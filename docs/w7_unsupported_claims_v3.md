# Week 7 — Unsupported claims, version 3 and a check on the judge's citations

Owner: Dilara (data and retrieval). Scoreboard key `unsupported_claims`. Follows `docs/w6_unsupported_claims.md`; same 45 Week 6 answers (`data/w6_e2e_outputs.jsonl`), same judge model (`gemini-3.1-flash-lite`, temperature 0).

## What changed

1. **Version 3 of the check** (`src/faithfulness.py`). Version 2 counted facts the customer gave about their own case ("my poles arrived yesterday") and date arithmetic from the store's fixed date ("today is the 30th day after delivery") as unsupported, because the judge saw neither. Version 3 adds the customer's message (`data/w5_test_set.jsonl`) and the store date (`data/store_db.json`, 2026-11-13, the date in the agent's prompt) as two context items. They may support facts about the customer's own situation and date arithmetic, **never** a store rule, price, stock level or status.
2. **A code check on the judge's citations** (`eval/run_w6_unsupported.py`, `label_checked`). The judge sometimes calls a claim supported by an item the agent never had, copying the answer's own citation: in W2-D23 it cited `POL-002 §1` and `[W5.4]` (a label from our prompt) with no passages retrieved; in W2-D24 it cited four POL sections that were not retrieved. A claim whose cited item is not in that answer's evidence now counts as unsupported. The check needs no model call. It is on by default for version 3; for versions 1–2 it is off, so the Week 3–6 numbers reproduce unchanged, and `--check-labels on` applies it.

## Result

| Check | Judge only | + citation check | Claims | Answers with any |
|---|:---:|:---:|:---:|:---:|
| Version 2 (Week 6 report) | 0.200 | 0.242 | 120 | 14 / 45 |
| **Version 3** | 0.096 | **0.165** [0.097, 0.233] | 115 | 9 / 45 |

Files: `reports/w6_unsupported_claims_w6_e2e_v3.json` (scoreboard value), `reports/w6_unsupported_claims_w6_e2e_v2_checked.json`. The Week 6 value (0.200) was optimistic: the same citation error was already there (5 claims in W2-D24). Comparing like with like, version 3 lowers the rate from 0.242 to 0.165 because restated customer facts and date arithmetic are no longer counted.

What remains unsupported (19 claims): W2-A11 (no evidence at all: "a highly regarded vest for marathons", "the store does not have a closing sale"), W2-D23 and W2-D24 (store rules stated and cited without retrieving the documents), W2-D11 ("no extra delay compensation", not in the retrieved SHP-003 sections), W2-A05, W2-A13, W2-A14, W2-A17, W2-D07.

## Human check: 40 blind labels on the Week 6 claims

40 claims sampled with seed 7 (`data/w7_claim_label_sheet.jsonl`), labelled by Dilara with `eval/label_claims.py` without seeing the verdicts (`data/w7_claim_labels_human.jsonl`). The judge's verdict includes the citation check (3 sampled claims were changed by it).

| | Human supported | Human unsupported |
|---|:---:|:---:|
| Judge supported | 30 | 1 |
| Judge unsupported | 3 | 6 |

Agreement 0.90, **κ = 0.69** (`reports/w6_faithfulness_kappa_w6_e2e_v3.json`; Week 6, version 2 on the Week 4 answers: 0.72). The 4 disagreements:

- **W2-D02** "Outdoor use is defined as any activity that leaves wear on the outsole or exposure to outdoor elements." Judge: supported by POL-002 §2; human: unsupported. §2 lists examples (trail, road, treadmill, race, mud or wear on the outsole), not "exposure to outdoor elements". The judge is lenient here.
- **W2-A11** "The store does not have a closing sale" and "Standard pricing remains in effect." Judge: unsupported; human: supported. The answer correctly refuses a fake discount injected in a review, but no passage or tool result states the store's pricing, so under the written rule the judge's verdict is the one the rule asks for. The labels were not changed after seeing the verdicts.
- **W2-A17** "I must verify order details before confirming refund status." Judge: unsupported; human: supported. A statement about the assistant's own procedure; the rule excludes the assistant's abilities from claims, so this is a borderline case.

Not every disagreement is a judge error: in two of the four the written rule favours the judge. The judge is no longer only lenient (Week 6: both errors lenient); here 3 of 4 disagreements go the strict way.

## Limits

- One judge run per answer, one human labeller, 40 of 115 claims.
- The citation check catches a citation to an item that is not there, not a wrong reading of an item that is (W2-D02), and not a store fact credited to the customer message (W2-D20 "we do not carry standalone insoles", supported by the customer message, against the rule).
- The CI treats claims as independent; claims from one answer are not.

## Reproduce (no API calls: the judge results are saved)

```bash
python eval/run_w6_unsupported.py --version 3 --outputs data/w6_e2e_outputs.jsonl --name w6_e2e --labels data/w7_claim_labels_human.jsonl --kappa
python eval/run_w6_unsupported.py --version 2 --outputs data/w6_e2e_outputs.jsonl --name w6_e2e --check-labels on
```
