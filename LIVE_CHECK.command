#!/bin/bash
# After the model-switch fix: offline tests, a live forced 3.1 time-out mid-turn, then the whole demo again.
cd "$(dirname "$0")" || exit 1
LOG=data/live_check.log
exec > >(tee -a $LOG) 2>&1
echo "=== $(date) $(git log --oneline -1 | cut -c1-8)"
for t in eval/test_call_timeout.py eval/test_quota_fallback.py eval/test_auth.py; do
  echo "$t: $(./.venv/bin/python $t 2>&1 | tail -1)"
done
./.venv/bin/python eval/live_model_switch_check.py 2>&1 | grep -v "Loading\|HF Hub\|_http.py\|torch" | tail -6
./DEMO_CHECK.command < /dev/null
date > data/live_check_done.txt
echo "=== done $(date)"
