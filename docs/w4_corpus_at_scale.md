# W4 — Corpus at scale: 10,000+ chunks

**Owner:** Dilara Yıldız · **Code:** `src/generate_catalog.py`, `src/chunker.py`, `src/retriever.py` · **Data:** `data/corpus_catalog/`

## Why

In the Week 3 session the instructor asked for a corpus of at least 10,000 chunks, so retrieval is tested at a size closer to a real store. The handbook minimum is 30 documents; our 32 hand-written documents gave 172 section chunks.

## What we added

A synthetic product catalog: **1,640 product pages**, each with the same 6 numbered clauses as our hand-written product pages (overview, specifications, sizes and SKUs, fit and use notes, stock and price, returns and warranty).

| Corpus | Documents | Section chunks | Window chunks |
| :--- | :---: | :---: | :---: |
| Hand-written (Week 3) | 32 | 172 | 71 |
| + catalog (Week 4) | 1,672 | **10,012** | 3,149 |

18 product types: trail and road shoes, jackets, tights, shorts, base layers, caps, gloves, socks, hydration vests, belts, trekking poles, GPS watches, heart-rate straps, soft flasks, headlamps and bottles. About 8% of the pages are clearance items marked `FINAL-SALE`.

## How it is generated

```bash
python src/generate_catalog.py          # writes data/corpus_catalog/CAT-0001.md ... CAT-1640.md
python src/generate_catalog.py --check  # a fresh build must be identical to the files on disk
python src/chunker.py                   # 10,012 section chunks
```

- **Synthetic and labelled as such.** Brands and product names are invented, so no real product gets made-up specifications. Every page's `source` field says it was generated, with the seed. No personal data (R10).
- **Reproducible (R8).** Fixed seed (42): the same command writes the same 1,640 files.
- **Consistent with our policies.** Each page points to the real policy for its type: footwear and apparel to `POL-002` and `WAR-001`, GPS watches to `POL-003` and `WAR-004`, heart-rate straps and soft flasks to `POL-003`, poles to `WAR-005`, other equipment to `POL-001`, and clearance pages to `POL-004` (no change-of-mind return or exchange). The generator stops if a page points to a document that does not exist.
- **Unique products.** Every page has its own name and SKU pattern.

## Effect on the system

- `HybridRetriever` and everything that uses it (`src/rag_chain.py`, `eval/run_w3_rag.py`, the demo UI) now search the 10,012-chunk corpus by default.
- `include_catalog=False` in code, or `--no-catalog` on the command line, gives the Week 3 corpus, so Week 3 numbers stay reproducible.
- Embedding 10,000 chunks takes minutes on a laptop, so `src/retriever.py` saves the embeddings in `data/cache/` (not committed) and reuses them while the chunk texts are unchanged.
- `eval/eval_retrieval.py` now searches public documents only by default, like the answer chain (`--include-internal` to add the internal SOPs).
- `src/retriever.py` tokenizer keeps Turkish letters and drops single letters (see Results).

## Results: 50-question retrieval set, section chunks, public documents

Two changes, measured one at a time: a **tokenizer fix** (below) and the **catalog**. All rows use the same test set (`data/w3_retrieval_test.jsonl`, 50 questions, 14 Turkish) and the same models.

| Mode | Week 3 (172 chunks, old tokenizer) | 172 chunks, fixed tokenizer | **10,012 chunks, fixed tokenizer** |
| :--- | :---: | :---: | :---: |
| BM25 | 0.64 / 0.550 | 0.66 / 0.572 | 0.66 / 0.550 |
| Dense | 0.90 / 0.683 | 0.90 / 0.683 | 0.70 / 0.589 |
| Hybrid | 0.82 / 0.638 | 0.88 / 0.706 | 0.86 / 0.654 |
| **Hybrid + reranker** | **0.92 / 0.791** | **0.92 / 0.757** | **0.86 / 0.758** |
| Hybrid + reranker, Turkish hit@5 | 0.86 | 0.86 | 0.71 |

Cells are hit@5 / MRR. Week 3 numbers from `reports/w3_retrieval.json`; the others from `reports/w4_retrieval_172.json` and `reports/w4_retrieval_10k.json`:

```bash
python eval/eval_retrieval.py --test-set data/w3_retrieval_test.jsonl --mode all --out reports/w4_retrieval_10k.json
python eval/eval_retrieval.py --test-set data/w3_retrieval_test.jsonl --mode all --no-catalog --out reports/w4_retrieval_172.json
```

**Tokenizer fix.** BM25 split words at every letter outside a–z, so Turkish words broke apart ("mısınız" became m, s, n, z) and single letters matched unrelated chunks. With the catalog this got worse: its sizes ("S/M") and units ("g") made Turkish questions retrieve catalog pages. The tokenizer now keeps Turkish letters and drops single letters. A Turkish question now shares no words with our English documents, so BM25 adds nothing instead of adding wrong chunks, and fusion no longer hurts Turkish: hybrid on 172 chunks goes from 0.71 to 0.93 in Turkish. This was the Week 3 finding “equal-weight fusion costs Turkish”; most of it was this bug, not the weighting.

**Effect of 10,000 chunks.** With the final mode, hybrid + reranker, hit@5 falls from 0.92 to 0.86 (3 of 50 questions) and MRR stays the same (0.757 vs 0.758). Turkish loses 2 of 14 questions (0.86 to 0.71). Dense search alone suffers most, 0.90 to 0.70: catalog clauses about returns, warranty and use are close in meaning to our policies, so they push policy clauses out of the top 5. Hybrid search with the reranker absorbs most of this. With n = 50, a 3-question drop is small; we have not tested it for significance.

Questions hybrid + reranker misses at 10,000 chunks: W3-R22 and W3R-D06 (shipping to Germany: the domestic page wins, as in Week 3), W3-R26 (sole separation: warranty vs returns), W3R-D02, D05, D07 (Turkish) and W3R-D08 (damage report deadline).

## Limits

- The catalog is written from templates, so its pages are more alike than real product pages. That makes it a hard test of telling similar products apart, but a weak test of varied language.
- All 50 retrieval questions have their gold clause in the hand-written documents. The catalog adds distractors, not new answers: it tests whether the right policy still reaches the top 5 among 10,000 chunks. Questions about catalog products are a possible addition to the retrieval set.
