"""Week 4 (W4.2): the TrailGuard agent loop.

    agent = Agent(StoreDB())                      # or Agent(db, compact_history=False)
    out = agent.send("Where is my order ORD-2026-8841? selin.kaya@example.com")
    out["answer"], out["steps"]

    python -m src.agent            # chat in the terminal (live demo); --no-compact to keep full history

One customer turn = up to MAX_STEPS model calls. In each call Gemini either asks for tools
(all of them are run, their results go back to the model) or writes the answer. Tool
calling is done here, not by the SDK, so every step is recorded for the traces (W4.4) and
the cost per task (W4.5):

    {"type": "llm", "model", "input_tokens", "output_tokens", "thinking_tokens", "latency_s"}
    {"type": "tool", "name", "args", "result"}

History compaction (compact_history=True, default): the last KEEP_TURNS turns are sent in
full; older turns are replaced by one short text summary (what the customer asked and what
the agent answered), without their tool calls and tool results. No extra model call is used
for the summary. With compact_history=False every earlier message and tool result is resent.

System prompt: prompts/agent_v1.txt. Tools: src/tools.py. Store: src/db.py (Dilara).
"""

import os
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from tools import DECLARATIONS, Tools, to_json  # noqa: E402

PROMPT_PATH = ROOT_DIR / "prompts" / "agent_v2.txt"   # v1: first Week 4 run (answered English customers with Turkish names in Turkish)
DEFAULT_MODEL = "gemini-3.1-flash-lite"   # the team's free-tier model (gemini-2.5-flash allows only 20 requests a day)
# No switching to another model family inside a conversation: Gemini 3 models reject a history
# whose function calls came from a 2.5 model ("missing thought_signature", 400). Overload
# errors are retried on the same model instead.
FALLBACK_MODELS = []
MAX_STEPS = 8
KEEP_TURNS = 2
STEP_LIMIT_ANSWER = ("I could not finish this request automatically. I have passed it to a colleague, "
                     "who will get back to you.")

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT_DIR / ".env")
except ImportError:
    pass


def make_client():
    from google import genai
    from google.genai import types
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set. Copy .env.example to .env and add the key.")
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(
        api_version="v1beta", retry_options=types.HttpRetryOptions(attempts=1)))


class Agent:
    def __init__(self, db, compact_history=True, max_steps=MAX_STEPS, model=None, client=None, retriever=None):
        from google.genai import types
        self.types = types
        self.tools = Tools(db, retriever=retriever)
        self.compact_history = compact_history
        self.max_steps = max_steps
        self.model = model or os.getenv("TRAILGUARD_AGENT_MODEL") or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
        self._client = client
        self.system_prompt = PROMPT_PATH.read_text(encoding="utf-8")
        self.turns = []          # one list of Content per finished turn
        self.summaries = []      # (customer message, agent answer) per finished turn

    @property
    def client(self):
        if self._client is None:
            self._client = make_client()
        return self._client

    # ------------------------------------------------------------- context

    def _context(self, current):
        t = self.types
        if not self.compact_history or len(self.turns) <= KEEP_TURNS:
            older = [c for turn in self.turns for c in turn]
            return older + current
        cut = len(self.turns) - KEEP_TURNS
        lines = [f"- Customer: {q}\n  Agent: {a}" for q, a in self.summaries[:cut]]
        summary = t.Content(role="user", parts=[t.Part(text="Summary of the earlier conversation (tool results "
                                                            "not kept; call the tools again if needed):\n" + "\n".join(lines))])
        ack = t.Content(role="model", parts=[t.Part(text="Understood.")])
        recent = [c for turn in self.turns[cut:] for c in turn]
        return [summary, ack] + recent + current

    def _config(self, model):
        t = self.types
        kwargs = {"system_instruction": self.system_prompt, "temperature": 0.0,
                  "tools": [t.Tool(function_declarations=[t.FunctionDeclaration(**d) for d in DECLARATIONS])],
                  "automatic_function_calling": t.AutomaticFunctionCallingConfig(disable=True)}
        if "2.5" in model:
            kwargs["thinking_config"] = t.ThinkingConfig(thinking_budget=0)
        return t.GenerateContentConfig(**kwargs)

    def _generate(self, contents):
        from google.genai.errors import APIError
        candidates = [self.model] + [m for m in FALLBACK_MODELS if m != self.model]
        last = None
        for attempt in range(6):
            for model in candidates:
                try:
                    t0 = time.perf_counter()
                    response = self.client.models.generate_content(model=model, contents=contents, config=self._config(model))
                    return model, response, time.perf_counter() - t0
                except APIError as err:
                    last = err
                    if err.code in (429, 500, 503, 504):
                        continue
                    raise
            time.sleep(5 * (attempt + 1))
        raise RuntimeError(f"Gemini call failed on all models: {last}")

    # ------------------------------------------------------------- one turn

    def send(self, message):
        t = self.types
        current = [t.Content(role="user", parts=[t.Part(text=message)])]
        steps, answer, empty_retries = [], None, 0
        for _ in range(self.max_steps):
            model, response, latency = self._generate(self._context(current))
            usage = response.usage_metadata
            finish = str(getattr(response.candidates[0], "finish_reason", "") or "") if response.candidates else "NO_CANDIDATE"
            steps.append({"type": "llm", "model": model,
                          "input_tokens": int(getattr(usage, "prompt_token_count", 0) or 0),
                          "output_tokens": int(getattr(usage, "candidates_token_count", 0) or 0),
                          "thinking_tokens": int(getattr(usage, "thoughts_token_count", 0) or 0),
                          "latency_s": round(latency, 3), "finish_reason": finish})
            calls = response.function_calls or []
            content = response.candidates[0].content if response.candidates else None
            if not calls and not (response.text or "").strip() and empty_retries < 2:
                empty_retries += 1   # Gemini sometimes returns nothing (e.g. MALFORMED_FUNCTION_CALL): ask again
                continue
            if not calls:
                answer = (response.text or "").strip() or STEP_LIMIT_ANSWER
                if content is not None and content.parts:
                    current.append(content)
                break
            current.append(content)
            parts = []
            for call in calls:
                args = dict(call.args or {})
                result = to_json(self.tools.run(call.name, args))
                steps.append({"type": "tool", "name": call.name, "args": args, "result": result})
                payload = {"result": result} if not isinstance(result, dict) else result
                parts.append(t.Part.from_function_response(name=call.name, response=payload))
            current.append(t.Content(role="user", parts=parts))
        if answer is None:
            answer = STEP_LIMIT_ANSWER
            current.append(t.Content(role="model", parts=[t.Part(text=answer)]))
        self.turns.append(current)
        self.summaries.append((message, answer))
        return {"answer": answer, "steps": steps}


def main():
    from db import StoreDB  # noqa: E402  (Dilara)
    agent = Agent(StoreDB(), compact_history="--no-compact" not in sys.argv)
    print("TrailGuard agent (sandbox, today 2026-11-13). Empty line to quit.")
    while True:
        try:
            message = input("\nCustomer: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not message:
            break
        out = agent.send(message)
        for s in out["steps"]:
            if s["type"] == "tool":
                print(f"  [tool] {s['name']}({', '.join(f'{k}={v}' for k, v in s['args'].items())})")
        print(f"\nTrailGuard: {out['answer']}")


if __name__ == "__main__":
    main()
