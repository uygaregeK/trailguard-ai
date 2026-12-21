#!/bin/bash
# The demo exactly as we will run it: UC1, UC2, UC3 through the MCP server, then two live variations.
# Writes data/demo_check_summary.txt.
cd "$(dirname "$0")"
export PYTHONUNBUFFERED=1
LOG=data/demo_check.log
echo "=== $(date) $(git log --oneline -1 | cut -c1-8)" | tee -a $LOG
for t in eval/test_call_timeout.py eval/test_quota_fallback.py eval/test_false_action.py eval/test_usecase_checks.py eval/test_privacy.py; do
  ./.venv/bin/python $t 2>&1 | tail -1 | sed "s#^#$t: #" | tee -a $LOG
done
./.venv/bin/python final/run_usecase.py --all 2>&1 | tee -a $LOG
./.venv/bin/python final/run_usecase.py UC1 --turn 3 "Sorry, my mistake: ORD-2026-8842. I wore it once on a trail run. How much would I get back?" 2>&1 | tee -a $LOG
for i in 1 2 3; do
  ./.venv/bin/python final/run_usecase.py UC2 --email can.demir@example.com --turn 2 "Sipariş numaram ORD-2026-8901." 2>&1 | tee -a $LOG
done
grep -E "^(=== |eval/|UC[0-9].*: (PASS|FAIL)|  \[(PASS|FAIL)\]|Summary)" $LOG | tail -60 > data/demo_check_summary.txt
date > data/demo_check_done.txt
echo "=== done $(date)" | tee -a $LOG
read -n1 -p "Bitti. Kapatmak icin bir tusa bas..."
