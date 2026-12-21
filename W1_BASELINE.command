#!/bin/bash
# Week 1 baseline pass^5 on the 20 Week 6 tasks (gemini-3.5-flash-lite, same as the final pass^5). Resumes if stopped.
cd "$(dirname "$0")"
export PYTHONUNBUFFERED=1
./.venv/bin/python eval/run_w1_baseline_pass5.py 2>&1 | tee -a data/w1_baseline_run.log
date > data/w1_baseline_done.txt
read -n1 -p "Bitti. Kapatmak icin bir tusa bas..."
