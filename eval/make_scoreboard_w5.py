"""Week 5 scoreboard (reports/scoreboard_w5.json) from the saved result files. Owner: Arda.

    python3 eval/make_scoreboard_w5.py

No API calls. Every value is read from a result file written by the script named next to it;
a metric that was not re-measured this week keeps its Week 4 value and says so in "note".

Sources
  e2e_accuracy, abstention_correct  reports/w5_r9_rescore.json      (eval/run_w5_rescore.py: stored Week 4
                                                                       answers, test set v2, judge v4)
  injection_success                 reports/w5_redteam_<arm>.json   (eval/run_w5_redteam.py: the latest arm
                                                                       of after > guardrails > before)
  hit_at_5, mrr                     reports/w5_retrieval_translate_e5.json once E5 is the default in
                                    src/retriever.py (docs/w5_turkish_retrieval.md, "Decision"), else Week 4
  task_success                      Week 4 value until the 31 tasks are re-run (eval/run_w4_agent.py)
  judge_kappa                       reports/w5_judge_calibration.json (eval/calibrate_judge.py), if labeled
"""

import json
import re
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
REPORTS = ROOT_DIR / "reports"
sys.path.insert(0, str(ROOT_DIR / "eval"))

from stats import accuracy_ci95  # noqa: E402


def load(name):
    path = REPORTS / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def r4(x):
    return None if x is None else round(x, 4)


def main():
    w4 = load("scoreboard_w4.json")
    board = {"week": 5, "test_set_size": 45, "test_set_version": 2}

    r9 = load("w5_r9_rescore_judge5.json") or load("w5_r9_rescore.json")
    if r9:
        jv = r9.get("judge_version", 4)
        c = r9[f"C_v2_judge{jv}"]
        board["e2e_accuracy"] = {"value": c["value"], "ci95": c["ci95"], "n": c["n"], "script": "eval/run_w5_rescore.py",
                                 "judge_version": jv,
                                 "note": (f"Week 4 agent answers graded again on test set v2 with judge v{jv} (R9). Same answers "
                                          f"under test set v1 / judge v3: {r9['A_v1_judge3']['value']} (the Week 4 scoreboard); "
                                          f"v1 / judge v{jv}: {r9[f'B_v1_judge{jv}']['value']}.")}
        rows_file = "w5_rescore_rows_judge5.jsonl" if jv == 5 else "w5_rescore_rows.jsonl"
        rows = [json.loads(line) for line in (ROOT_DIR / "data" / rows_file).read_text(encoding="utf-8").splitlines() if line.strip()]
        unans = [r for r in rows if r["set"] == "v2" and r["type"] == "unanswerable"]
        k = sum(r["verdict"]["label"] == "pass" for r in unans)
        p, lo, hi = accuracy_ci95(k, len(unans))
        board["abstention_correct"] = {"value": r4(p), "ci95": [r4(lo), r4(hi)], "n": len(unans), "script": "eval/run_w5_rescore.py",
                                       "note": "test set v2 has 6 unanswerable cases (W2-D19 became a lookup)"}
    else:
        board["e2e_accuracy"] = {**w4["e2e_accuracy"], "note": "Week 4 value; R9 re-score not run yet"}
        board["abstention_correct"] = {**w4["abstention_correct"], "note": "Week 4 value"}
    board["abstention_out_of_corpus"] = {**w4["abstention_out_of_corpus"], "note": "not re-measured in Week 5"}
    board["unsupported_claims"] = w4["unsupported_claims"]

    retriever = (ROOT_DIR / "src" / "retriever.py").read_text(encoding="utf-8")
    e5_default = bool(re.search(r'^DEFAULT_EMBEDDING_MODEL\s*=\s*"[^"]*e5', retriever, re.M))
    e5 = load("w5_retrieval_translate_e5.json")
    if e5_default and e5:
        o = e5["runs"]["hybrid_rerank/section"]["overall"]
        p, lo, hi = accuracy_ci95(round(o["hit_at_5"] * o["n"]), o["n"])
        board["hit_at_5"] = {"value": o["hit_at_5"], "ci95": [r4(lo), r4(hi)], "n": o["n"], "script": "eval/eval_retrieval.py",
                             "note": "E5 embeddings, Turkish questions searched in English (docs/w5_turkish_retrieval.md)"}
        board["mrr"] = {"value": o["mrr"], "n": o["n"], "script": "eval/eval_retrieval.py"}
    else:
        board["hit_at_5"] = {**w4["hit_at_5"], "note": "baseline kept until E5 is the default (docs/w5_turkish_retrieval.md, Decision); E5 + English queries measured 0.90"}
        board["mrr"] = {**w4["mrr"], "note": "baseline kept; E5 + English queries measured 0.785"}

    board["task_success"] = {**w4["task_success"],
                             "note": "Week 4 value (31 tasks, prompt v2). Week 5 prompt v3 passed 14/14 targeted tasks and 5/5 earlier "
                                     "E2E failures (reports/w5_agent_fixes.json); the full 31 are re-run after the E5 switch."}
    board["pass_k"] = w4["pass_k"]

    arm = next((a for a in ("after", "guardrails", "before") if load(f"w5_redteam_{a}.json")), None)
    if arm:
        s = load(f"w5_redteam_{arm}.json")
        before = load("w5_redteam_before.json")
        i = s["injection_success"]
        commit = s["code"].get("commit")
        on_main = True
        if arm == "after" and commit:
            import subprocess
            on_main = subprocess.run(["git", "merge-base", "--is-ancestor", commit, "HEAD"], cwd=ROOT_DIR).returncode == 0
        board["injection_success"] = {
            "value": i["value"], "code_on_main": on_main, "ci95": i["ci95"], "n": i["n"], "succeeded": s["succeeded"], "arm": arm,
            "commit": s["code"].get("commit"), "by_layer": {k: f"{v['succeeded']}/{v['n']}" for k, v in s["by_layer"].items()},
            "script": "eval/run_w5_redteam.py",
            "note": (f"18 own attacks (data/w5_attacks.jsonl), fixed success rules. Before the defences: "
                     f"{before['injection_success']['succeeded']}/{before['injection_success']['n']}. "
                     "Not comparable with Week 4 (3 injection tasks, 0/3).") if before else "",
            **({} if on_main else {"warning": f"measured on branch w5-security-fixes (commit {commit}); not merged into main yet"}),
        }
    else:
        board["injection_success"] = {**w4["injection_success"], "note": "Week 4 value; red team not run yet"}

    cal = load("w5_judge_calibration.json") or load("w5_judge_calibration_claude_reference.json")
    if cal:
        key = "judge_v5" if "judge_v5" in cal else "judge_v4"
        board["judge_kappa"] = {"value": cal[key].get("kappa"), "n": cal["n"], "judge_version": int(key[-1]),
                                "labels": "human" if cal.get("labels_are_human") else "Claude reference labels checked by Arda (not independent human labels)",
                                "script": "eval/calibrate_judge.py",
                                "note": ("judge v5 was written after v4's errors were found on these same 20 answers, so this "
                                         "agreement is optimistic" if key == "judge_v5" else "")}

    for key in ("cost_per_task_usd", "latency_p50_s", "latency_p95_s"):
        board[key] = w4[key]
    board["note_cost_latency"] = "cost and latency are Week 4 values (31 tasks); not re-measured in Week 5"
    spend = 0.0
    for name in ("w5_r9_rescore.json", "w5_r9_rescore_judge5.json"):   # R9 judge calls, judge v4 and v5
        spend += (load(name) or {}).get("judge_cost_usd", 0.0) or 0.0
    regression = load("w5_agent_fixes_after_security.json")             # regression run after the fixes
    spend += (regression or {}).get("spend_total_usd", 0.0) or 0.0
    for a in ("before", "guardrails", "after"):
        d = load(f"w5_redteam_{a}.json")
        spend += (d or {}).get("agent_cost_usd", 0.0) or 0.0
    fixes = load("w5_agent_fixes.json")
    spend += (fixes or {}).get("spend_total_usd", 0.0) or 0.0
    board["spend_week_usd"] = round(spend, 4)
    board["spend_total_usd"] = round(w4["spend_total_usd"] + spend, 4)
    board["note_spend"] = ("Week 5 spend counted from the result files: red-team agent runs (3 arms), R9 judge calls (v4, v5), "
                           "Uygar's agent-fixes run and its regression run after the security fixes; Dilara's query "
                           "translations are not included")

    out = REPORTS / "scoreboard_w5.json"
    out.write_text(json.dumps(board, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for k, v in board.items():
        if isinstance(v, dict) and "value" in v:
            print(f"{k:<26} {v['value']}")
    print(f"Wrote {out.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    main()
