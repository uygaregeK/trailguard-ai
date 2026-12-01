"""Week 4: chunk size and overlap sweep on the 10,012-chunk corpus. Owner: Arda (measurement);
chunking itself is Dilara's (src/chunker.py).

Instructor feedback, Week 3 session: "Did you try different chunk sizes and overlaps?
Try different scales and test them with your benchmark." Week 3 compared only two
chunkings (one chunk per clause, and 120-word windows with 30 words of overlap) on 172
chunks. This script measures 8 chunkings on the full corpus (32 documents + 1,640 catalog
pages), with the 50-question retrieval set (data/w3_retrieval_test.jsonl).

    python3 eval/run_w4_chunk_sweep.py              # bm25 and hybrid_rerank (local models, no API)
    python3 eval/run_w4_chunk_sweep.py --bm25-only  # fast check without the models

Chunkings: section (one chunk per numbered clause, the system default) and fixed word
windows of 40, 80 and 120 words without overlap, 80 and 120 words with 25% overlap,
200 and 300 words with 25% overlap. Windows are cut per document, as in src/chunker.py.

Two matching rules for windows (Week 3 report, Experiment 2, said the lenient rule favours
windows):
  lenient  a window is a hit if it covers any gold clause (src/chunker.py / eval_retrieval.py)
  strict   a window is a hit only if a gold clause is its main clause (the clause with the
           most words in the window). For section chunks both rules are the same.
Public documents only, as the customer-facing system searches. The configuration with the
best result is chosen on the same 50 questions it is measured on, so its numbers are optimistic.
"""

import argparse
import json
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "src"))
sys.path.insert(0, str(ROOT_DIR / "eval"))

from chunker import base_fields, corpus_files, parse_document, split_sections, chunk_by_section  # noqa: E402  (Dilara)
from eval_retrieval import load_questions  # noqa: E402  (Dilara)
from retriever import BM25, HybridRetriever  # noqa: E402  (Dilara)
from stats import accuracy_ci95, mcnemar  # noqa: E402
import run_w3_rag as w3  # noqa: E402

SCRIPT = "eval/run_w4_chunk_sweep.py"
RESULTS = ROOT_DIR / "reports" / "w4_chunk_sweep.json"
TEST_SET = ROOT_DIR / "data" / "w3_retrieval_test.jsonl"
PUBLIC = ("public",)
CONFIGS = [("section", None, None), ("w40", 40, 0), ("w80", 80, 0), ("w80o20", 80, 20), ("w120", 120, 0),
           ("w120o30", 120, 30), ("w200o50", 200, 50), ("w300o75", 300, 75)]
K = 10


def window_chunks(meta, body, size, overlap):
    words, clause_of = [], []
    for clause, title, text in split_sections(body):
        for word in f"{clause} {title} {text}".split():
            words.append(word)
            clause_of.append(clause)
    chunks, start = [], 0
    while start < len(words):
        end = min(start + size, len(words))
        counts = Counter(clause_of[start:end])
        chunks.append({"chunk_id": f"{meta['doc_id']}#w{size}-{len(chunks)}", **base_fields(meta),
                       "sections": list(dict.fromkeys(clause_of[start:end])),
                       "main_section": counts.most_common(1)[0][0],
                       "text": f"{meta['title']}\n" + " ".join(words[start:end])})
        if end == len(words):
            break
        start += size - overlap
    return chunks


def build(config):
    name, size, overlap = config
    chunks = []
    for path in corpus_files(include_catalog=True):
        meta, body = parse_document(path)
        if size is None:
            chunks += [{**c, "main_section": c["sections"][0]} for c in chunk_by_section(meta, body)]
        else:
            chunks += window_chunks(meta, body, size, overlap)
    return chunks


class FixedChunks(HybridRetriever):
    """Dilara's HybridRetriever search, on a chunk list built here."""

    def __init__(self, chunks, dense=None, reranker=None, candidates=20):
        self.strategy, self.include_catalog, self.chunks = "sweep", True, chunks
        self.bm25 = BM25(chunks)
        self.dense_index = dense.index(chunks) if dense is not None else None
        self.reranker, self.candidates = reranker, candidates


def gold_of(q):
    return q["gold_passages"] if q.get("gold_passages") else [(d, q["gold_section"]) for d in q["gold_docs"]]


def rank(results, q, strict):
    for r, c in enumerate(results, start=1):
        for d, s in gold_of(q):
            if c["doc_id"] == d and (s is None or (c["main_section"] == s if strict else s in c["sections"])):
                return r
    return None


def metrics(ranks, questions):
    n = len(ranks)
    out = {"n": n}
    for k in (1, 3, 5, 10):
        out[f"hit_at_{k}"] = round(sum(1 for r in ranks if r and r <= k) / n, 3)
    out["mrr"] = round(sum(1 / r for r in ranks if r) / n, 3)
    p, lo, hi = accuracy_ci95(sum(1 for r in ranks if r and r <= 5), n)
    out["hit_at_5_ci95"] = [round(lo, 3), round(hi, 3)]
    tr = [r for r, q in zip(ranks, questions) if q["language"] == "tr"]
    out["hit_at_5_tr"] = round(sum(1 for r in tr if r and r <= 5) / len(tr), 3) if tr else None
    return out


def main():
    parser = argparse.ArgumentParser(description="Chunk size sweep (Week 4)")
    parser.add_argument("--bm25-only", action="store_true")
    args = parser.parse_args()
    questions = load_questions(TEST_SET)
    modes = ["bm25"] if args.bm25_only else ["bm25", "hybrid_rerank"]
    dense, reranker = (None, None) if args.bm25_only else w3.local_models()
    out = {"script": SCRIPT, "offline": w3.offline(), "test_set": {"file": "data/w3_retrieval_test.jsonl",
           "sha256": w3.sha256(TEST_SET), "n": len(questions)}, "access": "public", "configs": {}}
    per_question = {}
    for config in CONFIGS:
        name, size, overlap = config
        t0 = time.perf_counter()
        chunks = build(config)
        public = [c for c in chunks if c["access_level"] == "public"]
        entry = {"size_words": size, "overlap_words": overlap, "chunks": len(chunks), "public_chunks": len(public),
                 "mean_words": round(statistics.mean(len(c["text"].split()) for c in chunks), 1),
                 "spans_several_clauses": round(sum(len(c["sections"]) > 1 for c in chunks) / len(chunks), 3)}
        for mode in modes:
            system = FixedChunks(chunks, dense=dense if mode != "bm25" else None,
                                 reranker=reranker if mode == "hybrid_rerank" else None)
            results = [system.search(q["query"], k=K, allowed_access=PUBLIC) for q in questions]
            for rule in ("lenient", "strict"):
                ranks = [rank(res, q, strict=(rule == "strict")) for res, q in zip(results, questions)]
                entry[f"{mode}_{rule}"] = metrics(ranks, questions)
                per_question[f"{name}|{mode}|{rule}"] = ranks
        entry["seconds"] = round(time.perf_counter() - t0, 1)
        out["configs"][name] = entry
        line = "  ".join(f"{m} hit@5 {entry[f'{m}_strict']['hit_at_5']:.2f}/{entry[f'{m}_lenient']['hit_at_5']:.2f} "
                         f"MRR {entry[f'{m}_strict']['mrr']:.3f}" for m in modes)
        print(f"{name:8s} {len(chunks):6d} chunks  {line}   (strict/lenient, {entry['seconds']} s)")

    system_mode = modes[-1]
    best = max(out["configs"], key=lambda n: (out["configs"][n][f"{system_mode}_strict"]["mrr"],
                                              out["configs"][n][f"{system_mode}_strict"]["hit_at_5"]))
    base, cand = per_question[f"section|{system_mode}|strict"], per_question[f"{best}|{system_mode}|strict"]
    b = sum(1 for x, y in zip(base, cand) if (x and x <= 5) and not (y and y <= 5))
    c = sum(1 for x, y in zip(base, cand) if not (x and x <= 5) and (y and y <= 5))
    out["choice"] = {"rule": f"highest {system_mode} MRR under the strict rule (ties: hit@5)", "best": best,
                     "vs_section_hit_at_5_mcnemar": mcnemar(b, c)}
    out["per_question_ranks"] = {k: v for k, v in per_question.items()}
    out["question_ids"] = [q["id"] for q in questions]
    RESULTS.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nBest ({out['choice']['rule']}): {best}; vs section on hit@5: {b} lost, {c} gained, "
          f"McNemar exact p = {out['choice']['vs_section_hit_at_5_mcnemar'].get('p_exact')}")
    print(f"Wrote {RESULTS.relative_to(ROOT_DIR)}")


if __name__ == "__main__":
    main()
