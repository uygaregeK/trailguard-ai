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

## First measurement (BM25, 50-question retrieval set, section chunks)

| Corpus | hit@5 | hit@5 Turkish | MRR |
| :--- | :---: | :---: | :---: |
| 172 chunks (Week 3) | 0.64 | 0.29 | 0.550 |
| 10,012 chunks | 0.62 | 0.21 | 0.556 |

Reproduce: `python eval/eval_retrieval.py --test-set data/w3_retrieval_test.jsonl --strategy section` (add `--no-catalog` for the first row). The dense, hybrid and reranker modes need the local models and are measured with `--mode all`.

## Limits

- The catalog is written from templates, so its pages are more alike than real product pages. That makes it a hard test of telling similar products apart, but a weak test of varied language.
- All 50 retrieval questions have their gold clause in the hand-written documents. The catalog adds distractors, not new answers: it tests whether the right policy still reaches the top 5 among 10,000 chunks. Questions about catalog products are a possible addition to the retrieval set.
