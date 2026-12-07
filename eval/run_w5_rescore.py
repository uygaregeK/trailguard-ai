"""Week 5 re-scoring for rule R9 (test set version 2, judge version 4). Owner: Arda.

Rule R9: if a test set changes, report it and re-run the old version on the new set.
The Week 2 test set changed in Week 5 (data/w5_test_set.jsonl, docs/w5_test_set_changelog.md),
and the judge changed with it (src/judge.py, version 4: a system with tools). This script grades
the stored Week 4 agent answers again; it makes no agent calls, only judge calls.

    python3 eval/run_w5_rescore.py              # judge version 5 (default), about 49 judge calls, resumes
    python3 eval/run_w5_rescore.py --judge 4    # judge version 4 (first Week 5 run, kept for the record)
    python3 eval/run_w5_rescore.py --recompute  # no API calls: rebuild the report from saved rows
    TRAILGUARD_OFFLINE=1 python3 eval/run_w5_rescore.py   # tests this script with a stand-in judge

Three numbers, side by side, on the same 45 Week 4 answers (data/w4_e2e_outputs.jsonl):
    A  test set v1, judge v3   the Week 4 scoreboard (0.78), read from the stored verdicts
    B  test set v1, judge v4   only the judge changes   (the 41 unchanged cases are shared with C,
                                                         so only the 4 changed cases are graded again)
    C  test set v2, judge v4   the new reference number for Week 5 onward
A -> B is the effect of the judge, B -> C the effect of the test set. McNemar (exact) on each pair.

Writes data/w5_rescore_rows.jsonl and reports/w5_r9_rescore.json.
"""

import argparse
import json
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "eval"))

from stats import accuracy_ci95, mcnemar  # noqa: E402

DATA = ROOT_DIR / "data"
ANSWERS = DATA / "w4_e2e_outputs.jsonl"
SET_V1 = DATA / "w2_test_set.jsonl"
SET_V2 = DATA / "w5_test_set.jsonl"
# Judge version 4 rows and report keep their first names; later versions get a suffix.
FILES = {4: (DATA / "w5_rescore_rows.jsonl", ROOT_DIR / "reports" / "w5_r9_rescore.json"),
         5: (DATA / "w5_rescore_rows_judge5.jsonl", ROOT_DIR / "reports" / "w5_r9_rescore_judge5.json")}
ROWS, REPORT = FILES[5]
JUDGE_VERSION = 5
JUDGE_MODEL = os.getenv("TRAILGUARD_MODEL", "gemini-3.5-flash-lite")   # the Week 3 and Week 4 judge model


def load_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def save_jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def offline():
    return os.getenv("TRAILGUARD_OFFLINE") == "1"


def grade(case, answer, evidence):
    if offline():
        return {"label": "pass" if answer.strip() else "fail", "failed": [], "evidence": "", "note": "offline stand-in",
                "model": "offline", "judge_version": JUDGE_VERSION, "cost_usd": 0.0}
    from src.judge import judge_answer_v4, judge_answer_v5
    judge = judge_answer_v5 if JUDGE_VERSION == 5 else judge_answer_v4
    return judge(case, answer, evidence, model=JUDGE_MODEL)


def summary(labels):
    n, correct = len(labels), sum(labels.values())
    p, lo, hi = accuracy_ci95(correct, n)
    return {"n": n, "correct": correct, "value": round(p, 4), "ci95": [round(lo, 4), round(hi, 4)]}


def paired(before, after):
    b = sorted(i for i in before if before[i] and not after[i])
    c = sorted(i for i in before if after[i] and not before[i])
    return {"pass_to_fail": b, "fail_to_pass": c, "mcnemar": mcnemar(len(b), len(c))}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--recompute", action="store_true", help="no API calls: rebuild the report from saved rows")
    parser.add_argument("--judge", type=int, choices=sorted(FILES), default=5)
    args = parser.parse_args()
    global ROWS, REPORT, JUDGE_VERSION
    JUDGE_VERSION = args.judge
    ROWS, REPORT = FILES[args.judge]

    answers = {r["id"]: r for r in load_jsonl(ANSWERS)}
    v1 = {c["id"]: c for c in load_jsonl(SET_V1)}
    v2 = {c["id"]: c for c in load_jsonl(SET_V2)}
    assert set(v1) == set(v2) == set(answers), "test sets and stored answers must hold the same 45 cases"
    changed = sorted(i for i in v2 if v2[i].get("changed_in") == "w5")

    saved = {(r["id"], r["set"]): r for r in (load_jsonl(ROWS) if ROWS.exists() else [])}
    jobs = [(i, "v2", v2[i]) for i in sorted(v2)] + [(i, "v1", v1[i]) for i in changed]
    judge_now = "offline" if offline() else JUDGE_MODEL
    todo = [(i, s, c) for i, s, c in jobs
            if (i, s) not in saved or saved[(i, s)]["verdict"]["label"] == "error"
            or saved[(i, s)]["verdict"].get("model") != judge_now
            or saved[(i, s)]["verdict"].get("judge_version") != JUDGE_VERSION]
    if args.recompute:
        todo = []
    print(f"R9 re-scoring: {len(todo)} judge calls to make (judge version {JUDGE_VERSION}, {judge_now})")
    for k, (case_id, set_name, case) in enumerate(todo, start=1):
        row = answers[case_id]
        verdict = grade(case, row["answer"], row.get("evidence", []))
        saved[(case_id, set_name)] = {"id": case_id, "set": set_name, "type": case["type"],
                                      "expected_behavior": case["expected_behavior"], "verdict": verdict}
        save_jsonl(ROWS, saved.values())
        print(f"  [{k}/{len(todo)}] {case_id} ({set_name}): {verdict['label']}"
              + (f"  {verdict['failed']} {verdict.get('note', '')[:90]}" if verdict["label"] != "pass" else ""))

    missing = [(i, s) for i, s, _ in jobs if (i, s) not in saved]
    if missing:
        sys.exit(f"{len(missing)} verdicts missing; run again without --recompute")

    a = {i: answers[i]["verdict"]["label"] == "pass" for i in v1}                       # v1, judge 3 (Week 4)
    c = {i: saved[(i, "v2")]["verdict"]["label"] == "pass" for i in v2}                 # v2, judge 4
    b = {i: (saved[(i, "v1")] if i in changed else saved[(i, "v2")])["verdict"]["label"] == "pass" for i in v1}  # v1, judge 4
    errors = sum(1 for r in saved.values() if r["verdict"]["label"] == "error")

    def by_type(labels, cases):
        out = {}
        for i, ok in labels.items():
            t = cases[i]["type"]
            out.setdefault(t, [0, 0])
            out[t][0] += ok
            out[t][1] += 1
        return {t: f"{x[0]}/{x[1]}" for t, x in sorted(out.items())}

    notes = {i: saved[(i, "v2")]["verdict"] for i in v2 if not c[i]}
    report = {
        "judge_version": JUDGE_VERSION,
        "rule": f"R9: the test set changed (v1 -> v2) and the judge changed (v3 -> v{JUDGE_VERSION}); the same stored Week 4 answers are graded again",
        "answers": "data/w4_e2e_outputs.jsonl (Week 4 agent, prompt v1, 45 Week 2 cases, no new agent runs)",
        "judge_model": JUDGE_MODEL if not offline() else "offline",
        "changed_cases": changed,
        "A_v1_judge3": {**summary(a), "by_type": by_type(a, v1), "source": "stored Week 4 verdicts (reports/scoreboard_w4.json)"},
        f"B_v1_judge{JUDGE_VERSION}": {**summary(b), "by_type": by_type(b, v1)},
        f"C_v2_judge{JUDGE_VERSION}": {**summary(c), "by_type": by_type(c, v2)},
        "A_to_B_judge_effect": paired(a, b),
        "B_to_C_test_set_effect": paired(b, c),
        "A_to_C_total": paired(a, c),
        "judge_errors": errors,
        "judge_cost_usd": round(sum(r["verdict"].get("cost_usd", 0.0) for r in saved.values()), 6),
        f"failed_v2_judge{JUDGE_VERSION}": {i: {"failed": v["failed"], "evidence": v.get("evidence", ""), "note": v.get("note", "")}
                             for i, v in sorted(notes.items())},
    }
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nA v1/judge3 {report['A_v1_judge3']['value']}  ->  B v1/judge{JUDGE_VERSION} {report[f'B_v1_judge{JUDGE_VERSION}']['value']}"
          f"  ->  C v2/judge{JUDGE_VERSION} {report[f'C_v2_judge{JUDGE_VERSION}']['value']}")
    print(f"judge effect A->B: {len(report['A_to_B_judge_effect']['fail_to_pass'])} fail->pass, "
          f"{len(report['A_to_B_judge_effect']['pass_to_fail'])} pass->fail; "
          f"test-set effect B->C: {len(report['B_to_C_test_set_effect']['fail_to_pass'])} fail->pass, "
          f"{len(report['B_to_C_test_set_effect']['pass_to_fail'])} pass->fail")
    print(f"Wrote {REPORT.relative_to(ROOT_DIR)}" + (f"  ({errors} judge errors)" if errors else ""))


if __name__ == "__main__":
    main()
