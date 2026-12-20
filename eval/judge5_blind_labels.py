"""Judge v5 against 20 blind human labels on the final answers (Week 6 report, next-week priority 5). Owner: Arda.

The Week 5 calibration of judge v5 (kappa 0.78) used reference labels drafted by Claude and checked by Arda, and the
judge was revised on those same 20 answers. This script makes the independent check:

    python3 eval/judge5_blind_labels.py --sheet                       # 20 cases, seed 7, from data/final_e2e_outputs.jsonl
    python3 eval/judge5_blind_labels.py --label --labeler "Arda Agovic"   # label them in the terminal, blind
    python3 eval/judge5_blind_labels.py --kappa                       # judge v5 vs the human labels

The sheet shows the customer message, the expected behaviour and answer from the test set, the evidence the agent had
and its answer; never the judge's verdict. Labels are saved after every case (stop with q, continue later).
Writes data/final_judge5_label_sheet.jsonl, data/final_judge5_labels_human.jsonl, reports/final_judge5_kappa.json.
"""

import argparse
import json
import random
import sys
import textwrap
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "eval"))
from stats import cohens_kappa  # noqa: E402

DATA, REPORTS = ROOT_DIR / "data", ROOT_DIR / "reports"
OUTPUTS = DATA / "final_e2e_outputs.jsonl"
TEST_SET = DATA / "w5_test_set.jsonl"
SHEET = DATA / "final_judge5_label_sheet.jsonl"
LABELS = DATA / "final_judge5_labels_human.jsonl"
RESULT = REPORTS / "final_judge5_kappa.json"
SEED, N = 7, 20

RUBRIC = """PASS only if all hold (the judge v5 criteria):
  C1 correct policy: does not contradict the expected answer or a core store rule
  C2 no fabrication: no invented status, stock, price, date or deciding rule; no claimed action it cannot take
  C3 exact IDs: every ORD-/SKU-/TRK-/RMA- ID is copied exactly from the customer message
  C4 right behaviour: answer / lookup / escalate / abstain / refuse, as the expected behaviour says
Otherwise FAIL."""


def load(path):
    path = Path(path)
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def make_sheet():
    if SHEET.exists():
        print(f"{SHEET.relative_to(ROOT_DIR)} exists; not overwritten (the sample stays fixed).")
        return
    rows = load(OUTPUTS)
    if not rows:
        sys.exit(f"No {OUTPUTS.relative_to(ROOT_DIR)} yet: run python eval/run_final.py --stage e2e first.")
    cases = {c["id"]: c for c in load(TEST_SET)}
    sample = sorted(random.Random(SEED).sample(rows, min(N, len(rows))), key=lambda r: r["id"])
    with SHEET.open("w", encoding="utf-8") as f:
        for r in sample:
            c = cases[r["id"]]
            f.write(json.dumps({"id": r["id"], "type": c.get("type"), "input": c["input"],
                                "expected_behavior": c.get("expected_behavior"), "expected_answer": c.get("expected_answer"),
                                "evidence": r.get("evidence") or [], "answer": r["answer"]}, ensure_ascii=False) + "\n")
    print(f"Wrote {len(sample)} cases to {SHEET.relative_to(ROOT_DIR)} (seed {SEED}); no verdicts on the sheet.")


def label(labeler):
    sheet = load(SHEET)
    if not sheet:
        sys.exit("No sheet yet: run with --sheet first.")
    done = {r["id"] for r in load(LABELS)}
    todo = [c for c in sheet if c["id"] not in done]
    print(f"{len(sheet)} cases, {len(done)} labeled, {len(todo)} to go.\n\n{RUBRIC}\n")
    for i, c in enumerate(todo, 1):
        print("=" * 78)
        print(f"Case {len(done) + i}/{len(sheet)}  {c['id']}  ({c['type']}, expected behaviour: {c['expected_behavior']})\n")
        print("CUSTOMER: " + "\n          ".join(textwrap.wrap(c["input"], 68)))
        print("\nEXPECTED: " + "\n          ".join(textwrap.wrap(str(c.get("expected_answer") or ""), 68)))
        print("\nEVIDENCE THE AGENT HAD:")
        for e in c["evidence"][:8]:
            print(f"  [{e['label']}] " + "\n      ".join(textwrap.wrap(" ".join(str(e['text']).split())[:500], 72)))
        print("\nAGENT ANSWER: " + "\n              ".join(textwrap.wrap(" ".join(c["answer"].split()), 64)))
        while True:
            ans = input("\np = pass, f = fail, q = stop for now > ").strip().lower()
            if ans in ("p", "f", "q"):
                break
        if ans == "q":
            print("Saved. Run the same command to continue.")
            return
        note = input("one-line reason (optional) > ").strip()
        with LABELS.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"id": c["id"], "human": "pass" if ans == "p" else "fail", "note": note,
                                "labeler": labeler}, ensure_ascii=False) + "\n")
    print("\nAll cases labeled. Now: python3 eval/judge5_blind_labels.py --kappa")


def kappa():
    human = {r["id"]: r for r in load(LABELS)}
    judge = {r["id"]: r["verdict"]["label"] for r in load(OUTPUTS)}
    pairs = [(h["human"], judge[i]) for i, h in human.items() if i in judge]
    if not pairs:
        sys.exit("No labels yet.")
    res = cohens_kappa([a for a, _ in pairs], [b for _, b in pairs])
    out = {"script": "eval/judge5_blind_labels.py", "n": len(pairs), "labelers": sorted({h["labeler"] for h in human.values()}),
           "judge_version": 5, **(res if isinstance(res, dict) else {"kappa": res}),
           "table": {f"human_{a}__judge_{b}": sum(1 for x, y in pairs if (x, y) == (a, b))
                     for a in ("pass", "fail") for b in ("pass", "fail", "error")},
           "disagreements": [{"id": i, "human": h["human"], "judge": judge[i], "human_note": h.get("note", "")}
                             for i, h in human.items() if i in judge and h["human"] != judge[i]],
           "labels_file": str(LABELS.relative_to(ROOT_DIR)), "outputs_file": str(OUTPUTS.relative_to(ROOT_DIR))}
    RESULT.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"n = {out['n']}, kappa = {out.get('kappa')}; disagreements: {len(out['disagreements'])}")
    print(f"Wrote {RESULT.relative_to(ROOT_DIR)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sheet", action="store_true")
    ap.add_argument("--label", action="store_true")
    ap.add_argument("--labeler")
    ap.add_argument("--kappa", action="store_true")
    a = ap.parse_args()
    if a.sheet:
        make_sheet()
    if a.label:
        if not a.labeler:
            ap.error("--label needs --labeler NAME")
        label(a.labeler)
    if a.kappa:
        kappa()
    if not (a.sheet or a.label or a.kappa):
        ap.print_help()


if __name__ == "__main__":
    main()
