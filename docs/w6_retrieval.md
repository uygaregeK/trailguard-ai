# Week 6 — Retrieval: E5 as default, and repeated catalog text

Owner: Dilara (data and retrieval). Benchmark: `data/w3_retrieval_test.jsonl`, 50 questions (36 EN, 14 TR), 10,012 section chunks, public documents only, reranker on (`hybrid_rerank`), Turkish questions searched in English (saved translations, `data/w5_query_translations.json`).

## 1. E5 is now the default embedding model

`src/retriever.py`: `DEFAULT_EMBEDDING_MODEL = "intfloat/multilingual-e5-small"` (was `paraphrase-multilingual-MiniLM-L12-v2`). This is the decision of `docs/w5_turkish_retrieval.md`: E5 with English queries was the best of four setups, and the agent already writes 27 of its 31 `search_policies` queries in English.

Re-run at the new default (R8): **hit@5 0.90, MRR 0.785**, the same as the Week 5 experiment (`reports/w6_retrieval_e5.json`).

## 2. Repeated catalog text pushed the right document out (W2-A07)

**Failure.** In W2-A07 the agent said the sizing guide has no size table for the Salomon Adv Skin 12. The table is in `PRD-010 §2`. The agent searched `sizing guide chest measurement` and got `PRD-010 §1` plus four catalog pages; `§2` was not among them.

**Root cause.** The synthetic catalog (`src/generate_catalog.py`) repeats the same sentences on many pages; only the title line (the product name) changes. Pages saying "Choose the size by chest measurement; see `PRD-010`." match this query better than the table does, so they filled the candidate lists. Across the corpus:

| | Chunks |
|---|---:|
| Section chunks | 10,012 |
| Unique texts (title line removed) | 3,683 |
| Chunks whose text appears more than once | 6,818 |
| Largest group: "Current stock and price come from the product database…" | 1,520 |

**Fix.** Before fusion, each ranker (BM25, dense) keeps only the best-ranked chunk of each repeated text (`body_key`, `drop_duplicates` in `src/retriever.py`), so other documents get the freed slots. On by default; `--no-dedupe` gives the Week 3–5 behaviour.

**A07 query** (`python src/retriever.py "sizing guide chest measurement" --mode hybrid_rerank --public-only --k 5`):

| | Top 5 | `PRD-010 §2` |
|---|---|:---:|
| MiniLM (W3–W5) | PRD-010 §1, 4 catalog pages | not in top 5 |
| E5 | PRD-010 §1, 4 catalog pages | not in top 5 |
| E5 + dedupe | PRD-010 §1, §5, §3, **§2**, §4 | **rank 4** |

**Benchmark, same 50 questions:**

| Run | hit@3 | hit@5 | hit@5 TR | hit@5 EN | MRR | File |
|---|:---:|:---:|:---:|:---:|:---:|---|
| E5 | 0.86 | 0.90 | 0.79 | 0.94 | 0.785 | `reports/w6_retrieval_e5.json` |
| E5 + dedupe | 0.84 | **0.94** | **0.93** | 0.94 | 0.791 | `reports/w6_retrieval_e5_dedupe.json` |

Paired, per question: hit@5 **2 gained, 0 lost** (W3R-D01 rank 10 → 4, W3R-D02 not found → 5; both Turkish, both pushed out by repeated policy lines); hit@3 0 gained, 1 lost (W3-R09 rank 3 → 4). McNemar exact p = 0.50 for hit@5: **not significant at n = 50**. BM25 alone is unchanged (hit@5 0.80 with and without).

## 3. What this does and does not show

- The gain on the benchmark is small and not significant. The main reason for the change is the mechanism, seen directly in A07 and in both gained questions: a repeated sentence should count once.
- The benchmark has only one kind of question that hits repeated text heavily, so it underestimates the effect; the agent's real queries ("sizing guide", "return policy") hit it more often. A07 must be re-checked end to end in the agent re-run.
- The 10,012-chunk corpus holds 3,683 different texts. The scale requirement is met in chunks, but the content is more repetitive than a real catalog. Stated here so the number is not read as 10,012 distinct passages.
- The dedupe also applies to the Week 3 answer chain and the abstention check (`eval/run_w4_abstention.py`), which build the same retriever; both are re-measured in the full re-run.

## Reproduce

```bash
python eval/eval_retrieval.py --test-set data/w3_retrieval_test.jsonl --mode hybrid_rerank --strategy section --translate-turkish --no-dedupe --out reports/w6_retrieval_e5.json
python eval/eval_retrieval.py --test-set data/w3_retrieval_test.jsonl --mode hybrid_rerank --strategy section --translate-turkish --out reports/w6_retrieval_e5_dedupe.json
python src/retriever.py "sizing guide chest measurement" --mode hybrid_rerank --public-only --k 5
```
