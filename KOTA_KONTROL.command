#!/bin/bash
# One tiny call per model: is there quota left right now?
cd "$(dirname "$0")"
./.venv/bin/python - <<'PY' 2>&1 | tee data/quota_check.txt
import os, sys
sys.path[:0] = ["src", "."]
from dotenv import load_dotenv
load_dotenv(dotenv_path=os.path.join(os.getcwd(), ".env"))
from google import genai
from google.genai import types
c = genai.Client(api_key=os.getenv("GEMINI_API_KEY"),
                 http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)))
for m in ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite"]:
    try:
        c.models.generate_content(model=m, contents="Say OK.",
                                  config=types.GenerateContentConfig(http_options=types.HttpOptions(timeout=30000)))
        print(m, "OK")
    except Exception as e:
        s = str(e)
        print(m, "DAILY QUOTA USED UP" if "PerDay" in s else ("per-minute limit" if "PerMinute" in s else s[:120]))
PY
date > data/quota_check_done.txt
read -n1 -t 20 -p "Bitti."
