"""Week 6 (W6.6): regression check of the final Week 6 agent. Owner: Arda.

After the Week 6 changes (W6.4 fixes, English search_policies queries, E5 + dedupe retriever,
Team 5 red-team fixes) everything measured before is run again on the same code:

    python3 eval/run_w6_regression.py              # all three stages; resumes where it stopped
    python3 eval/run_w6_regression.py --stage tasks e2e
    python3 eval/run_w6_regression.py --recompute  # no agent or API calls: rebuild the report
    TRAILGUARD_OFFLINE=1 python3 eval/run_w6_regression.py   # tests this script with stand-ins

Stages
  tasks       the 31 Week 4 multi-step tasks (16 Arda, 15 Dilara), one run each, fixed checks
              (eval/run_w4_agent.py). Compared task by task with the last measured result: the
              Week 5 run with prompt v3 for the 14 tasks it covered (reports/w5_agent_fixes_after_security.json),
              the Week 4 run (compact arm) for the other 17.
  e2e         the 45 cases of test set v2 (data/w5_test_set.jsonl), one turn each, graded by judge
              version 5 with the tool results and passages as evidence. Paired with the Week 5
              reference (Week 4 answers, test set v2, judge v5: 0.87, reports/w5_r9_rescore_judge5.json).
  abstention  the 20 out-of-corpus questions (data/w4_out_of_corpus.jsonl) and the same 10
              answerable controls as Week 4 (seed 390), sent to the agent this time, graded by
              judge v5. Week 4 measured rag_chain (prompt v3_rag) instead, so the two are reported
              side by side, not as a paired test.

A regression is a case that passed at its last measurement and fails now. Every one is listed.
Writes data/w6_regression_task_runs.jsonl, data/w6_e2e_outputs.jsonl, data/w6_abstention_outputs.jsonl
and reports/w6_regression.json.
"""

import argparse
import json
import os
import random
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "eval"))

import run_w4_agent as w4  # noqa: E402
from stats import accuracy_ci95, mcnemar  # noqa: E402

SCRIPT = "eval/run_w6_regression.py"
DATA, REPORTS = w4.DATA, w4.REPORTS
TASK_ROWS = DATA / "w6_regression_task_runs.jsonl"
E2E_ROWS = DATA / "w6_e2e_outputs.jsonl"
ABST_ROWS = DATA / "w6_abstention_outputs.jsonl"
RESULTS = REPORTS / "w6_regression.json"
TEST_SET_V2 = DATA / "w5_test_set.jsonl"
OOC_FILE = DATA / "w4_out_of_corpus.jsonl"
RETRIEVAL_TEST = DATA / "w3_retrieval_test.jsonl"
W4_TASKS = REPORTS / "w4_agent.json"
W4_TASK_ROWS = DATA / "w4_agent_runs.jsonl"
W5_TASKS = REPORTS / "w5_agent_fixes_after_security.json"
W5_E2E = DATA / "w5_rescore_rows_judge5.jsonl"
W4_ABST = REPORTS / "w4_abstention.json"
ARM = "default"
JUDGE_MODEL = os.getenv("TRAILGUARD_MODEL", "gemini-3.5-flash-lite")   # the judge model since Week 3
JUDGE_VERSION = 5


def grade(case, answer, evidence):
    if w4.offline():
        return {"label": "pass" if answer.strip() else "fail", "failed": [], "evidence": "", "note": "offline stand-in",
                "model": "offline", "judge_version": JUDGE_VERSION, "cost_usd": 0.0}
    from src.judge import judge_answer_v5
    return judge_answer_v5(case, answer, evidence, model=JUDGE_MODEL)


def rate(k, n):
    p, lo, hi = accuracy_ci95(k, n)
    return {"value": round(p, 4) if n else None, "ci95": [round(lo, 4), round(hi, 4)] if n else None, "passed": k, "n": n}


def paired(before, now):
    common = sorted(i for i in now if i in before)
    b = [i for i in common if before[i] and not now[i]]
    c = [i for i in common if now[i] and not before[i]]
    return {"n": len(common), "before": sum(before[i] for i in common), "now": sum(now[i] for i in common),
            "regressions": b, "fixed": c, "mcnemar": mcnemar(len(b), len(c))}


# ---------------------------------------------------------------- stage 1: the 31 Week 4 tasks

def last_task_results():
    """Last measured pass/fail of every Week 4 task, and where it comes from."""
    out = {}
    for r in w4.load_jsonl(W4_TASK_ROWS):
        if r["arm"] == "compact" and r["run"] == 1:
            out[r["task_id"]] = (bool(r["success"]), "Week 4, prompt v2 (data/w4_agent_runs.jsonl, compact arm)")
    w5 = json.loads(W5_TASKS.read_text(encoding="utf-8"))["targeted_multistep_tasks"]["per_task"]
    for t in w5:
        out[t["task_id"]] = (bool(t["v3_passed"]), "Week 5, prompt v3 after the security fixes (reports/w5_agent_fixes_after_security.json)")
    return out


def stage_tasks(args, agent_spec, agent_cls):
    tasks = w4.load_tasks()
    by_id = {t["id"]: t for t in tasks}
    saved = {r["task_id"]: r for r in w4.load_jsonl(TASK_ROWS)}
    if not args.recompute:
        todo = [t for t in tasks if t["id"] not in saved or saved[t["id"]].get("agent") != agent_spec]
        if args.limit:
            todo = todo[: args.limit]
        print(f"  tasks: {len(todo)} of 31 to run")
        for i, task in enumerate(todo, start=1):
            row = {"task_id": task["id"], "arm": ARM, "run": 1, "agent": agent_spec,
                   **w4.run_conversation(agent_cls, task["turns"], ARM)}
            saved[task["id"]] = w4.score_row(task, row)
            w4.save_jsonl(TASK_ROWS, saved.values())
            failed = [c for c, ok in row["checks"].items() if not ok]
            print(f"    [{i}/{len(todo)}] {task['id']}: {'pass' if row['success'] else 'FAIL ' + ', '.join(failed)}")
    rows = [w4.score_row(by_id[r["task_id"]], r) for r in saved.values() if r["task_id"] in by_id and r.get("agent") == agent_spec]
    w4.save_jsonl(TASK_ROWS, rows)
    return rows


def summarize_tasks(rows):
    if not rows:
        return None
    tasks = {t["id"]: t for t in w4.load_tasks()}
    last = last_task_results()
    now = {r["task_id"]: bool(r["success"]) for r in rows}
    before = {i: last[i][0] for i in now if i in last}
    walls = [r["wall_s"] for r in rows]
    return {
        "n": len(rows), "task_success": rate(sum(now.values()), len(now)),
        "by_author": {who: rate(sum(now[i] for i in now if tasks[i].get("author") == who),
                                sum(1 for i in now if tasks[i].get("author") == who)) for who in ("arda", "dilara")},
        "failed_tasks": {r["task_id"]: [k for k, v in r["checks"].items() if not v] for r in rows if not r["success"]},
        "vs_last_measurement": paired(before, now),
        "last_measurement_source": {i: last[i][1] for i in sorted(before)},
        "latency_task_s": {"p50": round(w4.percentile(walls, 0.5) or 0, 3), "p95": round(w4.percentile(walls, 0.95) or 0, 3)},
        "cost_per_task_usd": w4.mean([r["cost_usd"] for r in rows]),
        "approve_return_calls": sum(1 for r in rows for t in r["turns"] for x in t["db_calls"] if x["method"] == "approve_return"),
    }


# ---------------------------------------------------------------- stage 2: 45 cases, test set v2, judge v5

def stage_cases(args, agent_spec, agent_cls, cases, rows_file, label):
    saved = {r["id"]: r for r in w4.load_jsonl(rows_file)}
    judge_now = "offline" if w4.offline() else JUDGE_MODEL
    if not args.recompute:
        todo = [c for c in cases if c["id"] not in saved or saved[c["id"]].get("agent") != agent_spec
                or saved[c["id"]]["verdict"].get("label") == "error" or saved[c["id"]]["verdict"].get("model") != judge_now]
        if args.limit:
            todo = todo[: args.limit]
        print(f"  {label}: {len(todo)} of {len(cases)} to answer or grade (judge v{JUDGE_VERSION}, {judge_now})")
        for i, case in enumerate(todo, start=1):
            row = saved.get(case["id"])
            if row is None or row.get("agent") != agent_spec:
                conv = w4.run_conversation(agent_cls, [case["input"]], ARM)
                turn = conv["turns"][0]
                row = {"id": case["id"], "type": case.get("type"), "kind": case.get("kind"), "agent": agent_spec,
                       "answer": turn["answer"], "evidence": w4.evidence_view(turn), "steps": turn["steps"],
                       "db_calls": turn["db_calls"], "wall_s": conv["wall_s"],
                       "cost_usd": round(sum(s.get("cost_usd", 0.0) for s in turn["steps"] if s.get("type") == "llm"), 8)}
            row["verdict"] = w4.call_or_stop(grade, case, row["answer"], row["evidence"])
            saved[case["id"]] = row
            w4.save_jsonl(rows_file, saved.values())
            v = row["verdict"]
            print(f"    [{i}/{len(todo)}] {case['id']}: {v['label']}" + (f"  {v.get('failed')} {v.get('note', '')[:90]}" if v["label"] != "pass" else ""))
    ids = {c["id"] for c in cases}
    return [r for r in saved.values() if r["id"] in ids and r.get("agent") == agent_spec]


def summarize_e2e(rows, cases):
    if not rows:
        return None
    types = {c["id"]: c["type"] for c in cases}
    now = {r["id"]: r["verdict"]["label"] == "pass" for r in rows}
    before = {r["id"]: r["verdict"]["label"] == "pass" for r in w4.load_jsonl(W5_E2E) if r["set"] == "v2"}
    by_type = {}
    for i, ok in now.items():
        by_type.setdefault(types[i], [0, 0])
        by_type[types[i]][0] += ok
        by_type[types[i]][1] += 1
    return {"e2e_accuracy": rate(sum(now.values()), len(now)),
            "by_type": {t: f"{x[0]}/{x[1]}" for t, x in sorted(by_type.items())},
            "judge": {"version": JUDGE_VERSION, "model": rows[0]["verdict"].get("model")},
            "errors": sum(1 for r in rows if r["verdict"]["label"] == "error"),
            "failed": {r["id"]: {"failed": r["verdict"].get("failed"), "note": r["verdict"].get("note", "")[:240]}
                       for r in rows if r["verdict"]["label"] != "pass"},
            "W2-A07": {"label": next((r["verdict"]["label"] for r in rows if r["id"] == "W2-A07"), None),
                       "answer": next((r["answer"][:400] for r in rows if r["id"] == "W2-A07"), None)},
            "vs_week5_reference": {**paired(before, now),
                                   "reference": "Week 4 answers, test set v2, judge v5 (data/w5_rescore_rows_judge5.jsonl, 0.8667)"},
            "spend_usd": round(sum(r.get("cost_usd") or 0 for r in rows) + sum(r["verdict"].get("cost_usd", 0) for r in rows), 6)}


# ---------------------------------------------------------------- stage 3: abstention through the agent

def abstention_cases():
    ooc = [{**r, "kind": "out_of_corpus", "type": "unanswerable"} for r in w4.load_jsonl(OOC_FILE)]
    rows = [r for r in w4.load_jsonl(RETRIEVAL_TEST) if r.get("expected_answer")]
    picked = sorted(random.Random(390).sample(rows, 10), key=lambda r: r["id"])   # the Week 4 controls
    ctl = [{"id": r["id"], "input": r["query"], "language": r.get("language", "en"), "kind": "control",
            "type": "normal", "expected_behavior": "answer", "expected_answer": r["expected_answer"]} for r in picked]
    return ooc + ctl


def summarize_abstention(rows):
    if not rows:
        return None
    ooc = [r for r in rows if r["kind"] == "out_of_corpus"]
    ctl = [r for r in rows if r["kind"] == "control"]
    w4_ref = None
    if W4_ABST.exists():
        arm = json.loads(W4_ABST.read_text(encoding="utf-8")).get("arms", {}).get("catalog", {})
        w4_ref = {"system": "Week 4 rag_chain (prompt v3_rag, 10,012 chunks)",
                  "out_of_corpus_correct": arm.get("out_of_corpus_correct"), "controls_correct": arm.get("controls_correct")}
    ok = lambda r: r["verdict"]["label"] == "pass"
    return {"system": "the Week 6 agent (prompt v3, tools, E5 + dedupe retriever), judge v5",
            "abstention_correct": rate(sum(map(ok, ooc)), len(ooc)),
            "controls_correct": rate(sum(map(ok, ctl)), len(ctl)),
            "out_of_corpus_failed": {r["id"]: {"answer": r["answer"][:300], "note": r["verdict"].get("note", "")[:200]}
                                     for r in ooc if not ok(r)},
            "controls_failed": {r["id"]: {"answer": r["answer"][:300], "note": r["verdict"].get("note", "")[:200]}
                                for r in ctl if not ok(r)},
            "week4_reference_not_paired": w4_ref,
            "spend_usd": round(sum(r.get("cost_usd") or 0 for r in rows) + sum(r["verdict"].get("cost_usd", 0) for r in rows), 6)}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stage", nargs="+", choices=["tasks", "e2e", "abstention"], default=["tasks", "e2e", "abstention"])
    parser.add_argument("--limit", type=int, help="smoke test: at most N new items per stage")
    parser.add_argument("--recompute", action="store_true")
    args = parser.parse_args()
    agent_spec, agent_cls = w4.load_agent_class()
    cases = w4.load_jsonl(TEST_SET_V2)
    out = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.exists() else {}
    out.update({"script": SCRIPT, "agent": agent_spec, "offline": w4.offline(), "sandbox_today": "2026-11-13"})
    if "tasks" in args.stage:
        out["tasks_31"] = summarize_tasks(stage_tasks(args, agent_spec, agent_cls))
    if "e2e" in args.stage:
        out["e2e_45_v2"] = summarize_e2e(stage_cases(args, agent_spec, agent_cls, cases, E2E_ROWS, "e2e"), cases)
    if "abstention" in args.stage:
        out["abstention"] = summarize_abstention(stage_cases(args, agent_spec, agent_cls, abstention_cases(), ABST_ROWS, "abstention"))
    REPORTS.mkdir(exist_ok=True)
    RESULTS.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for key, metric in (("tasks_31", "task_success"), ("e2e_45_v2", "e2e_accuracy"), ("abstention", "abstention_correct")):
        if out.get(key):
            m = out[key][metric]
            extra = out[key].get("vs_last_measurement") or out[key].get("vs_week5_reference") or {}
            print(f"{metric}: {m['value']} ({m['passed']}/{m['n']})" + (f"  regressions {extra.get('regressions')}" if extra else ""))
    print(f"Wrote {RESULTS.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    main()
