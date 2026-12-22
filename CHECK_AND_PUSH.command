#!/bin/bash
# Every offline test (no API calls) on this Mac, then push w7-arda only if all pass.
cd "$(dirname "$0")" || exit 1
LOG=data/check_and_push.log
exec > >(tee -a $LOG) 2>&1
echo "=== $(date) $(git log --oneline -1 | cut -c1-8)"
FAIL=0
for t in eval/test_auth.py eval/test_autofix.py eval/test_call_timeout.py eval/test_quota_fallback.py eval/test_false_action.py \
         eval/test_usecase_checks.py eval/test_privacy.py eval/test_selfcheck.py; do
  out=$(./.venv/bin/python $t 2>&1); code=$?
  echo "$t: exit $code | $(echo "$out" | tail -1)"
  [ $code -eq 0 ] || FAIL=1
done
./.venv/bin/python -m src.mcp_server --self-test > /dev/null 2>&1; c=$?; echo "mcp self-test exit $c"; [ $c -eq 0 ] || FAIL=1
./.venv/bin/python -m app.run --self-test 2>&1 | tail -1
if [ $FAIL -eq 0 ]; then git push origin w7-arda && echo "PUSH_OK" || echo "PUSH_FAILED"; else echo "TESTS_FAILED: not pushed"; fi
date > data/check_and_push_done.txt
read -n1 -p "Bitti. Kapatmak icin bir tusa bas..."
