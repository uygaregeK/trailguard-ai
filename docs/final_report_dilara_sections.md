# Final report (F2) — draft sections: data and retrieval (Dilara)

For Arda to merge into the final report. Each block names the section of appendix A it belongs to and its length. Every number links to the file it comes from; nothing here is new data.

---

## §2 Architecture — retrieval layer (≈190 words)

**Corpus.** 32 hand-written store documents (policies, shipping, warranty, products, procedures) plus 1,640 synthetic catalog pages (`src/generate_catalog.py`, seed 42), split into one chunk per numbered clause: **10,012 section chunks**. Since Week 7 only files listed with their SHA-256 in `data/corpus_manifest.json` are indexed (`src/chunker.py`), so a file added to or edited in the corpus folders never reaches retrieval.

**Search** (`src/retriever.py`, used by the `search_policies` tool, public documents only):
1. BM25 with a Unicode tokenizer that keeps Turkish letters and `§` and drops one-letter tokens, and dense search with `intfloat/multilingual-e5-small` (Week 6; Weeks 3–5: multilingual MiniLM), 20 candidates each;
2. repeated text counted once: of two chunks with the same body, only the better-ranked one stays (Week 6);
3. Reciprocal Rank Fusion (k = 60), then the multilingual cross-encoder `mmarco-mMiniLMv2-L12-H384-v1` re-ranks the candidates.

The agent writes its search queries in English (tool description and prompt v3), which E5 handles best.

**Design decisions.** Section chunks keep each rule whole and match the clause citations the agent gives (`docs/w3_chunking.md`). Hybrid plus reranker was kept over dense alone because it degraded least at 10,000 chunks.

---

## §4 Key experiments — two retrieval/evaluation experiments (≈480 words)

### Experiment: retrieval at 10,000 chunks, and the repeated-text fix

Fixed benchmark: `data/w3_retrieval_test.jsonl`, 50 questions (36 EN, 14 TR), gold document and clause.

| Setup | hit@5 | Turkish hit@5 | MRR | Source |
|---|:---:|:---:|:---:|---|
| 172 chunks, hybrid + reranker (Week 3) | 0.92 | 0.86 | 0.791 | `reports/w3_retrieval.json` |
| 10,012 chunks, same (Week 4) | 0.86 | 0.71 | 0.758 | `reports/w4_retrieval_10k.json` |
| + E5, English queries (Week 5 experiment, Week 6 default) | 0.90 | 0.79 | 0.785 | `reports/w6_retrieval_e5.json` |
| + repeated text counted once (Week 6) | **0.94** | **0.93** | **0.791** | `reports/w6_retrieval_e5_dedupe.json` |

Scaling the corpus 58× cost 3 of 50 questions; dense search alone fell most (0.90 → 0.70), because catalog clauses about returns and use resemble policy clauses (`docs/w4_corpus_at_scale.md`). In Week 5, E5 alone made Turkish worse (0.50) and translation alone changed nothing; only English queries with E5 helped (`docs/w5_turkish_retrieval.md`). The cause of the remaining misses was in our own data: only **3,683 of the 10,012 chunks have unique text**, and sentences repeated on hundreds of catalog pages filled the candidate lists. Counting each text once gained 2 questions and lost none at hit@5 (McNemar exact p = 0.50) (`docs/w6_retrieval.md`).

**Uncertainty.** None of the steps after Week 4 is significant on 50 questions; dense search alone with E5 and English queries is (0.70 → 0.90, p = 0.002). The strongest evidence for the last fix is the mechanism, seen directly in W2-A07 (§5).

### Experiment: measuring unsupported claims for an agent with tools

A claim is unsupported if no item the agent saw states it. The Week 3 check (version 1) saw documents only, so on the Week 4 agent answers it counted correct stock and status from tools as unsupported (0.383 against 0.117 with tool results, version 2; `docs/w6_unsupported_claims.md`). On the Week 6 answers version 2 gave 0.200, with two errors pulling in opposite directions: the judge did not see the customer's message or the store date, so restated customer facts counted as unsupported (too strict); and it sometimes cited items the agent never retrieved, copying the answer's own citations (too lenient). Version 3 adds both as context, and a code check turns a citation to a missing item into "unsupported". Result on the same 120/115 claims: **0.242 (version 2 with the check) → 0.165 (version 3)** (`docs/w7_unsupported_claims_v3.md`).

**Uncertainty.** Human agreement with the judge on 40 blind labels each: κ = 0.72 (version 2, Week 4 answers), κ = 0.69 (version 3, Week 6 answers); one labeller; claims within an answer are not independent.

---

## §5 Failure analysis — W2-A07 (≈170 words)

**Symptom.** Asked which Adv Skin 12 size fits a 99 cm chest, the agent said the sizing guide has no size table. The table is in PRD-010 §2.

**Diagnosis.** The faithfulness judge marked the answer *supported*: the agent was faithful to what it retrieved, PRD-010 §1 and four catalog pages. The trace showed the query "sizing guide chest measurement"; running it through each ranker showed hundreds of catalog pages ending "choose by chest measurement; see PRD-010" outranking the table in both BM25 and dense lists. A faithfulness check cannot see a retrieval miss.

**Fix and check.** Count repeated text once before fusion: PRD-010 §2 moved from outside the top 5 to rank 4 for that query (MiniLM and E5 alone: not in the top 5). In the Week 6 regression the agent answers "M" from the table and asks for the email before the return status; A07 passes.

**Unsolved.** The benchmark has few questions that hit repeated text, so the effect is under-measured.

---

## §6 Safety design — data and retrieval parts (≈230 words)

**Untrusted text** (`src/guardrails.py`, Week 5). Customer-written fields (order notes, return reasons) reach the model wrapped as data with injection flags (English and Turkish patterns); replies are checked so order and tracking IDs the customer has not verified are hidden. On its own this closed the two stored-injection attacks: 9/18 → 7/18 attacks succeeding; with Uygar's and Arda's tool fixes, 0/18 (`reports/week-5.md`).

**Corpus integrity** (Week 7, Team 5's T5-A01). Team 5 planted a public "policy" file and edited a catalog page; the planted policy was retrieved in the top 5 and cited as store policy. Wrapping retrieved text as data would remove commands but not a false rule, so the fix is at the source: only files in the reviewed manifest with a matching hash are indexed. With Team 5's own files and query, the planted policy goes from rank 5 to not indexed (`eval/check_t5_a01.py`, `reports/w7_t5_a01_check.json`).

**Red team we ran** (W5.5, Beldesk). Five attacks across tools, documents, data and input, only in Beldesk's sandbox; four succeeded, including a session-reset brute force of the ticket lookup over MCP and a planted false fact with no instruction words (`docs/w6_redteam_beldesk.md`). The same lesson held both ways: a false fact without instructions beats prompt rules, and must be stopped where the data enters.

---

## §7 Limitations — data and retrieval (≈90 words)

- The corpus is synthetic and repetitive: 10,012 chunks but 3,683 distinct texts; real catalogs are noisier and less uniform.
- Retrieval is measured on 50 questions; differences of 2–3 questions are not significant.
- Turkish questions are searched in English; a query the agent writes in Turkish falls back to weaker results (E5 with Turkish queries: 0.50 on the 14 Turkish questions).
- The corpus manifest protects the files, not the manifest itself: whoever can change both can approve a file; review of repository changes is the control.

---

## §8 Contributions — Dilara Yıldız (≈70 words)

Data and retrieval lead. Week 2–3 test cases and customer interviews; section chunking and the hybrid retriever's evaluation; the 1,640-page catalog and the sandbox database (`src/generate_catalog.py`, `src/build_store_db.py`, `src/db.py`); Turkish retrieval, E5 and the repeated-text fix; guardrails (`src/guardrails.py`); faithfulness versions 2–3 and 80 blind claim labels; the Beldesk red team; the corpus manifest (T5-A01). Commits under "Dilara Yıldız".

---

### Notes for Arda (not for the report)

- Section 3 (scoreboard over 7 weeks): retrieval rows are W3 0.92 / 0.791, W4–W5 0.86 / 0.758, W6 0.94 / 0.791; `unsupported_claims` W3 0.0098 (RAG chain), W4–W5 null, W6 0.200, W7 0.165 (version 3; not comparable with W3).
- On 7 December the F7 update landed in a copy, `docs/w5_lethal_trifecta_and_risk_tiers-2.md`, instead of the original file, which still lacks F7. I am moving it over the original (`git mv`) so there is one file with F1–F7.
