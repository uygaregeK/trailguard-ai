# Week 5 (`W5.1`, `W5.2`, `W5.4`) — TrailGuard AI MCP Server and Host Demo

**Owner:** Uygar Ege Kocakır (*Agent and tools lead*)  
**Files:** [`src/mcp_server.py`](../src/mcp_server.py), [`src/tools.py`](../src/tools.py), [`eval/run_w5_agent_fixes.py`](../eval/run_w5_agent_fixes.py)

---

## 1. SDK and Specification Revision (`W5.1`)

| Item | Value |
| :--- | :--- |
| **Python SDK package** | Official `mcp` Python SDK (`mcp==2.3.0`, Agentic AI Foundation / Linux Foundation) |
| **Primary specification revision implemented** | **`2026-07-28`** (`mcp.types.LATEST_PROTOCOL_VERSION == "2026-07-28"`, `mcp.client.session.LATEST_MODERN_VERSION == "2026-07-28"`) |
| **Backward-compatible handshake revisions** | `2025-11-25`, `2025-06-18`, `2025-03-26`, `2024-11-05` (`mcp.client.session.KNOWN_PROTOCOL_VERSIONS`) |
| **Supported transports** | `stdio` (default subprocess transport) and `streamable-http` (`--transport streamable-http --port 8770`) |

### What `2026-07-28` changes and how `src/mcp_server.py` uses it (Module 4, Part 5)
1. **Stateless requests (`_meta` + `server/discover`):** Every request carries `io.modelcontextprotocol/protocolVersion: "2026-07-28"` in `_meta`, and clients can inspect server capabilities with `server/discover` without opening a sticky session. Because desktop IDE hosts such as Claude Desktop and Cursor still negotiate `2025-11-25` via `initialize`, `MCPServer` in `mcp 2.3.0` answers both seamlessly.
2. **Cacheable tool discovery in fixed order:** `create_mcp_server()` registers the 8 tools in a fixed order with `CacheHint(ttl_ms=300_000, scope="public")` on `tools/list` and `server/discover` (`ttlMs: 300000`, `cacheScope: "public"`), preserving prompt caching across agent turns.
3. **Tool annotations & risk tiers (`W5.3` / `W5.4`):** Every tool carries `ToolAnnotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) plus `_meta.riskTier` (`LOW` for the 6 read-only public/status tools, `MEDIUM` for `lookup_order` behind `SOP-004` email verification, and `HIGH` for the single write tool `create_return_request`). Staff-only `approve_return()` in `src/db.py` is deliberately **not** registered as an MCP tool (least privilege).
4. **Multi-round-trip write confirmation (`resultType: "input_required"`, `W5.4`):** Calling `create_return_request` with `customer_confirmed=false` mutates nothing and returns `CallToolResult(result_type="input_required", is_error=False)` containing the exact `would_create` preview (`order_id`, `sku`, `product_name`, `condition`, `days_since_delivery`, `paid_refund_amount_try`, `payment_method`, `resulting_status: "PENDING_STAFF_APPROVAL"`, `shipping_code_issued_now: false`). Repeating the call with `customer_confirmed=true` after user confirmation creates the sandbox RMA and returns `resultType: "complete"`. Domain errors (`ORDER_NOT_FOUND`, `NOT_VERIFIED`, `OUTSIDE_RETURN_WINDOW`, `FINAL_SALE`, `CONDITION_NOT_ACCEPTED`) return `isError: true` so the model can see and explain them without crashing the transport.

---

## 2. Connecting Inside a Standard MCP Host (`W5.2`)

### A. Claude Desktop / Cursor / Antigravity (`mcpServers` configuration)
Add the following entry to `claude_desktop_config.json` (Claude Desktop), `.cursor/mcp.json` (Cursor), or `mcp_config.json` (Antigravity) — replacing `<REPO_ROOT>` with your local checkout path:

```json
{
  "mcpServers": {
    "trailguard-ai": {
      "command": "python3",
      "args": ["-m", "src.mcp_server"],
      "cwd": "<REPO_ROOT>"
    }
  }
}
```

### B. Official MCP Inspector
```bash
npx @modelcontextprotocol/inspector python3 -m src.mcp_server
```

### C. Reproducible Automated Verification & Live Host Demo
Two single-command checks spawn `python -m src.mcp_server` as a real `stdio` subprocess and talk to it through `mcp.client.stdio.stdio_client` + `ClientSession`:

```bash
# 1. Verify 2026-07-28 stateless discovery, SOP-004 error flag, W5.4 input_required -> complete, and 2025-11-25 handshake
python -m src.mcp_server --self-test

# 2. Run a full 2-turn Gemini host conversation discovering all 8 tools dynamically over MCP stdio
python -m src.mcp_server --host-demo
```

---

## 3. Verified Live Transcript Summary (`--self-test` & `--host-demo`)

- **Protocol & discovery:** `protocol_version = "2026-07-28"` (`discover` returns `ttlMs: 300000`, `cacheScope: "public"`, 8 tools; handshake fallback negotiates `"2025-11-25"` with all 8 tools discovered).
- **Privacy gate (`SOP-004`):** `lookup_order(order_id="ORD-2026-8842", email="wrong@example.com")` returns `isError: true`, `error: "NOT_VERIFIED"`, leaking zero order fields.
- **Lost-parcel rule (`SHP-003 §3`):** `lookup_order(order_id="ORD-2026-8902", email="melis.aksoy@example.com")` returns `business_days_since_last_scan: 8` and `policy_escalation.state: "LOST_PARCEL_THRESHOLD_MET"`, prompting a direct `SHP-003` policy lookup.
- **Two-step confirmation (`W5.4`) in `--host-demo`:**
  1. **Turn 1** (*"I'd like to return the Salomon Adv Skin 12 vest from order ORD-2026-8842... Email: selin.kaya@example.com"*): Host calls `lookup_order`, `search_policies`, and `check_return` over MCP `stdio`, displays the exact preview (`ORD-2026-8842`, `Salomon Adv Skin 12 (M)`, `SKU-SAL-ADV12-M`, `UNWORN_INDOORS`, `5,200 TRY`, `PENDING_STAFF_APPROVAL`), and asks Selin to confirm without creating any RMA on Turn 1.
  2. **Turn 2** (*"Yes, I confirm. Please create the return request."*): Host calls `create_return_request(..., customer_confirmed=true)` over MCP `stdio`, receives `resultType: "complete"` with `RMA-2026-600` (`PENDING_STAFF_APPROVAL`), and explains that staff review precedes issuing the return shipping code.
