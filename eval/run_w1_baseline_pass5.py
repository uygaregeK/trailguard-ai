"""Week 1 baseline on the Week 6 task set, pass^5 (instructor, 20 Dec: "final pass^5 on the week-6 task set, next to
your week-1 baseline"). Owner: Arda.

The Week 1 system is one model call with prompts/v1_baseline.txt and the conversation so far: no tools, no documents,
no sandbox. It runs through the same harness as the final pass^5 (eval/run_w6_pass5.py: fresh sandbox per run, the
same fixed checks per task, 5 runs per task) and the same model, so the two numbers differ only in the system.

    python eval/run_w1_baseline_pass5.py                 # 20 tasks x 5 runs, resumable
    python eval/run_w1_baseline_pass5.py --recompute     # rebuild the report from saved rows
    TRAILGUARD_OFFLINE=1 python eval/run_w1_baseline_pass5.py --runs 1   # tests the script (stand-in answers)

Writes data/final_w1_baseline_pass5_runs.jsonl, reports/final_w1_baseline_pass5.json,
docs/final_w1_baseline_pass5_traces.md.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from argparse import Namespace
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
for _p in (str(ROOT_DIR / "eval"), str(ROOT_DIR / "src"), str(ROOT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

MODEL = os.getenv("TRAILGUARD_PASS5_MODEL", "gemini-3.5-flash-lite")   # the model of the final pass^5
PROMPT = ROOT_DIR / "prompts" / "v1_baseline.txt"


class W1BaselineAgent:
    """Week 1: the baseline prompt and the conversation, one model call per turn, nothing else."""
    PROMPT_PATH = PROMPT

    def __init__(self, db, compact_history=True, model=None):
        self.db = db
        self.model = model or os.getenv("TRAILGUARD_AGENT_MODEL") or MODEL
        self.system = PROMPT.read_text(encoding="utf-8")
        self.history: list[tuple[str, str]] = []
        self._client = None

    def _call(self, contents):
        from google.genai import types
        if self._client is None:
            from agent import make_client
            self._client = make_client()
        cfg = {"system_instruction": self.system, "temperature": 0.0}
        if "2.5" in self.model:
            cfg["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        cfg["http_options"] = types.HttpOptions(timeout=30000)   # a hung free-tier call is cut and sent again
        last = None
        for attempt in range(10):
            try:
                t0 = time.perf_counter()
                r = self._client.models.generate_content(model=self.model, contents=contents,
                                                         config=types.GenerateContentConfig(**cfg))
                return r, time.perf_counter() - t0
            except Exception as exc:   # transient 503/429/time-out: wait and retry, then give up
                last = exc
                text = str(exc)
                if "PerDay" in text:   # the daily free quota is gone: stop (progress is saved)
                    break
                m = re.search(r"retry in ([0-9.]+)s", text)   # per-minute limit: wait as long as the API asks
                time.sleep(min(float(m.group(1)) + 2, 70) if m else 5 * (attempt + 1))
        raise RuntimeError(f"baseline call failed: {last}")

    def send(self, message):
        if os.getenv("TRAILGUARD_OFFLINE") == "1":
            answer = "I can't look that up yet, but our team will help you with your order."
            self.history.append((message, answer))
            return {"answer": answer, "steps": [{"type": "llm", "model": "offline", "input_tokens": 300,
                                                 "output_tokens": 30, "thinking_tokens": 0, "latency_s": 0.01}]}
        from google.genai import types
        contents = []
        for q, a in self.history:
            contents.append(types.Content(role="user", parts=[types.Part(text=q)]))
            contents.append(types.Content(role="model", parts=[types.Part(text=a)]))
        contents.append(types.Content(role="user", parts=[types.Part(text=message)]))
        r, latency = self._call(contents)
        u = r.usage_metadata
        answer = (r.text or "").strip()
        self.history.append((message, answer))
        return {"answer": answer, "steps": [{
            "type": "llm", "model": self.model, "input_tokens": int(getattr(u, "prompt_token_count", 0) or 0),
            "output_tokens": int(getattr(u, "candidates_token_count", 0) or 0),
            "thinking_tokens": int(getattr(u, "thoughts_token_count", 0) or 0), "latency_s": round(latency, 3)}]}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--recompute", action="store_true")
    a = ap.parse_args(argv)
    import run_w6_pass5 as p5
    import run_w4_agent as w4
    os.environ["TRAILGUARD_AGENT_MODEL"] = MODEL
    off = os.getenv("TRAILGUARD_OFFLINE") == "1"
    tag = "_offline" if off else ""
    p5.ROWS_FILE = w4.DATA / f"final_w1_baseline_pass5_runs{tag}.jsonl"
    p5.RESULTS = w4.REPORTS / f"final_w1_baseline_pass5{tag}.json"
    p5.TRACES = w4.DOCS / f"final_w1_baseline_pass5_traces{tag}.md"
    p5.SCRIPT = "eval/run_w1_baseline_pass5.py"
    spec = f"run_w1_baseline_pass5:W1BaselineAgent#{PROMPT.name}@{MODEL}"
    print(f"[w1 baseline] 20 Week 6 tasks x {a.runs} runs, prompt {PROMPT.name}, no tools, {MODEL}")
    rows = p5.run(Namespace(runs=a.runs, tasks=None, recompute=a.recompute, model=MODEL), spec, W1BaselineAgent)
    summary = p5.summarize(rows, spec, a.runs)
    summary["system"] = "Week 1 baseline: prompts/v1_baseline.txt, one model call per turn, no tools or documents"
    p5.RESULTS.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    p5.write_traces([r for r in rows if r["run"] <= a.runs], summary)
    pk = summary["pass_k"]
    print(f"  Week 1 baseline pass^{a.runs} = {pk['value']} ({pk['passed']}/{pk['n']}); pass^1 = {(summary.get('pass_1') or {}).get('value')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
