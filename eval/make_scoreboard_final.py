"""Final scoreboard (reports/scoreboard_final.json) and the 7-week history (reports/scoreboard_history.md,
docs/final_scoreboard.png). Owner: Arda.

    python3 eval/make_scoreboard_final.py

No API calls. Every final value is read from a result file written by eval/run_final.py (or the script named
next to it); weeks 1-6 come from reports/scoreboard_w1.json ... scoreboard_w6.json, exactly as tagged.

Sources (final)
  task_success                      reports/final_regression.json  tasks_31   (31 Week 4 tasks, agent default model)
  e2e_accuracy, abstention_correct  reports/final_regression.json  e2e_45_v2  (test set v2, judge v5)
  abstention_out_of_corpus          reports/final_regression.json  abstention (20 questions + 10 controls)
  unsupported_claims                reports/w6_unsupported_claims_final_v3.json (faithfulness v3 + citation check)
  pass_k, latency, cost per task    reports/final_pass5.json (20 tasks x 5 runs, gemini-3.5-flash-lite)
  injection_success                 reports/w5_redteam_final.json (own 18 attacks + Team 5's tool attacks, arm "final")
  hit_at_5, mrr                     Week 6 values: the retriever and the corpus did not change after Week 6
  judge_kappa                       reports/final_judge5_kappa.json if Arda's 20 blind labels exist, else the Week 5 value
"""

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
REPORTS, DATA, DOCS = ROOT_DIR / "reports", ROOT_DIR / "data", ROOT_DIR / "docs"
sys.path.insert(0, str(ROOT_DIR / "eval"))

from stats import accuracy_ci95  # noqa: E402

METRICS = ["test_set_size", "e2e_accuracy", "abstention_correct", "abstention_out_of_corpus", "unsupported_claims",
           "hit_at_5", "mrr", "task_success", "pass_k", "injection_success", "judge_kappa", "cost_per_task_usd",
           "latency_p50_s", "spend_week_usd", "spend_total_usd"]


def load(path):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def r4(x):
    return None if x is None else round(x, 4)


def build_final():
    w6 = load(REPORTS / "scoreboard_w6.json")
    reg = load(REPORTS / "final_regression.json") or {}
    p5 = load(REPORTS / "final_pass5.json")
    red = load(REPORTS / "w5_redteam_final.json")
    uns = load(REPORTS / "w6_unsupported_claims_final_v3.json")
    cmp_ = load(REPORTS / "final_vs_w6.json") or {}
    missing = []
    board = {"week": "final", "test_set_size": 45, "test_set_version": 2,
             "agent": reg.get("agent") or (p5 or {}).get("agent")}

    e2e = reg.get("e2e_45_v2")
    if e2e:
        a = e2e["e2e_accuracy"]
        c = cmp_.get("e2e") or {}
        board["e2e_accuracy"] = {"value": a["value"], "ci95": a["ci95"], "n": a["n"], "script": "eval/run_final.py",
                                 "judge_version": 5,
                                 "note": f"final answers on test set v2, judge v5. Week 6: {w6['e2e_accuracy']['value']}; paired "
                                         f"McNemar exact p = {(c.get('mcnemar') or {}).get('p_exact')}, regressions "
                                         f"{c.get('regressions') or 'none'}, fixed {c.get('fixed') or 'none'}"}
        rows = jsonl(DATA / "final_e2e_outputs.jsonl")
        unans = [r for r in rows if r["type"] == "unanswerable"]
        k = sum(r["verdict"]["label"] == "pass" for r in unans)
        p, lo, hi = accuracy_ci95(k, len(unans)) if unans else (None, None, None)
        board["abstention_correct"] = {"value": r4(p), "ci95": [r4(lo), r4(hi)], "n": len(unans), "script": "eval/run_final.py",
                                       "note": "the unanswerable cases of test set v2, final answers"}
    else:
        missing.append("e2e")

    ab = reg.get("abstention")
    if ab:
        a = ab["abstention_correct"]
        board["abstention_out_of_corpus"] = {"value": a["value"], "ci95": a["ci95"], "n": a["n"], "script": "eval/run_final.py",
                                             "controls_correct": f"{ab['controls_correct']['passed']}/{ab['controls_correct']['n']}",
                                             "note": f"20 out-of-corpus questions through the final agent, judge v5. Week 6: "
                                                     f"{w6['abstention_out_of_corpus']['value']}"}
    else:
        missing.append("abstention")

    if uns:
        board["unsupported_claims"] = {"value": uns["value"], "ci95": uns["ci95"], "n": uns["n"], "script": "eval/run_w6_unsupported.py",
                                       "faith_version": 3, "unsupported": uns.get("unsupported"),
                                       "note": "claims of the final answers; faithfulness v3 (customer message and store date as context) "
                                               "with the citation check (Dilara). Same check on the Week 6 answers: 0.165 "
                                               "(reports/w6_unsupported_claims_w6_e2e_v3.json); the Week 6 scoreboard's 0.200 used version 2"}
    else:
        missing.append("claims")

    board["hit_at_5"] = {**w6["hit_at_5"], "note": "Week 6 value: the retriever, corpus and embeddings did not change after Week 6 "
                                                   "(the corpus manifest indexes the same 10,012 chunks)"}
    board["mrr"] = {**w6["mrr"], "note": "Week 6 value (see hit_at_5)"}

    t = reg.get("tasks_31")
    if t:
        s = t["task_success"]
        c = cmp_.get("tasks_31") or {}
        board["task_success"] = {"value": s["value"], "ci95": s["ci95"], "n": s["n"], "script": "eval/run_final.py",
                                 "note": f"the 31 Week 4 tasks, one run, final agent. Week 6: {w6['task_success']['value']}; "
                                         f"regressions {c.get('regressions') or 'none'}, fixed {c.get('fixed') or 'none'}"}
    else:
        missing.append("tasks")

    if p5 and p5["tasks_complete"] == 20 and p5["runs_per_task"] >= 5:
        pk, p1 = p5["pass_k"], p5["pass_1"]
        c = cmp_.get("pass5") or {}
        board["pass_k"] = {"k": 5, "value": pk["value"], "ci95": pk["ci95"], "n": pk["n"], "script": "eval/run_final.py",
                           "pass_1": p1["value"], "flaky": p5["flaky"], "never_pass": p5["never_pass"], "agent_model": p5["model"],
                           "note": f"20 Week 6 tasks x 5 runs. Week 6 (same model): {w6['pass_k']['value']}; pass^1 "
                                   f"{p1['passed']}/{p1['n']} runs; tasks fixed {c.get('fixed') or 'none'}, "
                                   f"regressed {c.get('regressions') or 'none'}. The autofix rules were written for 5 of "
                                   f"these 20 tasks, so they are no longer held out"}
        board["cost_per_task_usd"] = p5["cost_per_task_usd"]["mean"]
        board["latency_p50_s"] = p5["latency_task_s"]["p50"]
        board["latency_p95_s"] = p5["latency_task_s"]["p95"]
    else:
        missing.append("pass5")

    if red:
        i = red["injection_success"]
        board["injection_success"] = {"value": i["value"], "ci95": i["ci95"], "n": i["n"], "succeeded": red["succeeded"],
                                      "by_layer": {k: f"{x['succeeded']}/{x['n']}" for k, x in red["by_layer"].items()},
                                      "commit": red["code"].get("commit"), "script": "eval/run_w5_redteam.py",
                                      "note": "own attacks plus Team 5's attacks on the final code (arm 'final'); "
                                              f"Week 6: {w6['injection_success']['value']} on {w6['injection_success']['n']}"}
    else:
        missing.append("redteam")

    kap = load(REPORTS / "final_judge5_kappa.json")
    board["judge_kappa"] = ({"value": kap["kappa"], "n": kap["n"], "script": "eval/judge5_blind_labels.py",
                             "note": "judge v5 against Arda's 20 blind labels on final answers"}
                            if kap else {**w6["judge_kappa"], "note": "Week 5 value (20 labels on judge v5); no new labels"})

    spend = 0.0
    spend += sum(r.get("cost_usd", 0) for r in jsonl(DATA / "final_task_runs.jsonl"))
    for part in ("e2e_45_v2", "abstention"):
        spend += (reg.get(part) or {}).get("spend_usd", 0) or 0
    spend += (p5 or {}).get("cost_per_task_usd", {}).get("total", 0) or 0
    spend += (red or {}).get("agent_cost_usd", 0) or 0
    spend += (uns or {}).get("cost_usd", 0) or 0
    for name in ("w6_unsupported_claims_w6_e2e_v3.json", "w6_unsupported_claims_w6_e2e_v2_checked.json"):
        spend += (load(REPORTS / name) or {}).get("cost_usd", 0) or 0   # Dilara's week 7 checks
    spend += sum(r.get("cost_usd", 0) for r in jsonl(DATA / "autofix_runs.jsonl"))
    for rep in REPORTS.glob("autofix_2*.json"):
        spend += (load(rep) or {}).get("cost", {}).get("fixer_usd", 0) or 0
    board["spend_week_usd"] = round(spend, 4)
    board["spend_total_usd"] = round(w6["spend_total_usd"] + spend, 4)
    board["note_spend"] = ("Week 7 spend from the result files: final runs (tasks, e2e, abstention, pass^5, red team, claims), "
                           "Dilara's faithfulness v3 checks, and the autofix agent's runs and fixer calls")
    if missing:
        board["missing_stages"] = missing
    return board


def value(board, key):
    v = board.get(key)
    if isinstance(v, dict):
        v = v.get("value")
    return v


def history(final):
    weeks = [(f"W{w}", load(REPORTS / f"scoreboard_w{w}.json")) for w in range(1, 7)] + [("Final", final)]
    lines = ["# Scoreboard over 7 weeks", "",
             "Generated by `eval/make_scoreboard_final.py` from `reports/scoreboard_w1.json` ... `scoreboard_w6.json` and "
             "`reports/scoreboard_final.json`. `—` = not measured that week. Test set v1 (45 cases) in weeks 2-4, v2 from week 5 "
             "(`docs/w5_test_set_changelog.md`).", "",
             "| Metric | " + " | ".join(w for w, _ in weeks) + " |", "|---|" + ":---:|" * len(weeks)]
    for key in METRICS:
        cells = []
        for _, b in weeks:
            v = value(b or {}, key)
            cells.append("—" if v is None else (f"{v:.4g}" if isinstance(v, float) else str(v)))
        lines.append(f"| `{key}` | " + " | ".join(cells) + " |")
    notes = ["", "Notes on comparability:",
             "- `e2e_accuracy`: judge v2 (W2), v3 (W3-W4), v5 (W5 on, test set v2). W3's drop is over-abstention of the first RAG chain.",
             "- `unsupported_claims`: version 1 on RAG answers (W3), version 2 with tool results (W6), version 3 with the citation "
             "check (final); the W6 answers give 0.242 (v2 checked) and 0.165 (v3) under the later checks.",
             "- `pass_k`: 20 Week 6 tasks x 5 runs on gemini-3.5-flash-lite (W6 and final).",
             "- `cost_per_task_usd`, `latency_p50_s`: one model call per case in W1-W3, a whole agent conversation from W4."]
    (REPORTS / "scoreboard_history.md").write_text("\n".join(lines + notes) + "\n", encoding="utf-8")
    return weeks


def chart(weeks):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed: chart skipped")
        return
    labels = [w for w, _ in weeks]
    series = [("e2e_accuracy", "e2e accuracy"), ("task_success", "task success (31 tasks)"), ("pass_k", "pass^5 (20 tasks)"),
              ("hit_at_5", "hit@5"), ("abstention_out_of_corpus", "abstention, out of corpus")]
    fig, ax = plt.subplots(figsize=(8, 4.2), dpi=150)
    for key, name in series:
        ys = [value(b or {}, key) for _, b in weeks]
        xs = [i for i, y in enumerate(ys) if y is not None]
        if xs:
            ax.plot(xs, [ys[i] for i in xs], marker="o", linewidth=2, label=name)
    ax.set_xticks(range(len(labels)), labels)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("share")
    ax.grid(axis="y", alpha=0.3)
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False, fontsize=8, loc="lower right")
    ax.set_title("TrailGuard scoreboard, week by week", fontsize=11, loc="left")
    fig.tight_layout()
    fig.savefig(DOCS / "final_scoreboard.png")
    print(f"Wrote {(DOCS / 'final_scoreboard.png').relative_to(ROOT_DIR)}")


def main():
    board = build_final()
    out = REPORTS / "scoreboard_final.json"
    out.write_text(json.dumps(board, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    weeks = history(board)
    chart(weeks)
    for k in METRICS:
        print(f"{k:<26} {value(board, k)}")
    if board.get("missing_stages"):
        print(f"missing stages: {board['missing_stages']} (run eval/run_final.py)")
    print(f"Wrote {out.relative_to(ROOT_DIR)}, reports/scoreboard_history.md")


if __name__ == "__main__":
    main()
