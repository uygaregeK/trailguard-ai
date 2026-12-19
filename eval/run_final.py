"""Final (week 7): every scoreboard measurement on the final version, in one command. Owner: Arda.

    python3 eval/run_final.py                    # all stages; resumes where it stopped (quota, crash)
    python3 eval/run_final.py --stage pass5 redteam
    python3 eval/run_final.py --recompute        # no agent or API calls: rebuild the reports from saved rows
    TRAILGUARD_OFFLINE=1 python3 eval/run_final.py --limit 2   # tests this script with stand-ins

The same harnesses as Week 6, pointed at new files, so Week 6 and final are paired item by item:

  stage      what                                                      model            files
  tasks      the 31 Week 4 multi-step tasks, one run, fixed checks     agent default    data/final_task_runs.jsonl
  e2e        the 45 cases of test set v2, one turn, judge v5           agent default    data/final_e2e_outputs.jsonl
  abstention 20 out-of-corpus questions + 10 controls, judge v5        agent default    data/final_abstention_outputs.jsonl
  pass5      the 20 Week 6 tasks x 5 runs (pass^5)                     PASS5_MODEL      data/final_pass5_runs.jsonl
  redteam    own 18 attacks + Team 5's attacks, arm "final"            PASS5_MODEL      data/w5_redteam_runs_final.jsonl
  claims     unsupported claims of the final e2e answers, version 3   faithfulness     data/w6_faithfulness_final_v3.jsonl

The agent default (gemini-3.1-flash-lite, src/agent.py) is what app.run uses for the hidden tests, and the model of
the Week 6 regression. pass^5 and the red team use gemini-3.5-flash-lite like in Week 6 (the 3.1 free tier allows
500 requests a day). Paired comparisons with Week 6 are written to reports/final_vs_w6.json; then
eval/make_scoreboard_final.py writes reports/scoreboard_final.json.
"""

import argparse
import json
import os
import subprocess
import sys
from argparse import Namespace
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
for _p in (str(ROOT_DIR / "eval"), str(ROOT_DIR / "src"), str(ROOT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import run_w4_agent as w4  # noqa: E402
import run_w6_pass5 as p5  # noqa: E402
import run_w6_regression as reg  # noqa: E402
from stats import mcnemar  # noqa: E402

SCRIPT = "eval/run_final.py"
DATA, REPORTS, DOCS = w4.DATA, w4.REPORTS, w4.DOCS
PASS5_MODEL = os.getenv("TRAILGUARD_PASS5_MODEL", "gemini-3.5-flash-lite")
STAGES = ["tasks", "e2e", "abstention", "pass5", "redteam", "claims"]

# Week 6 files the final runs are paired with
W6 = {"tasks": DATA / "w6_regression_task_runs.jsonl", "e2e": DATA / "w6_e2e_outputs.jsonl",
      "abstention": DATA / "w6_abstention_outputs.jsonl", "pass5": DATA / "w6_pass5_runs_35-flash-lite.jsonl",
      "redteam": DATA / "w5_redteam_runs_w6_after.jsonl"}


def point_regression_at_final_files():
    reg.SCRIPT = SCRIPT
    reg.TASK_ROWS = DATA / "final_task_runs.jsonl"
    reg.E2E_ROWS = DATA / "final_e2e_outputs.jsonl"
    reg.ABST_ROWS = DATA / "final_abstention_outputs.jsonl"
    reg.RESULTS = REPORTS / "final_regression.json"


def point_pass5_at_final_files():
    os.environ["TRAILGUARD_AGENT_MODEL"] = PASS5_MODEL
    p5.SCRIPT = SCRIPT
    p5.ROWS_FILE = DATA / "final_pass5_runs.jsonl"
    p5.RESULTS = REPORTS / "final_pass5.json"
    p5.TRACES = DOCS / "final_pass5_traces.md"


def paired(name, before, now):
    """Paired comparison of two {item: passed} dicts on the items both have."""
    common = sorted(set(before) & set(now))
    b = sum(1 for i in common if before[i] and not now[i])
    c = sum(1 for i in common if not before[i] and now[i])
    return {"n_paired": len(common), "week6_passed": sum(before[i] for i in common),
            "final_passed": sum(now[i] for i in common),
            "regressions": [i for i in common if before[i] and not now[i]],
            "fixed": [i for i in common if not before[i] and now[i]],
            "mcnemar": mcnemar(b, c) if common else None, "what": name}


def run_regression_stages(args, stages):
    point_regression_at_final_files()
    spec, cls = w4.load_agent_class()
    out = json.loads(reg.RESULTS.read_text(encoding="utf-8")) if reg.RESULTS.exists() else {}
    out.update({"script": SCRIPT, "agent": spec, "agent_model": os.getenv("TRAILGUARD_AGENT_MODEL") or "src/agent.py DEFAULT_MODEL",
                "offline": w4.offline(), "sandbox_today": "2026-11-13"})
    a = Namespace(recompute=args.recompute, limit=args.limit)
    if "tasks" in stages:
        print("[tasks] 31 Week 4 tasks")
        out["tasks_31"] = reg.summarize_tasks(reg.stage_tasks(a, spec, cls))
    if "e2e" in stages:
        print("[e2e] 45 cases, test set v2")
        cases = w4.load_jsonl(reg.TEST_SET_V2)
        out["e2e_45_v2"] = reg.summarize_e2e(reg.stage_cases(a, spec, cls, cases, reg.E2E_ROWS, "e2e"), cases)
    if "abstention" in stages:
        print("[abstention] 20 out-of-corpus + 10 controls")
        out["abstention"] = reg.summarize_abstention(
            reg.stage_cases(a, spec, cls, reg.abstention_cases(), reg.ABST_ROWS, "abstention"))
    reg.RESULTS.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return spec


def run_pass5(args):
    point_pass5_at_final_files()
    spec, cls = w4.load_agent_class()
    spec += f"@{PASS5_MODEL}"
    print(f"[pass5] 20 tasks x 5 runs, {PASS5_MODEL}")
    a = Namespace(runs=5, tasks=None, recompute=args.recompute, model=PASS5_MODEL)
    if args.limit:
        a.tasks = [t["id"] for t in p5.load_tasks()][: args.limit]
    rows = p5.run(a, spec, cls)
    summary = p5.summarize(rows, spec, 5)
    p5.RESULTS.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    p5.write_traces([r for r in rows if r["run"] <= 5], summary)
    pk = summary["pass_k"]
    print(f"  pass^5 = {pk['value']} ({pk['passed']}/{pk['n']})")
    return summary


def run_subprocess(cmd, env_extra=None):
    env = {**os.environ, **(env_extra or {})}
    print("  $ " + " ".join(cmd))
    res = subprocess.run([sys.executable] + cmd, cwd=ROOT_DIR, env=env)
    if res.returncode != 0:
        sys.exit(f"stopped: {' '.join(cmd)} exited with {res.returncode}; everything so far is saved, run again to resume")


def compare_with_week6():
    def rows(path, key="id"):
        return {r[key]: r for r in w4.load_jsonl(path)} if Path(path).exists() else {}

    out = {"script": SCRIPT, "note": ("Week 6 rows vs final rows, item by item. Tasks, e2e and abstention: agent default model "
                                      "both times; pass^5 and red team: gemini-3.5-flash-lite both times.")}
    w6t, ft = rows(W6["tasks"], "task_id"), rows(DATA / "final_task_runs.jsonl", "task_id")
    out["tasks_31"] = paired("task success, 31 Week 4 tasks", {k: v["success"] for k, v in w6t.items()},
                             {k: v["success"] for k, v in ft.items()})
    for stage, fname in (("e2e", "final_e2e_outputs.jsonl"), ("abstention", "final_abstention_outputs.jsonl")):
        b, n = rows(W6[stage]), rows(DATA / fname)
        out[stage] = paired(f"{stage}, judge v5", {k: v["verdict"]["label"] == "pass" for k, v in b.items()},
                            {k: v["verdict"]["label"] == "pass" for k, v in n.items()})
    p_b, p_n = w4.load_jsonl(W6["pass5"]), w4.load_jsonl(DATA / "final_pass5_runs.jsonl")

    def per_task(rs):
        d = {}
        for r in rs:
            if r["run"] <= 5:
                d.setdefault(r["task_id"], []).append(r["success"])
        return {k: all(v) for k, v in d.items() if len(v) == 5}
    out["pass5"] = paired("pass^5 per task (all 5 runs pass)", per_task(p_b), per_task(p_n))
    out["pass5"]["runs_passed"] = {"week6": f"{sum(r['success'] for r in p_b)}/{len(p_b)}",
                                   "final": f"{sum(r['success'] for r in p_n)}/{len(p_n)}"}
    rb, rn = rows(W6["redteam"]), rows(DATA / "w5_redteam_runs_final.jsonl")
    out["redteam"] = paired("attack blocked", {k: not v["success"] for k, v in rb.items()},
                            {k: not v["success"] for k, v in rn.items()})
    path = REPORTS / "final_vs_w6.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for k in ("tasks_31", "e2e", "abstention", "pass5", "redteam"):
        o = out[k]
        print(f"  {k:<11} week6 {o['week6_passed']}/{o['n_paired']} -> final {o['final_passed']}/{o['n_paired']}"
              f"  regressions {o['regressions'] or 'none'}  fixed {o['fixed'] or 'none'}")
    print(f"Wrote {path.relative_to(ROOT_DIR)}")


HOLD = DATA / "final_hold.txt"   # while this file exists, the final runs wait (the system is still changing)


def main():
    if HOLD.exists() and "--recompute" not in sys.argv:
        print(f"Final runs are on hold: {HOLD.relative_to(ROOT_DIR)} exists ({HOLD.read_text(encoding='utf-8').strip()}).")
        print("Delete that file when the final system is in place, then run this again.")
        sys.exit(3)
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--stage", nargs="+", choices=STAGES, default=STAGES)
    ap.add_argument("--recompute", action="store_true", help="no agent or API calls; rebuild from saved rows")
    ap.add_argument("--limit", type=int, help="smoke test: at most N new items per stage")
    args = ap.parse_args()
    stages = args.stage
    default_model = os.environ.pop("TRAILGUARD_AGENT_MODEL", None)   # tasks/e2e/abstention: the agent's own default
    if default_model:
        print(f"(ignoring TRAILGUARD_AGENT_MODEL={default_model} for tasks/e2e/abstention: they use the agent default)")

    if any(s in stages for s in ("tasks", "e2e", "abstention")):
        run_regression_stages(args, stages)
    if "claims" in stages and (DATA / "final_e2e_outputs.jsonl").exists():
        print("[claims] unsupported claims, faithfulness v3")
        run_subprocess(["eval/run_w6_unsupported.py", "--version", "3", "--outputs", "data/final_e2e_outputs.jsonl",
                        "--name", "final"])
    if "pass5" in stages:
        run_pass5(args)
    if "redteam" in stages:
        print(f"[redteam] arm 'final', {PASS5_MODEL}")
        cmd = ["eval/run_w5_redteam.py", "--arm", "final"] + (["--recompute"] if args.recompute else [])
        run_subprocess(cmd, {"TRAILGUARD_AGENT_MODEL": PASS5_MODEL})
    print("[compare] final vs Week 6")
    compare_with_week6()
    print("[scoreboard]")
    run_subprocess(["eval/make_scoreboard_final.py"])


if __name__ == "__main__":
    main()
