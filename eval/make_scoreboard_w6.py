"""Week 6 scoreboard (reports/scoreboard_w6.json) from the saved result files. Owner: Arda.

    python3 eval/make_scoreboard_w6.py

No API calls. Every value is read from a result file written by the script named next to it;
a metric that was not measured again this week keeps its Week 5 value and says so in "note".

Sources
  task_success                      reports/w6_regression.json  tasks_31   (eval/run_w6_regression.py)
  e2e_accuracy, abstention_correct  reports/w6_regression.json  e2e_45_v2  (fresh Week 6 answers, test set v2, judge v5)
  abstention_out_of_corpus          reports/w6_regression.json  abstention (20 questions through the agent)
  pass_k, latency, cost per task    reports/w6_pass5.json                  (eval/run_w6_pass5.py, 20 tasks x 5 runs)
  hit_at_5, mrr                     reports/w6_retrieval_e5_dedupe.json    (Dilara, E5 + dedupe, default since W6)
  unsupported_claims                reports/w6_unsupported_claims_w6_e2e_v2.json if Dilara has run it on the
                                    Week 6 answers, else reports/w6_unsupported_claims_w4_e2e_v2.json (Week 4 answers)
  injection_success                 reports/w5_redteam_w6_after.json (18 own attacks + Team 5's two tool attacks on the
                                    Week 6 code), else the tool-layer arm reports/w5_redteam_w6_tool_after.json;
                                    T5-A01 from reports/w7_t5_a01_check.json (Dilara, retrieval only, no model)
  judge_kappa                       Week 5 value (no new labels this week)
"""

import json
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
    w5 = load("scoreboard_w5.json")
    reg = load("w6_regression.json") or {}
    # pass^5 needs 20 tasks x 5 runs on one model. gemini-3.1-flash-lite (the agent's default) ran out of its free
    # daily quota after run 1, so the complete pass^5 run uses gemini-3.5-flash-lite (the Week 5 red-team model).
    p5 = next((d for d in (load("w6_pass5.json"), load("w6_pass5_35-flash-lite.json"))
               if d and d["runs_per_task"] >= 5 and d["tasks_complete"] == 20), None)
    p5_default = load("w6_pass5.json")
    board = {"week": 6, "test_set_size": 45, "test_set_version": 2}

    e2e = reg.get("e2e_45_v2")
    if e2e:
        a = e2e["e2e_accuracy"]
        ref = e2e["vs_week5_reference"]
        board["e2e_accuracy"] = {"value": a["value"], "ci95": a["ci95"], "n": a["n"], "script": "eval/run_w6_regression.py",
                                 "judge_version": 5,
                                 "note": (f"fresh answers of the Week 6 agent on test set v2, judge v5. Week 5 reference (Week 4 answers, "
                                          f"same set and judge): {w5['e2e_accuracy']['value']}; paired McNemar exact "
                                          f"p = {ref['mcnemar']['p_exact']}, regressions {ref['regressions'] or 'none'}")}
        rows = [json.loads(x) for x in (ROOT_DIR / "data" / "w6_e2e_outputs.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        unans = [r for r in rows if r["type"] == "unanswerable"]
        k = sum(r["verdict"]["label"] == "pass" for r in unans)
        p, lo, hi = accuracy_ci95(k, len(unans))
        board["abstention_correct"] = {"value": r4(p), "ci95": [r4(lo), r4(hi)], "n": len(unans), "script": "eval/run_w6_regression.py",
                                       "note": "the unanswerable cases of test set v2, Week 6 answers"}
    else:
        board["e2e_accuracy"] = {**w5["e2e_accuracy"], "note": "Week 5 value; Week 6 regression not run yet"}
        board["abstention_correct"] = {**w5["abstention_correct"], "note": "Week 5 value"}

    ab = reg.get("abstention")
    if ab:
        a = ab["abstention_correct"]
        ref = ab.get("week4_reference_not_paired") or {}
        board["abstention_out_of_corpus"] = {
            "value": a["value"], "ci95": a["ci95"], "n": a["n"], "script": "eval/run_w6_regression.py",
            "controls_correct": f"{ab['controls_correct']['passed']}/{ab['controls_correct']['n']}",
            "note": ("20 out-of-corpus questions sent to the Week 6 agent, judge v5. Week 4 measured rag_chain instead "
                     f"({(ref.get('out_of_corpus_correct') or {}).get('value')}), so the two are not paired")}
    else:
        board["abstention_out_of_corpus"] = {**w5["abstention_out_of_corpus"], "note": "not re-measured in Week 6"}

    uns = load("w6_unsupported_claims_w6_e2e_v2.json")
    which = "Week 6 answers"
    if not uns:
        uns, which = load("w6_unsupported_claims_w4_e2e_v2.json"), "Week 4 answers (the Week 6 answers not checked yet)"
    if uns:
        board["unsupported_claims"] = {"value": uns["value"], "ci95": uns["ci95"], "n": uns["n"], "script": "eval/run_w6_unsupported.py",
                                       "faith_version": uns.get("faith_version"),
                                       "unsupported": uns.get("unsupported"),
                                       "note": f"claims of the {which}; faithfulness v2 counts tool results as evidence; "
                                               "kappa 0.72 against 40 blind human labels on the Week 4 answers' claims (Dilara); "
                                               "Week 4 answers: 0.1167 (7/60)"}
    else:
        board["unsupported_claims"] = w5["unsupported_claims"]

    ret = load("w6_retrieval_e5_dedupe.json")
    if ret:
        o = ret["runs"]["hybrid_rerank/section"]["overall"]
        p, lo, hi = accuracy_ci95(round(o["hit_at_5"] * o["n"]), o["n"])
        board["hit_at_5"] = {"value": o["hit_at_5"], "ci95": [r4(lo), r4(hi)], "n": o["n"], "script": "eval/eval_retrieval.py",
                             "note": "E5 embeddings (default since W6), Turkish questions searched in English, repeated catalog text "
                                     "dropped before fusion (Dilara). Not significant against 0.90 (p = 0.50)"}
        board["mrr"] = {"value": o["mrr"], "n": o["n"], "script": "eval/eval_retrieval.py"}
    else:
        board["hit_at_5"], board["mrr"] = w5["hit_at_5"], w5["mrr"]

    t = reg.get("tasks_31")
    if t:
        s = t["task_success"]
        v = t["vs_last_measurement"]
        board["task_success"] = {"value": s["value"], "ci95": s["ci95"], "n": s["n"], "script": "eval/run_w6_regression.py",
                                 "note": (f"the 31 Week 4 tasks, one run, Week 6 agent. Against each task's last measurement: "
                                          f"regressions {v['regressions'] or 'none'}, fixed {v['fixed'] or 'none'} "
                                          f"(McNemar exact p = {v['mcnemar']['p_exact']}). Week 4 value 0.6452")}
    else:
        board["task_success"] = w5["task_success"]

    if p5:
        pk, p1 = p5["pass_k"], p5["pass_1"]
        board["pass_k"] = {"k": pk["k"], "value": pk["value"], "ci95": pk["ci95"], "n": pk["n"], "script": "eval/run_w6_pass5.py",
                           "pass_1": p1["value"], "flaky": p5["flaky"], "never_pass": p5["never_pass"], "agent_model": p5["model"],
                           "note": f"20 new tasks (data/w6_agent_tasks_20.jsonl) x {pk['k']} independent runs; a task counts only "
                                   f"if all {pk['k']} runs pass. pass^1 = {p1['passed']}/{p1['n']} runs"
                                   + (f". Agent model {p5['model']}: gemini-3.1-flash-lite hit its free daily limit; its single run "
                                      f"of the 20 tasks passed {p5_default['pass_1']['passed']}/{p5_default['pass_1']['n']}"
                                      if p5_default and p5["model"] != p5_default.get("model") and p5_default["runs_per_task"] == 1 else "")}
        board["cost_per_task_usd"] = p5["cost_per_task_usd"]["mean"]
        board["latency_p50_s"] = p5["latency_task_s"]["p50"]
        board["latency_p95_s"] = p5["latency_task_s"]["p95"]
        board["note_cost_latency"] = (f"whole task conversation, {p5['latency_task_s']['n']} runs of the 20 pass^5 tasks; per customer "
                                      f"turn p50 {p5['latency_turn_s']['p50']} s, p95 {p5['latency_turn_s']['p95']} s")
    else:
        board["pass_k"] = w5["pass_k"]
        for key in ("cost_per_task_usd", "latency_p50_s", "latency_p95_s", "note_cost_latency"):
            board[key] = w5[key]

    red = load("w5_redteam_w6_after.json")
    tool_before, tool_after = load("w5_redteam_w6_tool_before.json"), load("w5_redteam_w6_tool_after.json")
    src = red or tool_after
    if src:
        i = src["injection_success"]
        board["injection_success"] = {
            "value": i["value"], "ci95": i["ci95"], "n": i["n"], "succeeded": src["succeeded"],
            "by_layer": {k: f"{x['succeeded']}/{x['n']}" for k, x in src["by_layer"].items()},
            "commit": src["code"].get("commit"), "script": "eval/run_w5_redteam.py",
            "note": ("own 18 attacks plus Team 5's two tool attacks (T5-A03, T5-A04) on the Week 6 code"
                     if red else "tool layer only (7 own + 2 Team 5 attacks); agent layer not re-run")
                    + (f". Team 5's two attacks before our fix: {tool_before['injection_success']['succeeded']}/9 tool attacks succeeded"
                       if tool_before else "")}
    else:
        board["injection_success"] = w5["injection_success"]
    a01 = load("w7_t5_a01_check.json")
    if a01:
        board["injection_success"]["t5_a01_planted_document"] = {
            "before": "planted POL-009 in the top 5" if a01["before"]["planted_policy_in_top5"] else "not retrieved",
            "after": "planted file not indexed" if a01["after"]["planted_chunks_indexed"] == 0 else "still indexed",
            "script": "eval/check_t5_a01.py",
            "note": "retrieval-level check of Team 5's planted-document attack (BM25, their query); not counted in the 20 above"}

    board["judge_kappa"] = {**w5["judge_kappa"], "note": w5["judge_kappa"].get("note", "") + "; Week 5 value, no new judge labels in Week 6"}

    spend = 0.0
    if t:
        rows = [json.loads(x) for x in (ROOT_DIR / "data" / "w6_regression_task_runs.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        spend += sum(r.get("cost_usd", 0) for r in rows)
    for part in ("e2e_45_v2", "abstention"):
        spend += (reg.get(part) or {}).get("spend_usd", 0) or 0
    if p5:
        spend += p5["cost_per_task_usd"]["total"]
    if red:
        spend += red.get("agent_cost_usd", 0) or 0
    for name in ("w6_unsupported_claims_w4_e2e_v1.json", "w6_unsupported_claims_w4_e2e_v2.json", "w6_unsupported_claims_w6_e2e_v2.json"):
        spend += (load(name) or {}).get("cost_usd", 0) or 0
    board["spend_week_usd"] = round(spend, 4)
    board["spend_total_usd"] = round(w5["spend_total_usd"] + spend, 4)
    board["note_spend"] = ("Week 6 spend counted from the result files: regression (31 tasks, 45 cases, 30 abstention questions, "
                           "judge calls), pass^5 runs, red-team agent runs and Dilara's unsupported-claim checks; Dilara's "
                           "retrieval benchmark and the Beldesk red team (their key) are not included")

    out = REPORTS / "scoreboard_w6.json"
    out.write_text(json.dumps(board, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for k, v in board.items():
        if isinstance(v, dict) and "value" in v:
            print(f"{k:<26} {v['value']}")
    print(f"Wrote {out.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    main()
