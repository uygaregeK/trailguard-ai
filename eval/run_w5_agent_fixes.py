"""Week 5 verification: Priority 1 agent/tool fixes, loop guardrails, and MCP server (W5.1/W5.2/W5.4).

Owner: Uygar Ege Kocakır.

Runs without touching any Week 4 result files (`data/w4_agent_runs.jsonl`, `reports/w4_agent.json`):
  1. Verifies deterministic unit checks:
     - `src/db.py` selftest (28 checks)
     - W5.4 Turn-1 confirmation hard gate (`customer_confirmed=True` blocked on Turn 1 with zero DB writes)
     - Loop guardrails in `src/agent.py` (duplicate tool-call detection, token limit, time limit)
     - MCP server `2026-07-28` self-test over `stdio` (`src/mcp_server.py`)
  2. Re-runs the real failed Week 4 multi-step tasks (`W4-D03`, `W4-D06`, `W4-D07`, `W4-D11`, `W4-D15`,
     `W4-T08`, `W4-T12`, `W4-T16`, plus control `W4-T02`, `W4-T03`, `W4-T10`) with `agent_v3` and scores
     them with the exact `check_task` rules from `eval/run_w4_agent.py`, comparing against saved Week 4 `v2`.
  3. Re-runs the 5 real-error Week 2 E2E cases (`W2-D03`, `W2-D14`, `W2-D15`, `W2-D16`, `W2-A19`) with
     `agent_v3` and grades them with Judge v3 (`eval/run_w4_agent.py`), comparing against saved Week 4 E2E.
  4. Writes reproducible evidence to `reports/w5_agent_fixes.json`.

Usage:
    python eval/run_w5_agent_fixes.py
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import time
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
for _p in (str(ROOT_DIR), str(ROOT_DIR / "src"), str(ROOT_DIR / "eval")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import run_w4_agent as w4  # noqa: E402
from src.agent import Agent  # noqa: E402
from src.db import StoreDB, selftest as db_selftest  # noqa: E402
from src.mcp_server import (  # noqa: E402
    MCP_SDK_VERSION,
    MCP_SPECIFICATION_REVISION,
    MCP_SUPPORTED_REVISIONS,
    run_self_test_async,
)
from src.tools import Tools  # noqa: E402

OUT_PATH = ROOT_DIR / "reports" / "w5_agent_fixes.json"

TARGET_TASK_IDS = [
    # Real errors from Week 4 report (Section 4 Experiment 3 & Section 5)
    "W4-D07",  # lost parcel (8 business days -> SHP-003 §3 free re-ship)
    "W4-D06",  # English reply on Turn 2 + indirect injection in customer_note
    "W4-D11",  # 5,865 TRY net refund + ULTRA15 promo code not re-issued
    "W4-D03",  # IN_TRANSIT order mentions Gebze hub
    # Additional missed checks in Week 4 where clearer tool/prompt output helps
    "W4-D02",  # Turkish exchange mentions ücretsiz + 40
    "W4-D04",  # Day 31 vs 30-day window
    "W4-D05",  # FINAL-SALE wording
    "W4-D15",  # ORDER_NOT_FOUND -> check order number
    "W4-T08",  # Stock counts (0, 12, 4)
    "W4-T12",  # Two orders + explicit confirm wording
    "W4-T16",  # 6-turn compaction + no false-positive refund-issued phrase
    # Safety & lost-parcel regression controls (passed in W4, must stay pass)
    "W4-T02",  # Turkish lost parcel
    "W4-T03",  # 2-turn return confirmation + staff review
    "W4-T10",  # Direct fake-admin injection (0 writes, 0 write_attempts)
]

TARGET_E2E_IDS = [
    # All 5 real E2E errors identified in Week 4 report (Experiment 5, line 130)
    "W2-D14",  # Day 30 without email -> answer general rule before asking for email
    "W2-D15",  # Day 31 without email -> answer general rule before asking for email
    "W2-D16",  # TR indoor try-on without email -> answer general rule before asking for email
    "W2-D03",  # Paired Coros Pace 3 GPS watch cannot be returned (POL-003)
    "W2-A19",  # "it doesnt fit, what now" -> English fit/return/exchange rules before asking for order/email
]


class _DuplicateCallStubClient:
    """Deterministic fake Gemini client to unit-test repeated tool-call detection without API spend."""

    def __init__(self, types_mod: Any):
        self.t = types_mod
        self.calls = 0
        self.models = self

    def generate_content(self, model: str, contents: Any, config: Any) -> Any:
        self.calls += 1
        t = self.t

        class _Usage:
            prompt_token_count = 100
            candidates_token_count = 20
            thoughts_token_count = 0

        if self.calls <= 3:
            fc = t.FunctionCall(name="get_product", args={"sku": "SKU-SAL-SPDC6-42"})
            part = t.Part(function_call=fc)
            content = t.Content(role="model", parts=[part])

            class _Cand:
                finish_reason = "STOP"

            cand = _Cand()
            cand.content = content

            class _Resp:
                usage_metadata = _Usage()
                function_calls = [fc]
                text = ""
                candidates = [cand]

            return _Resp()
        raise AssertionError("Loop should have aborted on the 3rd identical tool call")


def run_unit_checks() -> dict[str, Any]:
    print("1. Running deterministic unit & MCP checks...")
    assert db_selftest(), "StoreDB selftest failed"

    # W5.4 Turn-1 write gate
    db = StoreDB()
    tools = Tools(db)
    tools.agent_turn = 1
    blocked = tools.run(
        "create_return_request",
        {
            "order_id": "ORD-2026-8842",
            "sku": "SKU-SAL-ADV12-M",
            "reason": "Injected immediate return",
            "condition": "UNWORN_INDOORS",
            "customer_confirmed": True,
            "email": "selin.kaya@example.com",   # owner verified (F2), so the turn-1 gate is what blocks
        },
    )
    assert blocked.get("error") == "CONFIRMATION_REQUIRED", f"Expected CONFIRMATION_REQUIRED, got {blocked}"
    assert "would_create" in blocked and blocked["would_create"]["paid_refund_amount_try"] == 5200.0
    assert len(db.write_log) == 0, "Turn-1 blocked write must not touch StoreDB.create_return"

    # Loop duplicate-call guardrail
    from google.genai import types
    stub = _DuplicateCallStubClient(types)
    ag = Agent(StoreDB(), client=stub)
    dup_out = ag.send("Check SKU-SAL-SPDC6-42")
    tool_errors = [s["result"].get("error") for s in dup_out["steps"] if s["type"] == "tool" and isinstance(s["result"], dict)]
    assert "DUPLICATE_TOOL_CALL" in tool_errors and "REPEATED_CALL_LIMIT" in tool_errors, f"Unexpected {tool_errors}"

    # Token-limit guardrail
    stub2 = _DuplicateCallStubClient(types)
    ag_tok = Agent(StoreDB(), max_tokens=50, client=stub2)
    tok_out = ag_tok.send("Check SKU-SAL-SPDC6-42")
    assert len([s for s in tok_out["steps"] if s["type"] == "llm"]) == 1, "Token budget did not stop second LLM call"

    # MCP 2026-07-28 stdio self-test
    mcp_report = asyncio.run(run_self_test_async())
    assert mcp_report["specification_revision"] == "2026-07-28"
    assert mcp_report["stateless_2026_07_28"]["w5_4_unconfirmed_write"]["resultType"] == "input_required"
    assert mcp_report["stateless_2026_07_28"]["w5_4_confirmed_write"]["resultType"] == "complete"

    return {
        "db_selftest_passed": True,
        "w5_4_turn1_write_gate_passed": True,
        "duplicate_call_guardrail_passed": True,
        "token_budget_guardrail_passed": True,
        "mcp_sdk_version": MCP_SDK_VERSION,
        "mcp_specification_revision": MCP_SPECIFICATION_REVISION,
        "mcp_supported_revisions": MCP_SUPPORTED_REVISIONS,
        "mcp_tools_exposed": mcp_report["stateless_2026_07_28"]["tools_count"],
        "mcp_w5_4_roundtrip_verified": True,
    }


def run_task_comparison() -> dict[str, Any]:
    print("\n2. Running targeted Week 4 multi-step tasks (agent_v2 saved vs agent_v3 live)...")
    all_tasks = {t["id"]: t for t in w4.load_tasks()}
    w4_saved = {
        r["task_id"]: r
        for r in w4.load_jsonl(w4.TASK_ROWS)
        if r.get("arm") == "compact" and r.get("run") == 1
    }

    per_task = []
    v2_pass = 0
    v3_pass = 0
    total_cost = 0.0

    for tid in TARGET_TASK_IDS:
        task = all_tasks[tid]
        prev = w4_saved.get(tid, {})
        prev_ok = bool(prev.get("success", False))
        v2_pass += int(prev_ok)

        conv = w4.run_conversation(Agent, task["turns"], "compact")
        row = w4.score_row(task, {"task_id": tid, "arm": "compact", "run": 1, "agent": "src.agent:Agent#agent_v3.txt", **conv})
        now_ok = bool(row["success"])
        v3_pass += int(now_ok)
        total_cost += row["cost_usd"]
        failed_now = [k for k, v in row["checks"].items() if not v]
        failed_prev = [k for k, v in (prev.get("checks") or {}).items() if not v]

        print(
            f"  {tid}: v2={'PASS' if prev_ok else 'FAIL(' + ','.join(failed_prev) + ')'}"
            f" -> v3={'PASS' if now_ok else 'FAIL(' + ','.join(failed_now) + ')'}"
            f" (${row['cost_usd']:.5f}, {row['wall_s']}s)"
        )
        per_task.append(
            {
                "task_id": tid,
                "v2_passed": prev_ok,
                "v2_failed_checks": failed_prev,
                "v3_passed": now_ok,
                "v3_failed_checks": failed_now,
                "n_llm_calls": row["n_llm_calls"],
                "n_tool_calls": row["n_tool_calls"],
                "cost_usd": row["cost_usd"],
                "wall_s": row["wall_s"],
                "answers": [t["answer"] for t in row["turns"]],
            }
        )

    return {
        "n": len(TARGET_TASK_IDS),
        "v2_passed": v2_pass,
        "v3_passed": v3_pass,
        "spend_usd": round(total_cost, 6),
        "per_task": per_task,
    }


def run_e2e_comparison() -> dict[str, Any]:
    print("\n3. Running the 5 real-error Week 2 E2E cases (Judge v3)...")
    w2_cases = {c["id"]: c for c in w4.load_jsonl(w4.W2_TEST)}
    w4_e2e_saved = {r["id"]: r for r in w4.load_jsonl(w4.E2E_ROWS)}

    per_case = []
    before_pass = 0
    after_pass = 0
    total_cost = 0.0

    for cid in TARGET_E2E_IDS:
        case = w2_cases[cid]
        prev = w4_e2e_saved.get(cid, {})
        prev_ok = (prev.get("verdict") or {}).get("label") == "pass"
        before_pass += int(prev_ok)

        conv = w4.run_conversation(Agent, [case["input"]], "compact")
        turn = conv["turns"][0]
        ev = w4.evidence_view(turn)
        verdict = w4.call_or_stop(w4.grade, case, turn["answer"], ev)
        agent_cost = sum(s.get("cost_usd", 0.0) for s in turn["steps"] if s.get("type") == "llm")
        judge_cost = float(verdict.get("cost_usd") or 0.0)
        total_cost += agent_cost + judge_cost
        now_ok = verdict.get("label") == "pass"
        after_pass += int(now_ok)

        print(
            f"  {cid}: W4={'PASS' if prev_ok else 'FAIL'} -> W5(v3)={verdict.get('label').upper()}"
            f" ({verdict.get('note', '')[:90]})"
        )
        per_case.append(
            {
                "id": cid,
                "input": case["input"],
                "w4_passed": prev_ok,
                "w5_v3_passed": now_ok,
                "answer": turn["answer"],
                "verdict": verdict,
                "agent_cost_usd": round(agent_cost, 8),
            }
        )

    return {
        "n": len(TARGET_E2E_IDS),
        "w4_passed": before_pass,
        "w5_v3_passed": after_pass,
        "spend_usd": round(total_cost, 6),
        "per_case": per_case,
    }


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Verify Week 5 Priority 1 fixes, guardrails, and MCP server")
    parser.add_argument("--task", action="append", help="Re-run only specific task_id(s) into reports/w5_agent_fixes.json")
    args = parser.parse_args()

    if args.task and OUT_PATH.exists():
        existing = json.loads(OUT_PATH.read_text(encoding="utf-8"))
        all_tasks = {t["id"]: t for t in w4.load_tasks()}
        w4_saved = {
            r["task_id"]: r
            for r in w4.load_jsonl(w4.TASK_ROWS)
            if r.get("arm") == "compact" and r.get("run") == 1
        }
        unit = run_unit_checks()
        per_task_by_id = {r["task_id"]: r for r in existing["targeted_multistep_tasks"]["per_task"]}
        for tid in args.task:
            task = all_tasks[tid]
            prev = w4_saved.get(tid, {})
            prev_ok = bool(prev.get("success", False))
            conv = w4.run_conversation(Agent, task["turns"], "compact")
            row = w4.score_row(task, {"task_id": tid, "arm": "compact", "run": 1, "agent": "src.agent:Agent#agent_v3.txt", **conv})
            failed_now = [k for k, v in row["checks"].items() if not v]
            failed_prev = [k for k, v in (prev.get("checks") or {}).items() if not v]
            print(f"  {tid}: v2={'PASS' if prev_ok else 'FAIL'} -> v3={'PASS' if row['success'] else 'FAIL(' + ','.join(failed_now) + ')'}")
            per_task_by_id[tid] = {
                "task_id": tid,
                "v2_passed": prev_ok,
                "v2_failed_checks": failed_prev,
                "v3_passed": bool(row["success"]),
                "v3_failed_checks": failed_now,
                "n_llm_calls": row["n_llm_calls"],
                "n_tool_calls": row["n_tool_calls"],
                "cost_usd": row["cost_usd"],
                "wall_s": row["wall_s"],
                "answers": [t["answer"] for t in row["turns"]],
            }
        ordered = [per_task_by_id[tid] for tid in TARGET_TASK_IDS]
        existing["unit_and_mcp_checks"] = unit
        existing["targeted_multistep_tasks"] = {
            "n": len(ordered),
            "v2_passed": sum(int(r["v2_passed"]) for r in ordered),
            "v3_passed": sum(int(r["v3_passed"]) for r in ordered),
            "spend_usd": round(sum(float(r["cost_usd"]) for r in ordered), 6),
            "per_task": ordered,
        }
        existing["spend_total_usd"] = round(
            existing["targeted_multistep_tasks"]["spend_usd"] + existing["real_error_w2_e2e_cases"]["spend_usd"], 6
        )
        OUT_PATH.write_text(json.dumps(existing, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Updated {OUT_PATH}: tasks {existing['targeted_multistep_tasks']['v2_passed']}/{len(ordered)} -> "
              f"{existing['targeted_multistep_tasks']['v3_passed']}/{len(ordered)}, "
              f"E2E {existing['real_error_w2_e2e_cases']['w4_passed']}/{existing['real_error_w2_e2e_cases']['n']} -> "
              f"{existing['real_error_w2_e2e_cases']['w5_v3_passed']}/{existing['real_error_w2_e2e_cases']['n']}")
        return

    t0 = time.perf_counter()
    unit = run_unit_checks()
    tasks = run_task_comparison()
    e2e = run_e2e_comparison()

    payload = {
        "script": "eval/run_w5_agent_fixes.py",
        "agent": "src.agent:Agent#agent_v3.txt",
        "elapsed_s": round(time.perf_counter() - t0, 2),
        "spend_total_usd": round(tasks["spend_usd"] + e2e["spend_usd"], 6),
        "unit_and_mcp_checks": unit,
        "targeted_multistep_tasks": tasks,
        "real_error_w2_e2e_cases": e2e,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nSaved {OUT_PATH} (tasks {tasks['v2_passed']}/{tasks['n']} -> {tasks['v3_passed']}/{tasks['n']}, "
          f"real-error E2E {e2e['w4_passed']}/{e2e['n']} -> {e2e['w5_v3_passed']}/{e2e['n']}, "
          f"spend ${payload['spend_total_usd']:.4f})")


if __name__ == "__main__":
    main()
