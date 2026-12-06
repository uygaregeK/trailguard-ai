# W5 — Turkish retrieval at 10,012 chunks

**Owner:** Dilara Yıldız · **Metrics:** `hit_at_5`, `mrr` · **Code:** `src/retriever.py`, `eval/eval_retrieval.py` (commit `6d3d19c`)

## Problem

At 10,012 chunks the final retriever (hybrid search + reranker) found the gold clause in the top 5 for 0.71 of the 14 Turkish questions, against 0.92 for the English ones (`docs/w4_corpus_at_scale.md`). After the Week 4 tokenizer fix, BM25 finds nothing for a purely Turkish question, so fusion and the reranker only see the dense list, and dense search had fallen from 0.93 to 0.71 in Turkish once catalog pages competed with the policies. The bottleneck is the embedding model, not the fusion weights.

## Experiments

One change per run, same 50-question set (`data/w3_retrieval_test.jsonl`, 14 Turkish), section chunks, public documents, 10,012 chunks.

| Run | Change | Hybrid + reranker hit@5 | Turkish | English | MRR | vs baseline (hit@5) |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| Baseline | MiniLM embeddings, 20 candidates, questions as written | 0.86 | 0.71 | 0.92 | 0.758 | — |
| A | 50 candidates for fusion and the reranker | 0.86 | 0.71 | 0.92 | 0.764 | 1 gained, 1 lost, p = 1.0 |
| B | Embedding model `intfloat/multilingual-e5-small` | 0.82 | 0.50 | 0.94 | 0.717 | 2 gained, 4 lost, p = 0.69 |
| C | Turkish questions translated to English before search | 0.86 | 0.71 | 0.92 | 0.764 | 2 gained, 2 lost, p = 1.0 |
| **C + B** | **E5 and translated questions** | **0.90** | **0.79** | **0.94** | **0.785** | 3 gained, 1 lost, p = 0.63 |

p values are exact McNemar tests on the 50 paired questions. Results: `reports/w4_retrieval_10k.json` (baseline), `reports/w5_retrieval_cand50.json`, `reports/w5_retrieval_e5.json`, `reports/w5_retrieval_translate.json`, `reports/w5_retrieval_translate_e5.json`.

```bash
python eval/eval_retrieval.py --test-set data/w3_retrieval_test.jsonl --mode all --strategy section \
    --translate-turkish --embedding-model intfloat/multilingual-e5-small --out reports/w5_retrieval_translate_e5.json
```

Translations: the 14 Turkish questions were translated once by the agent's Gemini model (temperature 0) and saved in `data/w5_query_translations.json`, so re-runs make no API call and give the same numbers. All 14 were checked by hand; none changes the meaning.

## What we learned

- **More candidates do not help (A).** The gold clause is not in the dense top 50 either: the miss happens before the reranker.
- **E5 is much better in English and worse across languages (B).** Dense search alone in English goes from 0.69 to 0.94, but a Turkish question against English passages falls to 0.50.
- **Translation rescues keyword search (C).** BM25 in Turkish goes from 0.21 to 0.71, because the question now shares words with the documents; with MiniLM the final mode does not change.
- **Together they work (C + B).** With English questions E5's strength applies to every question: hybrid + reranker 0.90, Turkish 0.79, MRR 0.785. Dense search alone goes from 0.70 to 0.90 (10 gained, 0 lost, p = 0.002), a clear improvement; for the final mode the gain is 3 questions against 1 and not significant (p = 0.63).
- All four runs were compared on the same 50 questions and the best one picked, so its numbers are optimistic.

## Decision

Switch to **E5 with English search queries**, on two conditions:

1. **The agent writes `search_policies` queries in English.** In the Week 4 traces it already did so for 27 of 31 queries, so in the agent the translation costs no extra call. The other 4 were Turkish, and E5 is worse on raw Turkish queries (0.50), so the tool description must say it (Uygar, `src/tools.py`).
2. **The default embedding model becomes `intfloat/multilingual-e5-small`** (Dilara, `src/retriever.py`), after the agent tasks are re-run with it, since a change to retrieval can move the end-to-end numbers.

Until both are in, the scoreboard keeps the baseline (0.86 / 0.758).

## Remaining misses (C + B)

W3-R22 and W3R-D06 (shipping to Germany: the domestic shipping page still ranks higher, as since Week 3), W3-R26 (sole separation: warranty versus returns), W3R-D01 and W3R-D02 (return window and outdoor use: catalog return clauses rank higher).
