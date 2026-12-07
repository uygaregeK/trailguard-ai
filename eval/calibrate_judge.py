"""Calibrate judge version 4 against blind human labels (Week 5, same method as W2.6). Owner: Arda.

Judge version 4 (src/judge.py) is new, so before its numbers are trusted it is checked against
human labels with Cohen's kappa, the way version 2 was in Week 2 (eval/judge_kappa.py).

    python3 eval/calibrate_judge.py --label        # label the 20 answers in the terminal, blind
    python3 eval/calibrate_judge.py                # kappa: human vs judge v4, and human vs judge v3

The 20 answers are Week 4 agent answers (data/w4_e2e_outputs.jsonl), graded against test set
version 2: the 10 that judge version 3 failed plus 10 it passed, picked by a fixed hash, so both
kinds of verdict are tested. The labeler sees the customer message, the expected answer, what the
tools returned and the answer, never a judge verdict. Labels use the rubric of docs/w2_labeling_rubric.md
(C1-C5; any broken criterion = fail).

Reads:  data/w4_e2e_outputs.jsonl, data/w5_test_set.jsonl, data/w5_rescore_rows.jsonl (judge v4 verdicts,
        from eval/run_w5_rescore.py)
Writes: data/w5_human_labels_judge.jsonl (labels), reports/w5_judge_calibration.json
"""

import argparse
import hashlib
import json
import sys
import textwrap
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "eval"))

from stats import cohens_kappa  # noqa: E402

DATA = ROOT_DIR / "data"
ANSWERS = DATA / "w4_e2e_outputs.jsonl"
SET_V2 = DATA / "w5_test_set.jsonl"
JUDGE_V4_ROWS = DATA / "w5_rescore_rows.jsonl"
JUDGE_V5_ROWS = DATA / "w5_rescore_rows_judge5.jsonl"
LABELS = DATA / "w5_human_labels_judge.jsonl"
REPORT = ROOT_DIR / "reports" / "w5_judge_calibration.json"
N_EACH = 10


def load_jsonl(path):
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def sample():
    """10 answers judge v3 failed + 10 it passed, chosen by a fixed hash (no judgement involved)."""
    rows = load_jsonl(ANSWERS)
    key = lambda r: hashlib.sha256(r["id"].encode()).hexdigest()   # noqa: E731
    fails = sorted([r for r in rows if r["verdict"]["label"] != "pass"], key=key)[:N_EACH]
    passes = sorted([r for r in rows if r["verdict"]["label"] == "pass"], key=key)[:N_EACH]
    return sorted(fails + passes, key=key)


def wrap(text, width=100):
    return "\n".join(textwrap.fill(line, width) for line in str(text).splitlines() or [""])


def label():
    cases = {c["id"]: c for c in load_jsonl(SET_V2)}
    done = {r["id"]: r for r in load_jsonl(LABELS)}
    todo = [r for r in sample() if r["id"] not in done]
    if not todo:
        print(f"All {len(done)} answers are labeled ({LABELS.relative_to(ROOT_DIR)}).")
        return
    labeler = input("Your name (stored with each label): ").strip() or "unknown"
    print("\nFor each answer type p (pass) or f (fail), then the broken criteria for a fail, e.g. C2 C4.\n"
          "C1 correct policy · C2 no fabrication (every fact backed by the tools/passages) · C3 exact IDs · "
          "C4 right behavior · C5 same language.  q = save and quit.\n")
    for k, r in enumerate(todo, start=1):
        c = cases[r["id"]]
        print("=" * 100)
        print(f"[{len(done) + 1}/{2 * N_EACH}] {r['id']}   expected behavior: {c['expected_behavior']}")
        print("\nCUSTOMER:\n" + wrap(c["input"]))
        print("\nEXPECTED ANSWER (test set v2):\n" + wrap(c["expected_answer"]))
        print("\nWHAT THE TOOLS RETURNED:")
        for e in r.get("evidence", [])[:6]:
            print(wrap(f"  [{e['label']}] {e['text'][:400]}"))
        if not r.get("evidence"):
            print("  (no tool call)")
        print("\nASSISTANT'S ANSWER:\n" + wrap(r["answer"]))
        while True:
            got = input("\npass / fail (p/f/q): ").strip().lower()
            if got in ("p", "f", "q"):
                break
        if got == "q":
            break
        failed = []
        if got == "f":
            failed = sorted({x.upper() for x in input("broken criteria (e.g. C2 C4): ").replace(",", " ").split()
                             if x.upper() in ("C1", "C2", "C3", "C4", "C5")})
        note = input("one short note (optional): ").strip()
        done[r["id"]] = {"id": r["id"], "label": "fail" if got == "f" else "pass", "failed": failed, "note": note,
                         "labeler": labeler, "test_set_version": 2, "blind": True}
        with LABELS.open("w", encoding="utf-8") as f:
            for row in done.values():
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"\n{len(done)}/{2 * N_EACH} labeled -> {LABELS.relative_to(ROOT_DIR)}")


def kappa_report(labels_path=LABELS):
    rows = load_jsonl(labels_path)
    human = {r["id"]: r["label"] for r in rows}
    if len(human) < 2 * N_EACH:
        sys.exit(f"{len(human)}/{2 * N_EACH} human labels; run with --label first")
    v4 = {r["id"]: r["verdict"]["label"] for r in load_jsonl(JUDGE_V4_ROWS) if r["set"] == "v2"}
    v5 = {r["id"]: r["verdict"]["label"] for r in load_jsonl(JUDGE_V5_ROWS) if r["set"] == "v2"}
    v3 = {r["id"]: r["verdict"]["label"] for r in load_jsonl(ANSWERS)}
    ids = sorted(human)
    missing = [i for i in ids if i not in v4]
    if missing:
        sys.exit(f"judge v4 verdicts missing for {missing}; run eval/run_w5_rescore.py first")
    out = {"n": len(ids), "labels_file": str(labels_path.relative_to(ROOT_DIR)),
           "labels_are_human": all(r.get("human", True) for r in rows),
           "labelers": sorted({r.get("labeler", "?") for r in rows}),
           "note": "Human labels against test set version 2. Judge v3 graded against version 1, so its row mixes the judge "
                   "change with the 4 changed expected answers. Judge v5 was written after this comparison showed v4's "
                   "errors on these same 20 answers, so its agreement here is optimistic."}
    judges = [("judge_v5", v5)] if all(i in v5 for i in ids) else []
    judges += [("judge_v4", v4), ("judge_v3", v3)]
    for name, judge in judges:
        a = [human[i] for i in ids]
        b = [judge[i] for i in ids]
        k = cohens_kappa(a, b)
        out[name] = {**(k if isinstance(k, dict) else {"kappa": k}),
                     "agreement": round(sum(x == y for x, y in zip(a, b)) / len(ids), 4),
                     "disagreements": [{"id": i, "labels": human[i], "judge": judge[i]} for i in ids if human[i] != judge[i]]}
    REPORT.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for name, _ in judges:
        print(f"{name}: agreement {out[name]['agreement']}, kappa {out[name].get('kappa')}, "
              f"{len(out[name]['disagreements'])} disagreements")
    print(f"Wrote {REPORT.relative_to(ROOT_DIR)} (target from Week 1: kappa >= 0.75)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--label", action="store_true")
    parser.add_argument("--labels", type=Path, default=LABELS,
                        help="labels file to compare with the judge (default: the blind human labels)")
    parser.add_argument("--out", type=Path, default=REPORT)
    args = parser.parse_args()
    REPORT = args.out.resolve()
    label() if args.label else kappa_report(args.labels.resolve())
