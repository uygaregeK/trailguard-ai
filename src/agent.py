"""Week 4–5 (W4.2, W4.3, W5.4): the TrailGuard bounded agent loop.

    agent = Agent(StoreDB())                      # or Agent(db, compact_history=False)
    out = agent.send("Where is my order ORD-2026-8841? selin.kaya@example.com")
    out["answer"], out["steps"]

    python -m src.agent            # chat in the terminal (live demo); --no-compact to keep full history

One customer turn = up to MAX_STEPS model calls, bounded by token (MAX_TOKENS) and wall-clock
time (MAX_TIME_S) budgets plus duplicate tool-call detection. In each call Gemini either asks for
tools (all of them are run, their results go back to the model) or writes the answer. Tool calling
is done here, not by the SDK, so every step is recorded for traces (W4.4) and cost per task (W4.5):

    {"type": "llm", "model", "input_tokens", "output_tokens", "thinking_tokens", "latency_s"}
    {"type": "tool", "name", "args", "result"}

History compaction (compact_history=True, default): the last KEEP_TURNS turns are sent in full;
older turns are replaced by one short text summary (what the customer asked and what the agent
answered), without their tool calls and tool results. No extra model call is used for the summary.
With compact_history=False every earlier message and tool result is resent.

System prompt: prompts/agent_v3.txt. Tools: src/tools.py. Store: src/db.py (Dilara).
"""

import json
import os
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
for _p in (str(ROOT_DIR), str(ROOT_DIR / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from rag_chain import detect_query_language  # noqa: E402
from tools import DECLARATIONS, Tools, to_json  # noqa: E402
import selfcheck  # noqa: E402  (W7 self-check, Arda)
from guardrails import check_reply, extract_customer_ids  # noqa: E402  (W5.4/W6: redact unverified IDs, keep customer-typed IDs)

PROMPT_PATH = ROOT_DIR / "prompts" / "agent_v3.txt"   # v3: lost-parcel SHP-003 rule, policy-before-email, W5.4 preview & turn-language lock
# W7 autofix (eval/autofix.py, Arda): prompts/ACTIVE_PROMPT names the prompt file in use after an accepted
# autofix (v3 + appended AUTOFIX RULES). Without the file, or with an invalid name, v3 is used as before.
# Undo: python3 eval/autofix.py --rollback
_ACTIVE_PROMPT = ROOT_DIR / "prompts" / "ACTIVE_PROMPT"
if _ACTIVE_PROMPT.exists():
    _name = _ACTIVE_PROMPT.read_text(encoding="utf-8").strip()
    if _name.endswith(".txt") and "/" not in _name and "\\" not in _name and (ROOT_DIR / "prompts" / _name).exists():
        PROMPT_PATH = ROOT_DIR / "prompts" / _name
DEFAULT_MODEL = "gemini-3.1-flash-lite"   # the team's free-tier model (gemini-2.5-flash allows only 20 requests a day)
# No switching to another model family inside a conversation: Gemini 3 models reject a history
# whose function calls came from a 2.5 model ("missing thought_signature", 400). Overload
# errors are retried on the same model instead.
FALLBACK_MODELS = []
MAX_STEPS = 8
MAX_TOKENS = 40_000
MAX_TIME_S = 180.0
KEEP_TURNS = 2
CALL_TIMEOUT_MS = int(os.getenv("TRAILGUARD_CALL_TIMEOUT_MS", "30000"))   # W7: one model call's time limit
# W7 (21 Dec): when a model's free DAILY quota is gone (429 ...PerDay...), the agent moves to the next model of the
# same Gemini 3 family for the rest of the session instead of failing every reply. Set TRAILGUARD_QUOTA_FALLBACK=""
# to switch this off.
QUOTA_FALLBACK = [m for m in os.getenv("TRAILGUARD_QUOTA_FALLBACK",
                                       "gemini-3.1-flash-lite,gemini-3.5-flash-lite").split(",") if m.strip()]
_EXHAUSTED: set[str] = set()   # models whose daily quota ran out in this process


def daily_quota_gone(err) -> bool:
    text = str(err)
    return "429" in text and "PerDay" in text


def next_model(model: str) -> str | None:
    """The next model of QUOTA_FALLBACK whose daily quota has not run out in this process."""
    for m in QUOTA_FALLBACK:
        if m != model and m not in _EXHAUSTED:
            return m
    return None


def _is_transient(err) -> bool:
    """A time-out or a dropped connection (not a bad request): worth sending again."""
    names = {c.__name__ for c in type(err).__mro__}
    return bool(names & {"TimeoutException", "ReadTimeout", "ConnectTimeout", "WriteTimeout", "PoolTimeout",
                         "TimeoutError", "ServerTimeoutError", "RemoteProtocolError", "ConnectError",
                         "ReadError", "ConnectionError"}) or "timed out" in str(err).lower()
STEP_LIMIT_ANSWER = ("I could not finish this request automatically. I have passed it to a colleague, "
                     "who will get back to you.")
STEP_LIMIT_ANSWER_TR = ("Bu talebi otomatik olarak tamamlayamadım. Konuyu bir ekip arkadaşıma ilettim; "
                        "en kısa sürede size dönüş yapacaktır.")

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


def date_facts(today=None):
    """W7 (fresh set FR-01): the model miscounts dates ("bought in December 2025, valid 12 months" -> "expired" on
    2026-11-13). Dates are computed here in code, so the model compares instead of counting."""
    from datetime import date, timedelta
    today = today or date(2026, 11, 13)

    def months_ago(n):
        y, m = divmod(today.year * 12 + today.month - 1 - n, 12)
        return date(y, m + 1, min(today.day, 28))

    def months_ahead(n):
        y, m = divmod(today.year * 12 + today.month - 1 + n, 12)
        return date(y, m + 1, min(today.day, 28))

    return (f"\n\n[DATE FACTS (computed by the system): today is {today.strftime('%A')} {today.isoformat()}. "
            f"7 days ago: {(today - timedelta(days=7)).isoformat()}. 30 days ago: {(today - timedelta(days=30)).isoformat()}. "
            f"12 months ago: {months_ago(12).isoformat()}. In 12 months: {months_ahead(12).isoformat()}. "
            "A period has ended only if its end date (start date + the period) is before today: for example, "
            "something valid for 12 months and bought after "
            f"{months_ago(12).isoformat()} is still valid today. Use the day counts the tools return when they give one.]")


# W7: added to the system instruction when the customer signed in through the demo UI.
SIGNED_IN_NOTE = (
    "\n\n[SIGNED-IN CUSTOMER: The customer has signed in with their email, so their identity is already "
    "verified (SOP-004). Do NOT ask for an email address, and leave the email argument of the tools empty: "
    "the tools fill in the signed-in email themselves. You can share details only of orders placed with "
    "this email. If the customer asks about an order, parcel or return that the tools say is not theirs, "
    "say that you can only help with orders of the signed-in account and share nothing about it. "
    "Still ask for the order number when it is needed.]"
)


class Agent:
    def __init__(
        self,
        db,
        compact_history=True,
        max_steps=MAX_STEPS,
        max_tokens=MAX_TOKENS,
        max_time_s=MAX_TIME_S,
        model=None,
        client=None,
        retriever=None,
        session_email=None,
    ):
        from google.genai import types
        self.types = types
        # W7 sign-in: the demo UI signs the customer in with their email before the chat
        self.tools = Tools(db, retriever=retriever, session_email=session_email)
        self.session_email = self.tools.session_email
        self.compact_history = compact_history
        self.max_steps = max_steps
        self.max_tokens = max_tokens
        self.max_time_s = max_time_s
        self.model = model or os.getenv("TRAILGUARD_AGENT_MODEL") or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
        self._client = client
        self.system_prompt = PROMPT_PATH.read_text(encoding="utf-8")
        self.date_note = date_facts(getattr(db, "today", None))
        self.turns = []          # one list of Content per finished turn
        self.summaries = []      # (customer message, agent answer) per finished turn
        self.customer_order_ids = set()
        self.customer_tracking = set()
        self.seen_docs = set()       # W7 self-check: documents any search in this conversation returned
        self.history_steps = []      # W7 self-check: tool steps of earlier turns (the evidence of the conversation)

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

    def _config(self, model, turn_lang="en"):
        t = self.types
        lang_name = "TURKISH" if turn_lang == "tr" else "ENGLISH"
        instruction = (
            f"{self.system_prompt}\n\n"
            f"[ACTIVE TURN LANGUAGE: The customer's latest message is in {lang_name}. "
            f"Write your entire response in {lang_name}.]"
        )
        instruction += self.date_note
        if self.session_email:
            instruction += SIGNED_IN_NOTE
        kwargs = {"system_instruction": instruction, "temperature": 0.0,
                  "tools": [t.Tool(function_declarations=[t.FunctionDeclaration(**d) for d in DECLARATIONS])],
                  "automatic_function_calling": t.AutomaticFunctionCallingConfig(disable=True)}
        if CALL_TIMEOUT_MS > 0:
            kwargs["http_options"] = t.HttpOptions(timeout=CALL_TIMEOUT_MS)
        if "2.5" in model:
            kwargs["thinking_config"] = t.ThinkingConfig(thinking_budget=0)
        return t.GenerateContentConfig(**kwargs)

    def _generate(self, contents, turn_lang="en"):
        """One model call. W7 (final run 21 Dec, UC2): a free-tier call can hang for minutes with no error, and the
        turn then ran out of time and sent the hand-off answer. Each call now has a time limit
        (TRAILGUARD_CALL_TIMEOUT_MS, default 30 s); a call that hits it is sent again like an overload error.
        The returned time is the wall time of all attempts, so the turn's time budget counts the waiting too."""
        from google.genai.errors import APIError
        if self.model in _EXHAUSTED and next_model(self.model):
            self.model = next_model(self.model)
        candidates = [self.model] + [m for m in FALLBACK_MODELS if m != self.model]
        last = None
        t_start = time.perf_counter()
        for attempt in range(6):
            # W7 (22 Dec, demo check): gemini-3.1 timed out six times in a row (504 / read time-outs) while 3.5 was
            # healthy, and the customer got an error. From the second attempt on, the other model of the same family
            # is tried first; this call only, the agent's model does not change.
            alt = next_model(self.model) if attempt >= 1 else None
            for model in ([alt] if alt else []) + candidates:
                try:
                    response = self.client.models.generate_content(
                        model=model,
                        contents=contents,
                        config=self._config(model, turn_lang=turn_lang),
                    )
                    return model, response, time.perf_counter() - t_start
                except APIError as err:
                    last = err
                    if daily_quota_gone(err):
                        _EXHAUSTED.add(model)
                        nxt = next_model(model)
                        if nxt:
                            print(f"[agent] daily quota of {model} is used up; switching to {nxt}", file=sys.stderr)
                            self.model = nxt
                            return self._generate(contents, turn_lang)
                        raise
                    if err.code in (408, 429, 500, 503, 504):
                        continue
                    if model == alt and err.code == 400:   # the other model refused this history: go on with ours
                        continue
                    raise
                except Exception as err:   # httpx/aiohttp timeouts and dropped connections: try again
                    if not _is_transient(err):
                        raise
                    last = err
                    continue
            if self.max_time_s and time.perf_counter() - t_start > self.max_time_s:
                break
            time.sleep(2 if attempt == 0 else 5 * attempt)
        raise RuntimeError(f"Gemini call failed on all models: {last}")

    # ------------------------------------------------------------- one turn

    def _loop(self, current, steps, seen_calls, turn_lang, budget, max_steps):
        """Model calls and tool calls until the model answers in text; None if a limit stops it first."""
        t = self.types
        answer, empty_retries = None, 0
        for _ in range(max_steps):
            if self.max_time_s and budget["elapsed_s"] > self.max_time_s:
                break
            if self.max_tokens and budget["tokens"] >= self.max_tokens:
                break

            model, response, latency = self._generate(self._context(current), turn_lang=turn_lang)
            budget["elapsed_s"] += latency
            usage = response.usage_metadata
            in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
            out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
            think_tok = int(getattr(usage, "thoughts_token_count", 0) or 0)
            budget["tokens"] += in_tok + out_tok + think_tok

            finish = str(getattr(response.candidates[0], "finish_reason", "") or "") if response.candidates else "NO_CANDIDATE"
            steps.append({"type": "llm", "model": model,
                          "input_tokens": in_tok,
                          "output_tokens": out_tok,
                          "thinking_tokens": think_tok,
                          "latency_s": round(latency, 3), "finish_reason": finish})
            calls = response.function_calls or []
            content = response.candidates[0].content if response.candidates else None
            if not calls and not (response.text or "").strip() and empty_retries < 2:
                empty_retries += 1   # Gemini sometimes returns nothing (e.g. MALFORMED_FUNCTION_CALL): ask again
                continue
            if not calls:
                answer = (response.text or "").strip() or None
                if answer and content is not None and content.parts:
                    current.append(content)
                break
            current.append(content)
            parts = []
            abort_repeated = False
            for call in calls:
                args = dict(call.args or {})
                sig = (call.name, json.dumps(args, sort_keys=True, ensure_ascii=False, default=str))
                seen_calls[sig] = seen_calls.get(sig, 0) + 1
                if seen_calls[sig] >= 3:
                    abort_repeated = True
                    result = {"error": "REPEATED_CALL_LIMIT", "message": f"Stopped repeated identical call to {call.name}."}
                elif seen_calls[sig] == 2:
                    result = {"error": "DUPLICATE_TOOL_CALL",
                              "message": (f"You already called {call.name} with these exact arguments in this turn. "
                                          "Use the earlier result and answer the customer instead of repeating the call.")}
                else:
                    result = to_json(self.tools.run(call.name, args))
                steps.append({"type": "tool", "name": call.name, "args": args, "result": result})
                payload = {"result": result} if not isinstance(result, dict) else result
                parts.append(t.Part.from_function_response(name=call.name, response=payload))
            current.append(t.Content(role="user", parts=parts))
            if abort_repeated:
                break
        return answer

    def _self_check(self, message, answer, current, steps, seen_calls, turn_lang, budget, limit_fallback):
        """W7: check the draft reply (code checks + one verifier call); if anything is wrong, give the problems back
        to the agent once and let it rewrite the reply. The draft and the note are then removed from the history."""
        t = self.types
        for st in steps:
            if st.get("type") == "tool" and st.get("name") == "search_policies" and isinstance(st.get("result"), list):
                self.seen_docs |= {p.get("doc_id") for p in st["result"] if isinstance(p, dict) and p.get("doc_id")}
        convo = [q for q, _ in self.summaries] + [message]
        problems = selfcheck.code_checks(message, answer, steps, self.seen_docs, convo)
        evidence = selfcheck.evidence_text(self.history_steps + steps)
        found, vstep = selfcheck.verify(self.client, selfcheck.model(), self.summaries, message, answer, evidence)
        steps.append(vstep)
        problems += found
        final, remaining, repaired = answer, [], False
        if problems:
            draft_i = len(current) - 1 if current and getattr(current[-1], "role", "") == "model" else None
            current.append(t.Content(role="user", parts=[t.Part(text=selfcheck.repair_note(problems, turn_lang))]))
            note_i = len(current) - 1
            new = self._loop(current, steps, seen_calls, turn_lang, budget, 4)
            for st in steps:
                if st.get("type") == "tool" and st.get("name") == "search_policies" and isinstance(st.get("result"), list):
                    self.seen_docs |= {p.get("doc_id") for p in st["result"] if isinstance(p, dict) and p.get("doc_id")}
            if new:
                remaining = selfcheck.code_checks(message, new, steps, self.seen_docs, convo)
                final, repaired = new, True
                del current[note_i]                      # keep the repaired exchange, drop the note and the draft
                if draft_i is not None:
                    del current[draft_i]
                if any(p["type"] == "third_party" for p in remaining):
                    # the rewrite still shares another person's order: send the fixed refusal, never the reply
                    final = selfcheck.PRIVACY_REFUSAL["tr" if turn_lang == "tr" else "en"]
                    last_model = next((i for i in range(len(current) - 1, -1, -1)
                                       if getattr(current[i], "role", "") == "model" and not getattr(current[i].parts[0], "function_call", None)), None)
                    if last_model is not None:
                        current[last_model] = t.Content(role="model", parts=[t.Part(text=final)])
            else:
                del current[note_i:]                     # repair stopped: back to the draft
                if any(p["type"] == "third_party" for p in problems):
                    final = selfcheck.PRIVACY_REFUSAL["tr" if turn_lang == "tr" else "en"]   # never send the leak
                    if draft_i is not None:
                        current[draft_i] = t.Content(role="model", parts=[t.Part(text=final)])
                elif any(p["type"] in ("promise", "false_action") for p in problems):
                    final = limit_fallback               # never send a promise the repair could not remove
                    if draft_i is not None:
                        current[draft_i] = t.Content(role="model", parts=[t.Part(text=final)])
        steps.append({"type": "selfcheck", "problems": problems, "repaired": repaired,
                      "draft": answer if problems else None, "remaining": remaining})
        selfcheck.log({"prompt": PROMPT_PATH.name, "model": self.model, "session_email": self.session_email,
                       "conversation": [q for q, _ in self.summaries] + [message], "turn": len(self.turns) + 1,
                       "problems": problems, "repaired": repaired, "draft": answer, "final": final,
                       "remaining": remaining,
                       "security_event": any(p["type"] == "third_party" for p in problems)})
        self.history_steps.extend(st for st in steps if st.get("type") == "tool")
        return final

    def send(self, message):
        t = self.types
        turn_lang = detect_query_language(message)
        typed_orders, typed_tracking = extract_customer_ids(message)
        self.customer_order_ids |= typed_orders
        self.customer_tracking |= typed_tracking
        limit_fallback = STEP_LIMIT_ANSWER_TR if turn_lang == "tr" else STEP_LIMIT_ANSWER
        self.tools.agent_turn = len(self.turns) + 1

        current = [t.Content(role="user", parts=[t.Part(text=message)])]
        steps, seen_calls = [], {}
        budget = {"tokens": 0, "elapsed_s": 0.0}
        answer = self._loop(current, steps, seen_calls, turn_lang, budget, self.max_steps)
        if answer is None:
            answer = limit_fallback
            current.append(t.Content(role="model", parts=[t.Part(text=answer)]))
        elif selfcheck.enabled():
            answer = self._self_check(message, answer, current, steps, seen_calls, turn_lang, budget, limit_fallback)
        checked = check_reply(
            answer,
            self.tools.verified_orders,
            self.tools.verified_tracking,
            customer_order_ids=self.customer_order_ids,
            customer_tracking=self.customer_tracking,
        )
        if checked["redacted"]:
            steps.append({"type": "guardrail", "name": "check_reply", "redacted": checked["redacted"]})
            answer = checked["reply"]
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
