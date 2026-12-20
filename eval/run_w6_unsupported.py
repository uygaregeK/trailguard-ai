"""Unsupported-claim rate of the agent's answers (scoreboard key unsupported_claims, W6).

The metric was last measured in Week 3, on the RAG chain (0.0098, n = 102 claims).
Since Week 4 the answers come from the agent, which also answers from tool
results (stock, order and return status). The Week 3 check (faithfulness
version 1) sees document passages only, so a correct stock level from a tool
would count as unsupported. Version 2 sees both (src/faithfulness.py).

For every stored answer, one judge call splits it into claims and labels each
claim supported / unsupported against the evidence the agent saw.

    python eval/run_w6_unsupported.py                       # version 2, Week 4 answers
    python eval/run_w6_unsupported.py --version 1           # Week 3 check, documents only
    python eval/run_w6_unsupported.py --outputs data/<new agent run>.jsonl --name w6_e2e
    python eval/run_w6_unsupported.py --label-sheet         # blind sample for a human check
    python eval/run_w6_unsupported.py --kappa               # judge vs the human labels
    # W7, version 3: the judge also sees the customer's message and the store date
    python eval/run_w6_unsupported.py --version 3 --outputs data/w6_e2e_outputs.jsonl --name w6_e2e \
        --label-sheet --sheet data/w7_claim_label_sheet.jsonl --labels data/w7_claim_labels_human.jsonl --seed 7

Results are saved per answer in data/w6_faithfulness_<name>_v<version>.jsonl (w7_ for version 3, Week 7), so
a second run makes no calls and gives the same numbers (R8). Summary:
reports/w6_unsupported_claims_<name>_v<version>.json (w7_ for version 3 and the checked version 2, Week 7).
"""

import argparse
import json
import random
import re
import sys
import time
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "eval"))
from src.faithfulness import FAITH_MODEL, check_faithfulness  # noqa: E402
from stats import accuracy_ci95, cohens_kappa  # noqa: E402

DATA, REPORTS = ROOT_DIR / "data", ROOT_DIR / "reports"
DEFAULT_OUTPUTS = DATA / "w4_e2e_outputs.jsonl"
TEST_SET = DATA / "w5_test_set.jsonl"            # the customer messages of the 45 cases (version 3)
STORE_DB = DATA / "store_db.json"                # meta.sandbox_today: the date the agent is given
LABEL_SHEET = DATA / "w6_claim_label_sheet.jsonl"
HUMAN_LABELS = DATA / "w6_claim_labels_human.jsonl"
LABEL_SEED, LABEL_SAMPLE_SIZE = 6, 40


def rel(path):
    """Path relative to the repository when it is inside it, else as given (for messages)."""
    try:
        return path.relative_to(ROOT_DIR)
    except ValueError:
        return path


def load_jsonl(path):
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def append_jsonl(path, row):
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def clean_label(label):
    """'3] [PRD-010 §1' -> 'PRD-010 §1'; '1] [tool get_product' -> 'tool get_product'."""
    return label.split("[")[-1].strip()


def load_context():
    """Customer message per case id and the store date, for version 3."""
    messages = {r["id"]: r["input"] for r in load_jsonl(TEST_SET)}
    today = json.loads(STORE_DB.read_text(encoding="utf-8"))["meta"]["sandbox_today"]
    return messages, today


def evidence_for(row, version, context=None):
    items = [{"label": clean_label(e["label"]), "text": e["text"]} for e in row.get("evidence") or []]
    if version == 1:  # Week 3 check: document passages only
        items = [e for e in items if not e["label"].startswith("tool ")]
    if version >= 3:  # W7: plus the customer's message and the store date, as context
        messages, today = context
        if row["id"] in messages:
            items.append({"label": "customer message", "text": messages[row["id"]]})
        items.append({"label": "store date", "text": f"Today is {today} in the store system."})
    return items


def judge_with_retry(answer, evidence, model, version, pause):
    """The free Gemini tier allows 15 requests a minute: pace the calls, and wait a minute after a 429."""
    for attempt in range(5):
        try:
            result = check_faithfulness(answer, evidence, model=model, version=version)
            time.sleep(pause)
            return result
        except RuntimeError as exc:
            if "429" not in str(exc) or attempt == 4:
                raise
            print("  rate limit (429): waiting 60 s, results so far are saved")
            time.sleep(60)


def week_prefix(version, checked=False):
    """Version 3 and the citation-checked version 2 were added in Week 7 (Dilara): their files carry w7_."""
    return "w7" if version >= 3 or checked else "w6"


def judge_all(outputs, name, version, model, pause=4.5):
    context = load_context() if version >= 3 else None
    rows_path = DATA / f"{week_prefix(version)}_faithfulness_{name}_v{version}.jsonl"
    done = {r["id"]: r for r in load_jsonl(rows_path)}
    answers = [r for r in load_jsonl(outputs) if (r.get("answer") or "").strip()]
    for i, r in enumerate(answers, 1):
        if r["id"] in done:
            continue
        ev = evidence_for(r, version, context)
        f = judge_with_retry(r["answer"], ev, model, version, pause)
        row = {"id": r["id"], "type": r.get("type"), "answer": r["answer"], "evidence": ev, "faithfulness": f}
        append_jsonl(rows_path, row)
        done[r["id"]] = row
        print(f"[{i}/{len(answers)}] {r['id']}: {f['n_unsupported']}/{f['n_claims']} unsupported"
              f"{' (judge format error)' if f['error'] else ''}")
    return [done[r["id"]] for r in answers], rows_path


DOC_ID = re.compile(r"^([A-Z]{3}-\d{3,4})\s*(.*)$")


def cited_items(label):
    """Split the judge's "passage" field into evidence labels.

    "POL-001 §3, §4; POL-005 §1" -> ["POL-001 §3", "POL-001 §4", "POL-005 §1"];
    "tool get_product", "customer message" and "store date" stay as they are.
    """
    items = []
    for group in re.split(r"\s*;\s*", label.strip()):
        m = DOC_ID.match(group)
        if not m:
            items += [x.strip() for x in group.split(",") if x.strip()]
            continue
        doc, rest = m.groups()
        sections = re.findall(r"§\s*\d+", rest)
        items += [f"{doc} {sec.replace(' ', '')}" for sec in sections] or [doc]
    return items


def label_checked(rows):
    """Claims the judge called supported by an item that is NOT in this answer's evidence.

    The judge sometimes copies the answer's own citations (W2-D23 cites [W5.4], a label from our
    prompt; W2-D24 cites POL sections the agent never retrieved). Such a claim is unsupported.
    """
    flagged = []
    for r in rows:
        labels = {e["label"] for e in r["evidence"]}
        docs = {lab.split()[0] for lab in labels}
        for j, c in enumerate(r["faithfulness"]["claims"] or []):
            if c["verdict"] != "supported":
                continue
            for item in cited_items(c.get("passage") or ""):
                if item not in labels and not (DOC_ID.match(item) and " " not in item and item in docs):
                    flagged.append((r["id"], j, c["passage"]))
                    break
    return flagged


def by_type(rows):
    out = {}
    for r in rows:
        t = out.setdefault(str(r.get("type")), {"answers": 0, "claims": 0, "unsupported": 0})
        t["answers"] += 1
        t["claims"] += r["faithfulness"]["n_claims"]
        t["unsupported"] += r["faithfulness"]["n_unsupported"]
    return out


def summarise(rows, rows_path, outputs, name, version, check_labels=False):
    flagged = {(cid, j) for cid, j, _ in label_checked(rows)}
    claims = [(r["id"], c, j) for r in rows for j, c in enumerate(r["faithfulness"]["claims"] or [])]
    n = len(claims)
    judge_bad = [(cid, c) for cid, c, _ in claims if c["verdict"] == "unsupported"]
    bad = judge_bad + ([(cid, c) for cid, c, j in claims if (cid, j) in flagged] if check_labels else [])
    claims = [(cid, c) for cid, c, _ in claims]
    p, lo, hi = accuracy_ci95(len(bad), n)
    tool_backed = sum(1 for _, c in claims if c["verdict"] == "supported" and c.get("passage", "").startswith("tool "))
    return {
        "metric": "unsupported_claims",
        "value": round(p, 4) if p is not None else None,
        "ci95": [round(lo, 4), round(hi, 4)] if p is not None else None,
        "n": n,
        "unsupported": len(bad),
        "answers_checked": len(rows),
        "answers_with_any_unsupported": (len({cid for cid, _ in bad}) if check_labels
                                         else sum(r["faithfulness"]["n_unsupported"] > 0 for r in rows)),
        "supported_by_a_tool_result": tool_backed,
        "judge_errors": sum(bool(r["faithfulness"].get("error")) for r in rows),
        "faith_version": version,
        **({"label_check": {
            "applied": check_labels,
            "judge_unsupported": len(judge_bad),
            "supported_by_an_item_not_in_the_evidence": len(flagged),
            "judge_value": round(len(judge_bad) / n, 4) if n else None,
            "note": "A claim the judge calls supported by an evidence label that this answer did not have "
                    "(copied from the answer's own citations) is counted as unsupported.",
            "flagged": [{"id": cid, "claim": c["claim"], "cited": c.get("passage", "")}
                        for cid, c, j in [(r["id"], c, j) for r in rows
                                          for j, c in enumerate(r["faithfulness"]["claims"] or [])]
                        if (cid, j) in flagged],
        }} if check_labels else {}),
        "model": rows[0]["faithfulness"]["model"] if rows else None,
        "answers_file": str(outputs.relative_to(ROOT_DIR)),
        "rows_file": str(rows_path.relative_to(ROOT_DIR)),
        "cost_usd": round(sum(r["faithfulness"].get("cost_usd", 0.0) for r in rows), 6),
        "by_case_type": by_type(rows),
        "unsupported_claims": [{"id": cid, "claim": c["claim"]} for cid, c in bad],
        "note": "CI is p +/- 1.96*SE over claims; claims from one answer are not independent, so it is optimistic.",
    }


def write_label_sheet(rows, sheet=LABEL_SHEET, labels=HUMAN_LABELS, seed=LABEL_SEED):
    """Fixed random sample of claims for a blind human check; the judge's verdicts are not on the sheet."""
    if sheet.exists():
        print(f"{rel(sheet)} exists; not overwritten (the sample stays fixed).")
        return
    pool = [{"claim_id": f"{r['id']}#c{j}", "case_id": r["id"], "claim": c["claim"], "answer": r["answer"],
             "passages": r["evidence"]}
            for r in rows for j, c in enumerate(r["faithfulness"]["claims"] or [])]
    sample = random.Random(seed).sample(pool, min(LABEL_SAMPLE_SIZE, len(pool)))
    sheet.write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in sample), encoding="utf-8")
    print(f"Wrote {len(sample)} claims to {rel(sheet)}.\n"
          f'Label them: python eval/label_claims.py --labeler "Your Name" '
          f"--sheet {rel(sheet)} --out {rel(labels)}")


def kappa(rows, name, version, labels=HUMAN_LABELS, check_labels=False):
    human = load_jsonl(labels)
    if not human:
        print(f"No labels in {rel(labels)} yet.")
        return None
    judge = {f"{r['id']}#c{j}": c for r in rows for j, c in enumerate(r["faithfulness"]["claims"] or [])}
    if check_labels:  # the label check is part of the verdict: compare the human with the checked verdict
        flagged = {f"{cid}#c{j}" for cid, j, _ in label_checked(rows)}
        judge = {k: ({**c, "verdict": "unsupported"} if k in flagged else c) for k, c in judge.items()}
    pairs = [(h["human"], judge[h["claim_id"]]["verdict"]) for h in human
             if h["claim_id"] in judge and judge[h["claim_id"]]["claim"] == h["claim"]]
    res = cohens_kappa([a for a, _ in pairs], [b for _, b in pairs])
    out = {"n": len(pairs), "labelers": sorted({h["labeler"] for h in human}), "faith_version": version,
           **({"label_check": True} if check_labels else {}),
           **({k: (round(v, 4) if isinstance(v, float) else v) for k, v in res.items()} if isinstance(res, dict)
              else {"kappa": res}),
           "confusion": dict(Counter(f"human_{a}__judge_{b}" for a, b in pairs))}
    path = REPORTS / f"{week_prefix(version)}_faithfulness_kappa_{name}_v{version}.json"
    if labels != HUMAN_LABELS:
        out["labels_file"] = str(rel(labels))
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2)); print(f"Wrote {path.relative_to(ROOT_DIR)}")
    return out


def main():
    ap = argparse.ArgumentParser(description="Unsupported-claim rate of stored agent answers (W6)")
    ap.add_argument("--outputs", type=Path, default=DEFAULT_OUTPUTS, help="JSONL with id, answer, evidence")
    ap.add_argument("--name", default=None, help="Short name for the result files (default: from --outputs)")
    ap.add_argument("--version", type=int, choices=[1, 2, 3], default=2,
                    help="1 = documents only (W3), 2 = + tool results (W6), 3 = + customer message and store date (W7)")
    ap.add_argument("--model", default=FAITH_MODEL)
    ap.add_argument("--check-labels", choices=["auto", "on", "off"], default="auto",
                    help="Count a 'supported' verdict citing an item not in the evidence as unsupported "
                         "(auto: on for version 3, off for 1-2 so Week 3-6 numbers reproduce)")
    ap.add_argument("--pause", type=float, default=4.5, help="Seconds between judge calls (free tier: 15 a minute)")
    ap.add_argument("--label-sheet", action="store_true", help="Write the blind sample of 40 claims")
    ap.add_argument("--kappa", action="store_true", help="Compare the judge with the human labels (--labels)")
    ap.add_argument("--sheet", type=Path, default=LABEL_SHEET, help="Label sheet to write (default: the W6 sheet)")
    ap.add_argument("--labels", type=Path, default=HUMAN_LABELS, help="Human labels to compare (default: the W6 labels)")
    ap.add_argument("--seed", type=int, default=LABEL_SEED, help="Seed of the label sample (W6: 6)")
    args = ap.parse_args()
    outputs = args.outputs if args.outputs.is_absolute() else (Path.cwd() / args.outputs).resolve()
    name = args.name or outputs.stem.replace("_outputs", "")

    rows, rows_path = judge_all(outputs, name, args.version, args.model, args.pause)
    check = args.version >= 3 if args.check_labels == "auto" else args.check_labels == "on"
    summary = summarise(rows, rows_path, outputs, name, args.version, check)
    REPORTS.mkdir(exist_ok=True)
    suffix = "_checked" if check and args.version < 3 else ""
    out = REPORTS / f"{week_prefix(args.version, bool(suffix))}_unsupported_claims_{name}_v{args.version}{suffix}.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nunsupported_claims = {summary['value']} ({summary['unsupported']}/{summary['n']} claims, "
          f"95% CI {summary['ci95']}), {summary['answers_with_any_unsupported']}/{summary['answers_checked']} answers "
          f"with any; {summary['supported_by_a_tool_result']} claims supported by a tool result; "
          f"judge errors {summary['judge_errors']}; cost ${summary['cost_usd']}")
    print(f"Wrote {out.relative_to(ROOT_DIR)}")
    sheet = args.sheet if args.sheet.is_absolute() else (Path.cwd() / args.sheet).resolve()
    labels = args.labels if args.labels.is_absolute() else (Path.cwd() / args.labels).resolve()
    if args.label_sheet:
        write_label_sheet(rows, sheet, labels, args.seed)
    if args.kappa:
        kappa(rows, name, args.version, labels, check)


if __name__ == "__main__":
    main()
