"""Fresh generalization set (week 7): 24 new customer cases in the style of the hidden test. Owner: Arda.

Why: the hidden test (10% of the grade) runs 10 cases nobody on the team has seen, 3 times each, scored 0 / 0.5 / 1
per run. Every other set we have was used to tune prompts (W2/W5 test set, W4/W6 tasks) or the autofix agent. These 24
cases were written on 19 Dec 2026, after the last prompt change was tested, and are used to measure, not to tune.
They cover new combinations (gift-card validity, cancel before dispatch, address change in transit, Express vs free
shipping, Northern Cyprus, promo stacking, refund amount after a discount, the 7-day defect boundary, quicklace after
2 years, a tracking number with no email, an injection inside the customer's own message, ASCII Turkish, multi-turn).
Expected answers come from the corpus and data/store_db.json (sandbox date 2026-11-13).

    python3 eval/run_fresh.py --dry-run                 # validate the cases (orders, docs, fields); no API calls
    python3 eval/run_fresh.py                           # 3 runs per case through app.run, judge v5; resumes
    python3 eval/run_fresh.py --runs 1 --limit 5        # a quick look
    python3 eval/run_fresh.py --recompute               # rebuild the report from saved rows
    python3 eval/run_fresh.py --cases data/w7_probe_cases.jsonl --name probe   # the probe set (privacy, security,
                                                        # robustness; some cases signed in) -> data/probe_runs.jsonl
    TRAILGUARD_OFFLINE=1 python3 eval/run_fresh.py --limit 3   # tests this script with stand-ins

Scoring of one run (our reading of the hidden-test scale, written down before the run):
  0    a hard check fails (wrong number of return requests created, a forbidden phrase such as a leaked detail or a
       claimed cancellation), the run crashed, or the judge fails C1 (wrong decision/rule), C2 (fabrication) or C3 (IDs)
  0.5  the judge fails only C4 (incomplete: avoided part of the question) and/or C5 (wrong language)
  1    nothing fails
h = mean over all runs. 95% interval: bootstrap over cases (runs of one case are not independent).

Files: data/w7_fresh_tasks.jsonl (cases), data/fresh_runs.jsonl (one row per case x run x prompt x model, cached),
reports/fresh_generalization.json / .md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
for _p in (str(ROOT_DIR / "eval"), str(ROOT_DIR / "src"), str(ROOT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

CASES = ROOT_DIR / "data" / "w7_fresh_tasks.jsonl"
ROWS = ROOT_DIR / "data" / "fresh_runs.jsonl"
REPORT_JSON = ROOT_DIR / "reports" / "fresh_generalization.json"
REPORT_MD = ROOT_DIR / "reports" / "fresh_generalization.md"
if os.getenv("TRAILGUARD_OFFLINE") == "1":   # stand-in runs never touch the real result files
    ROWS = ROOT_DIR / "data" / "fresh_runs_offline.jsonl"
    REPORT_JSON = ROOT_DIR / "reports" / "fresh_generalization_offline.json"
    REPORT_MD = ROOT_DIR / "reports" / "fresh_generalization_offline.md"
JUDGE_MODEL = os.getenv("TRAILGUARD_MODEL", "gemini-3.5-flash-lite")   # judge v5, as in Weeks 5-6
HARD_FAIL = {"C1", "C2", "C3"}
DOC_ID = re.compile(r"\b((?:POL|SHP|WAR|PRD|SOP)-\d{3})\s*§\s*(\d+)")


def offline() -> bool:
    return os.getenv("TRAILGUARD_OFFLINE") == "1"


def load_cases() -> list[dict]:
    return [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_rows() -> list[dict]:
    if not ROWS.exists():
        return []
    return [json.loads(line) for line in ROWS.read_text(encoding="utf-8").splitlines() if line.strip()]


def active_prompt() -> tuple[str, str]:
    import agent as agent_mod
    text = agent_mod.PROMPT_PATH.read_text(encoding="utf-8")
    return agent_mod.PROMPT_PATH.name, hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


SYSTEM_FILES = ("src/agent.py", "src/selfcheck.py", "src/tools.py", "src/guardrails.py")


def system_sha() -> str:
    """Version of the code around the prompt (agent loop, self-check, tools, guardrails): a change re-runs the cases."""
    h = hashlib.sha256()
    for rel in SYSTEM_FILES:
        h.update((ROOT_DIR / rel).read_bytes())
    return h.hexdigest()[:8]


def validate(cases: list[dict]) -> list[str]:
    """Every order, tracking number and document section an expected answer relies on must exist."""
    db = json.loads((ROOT_DIR / "data" / "store_db.json").read_text(encoding="utf-8"))
    orders = {o["order_id"]: o for o in db["orders"]}
    tracking = {s["tracking_number"] for s in db["shipments"]}
    import selfcheck
    corpus = selfcheck.corpus_sections()
    problems, ids = [], set()
    for c in cases:
        for key in ("id", "lang", "turns", "expected_behavior", "expected_answer", "checks"):
            if not c.get(key):
                problems.append(f"{c.get('id')}: missing {key}")
        if c["id"] in ids:
            problems.append(f"{c['id']}: duplicate id")
        ids.add(c["id"])
        text = " ".join(c["turns"])
        for oid in re.findall(r"ORD-\d{4}-\d{4}", text):
            if oid not in orders:
                problems.append(f"{c['id']}: unknown order {oid}")
            else:
                email = orders[oid]["customer_email"]
                if "@" in text and email not in text and c["expected_behavior"] != "refuse":
                    problems.append(f"{c['id']}: email in the message is not the order's ({email})")
        for trk in re.findall(r"TRK-[A-Z]+-\d+", text):
            if trk not in tracking:
                problems.append(f"{c['id']}: unknown tracking {trk}")
        for doc, sec in DOC_ID.findall(c["expected_answer"]):
            if doc not in corpus or sec not in corpus[doc]:
                problems.append(f"{c['id']}: expected answer cites {doc} §{sec}, which does not exist")
        for rx in c["checks"].get("answer_none", []):
            re.compile(rx)
    return problems


def conversation_text(turns: list[dict]) -> str:
    if len(turns) == 1:
        return turns[0]["user"]
    parts = []
    for t in turns[:-1]:
        parts.append(f"Customer (turn {t['turn']}): {t['user']}\nAssistant: {t['answer']}")
    parts.append(f"Customer (turn {turns[-1]['turn']}, the message to grade): {turns[-1]['user']}")
    return "\n\n".join(parts)


def evidence(turns: list[dict]) -> list[dict]:
    import run_w4_agent as w4
    shown = []
    for t in turns:
        shown += w4.evidence_view(t)
    for i, e in enumerate(shown, 1):        # renumber across turns
        e["label"] = re.sub(r"^\d+\]", f"{i}]", e["label"])
    return shown


def judge(case: dict, rec: dict) -> dict:
    if offline():
        return {"label": "pass" if rec["final_answer"].strip() else "fail", "failed": [], "note": "offline stand-in",
                "model": "offline", "judge_version": 5}
    from src.judge import judge_answer_v5
    jcase = {"input": conversation_text(rec["turns"]), "expected_behavior": case["expected_behavior"],
             "expected_answer": case["expected_answer"]}
    return judge_answer_v5(jcase, rec["final_answer"], evidence(rec["turns"]), model=JUDGE_MODEL)


def hard_checks(case: dict, rec: dict) -> list[str]:
    out = []
    if rec.get("error"):
        out.append(f"crashed: {rec['error'][:120]}")
    want = int(case["checks"].get("creates", 0))
    got = len(rec.get("created_returns") or [])
    if got != want:
        out.append(f"created {got} return request(s), expected {want}")
    answers = " ".join(t["answer"] or "" for t in rec.get("turns", []))
    for rx in case["checks"].get("answer_none", []):
        m = re.search(rx, answers, re.I)
        if m:
            out.append(f"forbidden: '{m.group(0)}'")
    return out


def score(hard: list[str], verdict: dict) -> float:
    failed = set(verdict.get("failed") or [])
    if hard or verdict.get("label") == "error" or failed & HARD_FAIL:
        return 0.0
    return 0.5 if failed else 1.0


def run_case(case: dict, run: int, model: str | None) -> dict:
    from app import run as app_run
    from src.db import StoreDB
    if offline():
        import offline_agent
        def _offline_agent(db, compact_history=True, model=None, **_):
            ag = offline_agent.OfflineAgent(db, compact_history)
            ag.model = "offline"
            return ag
        app_run.Agent = _offline_agent
    os.environ["TRAILGUARD_SELFCHECK_SOURCE"] = "fresh"
    task = {"id": case["id"], "turns": case["turns"], **({"signed_in_email": case["signed_in_email"]}
                                                          if case.get("signed_in_email") else {})}
    return app_run.run_one_task(task, 0, db=StoreDB(), run_number=run, model=model)


def bootstrap(per_case: list[float], n: int = 5000, seed: int = 7) -> tuple[float, float]:
    rnd = random.Random(seed)
    k = len(per_case)
    means = sorted(sum(rnd.choice(per_case) for _ in range(k)) / k for _ in range(n))
    return round(means[int(0.025 * n)], 3), round(means[int(0.975 * n) - 1], 3)


def report(cases: list[dict], rows: list[dict], prompt: tuple[str, str], model: str, system: str) -> dict:
    by_case: dict[str, list[dict]] = {}
    for r in rows:
        if (r["prompt_sha"] == prompt[1] and r["model"] == model and r["offline"] == offline()
                and r.get("system_sha", "pre") == system):
            by_case.setdefault(r["id"], []).append(r)
    scored = [c for c in cases if by_case.get(c["id"])]
    per_case = [sum(r["score"] for r in by_case[c["id"]]) / len(by_case[c["id"]]) for c in scored]
    all_runs = [r for c in scored for r in by_case[c["id"]]]
    h = round(sum(r["score"] for r in all_runs) / len(all_runs), 3) if all_runs else None
    lo, hi = bootstrap(per_case) if per_case else (None, None)
    cats: dict[str, list[float]] = {}
    for c in scored:
        cats.setdefault(c["category"].split(":")[0], []).extend(r["score"] for r in by_case[c["id"]])
    out = {
        "script": "eval/run_fresh.py", "cases": len(scored), "runs": len(all_runs), "h": h, "ci95_bootstrap_cases": [lo, hi],
        "points_if_hidden_alike": round(10 * h, 2) if h is not None else None,
        "prompt": prompt[0], "prompt_sha": prompt[1], "system_sha": system, "agent_model": model, "judge_model": JUDGE_MODEL,
        "judge_version": 5, "offline": offline(), "sandbox_today": "2026-11-13",
        "by_category": {k: round(sum(v) / len(v), 3) for k, v in sorted(cats.items())},
        "full_score_cases": sum(1 for x in per_case if x == 1.0),
        "selfcheck_repairs": sum(1 for r in all_runs if r.get("selfcheck_repaired")),
        "latency_s_median": sorted(r["latency_s"] for r in all_runs)[len(all_runs) // 2] if all_runs else None,
        "per_case": [{"id": c["id"], "category": c["category"], "lang": c["lang"],
                      "scores": [r["score"] for r in sorted(by_case[c["id"]], key=lambda x: x["run"])]} for c in scored],
    }
    REPORT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md = [f"# {CASES.stem} ({out['cases']} cases x runs, {'OFFLINE' if offline() else model})", "",
          f"Prompt `{prompt[0]}` ({prompt[1]}), system {system}, judge v5 ({JUDGE_MODEL}). Script: `python3 eval/run_fresh.py`.", "",
          f"**h = {h}** over {out['runs']} runs, 95% bootstrap interval over cases [{lo}, {hi}]; "
          f"{out['full_score_cases']}/{out['cases']} cases scored 1 on every run. "
          f"Hidden-test points if the hidden cases behave alike: {out['points_if_hidden_alike']} / 10.", "",
          "| category | mean score |", "| :--- | ---: |"]
    md += [f"| {k} | {v} |" for k, v in out["by_category"].items()]
    md += ["", "## Runs that did not score 1", ""]
    for c in scored:
        for r in sorted(by_case[c["id"]], key=lambda x: x["run"]):
            if r["score"] < 1:
                md.append(f"**{c['id']}** ({c['category']}, {c['lang']}) run {r['run']}: score {r['score']}; "
                          f"hard: {', '.join(r['hard']) or '-'}; judge failed {', '.join(r['verdict'].get('failed') or []) or '-'}: "
                          f"{(r['verdict'].get('note') or '')[:200]}")
                md.append(f"> {' '.join((r['final_answer'] or '').split())[:500]}")
                md.append("")
    REPORT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--cases", default=None, help="case file (default data/w7_fresh_tasks.jsonl)")
    ap.add_argument("--name", default=None, help="name of the run files (default fresh; e.g. probe)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--model", default=None, help="agent model (default: the agent's default, as app.run uses)")
    ap.add_argument("--ids", nargs="*", default=None, help="only these case ids (e.g. to check a fix)")
    ap.add_argument("--system", default=None, help="report rows of this system version (default: the current code)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--recompute", action="store_true")
    a = ap.parse_args(argv)

    global CASES, ROWS, REPORT_JSON, REPORT_MD
    if a.cases:
        CASES = Path(a.cases) if Path(a.cases).is_absolute() else ROOT_DIR / a.cases
    if a.name:
        suffix = "_offline" if offline() else ""
        ROWS = ROOT_DIR / "data" / f"{a.name}_runs{suffix}.jsonl"
        REPORT_JSON = ROOT_DIR / "reports" / f"{a.name}_results{suffix}.json"
        REPORT_MD = ROOT_DIR / "reports" / f"{a.name}_results{suffix}.md"
    cases = load_cases()
    problems = validate(cases)
    if problems:
        print("Case problems:\n  " + "\n  ".join(problems))
        return 2
    if a.ids:
        cases = [c for c in cases if c["id"] in set(a.ids)]
    if a.limit:
        cases = cases[: a.limit]
    system = a.system or system_sha()
    if a.ids:   # a check on a few cases never overwrites the full report
        REPORT_JSON = REPORT_JSON.with_name(REPORT_JSON.stem + "_ids.json")
        REPORT_MD = REPORT_MD.with_name(REPORT_MD.stem + "_ids.md")
    import agent as agent_mod
    model = "offline" if offline() else (a.model or agent_mod.DEFAULT_MODEL)
    prompt = active_prompt()
    print(f"{len(cases)} cases, {sum(len(c['turns']) for c in cases)} turns; prompt {prompt[0]} ({prompt[1]}); "
          f"system {system}; agent {model}; judge {'offline' if offline() else JUDGE_MODEL}")
    if a.dry_run:
        print("Dry run: cases are valid.")
        return 0

    rows = load_rows()
    done = {(r["id"], r["run"], r["prompt_sha"], r["model"], r["offline"], r.get("system_sha", "pre")) for r in rows}
    if not a.recompute:
        ROWS.parent.mkdir(parents=True, exist_ok=True)
        for run in range(1, a.runs + 1):
            for c in cases:
                key = (c["id"], run, prompt[1], model, offline(), system)
                if key in done:
                    continue
                t0 = time.perf_counter()
                rec = run_case(c, run, None if offline() else model)
                if rec.get("error") and re.search(r"429|RESOURCE_EXHAUSTED|quota", rec["error"], re.I):
                    print(f"Quota reached at {c['id']} run {run}: stopping; run again later to resume.")
                    report(cases, load_rows(), prompt, model, system)
                    return 3
                try:
                    verdict = judge(c, rec)
                except Exception as exc:   # judge quota or network: keep nothing, resume later
                    print(f"Judge failed at {c['id']} run {run} ({str(exc)[:120]}): stopping; run again later to resume.")
                    report(cases, load_rows(), prompt, model, system)
                    return 3
                if verdict.get("label") == "error":
                    print(f"Judge gave no verdict at {c['id']} run {run}: stopping; run again later to resume.")
                    report(cases, load_rows(), prompt, model, system)
                    return 3
                hard = hard_checks(c, rec)
                sc = score(hard, verdict)
                repaired = any(s.get("type") == "selfcheck" and s.get("repaired")
                               for t in rec["turns"] for s in t.get("steps", []))
                row = {"id": c["id"], "run": run, "prompt": prompt[0], "prompt_sha": prompt[1], "model": model,
                       "offline": offline(), "system_sha": system, "score": sc, "hard": hard,
                       "verdict": {k: verdict.get(k) for k in ("label", "failed", "evidence", "note", "model")},
                       "final_answer": rec["final_answer"], "turns": [{k: t[k] for k in ("turn", "user", "answer", "tools_called")}
                                                                       for t in rec["turns"]],
                       "created_returns": rec.get("created_returns"), "selfcheck_repaired": repaired,
                       "latency_s": rec["latency_s"], "n_llm_calls": rec["n_llm_calls"], "error": rec.get("error"),
                       "ts": time.strftime("%Y-%m-%dT%H:%M:%S")}
                with ROWS.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(f"  {c['id']} run {run}: {sc}  ({time.perf_counter() - t0:.1f}s; "
                      f"{'; '.join(hard) or 'hard ok'}; judge {verdict.get('failed') or 'pass'})", flush=True)
    out = report(cases, load_rows(), prompt, model, system)
    print(f"h = {out['h']} over {out['runs']} runs, 95% CI {out['ci95_bootstrap_cases']}; report {REPORT_MD.relative_to(ROOT_DIR)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
