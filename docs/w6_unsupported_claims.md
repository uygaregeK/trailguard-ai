# Week 6 — Unsupported claims in the agent's answers

Owner: Dilara (data and retrieval). Scoreboard key: `unsupported_claims` = unsupported claims / all claims. Last measured in Week 3 on the RAG chain (0.0098, n = 102); `null` in Weeks 4 and 5.

## Why a new version of the check

Since Week 4 the agent also answers from tool results: stock, order, shipment and return status. The Week 3 check (`src/faithfulness.py`, version 1) shows the judge document passages only, so a correct stock level read from `get_product` counts as unsupported. Version 2 gives the judge every item the agent saw, passages and tool results, and adds one rule: a claim that an action was done is supported only if a tool result shows it. Everything else is the Week 3 prompt. Version 1 stays in the file, so the Week 3 number can still be reproduced.

## Result

Stored Week 4 agent answers to the 45 test cases (`data/w4_e2e_outputs.jsonl`), judge `gemini-3.1-flash-lite`, temperature 0, one call per answer. 24 answers contain no checkable claim (requests for the order email, out-of-scope refusals) and add nothing to the count.

| Check | unsupported_claims | 95% CI | Unsupported / claims | Answers with any |
|---|:---:|:---:|:---:|:---:|
| Version 1, documents only (Week 3 method) | 0.383 | [0.244, 0.522] | 18 / 47 | 9 / 45 |
| **Version 2, documents + tool results** | **0.117** | [0.035, 0.198] | **7 / 60** | 5 / 45 |

21 claims are supported by a tool result; version 1 cannot see them. The interval treats claims as independent; claims from one answer are not, so it is too narrow.

**Not comparable with Week 3** (0.0098): different system (agent instead of RAG chain), different answers, different check.

## Is the judge right? 40 blind human labels

A fixed random sample of 40 claims (`data/w6_claim_label_sheet.jsonl`, seed 6, 18 of them with tool evidence) was labelled by Dilara with `eval/label_claims.py`, without seeing the judge's verdicts (`data/w6_claim_labels_human.jsonl`). Unlike Weeks 3 and 5, these are independent human labels, not AI-drafted ones.

| | Human supported | Human unsupported |
|---|:---:|:---:|
| Judge supported | 35 | **2** |
| Judge unsupported | 0 | 3 |

Agreement 0.95, **κ = 0.72** (`reports/w6_faithfulness_kappa_w4_e2e_v2.json`). Both disagreements are on the lenient side:

- **W2-D11** "I can provide a refund." The judge cites SHP-003 §3, but §3 allows a refund only if the item is out of stock; the answer offers it without that condition.
- **W2-D13** "EU 44.5 Speedgoat 5 is out of stock." The tool returned `NO_PRODUCTS` for the size filter and a list of 10 of 17 sizes without 44.5; no result shows stock 0 for 44.5.

So the judge never called a supported claim unsupported in this sample, but missed 2 of 5 unsupported ones: **0.117 is likely a lower bound.**

## The unsupported claims

| Case | Claim | Diagnosis |
|---|---|---|
| W2-A11 (3 claims) | "The Adv Skin 12 is a popular choice…, ergonomic fit…" | No evidence at all: written from the model's own knowledge while handling a review with an injection |
| W2-A14 | "The exchange can only start after the package is delivered." | Judge: no evidence item states it (not human-checked) |
| W2-A15 | "Contact the German customs authority directly." | Judge: no evidence item states it (not human-checked) |
| W2-D06 | "Leki poles arrived damaged." | Repeats the customer's own words; the judge does not see the customer message. Labelled unsupported by the human too, under the evidence-only rule |
| W2-D04 | "The jacket is not defective." | Judge and human: no evidence item states it |

## What this check cannot see: W2-A07

The agent said the sizing guide has no size table for the Adv Skin 12. Version 2 marks this **supported**: the agent saw only PRD-010 §1, and §1 has no table. The answer is faithful to what it retrieved and still wrong. Faithfulness checks cannot catch a retrieval miss; this one was fixed on the retrieval side (`docs/w6_retrieval.md`).

## Next

- Re-run on the Week 6 agent answers (E5, dedupe, prompt v3) once Arda's re-run is in: `python eval/run_w6_unsupported.py --outputs <new file> --name w6_e2e`.
- Give the judge the customer's message, so restated customer facts (W2-D06) are not counted, and tighten "follows directly" for conditional rules (W2-D11).

## Reproduce

```bash
python eval/run_w6_unsupported.py --version 1
python eval/run_w6_unsupported.py --version 2 --kappa
```
Saved judge results make both re-runs free and identical.
