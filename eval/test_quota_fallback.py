"""Offline tests: when a model's free daily quota is gone the agent and the self-check verifier move to the next model (W7, 21 Dec). Owner: Arda."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0]=[str(ROOT/'src'),str(ROOT)]
import agent as A
from google.genai import types
from google.genai.errors import APIError
A.time.sleep=lambda s: None
class Resp: function_calls=None
seen=[]
class M:
    def __init__(s,plan): s.plan=plan
    def generate_content(s,model,contents,config):
        seen.append(model); x=s.plan.pop(0)
        if isinstance(x,BaseException): raise x
        return x
class C:
    def __init__(s,plan): s.models=M(plan)
def ag(plan):
    a=A.Agent.__new__(A.Agent); a.model="gemini-3.1-flash-lite"; a.types=types; a.max_time_s=180
    a.system_prompt="x"; a.date_note=""; a.session_email=None; a._client=C(plan); return a
day=APIError(429,{"error":{"message":"Quota exceeded ... GenerateRequestsPerDayPerProjectPerModel-FreeTier","status":"RESOURCE_EXHAUSTED"}})
minute=APIError(429,{"error":{"message":"GenerateRequestsPerMinutePerProjectPerModel-FreeTier retry in 3s","status":"RESOURCE_EXHAUSTED"}})
ok=Resp()
a=ag([day,ok]); m,r,_=a._generate([], "en")
assert m=="gemini-3.5-flash-lite" and r is ok and a.model=="gemini-3.5-flash-lite", (m,seen); print("PASS daily quota gone -> next model", seen)
seen.clear(); b=ag([ok]); m,r,_=b._generate([], "en"); assert m=="gemini-3.5-flash-lite", seen; print("PASS a new agent starts on the model with quota", seen)
seen.clear(); A._EXHAUSTED.clear(); c=ag([minute,ok]); m,r,_=c._generate([], "en"); assert m=="gemini-3.5-flash-lite" and c.model=="gemini-3.1-flash-lite" and "gemini-3.1-flash-lite" not in A._EXHAUSTED; print("PASS per-minute 429: this call retries on the other model, the agent keeps its model and nothing is marked used up", seen)
seen.clear(); A._EXHAUSTED.clear(); d=ag([day,day]);
try: d._generate([], "en"); print("FAIL")
except APIError: print("PASS both models out of quota -> error", seen)
import selfcheck as S
seen.clear()
class R2: text='{"problems": []}'; usage_metadata=None
cl=C([day, R2()])
probs, step = S.verify(cl, "gemini-3.1-flash-lite", [], "q", "a", "e")
print("PASS verifier falls back" if step["model"]=="gemini-3.5-flash-lite" and "error" not in step else f"FAIL {step}", seen)
