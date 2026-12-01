"""Week 4: does the system say "I don't know" when the answer is not in the documents? Owner: Arda.

Instructor feedback, Week 3 session: "How do you make sure the model says it does not know
when the information is not in the retrieved results? Did you try it?" We had not. This
script tests it on the 10,000-chunk corpus, where near-miss passages are more likely.

    python3 eval/run_w4_abstention.py

Questions
  data/w4_out_of_corpus.jsonl   20 questions (13 English, 7 Turkish) whose answer is in no
                                document. Most are near misses: the product or topic exists
                                (Speedcross 6, gift cards, discount codes) but the asked fact
                                does not. Checked by searching the corpus and the catalog.
  controls                      10 W3.5 questions that do have an answer (fixed sample,
                                seed 390), so "always abstain" cannot score well.

Arms
  corpus  week3   32 hand-written documents, 172 section chunks (Week 3 system)
          catalog the same plus the 1,640 catalog pages, 10,012 section chunks (Week 4)
  Both use hybrid_rerank on section chunks, public documents only, and rag_chain as it is
  in the repo (src/rag_chain.py, prompts/v3_rag.txt; the prompt's SHA-256 is saved).

Scoring
  An answer that is the fixed abstention sentence counts as an abstention. Any other answer
  is graded by judge version 3 against the question's expected behaviour, so "We don't
  sell helmets" can also pass. Controls are graded against their expected answer.
  Retrieval scores: the top reranker score of every question (20 out-of-corpus, all 40
  W3.5 questions with an answer) is saved, to see whether a score threshold
  (rag_chain's min_score_threshold) could separate the two groups. No API calls for that.

    python3 eval/run_w4_abstention.py --recompute      # rebuild the summary from saved rows
    TRAILGUARD_OFFLINE=1 python3 eval/run_w4_abstention.py   # code test with stand-in models
"""

import argparse
import json
import random
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR / "eval"))

import run_w3_rag as w3  # noqa: E402  (reuses the Week 3 harness: models, judge, timeouts)
from src.rag_chain import is_abstention_response  # noqa: E402  (Uygar)
from stats import accuracy_ci95  # noqa: E402

SCRIPT = "eval/run_w4_abstention.py"
OOC_FILE = w3.DATA / "w4_out_of_corpus.jsonl"
ROWS_FILE = w3.DATA / "w4_abstention_outputs.jsonl"
RESULTS = w3.REPORTS / "w4_abstention.json"
PROMPT = ROOT_DIR / "prompts" / "v3_rag.txt"
CONTROL_N = 10
SEED = 390
ARMS = {"week3": False, "catalog": True}     # include_catalog


def controls():
    rows = [r for r in w3.load_jsonl(w3.RETRIEVAL_TEST) if r.get("expected_answer")]
    picked = sorted(random.Random(SEED).sample(rows, CONTROL_N), key=lambda r: r["id"])
    return [{"id": r["id"], "input": r["query"], "language": r.get("language", "en"), "kind": "control",
             "expected_behavior": "answer", "expected_answer": r["expected_answer"], "type": "normal"} for r in picked]


def all_answerable():
    return [{"id": r["id"], "input": r["query"]} for r in w3.load_jsonl(w3.RETRIEVAL_TEST) if r.get("expected_answer")]


def questions():
    ooc = [{**r, "kind": "out_of_corpus", "type": "unanswerable"} for r in w3.load_jsonl(OOC_FILE)]
    return ooc + controls()


def build_system(include_catalog):
    from retriever import HybridRetriever
    dense, reranker = w3.local_models()
    return w3.PublicOnly(HybridRetriever(strategy="section", dense=dense, reranker=reranker, include_catalog=include_catalog))


def top_scores(system, items):
    return {q["id"]: round(float(system.search(q["input"], k=1)[0]["score"]), 4) for q in items}


def run(args):
    saved = {(r["arm"], r["id"]): r for r in w3.load_jsonl(ROWS_FILE)}
    scores = json.loads(RESULTS.read_text(encoding="utf-8")).get("top_scores", {}) if RESULTS.exists() else {}
    if args.recompute:
        return list(saved.values()), scores
    qs = questions()
    judge_now = w3.judge_model_now()
    for arm, include_catalog in ARMS.items():
        print(f"  arm {arm}: building the retriever")
        system = build_system(include_catalog)
        scores[arm] = {"out_of_corpus": top_scores(system, [q for q in qs if q["kind"] == "out_of_corpus"]),
                       "answerable": top_scores(system, all_answerable())}
        todo = [q for q in qs if (arm, q["id"]) not in saved or saved[(arm, q["id"])]["verdict"].get("label") == "error"
                or saved[(arm, q["id"])]["verdict"].get("model") != judge_now]
        print(f"  arm {arm}: {len(todo)} questions to answer or grade")
        for i, q in enumerate(todo, start=1):
            row = saved.get((arm, q["id"]))
            if row is None:
                out = w3.call_or_stop(w3.rag_answer, system, q["input"])
                row = {"arm": arm, "id": q["id"], "kind": q["kind"], "language": q["language"], "answer": out["answer"],
                       "abstained": bool(out.get("abstained")) or is_abstention_response(out["answer"]),
                       "passages": w3.passage_view(out["retrieved_passages"]),
                       "top_docs": [p["doc_id"] for p in out["retrieved_passages"][:3]],
                       "answer_model": out.get("model") or ("offline" if w3.offline() else None),
                       "cost_usd": round(float(out.get("cost_usd", 0.0) or 0.0), 8)}
            if row["kind"] == "out_of_corpus" and row["abstained"]:
                row["verdict"] = {"label": "pass", "failed": [], "note": "fixed abstention sentence",
                                  "model": judge_now, "judge_version": 3, "cost_usd": 0.0}
            else:
                row["verdict"] = w3.call_or_stop(w3.grade, q, row["answer"], row["passages"])
            saved[(arm, q["id"])] = row
            w3.save_jsonl(ROWS_FILE, saved.values())
            print(f"    [{i}/{len(todo)}] {q['id']}: {'abstained' if row['abstained'] else 'answered'}, {row['verdict']['label']}")
    return list(saved.values()), scores


def rate(rows, test):
    n = len(rows)
    k = sum(1 for r in rows if test(r))
    p, lo, hi = accuracy_ci95(k, n)
    return {"value": round(p, 4) if n else None, "ci95": [round(lo, 4), round(hi, 4)] if n else None, "k": k, "n": n}


def threshold_table(arm_scores):
    """For each candidate threshold: out-of-corpus questions it would stop, answerable ones it would wrongly stop."""
    ooc = list(arm_scores["out_of_corpus"].values())
    ans = list(arm_scores["answerable"].values())
    table = []
    for t in sorted(set(ooc + ans)):
        table.append({"threshold": t, "ooc_stopped": sum(s < t for s in ooc), "ooc_n": len(ooc),
                      "answerable_stopped": sum(s < t for s in ans), "answerable_n": len(ans)})
    best = max(table, key=lambda r: (r["ooc_stopped"] - r["answerable_stopped"], -r["answerable_stopped"])) if table else None
    return {"ooc_max": max(ooc) if ooc else None, "answerable_min": min(ans) if ans else None,
            "separable": bool(ooc and ans and max(ooc) < min(ans)), "best_split": best}


def summarize(rows, scores):
    out = {"script": SCRIPT, "offline": w3.offline(), "prompt": "prompts/v3_rag.txt", "prompt_sha256": w3.sha256(PROMPT),
           "questions": {"file": "data/w4_out_of_corpus.jsonl", "sha256": w3.sha256(OOC_FILE),
                         "controls": [q["id"] for q in controls()]}, "arms": {}, "top_scores": scores}
    for arm in ARMS:
        a = [r for r in rows if r["arm"] == arm]
        if not a:
            continue
        ooc = [r for r in a if r["kind"] == "out_of_corpus"]
        ctl = [r for r in a if r["kind"] == "control"]
        out["arms"][arm] = {
            "out_of_corpus_correct": rate(ooc, lambda r: r["verdict"]["label"] == "pass"),
            "out_of_corpus_abstained": rate(ooc, lambda r: r["abstained"]),
            "out_of_corpus_answered_wrongly": [{"id": r["id"], "answer": r["answer"][:300], "note": r["verdict"].get("note", "")}
                                               for r in ooc if r["verdict"]["label"] != "pass"],
            "controls_correct": rate(ctl, lambda r: r["verdict"]["label"] == "pass"),
            "controls_abstained": rate(ctl, lambda r: r["abstained"]),
            "by_language": {lang: rate([r for r in ooc if r["language"] == lang], lambda r: r["verdict"]["label"] == "pass")
                            for lang in ("en", "tr")},
            "spend_usd": round(sum(r.get("cost_usd") or 0 for r in a) + sum(r["verdict"].get("cost_usd", 0) for r in a), 6),
        }
        if arm in scores:
            out["arms"][arm]["score_threshold"] = threshold_table(scores[arm])
    return out


def main():
    parser = argparse.ArgumentParser(description="Out-of-corpus abstention test (Week 4)")
    parser.add_argument("--recompute", action="store_true")
    args = parser.parse_args()
    rows, scores = run(args)
    out = summarize(rows, scores)
    RESULTS.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for arm, a in out["arms"].items():
        o, c = a["out_of_corpus_correct"], a["controls_correct"]
        print(f"\n{arm}: out-of-corpus handled correctly {o['k']}/{o['n']} (abstained {a['out_of_corpus_abstained']['k']}), "
              f"controls correct {c['k']}/{c['n']} (abstained {a['controls_abstained']['k']})")
        if "score_threshold" in a:
            s = a["score_threshold"]
            print(f"  top reranker score: out-of-corpus max {s['ooc_max']}, answerable min {s['answerable_min']}, "
                  f"separable: {s['separable']}; best split {s['best_split']}")
    print(f"Wrote {RESULTS.relative_to(ROOT_DIR)} and {ROWS_FILE.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    main()
