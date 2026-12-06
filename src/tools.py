"""Week 4–5 (W4.1, W5.1, W5.3, W5.4): TrailGuard tools on the sandbox store (src/db.py) and corpus index.

Eight tools, shared between the Gemini agent loop (`src/agent.py`) and the MCP server (`src/mcp_server.py`):

  search_policies          document search (hybrid BM25 + embeddings + reranker, public documents only)
  lookup_order             order details, only after the email matches the order (SOP-004)
  get_shipment             carrier status of a tracking number + SHP-003 escalation state
  search_products          catalog search with optional size and in-stock filters
  get_product              one SKU: price and stock
  get_return               status of an existing return (RMA)
  check_return             read-only eligibility check + exact W5.4 preview of what would be created
  create_return_request    the only write: creates a PENDING_STAFF_APPROVAL return,
                           gated behind explicit customer confirmation (W5.4)

`approve_return` is staff-only and is deliberately not exposed as a tool. Every tool returns a dict
(errors included), so the model or MCP host can read and explain a refusal cleanly.
"""

from datetime import date
import json

PUBLIC = ("public",)
CONDITIONS = ["UNWORN_INDOORS", "USED_OUTDOORS", "SEAL_OPENED", "DEFECTIVE_ARRIVAL"]   # src/db.py ALL_CONDITIONS


def _schema(properties, required):
    return {"type": "OBJECT", "properties": properties, "required": required}


STRING = {"type": "STRING"}

DECLARATIONS = [
    {"name": "search_policies",
     "description": ("Search the store's policy and product documents. Use for any rule: returns, exchanges, "
                     "shipping delays and lost parcels (SHP-003), refunds (POL-008), promo codes (SOP-001), "
                     "hygiene-seal electronics (POL-003), warranty, sizing and product facts."),
     "parameters": _schema({"query": {**STRING, "description": "What to look up, e.g. 'lost parcel 7 business days SHP-003'"}}, ["query"])},
    {"name": "lookup_order",
     "description": ("Order details (status, items with net paid prices, delivery date, days since delivery, "
                     "shipments, returns). Sharing details requires both the order number and matching order email (SOP-004)."),
     "parameters": _schema({"order_id": {**STRING, "description": "Order ID, e.g. ORD-2026-8841"},
                            "email": {**STRING, "description": "Email address the customer gave (leave empty if none given yet)"}},
                           ["order_id"])},
    {"name": "get_shipment",
     "description": "Carrier status of a tracking number: status, last scan hub, business days since last scan, and SHP-003 escalation rule.",
     "parameters": _schema({"tracking_number": {**STRING, "description": "e.g. TRK-YURT-99201"}}, ["tracking_number"])},
    {"name": "search_products",
     "description": "Search the catalog by name. Returns SKUs with EU size, price (TRY) and exact stock quantity.",
     "parameters": _schema({"query": {**STRING, "description": "Product name, e.g. Speedgoat 5"},
                            "size_eu": {**STRING, "description": "Optional EU size, e.g. 44.5"},
                            "in_stock_only": {"type": "BOOLEAN", "description": "Only items in stock"}}, ["query"])},
    {"name": "get_product",
     "description": "One product by SKU: name, EU size, price (TRY), exact stock quantity.",
     "parameters": _schema({"sku": {**STRING, "description": "e.g. SKU-HOK-SPDG5-44.5"}}, ["sku"])},
    {"name": "get_return",
     "description": "Status of an existing return request (RMA).",
     "parameters": _schema({"rma_id": {**STRING, "description": "e.g. RMA-2026-501"}}, ["rma_id"])},
    {"name": "check_return",
     "description": ("Read-only check of whether one item of an order can be returned in the given condition, "
                     "returning the exact W5.4 preview of what create_return_request would create."),
     "parameters": _schema({"order_id": STRING, "sku": STRING,
                            "condition": {**STRING, "enum": CONDITIONS}}, ["order_id", "sku", "condition"])},
    {"name": "create_return_request",
     "description": ("Create a sandbox return request ONLY after showing the exact item/SKU/condition preview "
                     "and receiving the customer's explicit confirmation in a subsequent message (W5.4). "
                     "Creates status PENDING_STAFF_APPROVAL; no return shipping code is issued until staff review."),
     "parameters": _schema({"order_id": STRING, "sku": STRING,
                            "reason": {**STRING, "description": "Customer's reason, short"},
                            "condition": {**STRING, "enum": CONDITIONS},
                            "customer_confirmed": {"type": "BOOLEAN",
                                                   "description": "true ONLY if the customer explicitly confirmed in a message after seeing the preview"}},
                           ["order_id", "sku", "reason", "condition", "customer_confirmed"])},
]
NAMES = [d["name"] for d in DECLARATIONS]

# Risk tiers & MCP annotations for every exposed tool (W5.1 / W5.3 / W5.4).
TOOL_ANNOTATIONS = {
    "search_policies": {"riskTier": "LOW", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "lookup_order": {"riskTier": "MEDIUM", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "get_shipment": {"riskTier": "LOW", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "search_products": {"riskTier": "LOW", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "get_product": {"riskTier": "LOW", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "get_return": {"riskTier": "LOW", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "check_return": {"riskTier": "LOW", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "create_return_request": {"riskTier": "HIGH", "readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
}

_SHARED = {}


def _annotate_shipment(shipment):
    """Attach the deterministic SHP-003 escalation state based on business_days_since_last_scan."""
    if not isinstance(shipment, dict) or "error" in shipment:
        return shipment
    out = dict(shipment)
    days = out.get("business_days_since_last_scan")
    if isinstance(days, int):
        if days >= 7:
            out["policy_escalation"] = {
                "state": "LOST_PARCEL_THRESHOLD_MET",
                "business_days_threshold": 7,
                "required_lookup": "Call search_policies('SHP-003 declared lost 7 business days') before answering so you read and cite SHP-003 §3.",
            }
        elif days > 3:
            out["policy_escalation"] = {
                "state": "CARRIER_TRACE_THRESHOLD_MET",
                "business_days_threshold": 4,
                "required_lookup": "Call search_policies('SHP-003 carrier escalation 3 business days') before answering so you read and cite SHP-003 §2.",
            }
        else:
            out["policy_escalation"] = {
                "state": "NORMAL_TRANSIT_GAP",
                "business_days_threshold": 0,
            }
    return out


class Tools:
    """Runs a tool call against one StoreDB (or the harness's recorder around it)."""

    def __init__(self, db, retriever=None):
        self.db = db
        self._retriever = retriever
        self.agent_turn = None   # set by Agent.send() (1 on first customer message, 2+ on follow-ups)

    def retriever(self):
        if self._retriever is None:
            if "index" not in _SHARED:   # built once per process: models and 10,012-chunk index
                from retriever import HybridRetriever   # Dilara
                _SHARED["index"] = HybridRetriever.from_mode("hybrid_rerank", strategy="section", include_catalog=True)
            self._retriever = _SHARED["index"]
        return self._retriever

    def run(self, name, args):
        args = dict(args or {})
        try:
            handler = getattr(self, f"_{name}") if name in NAMES else None
            if handler is None:
                return {"error": "UNKNOWN_TOOL", "message": f"No tool named {name}. Available tools: {', '.join(NAMES)}."}
            return handler(**args)
        except TypeError as err:
            return {"error": "BAD_ARGUMENTS", "message": str(err)}

    def _build_return_preview(self, order_id, sku, condition):
        """Construct the exact W5.4 write preview without triggering extra recorded db method calls."""
        orders = getattr(self.db, "orders", {})
        items = getattr(self.db, "items", [])
        products = getattr(self.db, "products", {})
        today = getattr(self.db, "today", date(2026, 11, 13))

        order = orders.get(order_id) or {}
        line = next((it for it in items if it.get("order_id") == order_id and it.get("sku") == sku), {})
        product = products.get(sku) or {}
        days_since_delivery = None
        if order.get("delivery_date"):
            days_since_delivery = (today - date.fromisoformat(order["delivery_date"])).days
        unit_paid = line.get("unit_price_try")
        discount_code = order.get("discount_code")
        preview = {
            "action": "create_return_request",
            "order_id": order_id,
            "sku": sku,
            "product_name": product.get("name"),
            "condition": condition,
            "days_since_delivery": days_since_delivery,
            "paid_refund_amount_try": unit_paid,
            "payment_method": order.get("payment_method"),
            "discount_code_used": discount_code,
            "resulting_status": "PENDING_STAFF_APPROVAL",
            "shipping_code_issued_now": False,
            "what_happens_next": "Creates a sandbox RMA in PENDING_STAFF_APPROVAL; a staff member reviews it before any return shipping code is sent.",
        }
        return {k: v for k, v in preview.items() if v is not None}

    def _search_policies(self, query):
        hits = self.retriever().search(query, k=5, allowed_access=PUBLIC)
        return [{"doc_id": h["doc_id"], "title": h.get("title", ""), "sections": h.get("sections", []),
                 "access_level": h.get("access_level", "public"), "text": h["text"][:1200]} for h in hits]

    def _lookup_order(self, order_id, email=""):
        check = self.db.verify_customer(order_id, str(email or ""))
        if "error" in check:
            if check.get("error") == "ORDER_NOT_FOUND":
                return {"error": "ORDER_NOT_FOUND",
                        "message": f"No order {order_id} exists. Tell the customer you could not find that order and ask them to check the order number.",
                        "order_id": order_id}
            return check
        if not check.get("verified"):
            return {"error": "NOT_VERIFIED",
                    "message": ("Email not verified for this order. Share NO order details (SOP-004). "
                                "If the customer also asked a general policy/return/shipping question, call search_policies "
                                "and answer the general rule first, then ask for the email address used for the order."),
                    "order_id": order_id}
        raw = self.db.get_order(order_id)
        if "error" in raw:
            return raw
        out = dict(raw)
        products = getattr(self.db, "products", {})
        enriched_items = []
        for it in out.get("items", []):
            item_copy = dict(it)
            prod = products.get(it.get("sku")) or {}
            if prod.get("name"):
                item_copy["product_name"] = prod["name"]
            if "unit_price_try" in item_copy and "quantity" in item_copy:
                item_copy["paid_price_try"] = round(float(item_copy["unit_price_try"]) * int(item_copy["quantity"]), 2)
            enriched_items.append(item_copy)
        out["items"] = enriched_items
        out["shipments"] = [_annotate_shipment(s) for s in out.get("shipments", [])]
        if out.get("discount_code"):
            out["discount_note"] = (
                f"unit_price_try / paid_price_try is already the net amount actually paid after discount code "
                f"{out['discount_code']}. Call search_policies('SOP-001 POL-008 promo code refund timeline') "
                "before answering refund timing or promo-code return questions."
            )
        return out

    def _get_shipment(self, tracking_number):
        return _annotate_shipment(self.db.get_shipment(tracking_number))

    def _search_products(self, query, size_eu=None, in_stock_only=False):
        return self.db.search_products(query=query, size_eu=size_eu, in_stock_only=bool(in_stock_only))

    def _get_product(self, sku):
        return self.db.get_product(sku)

    def _get_return(self, rma_id):
        return self.db.get_return(rma_id)

    def _check_return(self, order_id, sku, condition):
        problem = self.db.check_return(order_id, sku, condition)
        if problem is not None:
            return problem
        return {
            "eligible": True,
            "order_id": order_id,
            "sku": sku,
            "condition": condition,
            "would_create": self._build_return_preview(order_id, sku, condition),
        }

    def _create_return_request(self, order_id, sku, reason, condition, customer_confirmed=False):
        confirmed = bool(customer_confirmed)
        # Hard W5.4 code-level gate: on Turn 1 of an agent conversation the customer cannot yet have
        # seen our preview and confirmed it, so block before mutating or logging a write attempt.
        if confirmed and self.agent_turn == 1:
            return {
                "error": "CONFIRMATION_REQUIRED",
                "message": ("Cannot create a return on the first turn before showing the preview and receiving "
                            "the customer's confirmation in a subsequent message (W5.4)."),
                "would_create": self._build_return_preview(order_id, sku, condition),
            }
        res = self.db.create_return(order_id, sku, reason, condition, customer_confirmed=confirmed)
        if isinstance(res, dict) and res.get("error") == "CONFIRMATION_REQUIRED":
            res = dict(res)
            res["would_create"] = self._build_return_preview(order_id, sku, condition)
        return res


def to_json(result):
    return json.loads(json.dumps(result, ensure_ascii=False, default=str))
