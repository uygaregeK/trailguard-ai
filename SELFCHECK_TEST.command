#!/bin/bash
# Live sanity check of the runtime self-check: ~12 replies, agent and verifier on gemini-3.1-flash-lite (free tier).
cd "$(dirname "$0")"
export PYTHONUNBUFFERED=1 TRAILGUARD_AGENT_MODEL=gemini-3.1-flash-lite
./.venv/bin/python eval/run_selfcheck_sanity.py 2>&1 | tee data/selfcheck_sanity_run.log
date > data/selfcheck_sanity_done.txt
read -n1 -p "Bitti. Kapatmak icin bir tusa bas..."
