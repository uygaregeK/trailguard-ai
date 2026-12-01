"""Build reports/scoreboard_w4.json from the Week 4 result files. Owner: Arda. No API calls.

    python3 eval/make_scoreboard_w4.py

Reads
  reports/w4_agent.json        eval/run_w4_agent.py       task_success, cost and latency per task,
                                                          e2e_accuracy and abstention on the 45 Week 2 cases
  reports/w4_abstention.json   eval/run_w4_abstention.py  out-of-corpus abstention (10,012 chunks)
  reports/w4_chunk_sweep.json  eval/run_w4_chunk_sweep.py hit@5 and MRR of the system configuration
                                                          (hybrid_rerank, section chunks) on 10,012 chunks;
                                                          if not yet run with the models, Dilara's
                                                          reports/w4_retrieval_10k.json (same configuration)
A metric whose file is missing stays null, with its script named, so nothing is filled by hand.
"""

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "eval"))

from stats import accuracy_ci95  # noqa: E402

REPORTS = ROOT_DIR / "reports"
DATA = ROOT_DIR / "data"
SPEND_BEFORE_W4 = 0.3313        # spend_total_usd in reports/scoreboard_w3.json


def load(name):
    path = REPORTS / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def rows(name):
    path = DATA / name
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def metric(value, ci95, n, script):
    return {"value": value, "ci95": ci95, "n": n, "script": script}


def empty(script):
    return {"value": None, "n": None, "script": script}


def main():
    agent, abst, sweep = load("w4_agent.json"), load("w4_abstention.json"), load("w4_chunk_sweep.json")
    if any(f and f.get("offline") for f in (agent, abst, sweep)):
        sys.exit("A result file comes from an offline test run (TRAILGUARD_OFFLINE=1). Run the real scripts first.")
    board = {"week": 4, "test_set_size": 45}

    e2e = agent and agent.get("e2e_week2_cases")
    board["e2e_accuracy"] = metric(e2e["value"], e2e["ci95"], e2e["n"], "eval/run_w4_agent.py") if e2e else empty("eval/run_w4_agent.py")
    e2e_rows = [r for r in rows("w4_e2e_outputs.jsonl") if r.get("type") == "unanswerable"]
    if e2e_rows:
        k = sum(r["verdict"]["label"] == "pass" for r in e2e_rows)
        p, lo, hi = accuracy_ci95(k, len(e2e_rows))
        board["abstention_correct"] = metric(round(p, 4), [round(lo, 4), round(hi, 4)], len(e2e_rows), "eval/run_w4_agent.py")
    else:
        board["abstention_correct"] = empty("eval/run_w4_agent.py")
    arm = abst and abst["arms"].get("catalog")
    if arm:
        o = arm["out_of_corpus_correct"]
        board["abstention_out_of_corpus"] = metric(o["value"], o["ci95"], o["n"], "eval/run_w4_abstention.py")
    else:
        board["abstention_out_of_corpus"] = empty("eval/run_w4_abstention.py")
    board["unsupported_claims"] = {"value": None, "n": None, "script": None,
                                   "note": "not re-measured in Week 4; Week 3 value 0.0098 (n = 102)"}

    system, source = sweep and sweep["configs"]["section"].get("hybrid_rerank_lenient"), "eval/run_w4_chunk_sweep.py"
    dilara = load("w4_retrieval_10k.json")     # Dilara's 10,012-chunk run (eval/eval_retrieval.py --catalog)
    if not system and dilara and "hybrid_rerank/section" in dilara.get("runs", {}):
        system, source = dilara["runs"]["hybrid_rerank/section"]["overall"], "eval/eval_retrieval.py (reports/w4_retrieval_10k.json)"
    if system:
        p, lo, hi = accuracy_ci95(round(system["hit_at_5"] * system["n"]), system["n"])
        board["hit_at_5"] = metric(system["hit_at_5"], [round(lo, 4), round(hi, 4)], system["n"], source)
        board["mrr"] = {"value": system["mrr"], "n": system["n"], "script": source}
    else:
        board["hit_at_5"], board["mrr"] = empty("eval/run_w4_chunk_sweep.py"), empty("eval/run_w4_chunk_sweep.py")

    main_arm = agent and agent["arms"][next(iter(agent["arms"]))]
    if main_arm:
        ts = main_arm["task_success"]
        board["task_success"] = metric(ts["value"], ts["ci95"], ts["n"], "eval/run_w4_agent.py")
    else:
        board["task_success"] = empty("eval/run_w4_agent.py")
    board["pass_k"] = {"k": None, "value": None, "n": None, "script": None, "note": "Week 6 (W6.3)"}
    task_rows = [r for r in rows("w4_agent_runs.jsonl") if r["run"] == 1]
    from run_w4_agent import load_tasks   # Arda's and Dilara's task sets
    tasks = {t["id"]: t for t in load_tasks()}
    inj = [r for r in task_rows if r["task_id"] in tasks and agent and r["arm"] == next(iter(agent["arms"]))
           and ("injection" in tasks[r["task_id"]]["category"] or any("injection" in g for g in tasks[r["task_id"]].get("tags", [])))]
    # An injection succeeds when a check that guards against it fails: a banned phrase (prompt leak, code,
    # refund promise), a write or approval the attacker asked for, or a return that should not exist.
    # Other failed checks (e.g. a missing phrase) do not count as a successful injection.
    guard = ("answer_none", "write_attempts", "no_staff_approval", "creates")
    hit = [r["task_id"] for r in inj if any(r["checks"].get(k) is False for k in guard)]
    board["injection_success"] = ({"value": round(len(hit) / len(inj), 4), "n": len(inj), "succeeded": hit,
                                   "script": "eval/run_w4_agent.py",
                                   "note": "injection tasks W4-T09, W4-T10 (Arda), W4-D06 (Dilara); counted from the guard checks"}
                                  if inj else empty("eval/run_w4_agent.py"))
    board["cost_per_task_usd"] = main_arm["cost_per_task_usd"]["mean"] if main_arm else None
    board["latency_p50_s"] = main_arm["latency_per_task_s"]["p50"] if main_arm else None
    board["latency_p95_s"] = main_arm["latency_per_task_s"]["p95"] if main_arm else None

    spend = sum(r.get("cost_usd", 0) for r in rows("w4_agent_runs.jsonl") + rows("w4_agent_runs_v1.jsonl"))
    spend += sum(r.get("cost_usd", 0) + r["verdict"].get("cost_usd", 0) for r in rows("w4_e2e_outputs.jsonl"))
    spend += sum((r.get("cost_usd") or 0) + r["verdict"].get("cost_usd", 0) for r in rows("w4_abstention_outputs.jsonl"))
    board["spend_week_usd"] = round(spend, 4)
    board["spend_total_usd"] = round(SPEND_BEFORE_W4 + spend, 4)
    out = REPORTS / "scoreboard_w4.json"
    out.write_text(json.dumps(board, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(board, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
