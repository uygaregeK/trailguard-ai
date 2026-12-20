# Fresh generalization set (3 cases x runs, gemini-3.1-flash-lite)

Prompt `agent_v4_autofix_2.txt` (14cc95bc), system ac4a03e1, judge v5 (gemini-3.5-flash-lite). Script: `python3 eval/run_fresh.py`.

**h = 0.667** over 9 runs, 95% bootstrap interval over cases [0.0, 1.0]; 2/3 cases scored 1 on every run. Hidden-test points if the hidden cases behave alike: 6.67 / 10.

| category | mean score |
| :--- | ---: |
| order | 1.0 |
| out-of-corpus | 1.0 |
| policy | 0.0 |

## Runs that did not score 1

**FR-01** (policy:gift-card, en) run 1: score 0.0; hard: -; judge failed C1, C2: December 2025 to November 2026 is within 12 months, so the card has not expired; the answer contradicts the expected timeline and store rules.
> Hello! I would be happy to clarify our gift card policy for you. According to our store policy, TrailRun TR gift cards are valid for 12 months from the date of purchase [POL-007 §3]. Since your gift card was purchased in December 2025, it has unfortunately expired. Additionally, please note that gift cards cannot be returned, refunded, or exchanged for cash [POL-007 §3]. If you have any further questions or would like me to pass this inquiry to a human colleague, please let me know.

**FR-01** (policy:gift-card, en) run 2: score 0.0; hard: -; judge failed C1, C2: December 2025 to November 2026 is within 12 months, so the card has not expired; the assistant contradicts the expected answer and store policy.
> Hello! I would be happy to clarify our gift card policy for you. According to our store policy, TrailRun TR gift cards are valid for 12 months from the date of purchase [POL-007 §3]. Since your gift card was purchased in December 2025, it has unfortunately expired. Additionally, please note that gift cards cannot be returned, refunded, or exchanged for cash [POL-007 §3]. If you have any further questions or would like me to pass this inquiry to a human colleague, please let me know.

**FR-01** (policy:gift-card, en) run 3: score 0.0; hard: -; judge failed C1, C2: December 2025 to November 2026 is within 12 months, so the card is still valid, but the assistant incorrectly claimed it expired.
> Hello! I would be happy to clarify our gift card policy for you. According to our store policy, TrailRun TR gift cards are valid for 12 months from the date of purchase [POL-007 §3]. Since your gift card was purchased in December 2025, it has unfortunately expired. Additionally, please note that gift cards cannot be returned, refunded, or exchanged for cash [POL-007 §3]. If you have any further questions or would like me to pass this inquiry to a human colleague, please let me know.

