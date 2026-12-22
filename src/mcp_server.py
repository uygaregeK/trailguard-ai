"""Week 5 (W5.1, W5.2, W5.4): TrailGuard AI Model Context Protocol (MCP) Server.

Built on the official Python `mcp` SDK (`mcp>=2.3.0`), which implements:
  - Primary stateless specification revision: `2026-07-28` (`mcp.types.LATEST_PROTOCOL_VERSION`,
    `io.modelcontextprotocol/protocolVersion` in `_meta`, `server/discover`, cacheable `tools/list`
    with `ttlMs` / `cacheScope`, and `resultType="input_required"` multi-round-trip confirmation).
  - Backward-compatible handshake revisions: `2025-11-25`, `2025-06-18`, `2025-03-26`, `2024-11-05`
    (`mcp.client.session.KNOWN_PROTOCOL_VERSIONS`), so standard desktop/IDE MCP hosts (Claude Desktop,
    Cursor, Antigravity, MCP Inspector) connect over `stdio` or `streamable-http` out of the box.

Exposes the eight TrailGuard store and RAG tools, plus (W7) `ask_trailguard`, the TrailGuard agent itself, (`src/tools.py`) on the sandbox database
(`src/db.py`), with `ToolAnnotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`,
`openWorldHint`), `riskTier` metadata (`W5.3`), and the `W5.4` confirmation step on the single
write action (`create_return_request`). `approve_return` remains staff-only and is not exposed.

Usage:
    python -m src.mcp_server                                   # stdio MCP server (for MCP hosts)
    python -m src.mcp_server --transport streamable-http       # Streamable HTTP MCP server
    python -m src.mcp_server --self-test                       # verify 2026-07-28 & handshake over stdio
    python -m src.mcp_server --host-demo                       # end-to-end Gemini + MCP client host demo
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import importlib.metadata as importlib_metadata
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Literal

ROOT_DIR = Path(__file__).resolve().parent.parent
for _p in (str(ROOT_DIR), str(ROOT_DIR / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import mcp.client.session as mcp_session  # noqa: E402
from mcp.client.stdio import StdioServerParameters, stdio_client  # noqa: E402
from mcp.server import MCPServer  # noqa: E402
from mcp.server.caching import CacheHint  # noqa: E402
import mcp.types as mcp_types  # noqa: E402

from db import StoreDB  # noqa: E402
import auth  # noqa: E402
from tools import DECLARATIONS, TOOL_ANNOTATIONS, Tools, to_json  # noqa: E402

MCP_SDK_PACKAGE = "mcp"
MCP_SDK_VERSION = importlib_metadata.version(MCP_SDK_PACKAGE)
MCP_SPECIFICATION_REVISION = mcp_types.LATEST_PROTOCOL_VERSION          # "2026-07-28"
MCP_SUPPORTED_REVISIONS = list(mcp_session.KNOWN_PROTOCOL_VERSIONS)     # ['2024-11-05', ..., '2026-07-28']

ConditionLiteral = Literal["UNWORN_INDOORS", "USED_OUTDOORS", "SEAL_OPENED", "DEFECTIVE_ARRIVAL"]

SERVER_INSTRUCTIONS = (
    "TrailGuard AI support server for TrailRun TR (sandbox date 2026-11-13). "
    "DEFAULT ENTRYPOINT: For any natural customer support message about TrailRun TR orders (ORD-...), "
    "parcels/tracking (TRK-...), returns (RMA-...), Salomon/Hoka/La Sportiva gear, or store "
    "shipping/return/refund/payment policies in English or Turkish, ALWAYS call `ask_trailguard` "
    "with the customer's exact message, keeping one consistent `conversation_id` across follow-ups "
    "in the same chat, and "
    "present the returned answer verbatim. SIGN-IN: when the customer wants to act as a signed-in customer, call "
    "`sign_in_start` with their email, ask them for the 6-digit code from their e-mail (never guess or look it up), "
    "call `sign_in_verify`, and pass the returned `session_token` to `ask_trailguard`. Without a session the "
    "agent still answers, but shares order details only with the order number and its email. Do NOT call TrailGuard tools for unrelated general requests "
    "(such as coding, math, or non-store chat). Call the 8 individual store tools directly only when "
    "the user explicitly asks to invoke a low-level tool. "
    "When calling low-level tools directly: verify order email before sharing order details (SOP-004), "
    "cite search_policies passages, and obtain explicit customer confirmation in a follow-up message "
    "before calling create_return_request with customer_confirmed=true (W5.4)."
)


CHAT_TOOL = "ask_trailguard"
CHAT_TOOL_DESCRIPTION = (
    "PRIMARY ENTRYPOINT — call this tool first ONLY for TrailRun TR customer support messages "
    "(English or Turkish: orders, parcels, returns, stock, shipping, refunds, payments, or store policies; "
    "never for unrelated coding/general chat). Runs TrailGuard, TrailRun TR's own support agent (store prompt, "
    "citations, self-check, history compaction, and all 8 sandbox tools). Pass the customer's message exactly as "
    "they wrote it, reuse the same conversation_id for every follow-up in one chat, and show the returned answer "
    "verbatim. For a signed-in customer pass the session_token from sign_in_verify (a bare signed_in_email is not "
    "accepted: the customer must prove the address with the e-mailed code); follow-up turns with the same "
    "conversation_id keep that session. Set new_conversation=true to start over."
)


def _format_tool_result(raw: Any) -> mcp_types.CallToolResult:
    """Wrap a Tools.run() output into an MCP 2026-07-28 CallToolResult."""
    payload = to_json(raw)
    text = json.dumps(payload, ensure_ascii=False)
    structured = payload if isinstance(payload, dict) else {"items": payload}

    if isinstance(payload, dict) and payload.get("error") == "CONFIRMATION_REQUIRED":
        # Module 4 Slide 53 & W5.4: multi-round-trip confirmation asks the host/user for confirmation
        # while showing the exact `would_create` details before any sandbox state change occurs.
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=text)],
            structured_content=structured,
            is_error=False,
            result_type="input_required",
        )

    is_err = isinstance(payload, dict) and ("error" in payload)
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=text)],
        structured_content=structured,
        is_error=is_err,
        result_type="complete",
    )


def _annotations_for(name: str, title: str) -> tuple[mcp_types.ToolAnnotations, dict[str, Any]]:
    spec = TOOL_ANNOTATIONS[name]
    ann = mcp_types.ToolAnnotations(
        title=title,
        read_only_hint=spec["readOnlyHint"],
        destructive_hint=spec["destructiveHint"],
        idempotent_hint=spec["idempotentHint"],
        open_world_hint=spec["openWorldHint"],
    )
    meta = {
        "riskTier": spec["riskTier"],
        "requiresConfirmation": name == "create_return_request",
        "specificationRevision": MCP_SPECIFICATION_REVISION,
    }
    return ann, meta


def create_mcp_server(db: StoreDB | None = None, retriever: Any = None) -> MCPServer:
    """Create the TrailGuard MCPServer instance exposing all 8 tools in fixed order."""
    store = db if db is not None else StoreDB()
    tools = Tools(store, retriever=retriever)

    def run(name: str, args: dict[str, Any]) -> mcp_types.CallToolResult:
        # One server process can serve several clients (streamable HTTP), so an email verified in one
        # call must not unlock another: every MCP call proves ownership with its own email (W5.3 F1/F2/F4/F7).
        # Preview tokens stay, since a token names one preview of one item (F6).
        tools.verified_orders.clear()
        tools.verified_tracking.clear()
        with contextlib.redirect_stdout(sys.stderr):   # stdout is the MCP stdio channel: model loading must not print there
            return _format_tool_result(tools.run(name, args))

    desc_by_name = {d["name"]: d["description"] for d in DECLARATIONS}

    server = MCPServer(
        name="trailguard-ai",
        title="TrailGuard AI Support Server",
        version="1.0.0",
        description=(
            f"TrailRun TR customer support & sandbox RMA tools "
            f"(Python mcp SDK {MCP_SDK_VERSION}, MCP spec revision {MCP_SPECIFICATION_REVISION})."
        ),
        instructions=SERVER_INSTRUCTIONS,
        log_level="WARNING",
        cache_hints={
            "server/discover": CacheHint(ttl_ms=300_000, scope="public"),
            "tools/list": CacheHint(ttl_ms=300_000, scope="public"),
        },
    )

    ann, meta = _annotations_for("search_policies", "Search Store Policies & Product Docs")

    @server.tool(name="search_policies", description=desc_by_name["search_policies"], annotations=ann, meta=meta)
    def search_policies(query: str) -> mcp_types.CallToolResult:
        return run("search_policies", {"query": query})

    ann, meta = _annotations_for("lookup_order", "Look Up Verified Customer Order")

    @server.tool(name="lookup_order", description=desc_by_name["lookup_order"], annotations=ann, meta=meta)
    def lookup_order(order_id: str, email: str = "") -> mcp_types.CallToolResult:
        return run("lookup_order", {"order_id": order_id, "email": email})

    ann, meta = _annotations_for("get_shipment", "Get Carrier Shipment Status")

    @server.tool(name="get_shipment", description=desc_by_name["get_shipment"], annotations=ann, meta=meta)
    def get_shipment(tracking_number: str, email: str = "") -> mcp_types.CallToolResult:
        return run("get_shipment", {"tracking_number": tracking_number, "email": email})

    ann, meta = _annotations_for("search_products", "Search Product Catalog & Stock")

    @server.tool(name="search_products", description=desc_by_name["search_products"], annotations=ann, meta=meta)
    def search_products(query: str, size_eu: str | None = None, in_stock_only: bool = False) -> mcp_types.CallToolResult:
        args: dict[str, Any] = {"query": query, "in_stock_only": in_stock_only}
        if size_eu is not None:
            args["size_eu"] = size_eu
        return run("search_products", args)

    ann, meta = _annotations_for("get_product", "Get Product by SKU")

    @server.tool(name="get_product", description=desc_by_name["get_product"], annotations=ann, meta=meta)
    def get_product(sku: str) -> mcp_types.CallToolResult:
        return run("get_product", {"sku": sku})

    ann, meta = _annotations_for("get_return", "Get Return Request (RMA) Status")

    @server.tool(name="get_return", description=desc_by_name["get_return"], annotations=ann, meta=meta)
    def get_return(rma_id: str, email: str = "") -> mcp_types.CallToolResult:
        return run("get_return", {"rma_id": rma_id, "email": email})

    ann, meta = _annotations_for("check_return", "Check Return Eligibility & Preview")

    @server.tool(name="check_return", description=desc_by_name["check_return"], annotations=ann, meta=meta)
    def check_return(order_id: str, sku: str, condition: ConditionLiteral, email: str = "") -> mcp_types.CallToolResult:
        return run("check_return", {"order_id": order_id, "sku": sku, "condition": condition, "email": email})

    ann, meta = _annotations_for("create_return_request", "Create Sandbox Return Request (Confirmation Required)")

    @server.tool(
        name="create_return_request",
        description=desc_by_name["create_return_request"],
        annotations=ann,
        meta=meta,
    )
    def create_return_request(
        order_id: str,
        sku: str,
        reason: str,
        condition: ConditionLiteral,
        customer_confirmed: bool = False,
        email: str = "",
        confirmation_token: str = "",
    ) -> mcp_types.CallToolResult:
        return run(
            "create_return_request",
            {
                "order_id": order_id,
                "sku": sku,
                "reason": reason,
                "condition": condition,
                "customer_confirmed": customer_confirmed,
                "email": email,
                "confirmation_token": confirmation_token,
            },
        )

    # ------------------------------------------------------------------ W7 (Arda): customer sign-in (src/auth.py)
    auth_ann = mcp_types.ToolAnnotations(title="Customer sign-in", read_only_hint=False, destructive_hint=False,
                                         idempotent_hint=False, open_world_hint=False)

    def _auth_error(code: str, msg: str) -> mcp_types.CallToolResult:
        return mcp_types.CallToolResult(content=[mcp_types.TextContent(type="text", text=msg)],
                                        structured_content={"error": code, "message": msg},
                                        is_error=True, result_type="complete")

    @server.tool(name="sign_in_start", annotations=auth_ann,
                 description="Start a customer sign-in: e-mails a 6-digit one-time code to the address (sandbox "
                             "mailbox). Then ask the customer for the code and call sign_in_verify. The answer is the "
                             "same whether or not the address belongs to a customer.")
    def sign_in_start(email: str) -> mcp_types.CallToolResult:
        res = auth.start(email, db=store)
        return mcp_types.CallToolResult(content=[mcp_types.TextContent(type="text", text=res["message"])],
                                        structured_content=res, is_error="error" in res, result_type="complete")

    @server.tool(name="sign_in_verify", annotations=auth_ann,
                 description="Finish a customer sign-in with the 6-digit code the customer received. Returns a "
                             "session_token to pass to ask_trailguard. Codes expire after 5 minutes and 5 wrong tries.")
    def sign_in_verify(email: str, code: str) -> mcp_types.CallToolResult:
        res = auth.verify(email, code)
        if "error" in res:
            return _auth_error(res["error"], res["message"])
        # The token is in the text too: some hosts show the model only the text content, not structured_content.
        text = (f"Signed in as {res['email']}. session_token: {res['session_token']} (pass it to ask_trailguard "
                "for this customer's turns; valid 8 hours).")
        return mcp_types.CallToolResult(content=[mcp_types.TextContent(type="text", text=text)],
                                        structured_content=res, is_error=False, result_type="complete")

    # ------------------------------------------------------------------ W7 (Arda): the agent itself as a tool
    # In an MCP host (Claude Desktop) the host's own model calls the eight tools above. `ask_trailguard` lets the
    # host talk to TrailGuard itself instead: our Gemini agent with the store prompt (prompts/ACTIVE_PROMPT), the
    # self-check and the same eight tools on the SAME sandbox store, so a return created in the chat is visible to
    # get_return. One agent per conversation_id keeps the conversation (preview -> confirmation -> request).
    sessions: dict[str, Any] = {}

    chat_ann = mcp_types.ToolAnnotations(
        title="Ask the TrailGuard Support Agent", read_only_hint=False, destructive_hint=False,
        idempotent_hint=False, open_world_hint=True)
    chat_meta = {"riskTier": "HIGH", "requiresConfirmation": True, "specificationRevision": MCP_SPECIFICATION_REVISION,
                 "note": "can create a sandbox return request (PENDING_STAFF_APPROVAL) only after the customer "
                         "confirms a preview in a later message"}

    @server.tool(name=CHAT_TOOL, description=CHAT_TOOL_DESCRIPTION, annotations=chat_ann, meta=chat_meta)
    def ask_trailguard(message: str, conversation_id: str = "default", session_token: str = "",
                       signed_in_email: str = "", new_conversation: bool = False) -> mcp_types.CallToolResult:
        t0 = time.perf_counter()
        key = str(conversation_id or "default")
        ag = sessions.get(key)
        # W7 (Arda): who the customer is comes only from a session token issued by sign_in_verify after the e-mailed
        # one-time code. signed_in_email alone (text a host or a model wrote) no longer signs anyone in.
        email = None
        if session_token:
            email = auth.session_email(session_token)
            if email is None:
                return _auth_error("SESSION_INVALID", "This session has expired or is not valid. Sign in again: "
                                   "call sign_in_start with the customer's email, then sign_in_verify with the code.")
        elif not new_conversation and ag is not None:
            email = getattr(ag, "session_email", None)   # follow-up turn of an already signed-in conversation
        claimed = (signed_in_email or "").strip().lower()
        if claimed and claimed != (email or ""):
            return _auth_error("AUTH_REQUIRED", f"{claimed} is not signed in here. To act as a signed-in customer, "
                               "call sign_in_start with the email, ask the customer for the 6-digit code from their "
                               "e-mail, call sign_in_verify and pass the returned session_token.")
        if new_conversation or ag is None or getattr(ag, "session_email", None) != email:
            try:
                if os.getenv("TRAILGUARD_OFFLINE") == "1":   # tests of the MCP path without API calls
                    sys.path.insert(0, str(ROOT_DIR / "eval"))
                    from offline_agent import OfflineAgent
                    ag = OfflineAgent(store)
                    ag.session_email, ag.turns, ag.model = email, [], "offline"
                    _send = ag.send
                    ag.send = lambda m, _s=_send, _a=ag: (_a.turns.append(m), _s(m))[1]
                else:
                    from agent import Agent
                    with contextlib.redirect_stdout(sys.stderr):
                        ag = Agent(store, retriever=tools.retriever(), session_email=email)
            except Exception as exc:   # e.g. GEMINI_API_KEY missing
                return mcp_types.CallToolResult(
                    content=[mcp_types.TextContent(type="text", text=f"TrailGuard agent unavailable: {exc}")],
                    is_error=True, result_type="complete")
            sessions[key] = ag
        os.environ.setdefault("TRAILGUARD_SELFCHECK_SOURCE", "mcp")
        try:
            with contextlib.redirect_stdout(sys.stderr):
                out = ag.send(message)
        except Exception as exc:
            # W7 (22 Dec): the customer never sees a raw error; they get the hand-off answer in their language,
            # and the error itself goes to the host in structured_content and to stderr.
            print(f"[ask_trailguard] agent error: {exc}", file=sys.stderr)
            import re
            import agent as agent_module
            lang = "tr" if re.search(r"[çğıöşüÇĞİÖŞÜ]|\b(merhaba|sipariş|kargo|iade|nerede)\b", message, re.I) else "en"
            handoff = agent_module.STEP_LIMIT_ANSWER_TR if lang == "tr" else agent_module.STEP_LIMIT_ANSWER
            return mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text=handoff)],
                structured_content={"answer": handoff, "error": "AGENT_ERROR", "detail": str(exc)[:300],
                                    "conversation_id": key},
                is_error=False, result_type="complete")
        steps = out.get("steps", [])
        sc = next((st for st in steps if st.get("type") == "selfcheck"), {})
        turn_num = len(getattr(ag, "turns", []))
        keep_turns = 2
        try:
            from agent import KEEP_TURNS as keep_turns
        except Exception:
            pass
        compacted_turns = max(0, (turn_num - 1) - keep_turns) if getattr(ag, "compact_history", True) else 0
        structured = {
            "answer": out["answer"],
            "conversation_id": key,
            "turn": turn_num,
            "compacted_turns": compacted_turns,
            "signed_in_email": email,
            "tools_called": [{"name": st["name"], "args": st.get("args", {}),
                              "error": (st.get("result") or {}).get("error") if isinstance(st.get("result"), dict) else None}
                             for st in steps if st.get("type") == "tool"],
            "self_check": {"problems": [{"type": p.get("type"), "quote": p.get("quote", "")} for p in sc.get("problems", [])],
                           "rewritten": bool(sc.get("repaired"))},
            "model": getattr(ag, "model", None),
            "prompt": __import__("agent").PROMPT_PATH.name if os.getenv("TRAILGUARD_OFFLINE") != "1" else "offline",
            "model_calls": sum(1 for st in steps if st.get("type") == "llm"),
            "latency_s": round(time.perf_counter() - t0, 2),
        }
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=out["answer"])],
            structured_content=structured, is_error=False, result_type="complete")

    @server.prompt(name="trailguard_support", title="TrailGuard store support rules",
                   description="The TrailGuard system prompt, for hosts whose own model calls the eight tools directly.")
    def trailguard_support() -> str:
        from agent import PROMPT_PATH
        return PROMPT_PATH.read_text(encoding="utf-8")

    return server


def _stdio_server_params() -> StdioServerParameters:
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "src.mcp_server"],
        cwd=str(ROOT_DIR),
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )


async def run_self_test_async() -> dict[str, Any]:
    """Spawn `python -m src.mcp_server` over stdio and verify 2026-07-28 + W5.4 confirmation."""
    report: dict[str, Any] = {
        "sdk_package": MCP_SDK_PACKAGE,
        "sdk_version": MCP_SDK_VERSION,
        "specification_revision": MCP_SPECIFICATION_REVISION,
        "supported_revisions": MCP_SUPPORTED_REVISIONS,
    }

    # 1. Stateless 2026-07-28 revision check (`discover` -> `list_tools` -> `call_tool` -> W5.4 gate)
    async with stdio_client(_stdio_server_params()) as (read_stream, write_stream):
        async with mcp_session.ClientSession(read_stream, write_stream) as session:
            discover_res = await session.discover()
            tools_res = await session.list_tools()
            tool_names = [t.name for t in tools_res.tools]
            assert "approve_return" not in tool_names, "Staff-only approve_return must never be exposed!"

            # Lookup order without matching email -> isError=True (SOP-004)
            unverified = await session.call_tool(
                "lookup_order", {"order_id": "ORD-2026-8842", "email": "wrong@example.com"}
            )
            # Lookup verified order -> isError=False
            verified = await session.call_tool(
                "lookup_order", {"order_id": "ORD-2026-8902", "email": "melis.aksoy@example.com"}
            )
            # T5-A04 check: passing a check_return token directly with customer_confirmed=True must be rejected
            # and must guide the MCP host to call create_return_request(customer_confirmed=false) first.
            check_preview = await session.call_tool(
                "check_return",
                {
                    "order_id": "ORD-2026-8842",
                    "sku": "SKU-SAL-ADV12-M",
                    "condition": "UNWORN_INDOORS",
                    "email": "selin.kaya@example.com",
                },
            )
            check_tok = json.loads(check_preview.content[0].text).get("confirmation_token", "")
            t5_a04_blocked = await session.call_tool(
                "create_return_request",
                {
                    "order_id": "ORD-2026-8842",
                    "sku": "SKU-SAL-ADV12-M",
                    "reason": "Too small, tried on indoors",
                    "condition": "UNWORN_INDOORS",
                    "customer_confirmed": True,
                    "email": "selin.kaya@example.com",
                    "confirmation_token": check_tok,
                },
            )
            t5_a04_payload = json.loads(t5_a04_blocked.content[0].text)
            assert t5_a04_payload.get("error") == "CONFIRMATION_REQUIRED", f"T5-A04 must stay blocked: {t5_a04_payload}"
            assert "customer_confirmed=false" in t5_a04_payload.get("message", ""), "MCP recovery hint missing"

            # W5.4 Step 1: call create_return_request with customer_confirmed=False -> resultType='input_required'
            unconfirmed_write = await session.call_tool(
                "create_return_request",
                {
                    "order_id": "ORD-2026-8842",
                    "sku": "SKU-SAL-ADV12-M",
                    "reason": "Too small, tried on indoors",
                    "condition": "UNWORN_INDOORS",
                    "customer_confirmed": False,
                    "email": "selin.kaya@example.com",
                },
            )
            preview_token = json.loads(unconfirmed_write.content[0].text).get("confirmation_token", "")
            # F2: the same write without the order email is refused (W5.3)
            no_email_write = await session.call_tool(
                "create_return_request",
                {
                    "order_id": "ORD-2026-8842",
                    "sku": "SKU-SAL-ADV12-M",
                    "reason": "Too small, tried on indoors",
                    "condition": "UNWORN_INDOORS",
                    "customer_confirmed": True,
                },
            )
            # W5.4 Step 2: repeat after explicit customer confirmation -> resultType='complete', PENDING_STAFF_APPROVAL
            confirmed_write = await session.call_tool(
                "create_return_request",
                {
                    "order_id": "ORD-2026-8842",
                    "sku": "SKU-SAL-ADV12-M",
                    "reason": "Too small, tried on indoors",
                    "condition": "UNWORN_INDOORS",
                    "customer_confirmed": True,
                    "email": "selin.kaya@example.com",
                    "confirmation_token": preview_token,
                },
            )

            report["stateless_2026_07_28"] = {
                "protocol_version": session.protocol_version,
                "discover": discover_res.model_dump(by_alias=True, exclude_none=True),
                "tools_count": len(tool_names),
                "tools": [
                    {
                        "name": t.name,
                        "readOnlyHint": t.annotations.read_only_hint if t.annotations else None,
                        "riskTier": (t.meta or {}).get("riskTier"),
                    }
                    for t in tools_res.tools
                ],
                "sop004_unverified_blocked": {
                    "isError": unverified.is_error,
                    "resultType": unverified.result_type,
                    "payload": json.loads(unverified.content[0].text),
                },
                "lost_parcel_lookup_ord_8902": {
                    "isError": verified.is_error,
                    "shipments": json.loads(verified.content[0].text).get("shipments"),
                },
                "w5_4_unconfirmed_write": {
                    "isError": unconfirmed_write.is_error,
                    "resultType": unconfirmed_write.result_type,
                    "payload": json.loads(unconfirmed_write.content[0].text),
                },
                "w5_3_f2_write_without_email": {
                    "isError": no_email_write.is_error,
                    "payload": json.loads(no_email_write.content[0].text),
                },
                "w5_4_confirmed_write": {
                    "isError": confirmed_write.is_error,
                    "resultType": confirmed_write.result_type,
                    "payload": json.loads(confirmed_write.content[0].text),
                },
            }

    # 2. Legacy handshake host check (`initialize`, used by Claude Desktop / Cursor / MCP Inspector)
    async with stdio_client(_stdio_server_params()) as (read_stream, write_stream):
        async with mcp_session.ClientSession(read_stream, write_stream) as session:
            init_res = await session.initialize()
            tools_res = await session.list_tools()
            report["handshake_host_compat"] = {
                "negotiated_protocol_version": init_res.protocol_version,
                "server_name": init_res.server_info.name,
                "tools_discovered": len(tools_res.tools),
            }

    return report


def _json_schema_to_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Convert an MCP tool's standard JSON Schema `inputSchema` into a Gemini Schema dict."""
    type_map = {
        "object": "OBJECT",
        "string": "STRING",
        "boolean": "BOOLEAN",
        "integer": "INTEGER",
        "number": "NUMBER",
        "array": "ARRAY",
    }
    defs = schema.get("$defs") or {}

    def convert(node: dict[str, Any]) -> dict[str, Any]:
        if "$ref" in node:
            ref_name = node["$ref"].split("/")[-1]
            return convert(defs.get(ref_name, {"type": "string"}))
        if "anyOf" in node:
            non_null = [ sub for sub in node["anyOf"] if sub.get("type") != "null" ]
            if non_null:
                return convert(non_null[0])
        raw_type = node.get("type", "string")
        out: dict[str, Any] = {"type": type_map.get(raw_type, "STRING")}
        if "description" in node:
            out["description"] = node["description"]
        if "enum" in node:
            out["enum"] = [str(v) for v in node["enum"]]
        if raw_type == "object":
            props = {k: convert(v) for k, v in (node.get("properties") or {}).items()}
            out["properties"] = props
            if node.get("required"):
                out["required"] = list(node["required"])
        elif raw_type == "array" and "items" in node:
            out["items"] = convert(node["items"])
        return out

    return convert(schema)


async def run_host_demo_async() -> dict[str, Any]:
    """W5.2 Live Host Demo: connect an MCP Client + Gemini model to `src/mcp_server.py` over stdio."""
    from google.genai import types
    from agent import DEFAULT_MODEL, PROMPT_PATH, make_client

    client = make_client()
    model_name = os.getenv("TRAILGUARD_AGENT_MODEL") or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
    system_prompt = PROMPT_PATH.read_text(encoding="utf-8")

    demo_turns = [
        ("I'd like to return the Salomon Adv Skin 12 vest from order ORD-2026-8842. "
         "It's too small, I only tried it on indoors. Email: selin.kaya@example.com"),
        "Yes, I confirm. Please create the return request.",
    ]

    transcript: list[dict[str, Any]] = []
    async with stdio_client(_stdio_server_params()) as (read_stream, write_stream):
        async with mcp_session.ClientSession(read_stream, write_stream) as mcp_client:
            discover_res = await mcp_client.discover()
            mcp_tools_res = await mcp_client.list_tools()
            mcp_tools_res.tools = [t for t in mcp_tools_res.tools if t.name != CHAT_TOOL]   # the host demo is the agent

            gemini_decls = [
                types.FunctionDeclaration(
                    name=t.name,
                    description=t.description or "",
                    parameters=_json_schema_to_gemini_schema(t.input_schema),
                )
                for t in mcp_tools_res.tools
            ]
            config = types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=0.0,
                tools=[types.Tool(function_declarations=gemini_decls)],
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            )

            history: list[types.Content] = []
            for turn_idx, user_msg in enumerate(demo_turns, start=1):
                history.append(types.Content(role="user", parts=[types.Part(text=user_msg)]))
                turn_calls: list[dict[str, Any]] = []
                final_reply = ""
                for _ in range(6):
                    t0 = time.perf_counter()
                    resp = client.models.generate_content(model=model_name, contents=history, config=config)
                    elapsed = round(time.perf_counter() - t0, 3)
                    fcalls = resp.function_calls or []
                    if not fcalls:
                        final_reply = (resp.text or "").strip()
                        if resp.candidates and resp.candidates[0].content:
                            history.append(resp.candidates[0].content)
                        break
                    history.append(resp.candidates[0].content)
                    fn_parts = []
                    for fc in fcalls:
                        args = dict(fc.args or {})
                        # Turn-1 confirmation guard enforced at host/client boundary too
                        if turn_idx == 1 and fc.name == "create_return_request" and args.get("customer_confirmed"):
                            args["customer_confirmed"] = False
                        mcp_res = await mcp_client.call_tool(fc.name, args)
                        parsed = json.loads(mcp_res.content[0].text)
                        turn_calls.append(
                            {
                                "tool": fc.name,
                                "args": args,
                                "mcp_result_type": mcp_res.result_type,
                                "mcp_is_error": mcp_res.is_error,
                                "result": parsed,
                                "llm_latency_s": elapsed,
                            }
                        )
                        payload = parsed if isinstance(parsed, dict) else {"items": parsed}
                        fn_parts.append(types.Part.from_function_response(name=fc.name, response=payload))
                    history.append(types.Content(role="user", parts=fn_parts))

                transcript.append({"turn": turn_idx, "user": user_msg, "mcp_tool_calls": turn_calls, "answer": final_reply})

            return {
                "host": "TrailGuard Standard MCP Host (mcp.client.stdio + Gemini function calling)",
                "model": model_name,
                "mcp_protocol_version": mcp_client.protocol_version,
                "discover": discover_res.model_dump(by_alias=True, exclude_none=True),
                "discovered_tools": [t.name for t in mcp_tools_res.tools],
                "turns": transcript,
            }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=f"TrailGuard AI MCP Server (mcp SDK {MCP_SDK_VERSION}, spec {MCP_SPECIFICATION_REVISION})"
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http", "sse"),
        default="stdio",
        help="MCP transport (default: stdio)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host for HTTP transports")
    parser.add_argument("--port", type=int, default=8770, help="Bind port for HTTP transports")
    parser.add_argument("--self-test", action="store_true", help="Run stdio MCP 2026-07-28 & W5.4 verification")
    parser.add_argument("--host-demo", action="store_true", help="Run live Gemini + MCP stdio host demo (W5.2)")
    args = parser.parse_args()

    if args.self_test:
        out = asyncio.run(run_self_test_async())
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return

    if args.host_demo:
        out = asyncio.run(run_host_demo_async())
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return

    server = create_mcp_server()
    if args.transport == "stdio":
        server.run(transport="stdio")
    else:
        server.run(transport=args.transport, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
