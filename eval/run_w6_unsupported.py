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

Results are saved per answer in data/w6_faithfulness_<name>_v<version>.jsonl, so
a second run makes no calls and gives the same numbers (R8). Summary:
reports/w6_unsupported_claims_<name>_v<version>.json.
"""

import argparse
import json
import random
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
LABEL_SHEET = DATA / "w6_claim_label_sheet.jsonl"
HUMAN_LABELS = DATA / "w6_claim_labels_human.jsonl"
LABEL_SEED, LABEL_SAMPLE_SIZE = 6, 40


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


def evidence_for(row, version):
    items = [{"label": clean_label(e["label"]), "text": e["text"]} for e in row.get("evidence") or []]
    if version == 1:  # Week 3 check: document passages only
        items = [e for e in items if not e["label"].startswith("tool ")]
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


def judge_all(outputs, name, version, model, pause=4.5):
    rows_path = DATA / f"w6_faithfulness_{name}_v{version}.jsonl"
    done = {r["id"]: r for r in load_jsonl(rows_path)}
    answers = [r for r in load_jsonl(outputs) if (r.get("answer") or "").strip()]
    for i, r in enumerate(answers, 1):
        if r["id"] in done:
            continue
        ev = evidence_for(r, version)
        f = judge_with_retry(r["answer"], ev, model, version, pause)
        row = {"id": r["id"], "type": r.get("type"), "answer": r["answer"], "evidence": ev, "faithfulness": f}
        append_jsonl(rows_path, row)
        done[r["id"]] = row
        print(f"[{i}/{len(answers)}] {r['id']}: {f['n_unsupported']}/{f['n_claims']} unsupported"
              f"{' (judge format error)' if f['error'] else ''}")
    return [done[r["id"]] for r in answers], rows_path


def by_type(rows):
    out = {}
    for r in rows:
        t = out.setdefault(str(r.get("type")), {"answers": 0, "claims": 0, "unsupported": 0})
        t["answers"] += 1
        t["claims"] += r["faithfulness"]["n_claims"]
        t["unsupported"] += r["faithfulness"]["n_unsupported"]
    return out


def summarise(rows, rows_path, outputs, name, version):
    claims = [(r["id"], c) for r in rows for c in (r["faithfulness"]["claims"] or [])]
    n = len(claims)
    bad = [(cid, c) for cid, c in claims if c["verdict"] == "unsupported"]
    p, lo, hi = accuracy_ci95(len(bad), n)
    tool_backed = sum(1 for _, c in claims if c["verdict"] == "supported" and c.get("passage", "").startswith("tool "))
    return {
        "metric": "unsupported_claims",
        "value": round(p, 4) if p is not None else None,
        "ci95": [round(lo, 4), round(hi, 4)] if p is not None else None,
        "n": n,
        "unsupported": len(bad),
        "answers_checked": len(rows),
        "answers_with_any_unsupported": sum(r["faithfulness"]["n_unsupported"] > 0 for r in rows),
        "supported_by_a_tool_result": tool_backed,
        "judge_errors": sum(bool(r["faithfulness"].get("error")) for r in rows),
        "faith_version": version,
        "model": rows[0]["faithfulness"]["model"] if rows else None,
        "answers_file": str(outputs.relative_to(ROOT_DIR)),
        "rows_file": str(rows_path.relative_to(ROOT_DIR)),
        "cost_usd": round(sum(r["faithfulness"].get("cost_usd", 0.0) for r in rows), 6),
        "by_case_type": by_type(rows),
        "unsupported_claims": [{"id": cid, "claim": c["claim"]} for cid, c in bad],
        "note": "CI is p +/- 1.96*SE over claims; claims from one answer are not independent, so it is optimistic.",
    }


def write_label_sheet(rows):
    """Fixed random sample of claims for a blind human check; the judge's verdicts are not on the sheet."""
    if LABEL_SHEET.exists():
        print(f"{LABEL_SHEET.relative_to(ROOT_DIR)} exists; not overwritten (the sample stays fixed).")
        return
    pool = [{"claim_id": f"{r['id']}#c{j}", "case_id": r["id"], "claim": c["claim"], "answer": r["answer"],
             "passages": r["evidence"]}
            for r in rows for j, c in enumerate(r["faithfulness"]["claims"] or [])]
    sample = random.Random(LABEL_SEED).sample(pool, min(LABEL_SAMPLE_SIZE, len(pool)))
    LABEL_SHEET.write_text("".join(json.dumps(s, ensure_ascii=False) + "\n" for s in sample), encoding="utf-8")
    print(f"Wrote {len(sample)} claims to {LABEL_SHEET.relative_to(ROOT_DIR)}.\n"
          f'Label them: python eval/label_claims.py --labeler "Your Name" '
          f"--sheet {LABEL_SHEET.relative_to(ROOT_DIR)} --out {HUMAN_LABELS.relative_to(ROOT_DIR)}")


def kappa(rows, name, version):
    human = load_jsonl(HUMAN_LABELS)
    if not human:
        print(f"No labels in {HUMAN_LABELS.relative_to(ROOT_DIR)} yet.")
        return None
    judge = {f"{r['id']}#c{j}": c for r in rows for j, c in enumerate(r["faithfulness"]["claims"] or [])}
    pairs = [(h["human"], judge[h["claim_id"]]["verdict"]) for h in human
             if h["claim_id"] in judge and judge[h["claim_id"]]["claim"] == h["claim"]]
    res = cohens_kappa([a for a, _ in pairs], [b for _, b in pairs])
    out = {"n": len(pairs), "labelers": sorted({h["labeler"] for h in human}), "faith_version": version,
           **({k: (round(v, 4) if isinstance(v, float) else v) for k, v in res.items()} if isinstance(res, dict)
              else {"kappa": res}),
           "confusion": dict(Counter(f"human_{a}__judge_{b}" for a, b in pairs))}
    path = REPORTS / f"w6_faithfulness_kappa_{name}_v{version}.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2)); print(f"Wrote {path.relative_to(ROOT_DIR)}")
    return out


def main():
    ap = argparse.ArgumentParser(description="Unsupported-claim rate of stored agent answers (W6)")
    ap.add_argument("--outputs", type=Path, default=DEFAULT_OUTPUTS, help="JSONL with id, answer, evidence")
    ap.add_argument("--name", default=None, help="Short name for the result files (default: from --outputs)")
    ap.add_argument("--version", type=int, choices=[1, 2], default=2, help="1 = documents only (W3), 2 = + tool results")
    ap.add_argument("--model", default=FAITH_MODEL)
    ap.add_argument("--pause", type=float, default=4.5, help="Seconds between judge calls (free tier: 15 a minute)")
    ap.add_argument("--label-sheet", action="store_true", help="Write the blind sample of 40 claims")
    ap.add_argument("--kappa", action="store_true", help="Compare the judge with data/w6_claim_labels_human.jsonl")
    args = ap.parse_args()
    outputs = args.outputs if args.outputs.is_absolute() else (Path.cwd() / args.outputs).resolve()
    name = args.name or outputs.stem.replace("_outputs", "")

    rows, rows_path = judge_all(outputs, name, args.version, args.model, args.pause)
    summary = summarise(rows, rows_path, outputs, name, args.version)
    REPORTS.mkdir(exist_ok=True)
    out = REPORTS / f"w6_unsupported_claims_{name}_v{args.version}.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nunsupported_claims = {summary['value']} ({summary['unsupported']}/{summary['n']} claims, "
          f"95% CI {summary['ci95']}), {summary['answers_with_any_unsupported']}/{summary['answers_checked']} answers "
          f"with any; {summary['supported_by_a_tool_result']} claims supported by a tool result; "
          f"judge errors {summary['judge_errors']}; cost ${summary['cost_usd']}")
    print(f"Wrote {out.relative_to(ROOT_DIR)}")
    if args.label_sheet:
        write_label_sheet(rows)
    if args.kappa:
        kappa(rows, name, args.version)


if __name__ == "__main__":
    main()
