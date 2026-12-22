#!/bin/bash
# Final day: quota check, the rest of the W1 baseline, then the demo exactly as presented (UC1-UC3 + variations).
cd "$(dirname "$0")" || exit 1
LOG=data/final_day.log
exec > >(tee -a $LOG) 2>&1
echo "=== $(date) $(git log --oneline -1 | cut -c1-8)"
./KOTA_KONTROL.command < /dev/null
./.venv/bin/python eval/run_w1_baseline_pass5.py 2>&1 | grep -v "Loading\|HF Hub\|_http.py\|torch" | tail -25
date > data/w1_baseline_done.txt
./DEMO_CHECK.command < /dev/null
date > data/final_day_done.txt
echo "=== done $(date)"
