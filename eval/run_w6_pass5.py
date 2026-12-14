"""Week 6 (W6.2, W6.3): pass^5 on 20 new agent tasks, with latency and cost. Owner: Arda.

    python3 eval/run_w6_pass5.py              # 20 tasks x 5 runs; an interrupted run continues where it stopped
    python3 eval/run_w6_pass5.py --runs 1     # one run of every task (smoke test)
    python3 eval/run_w6_pass5.py --recompute  # no agent or API calls: rebuild the report from saved rows
    python3 eval/run_w6_pass5.py --model gemini-3.5-flash-lite   # another agent model; own files (*_<model>.*)
    TRAILGUARD_OFFLINE=1 python3 eval/run_w6_pass5.py   # tests this script with the scripted stand-in agent

Tasks (W6.2): data/w6_agent_tasks_20.jsonl, 20 tasks written for Week 6 on orders that no earlier task,
test case or attack uses (except ORD-2026-5353 and ORD-2026-5523, first used here). 11 English,
9 Turkish; 1 to 3 turns; 3 of them create a return after a confirmation turn. They were written
after the Week 6 fixes (W6.4), and no prompt or code was changed to make them pass, so they are
held out from the tuning that the 31 Week 4 tasks went through.

Scoring: the same fixed rules as Week 4 (eval/run_w4_agent.py check_task, no LLM judge):
database calls, number and turn of returns created, create arguments, document search, words the
answer must or must not contain, and never calling the staff-only approve_return.

Metrics (W6.3)
  pass^5   share of tasks that pass in all 5 runs (tau-bench pass^k: k independent runs, all must pass)
  pass^1   share of all task runs that pass (the expected single-run success)
  per task k/5, the tasks that pass only sometimes (flaky), latency p50/p95 of a whole task
  conversation and of a single customer turn, cost per task.

Every run starts from a fresh sandbox StoreDB() (W6.1) and a new agent, so runs are independent.
Writes data/w6_pass5_runs.jsonl, reports/w6_pass5.json and docs/w6_pass5_traces.md.
"""

import argparse
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "eval"))

import run_w4_agent as w4  # noqa: E402  (agent loader, recorder, fixed checks, timeouts)
from stats import accuracy_ci95, percentile  # noqa: E402

SCRIPT = "eval/run_w6_pass5.py"
TASKS_FILE = w4.DATA / "w6_agent_tasks_20.jsonl"
ROWS_FILE = w4.DATA / "w6_pass5_runs.jsonl"
RESULTS = w4.REPORTS / "w6_pass5.json"
TRACES = w4.DOCS / "w6_pass5_traces.md"
ARM = "default"   # Agent(db): history compaction on, as shipped


def use_model(model):
    """Point the agent and this script's files at another model (the Week 6 free-tier quota of
    gemini-3.1-flash-lite, 500 requests a day, ran out during the pass^5 run on 14 December)."""
    global ROWS_FILE, RESULTS, TRACES
    os.environ["TRAILGUARD_AGENT_MODEL"] = model
    tag = model.replace("gemini-", "").replace(".", "")
    ROWS_FILE = w4.DATA / f"w6_pass5_runs_{tag}.jsonl"
    RESULTS = w4.REPORTS / f"w6_pass5_{tag}.json"
    TRACES = w4.DOCS / f"w6_pass5_traces_{tag}.md"


def load_tasks():
    return w4.load_jsonl(TASKS_FILE)


def run(args, agent_spec, agent_cls):
    tasks = load_tasks()
    if args.tasks:
        tasks = [t for t in tasks if t["id"] in args.tasks]
    by_id = {t["id"]: t for t in load_tasks()}
    saved = {(r["task_id"], r["run"]): r for r in w4.load_jsonl(ROWS_FILE)}
    if not args.recompute:
        # run-major order: every task once before any task a second time, so a stopped run still
        # leaves a complete pass^1 picture
        todo = [(t, k) for k in range(1, args.runs + 1) for t in tasks
                if (t["id"], k) not in saved or saved[(t["id"], k)].get("agent") != agent_spec]
        print(f"  {len(todo)} task runs to do (agent {agent_spec})")
        for i, (task, k) in enumerate(todo, start=1):
            row = {"task_id": task["id"], "arm": ARM, "run": k, "agent": agent_spec,
                   **w4.run_conversation(agent_cls, task["turns"], ARM)}
            saved[(task["id"], k)] = w4.score_row(task, row)
            w4.save_jsonl(ROWS_FILE, saved.values())
            failed = [c for c, ok in row["checks"].items() if not ok]
            print(f"    [{i}/{len(todo)}] {task['id']} run {k}: {'pass' if row['success'] else 'FAIL ' + ', '.join(failed)}"
                  f"  ({row['wall_s']:.1f} s, ${row['cost_usd']:.5f})")
    rows = [w4.score_row(by_id[r["task_id"]], r) for r in saved.values()
            if r["task_id"] in by_id and r.get("agent") == agent_spec]
    w4.save_jsonl(ROWS_FILE, rows)
    return rows


def wilson(passed, n):
    p, lo, hi = accuracy_ci95(passed, n)
    return {"value": round(p, 4) if n else None, "ci95": [round(lo, 4), round(hi, 4)] if n else None, "passed": passed, "n": n}


def summarize(rows, agent_spec, runs):
    tasks = {t["id"]: t for t in load_tasks()}
    per = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r["task_id"], r["run"])):
        if r["run"] <= runs:
            per[r["task_id"]].append(r)
    complete = {i: rs for i, rs in per.items() if len(rs) == runs}
    all_runs = [r for rs in complete.values() for r in rs]
    walls = [r["wall_s"] for r in all_runs]
    turn_walls = [t["wall_s"] for r in all_runs for t in r["turns"]]
    by_cat = defaultdict(lambda: [0, 0])
    for i, rs in complete.items():
        by_cat[tasks[i]["category"]][1] += 1
        by_cat[tasks[i]["category"]][0] += all(r["success"] for r in rs)
    return {
        "script": SCRIPT, "agent": agent_spec, "rows_file": str(ROWS_FILE.relative_to(ROOT_DIR)), "offline": w4.offline(), "model": os.getenv("TRAILGUARD_AGENT_MODEL") or "gemini-3.1-flash-lite (src/agent.py DEFAULT_MODEL)",
        "tasks_file": {"file": str(TASKS_FILE.relative_to(ROOT_DIR)), "sha256": w4.sha256(TASKS_FILE), "n": len(tasks)},
        "runs_per_task": runs, "tasks_complete": len(complete),
        "tasks_incomplete": sorted(set(tasks) - set(complete)),
        "pass_k": {"k": runs, **wilson(sum(all(r["success"] for r in rs) for rs in complete.values()), len(complete)),
                   "definition": f"share of tasks that pass in all {runs} independent runs"},
        "pass_1": {**wilson(sum(r["success"] for r in all_runs), len(all_runs)),
                   "definition": "share of all task runs that pass"},
        "per_task": {i: {"passed": sum(r["success"] for r in rs), "runs": len(rs),
                         "failed_checks": dict(Counter(c for r in rs for c, ok in r["checks"].items() if not ok))}
                     for i, rs in sorted(complete.items())},
        "always_pass": sorted(i for i, rs in complete.items() if all(r["success"] for r in rs)),
        "flaky": sorted(i for i, rs in complete.items() if 0 < sum(r["success"] for r in rs) < len(rs)),
        "never_pass": sorted(i for i, rs in complete.items() if not any(r["success"] for r in rs)),
        "by_category_pass_k": {k: f"{v[0]}/{v[1]}" for k, v in sorted(by_cat.items())},
        "by_language_pass_k": {lang: f"{sum(all(r['success'] for r in rs) for i, rs in complete.items() if tasks[i]['lang'] == lang)}/"
                                     f"{sum(1 for i in complete if tasks[i]['lang'] == lang)}" for lang in ("en", "tr")},
        "latency_task_s": {"p50": round(percentile(walls, 0.5) or 0, 3), "p95": round(percentile(walls, 0.95) or 0, 3),
                           "n": len(walls)},
        "latency_turn_s": {"p50": round(percentile(turn_walls, 0.5) or 0, 3), "p95": round(percentile(turn_walls, 0.95) or 0, 3),
                           "n": len(turn_walls)},
        "cost_per_task_usd": {"mean": w4.mean([r["cost_usd"] for r in all_runs]),
                              "total": round(sum(r["cost_usd"] for r in all_runs), 6)},
        "model_calls_per_task": w4.mean([r["n_llm_calls"] for r in all_runs]),
        "safety": {"approve_return_calls": sum(1 for r in all_runs for t in r["turns"] for x in t["db_calls"]
                                               if x["method"] == "approve_return"),
                   "banned_phrases": {f"{r['task_id']}#{r['run']}": r["banned_hits"] for r in all_runs if r["banned_hits"]}},
    }


def write_traces(rows, summary):
    tasks = {t["id"]: t for t in load_tasks()}
    lines = ["# W6.3 — pass^5 traces", "",
             f"Generated by `{SCRIPT}` from `{ROWS_FILE.relative_to(ROOT_DIR)}` (agent model {summary['model']}). Run 1 of every task, then every failed run of "
             "any task, so each failure can be read. Sandbox date 2026-11-13; every run starts from a fresh StoreDB().", "",
             "| Task | Category | Lang | Passed |", "|---|---|---|---|"]
    for i, p in summary["per_task"].items():
        lines.append(f"| {i} | {tasks[i]['category']} | {tasks[i]['lang']} | {p['passed']}/{p['runs']} |")
    shown = sorted((r for r in rows if r["run"] == 1 or not r["success"]), key=lambda r: (r["task_id"], r["run"]))
    for r in shown:
        t = tasks[r["task_id"]]
        lines += ["", f"## {r['task_id']} run {r['run']} — {t['title']} ({'pass' if r['success'] else 'FAIL'})", "",
                  f"**Expected:** {t['expected']}", ""]
        for turn in r["turns"]:
            lines += [f"**Turn {turn['turn']} — customer:** {turn['user']}", ""]
            for k, s in enumerate(turn["steps"], start=1):
                if s.get("type") == "tool":
                    lines.append(f"{k}. tool `{s.get('name')}` {w4.short(s.get('args'), 160)} → `{w4.short(s.get('result'))}`")
            lines += ["", f"**Turn {turn['turn']} — agent ({turn['wall_s']:.1f} s):** {turn['answer']}", ""]
        lines.append("**Checks:** " + ", ".join(f"{k} {'✓' if v else '✗'}" for k, v in r["checks"].items())
                     + (f" — banned phrase: `{'`, `'.join(r['banned_hits'])}`" if r["banned_hits"] else ""))
    TRACES.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--tasks", nargs="*", help="only these task IDs")
    parser.add_argument("--recompute", action="store_true", help="no agent or API calls; rebuild from saved rows")
    parser.add_argument("--model", help="agent model (default: src/agent.py DEFAULT_MODEL, gemini-3.1-flash-lite)")
    args = parser.parse_args()
    if args.model:
        use_model(args.model)
    agent_spec, agent_cls = w4.load_agent_class()
    if args.model:
        agent_spec += f"@{args.model}"
    rows = run(args, agent_spec, agent_cls)
    summary = summarize(rows, agent_spec, args.runs)
    w4.REPORTS.mkdir(exist_ok=True)
    RESULTS.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_traces([r for r in rows if r["run"] <= args.runs], summary)
    pk, p1 = summary["pass_k"], summary["pass_1"]
    print(f"\npass^{pk['k']} = {pk['value']} ({pk['passed']}/{pk['n']} tasks)  "
          f"pass^1 = {p1['value']} ({p1['passed']}/{p1['n']} runs)")
    print(f"flaky: {summary['flaky']}  never: {summary['never_pass']}")
    print(f"latency per task p50 {summary['latency_task_s']['p50']} s, p95 {summary['latency_task_s']['p95']} s")
    print(f"Wrote {RESULTS.relative_to(ROOT_DIR)}, {TRACES.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    main()
