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

import hashlib
import json
from datetime import date

from guardrails import sanitize_tool_result   # W5.4 (Dilara): customer-written fields reach the model as data

PUBLIC = ("public",)
CONDITIONS = ["UNWORN_INDOORS", "USED_OUTDOORS", "SEAL_OPENED", "DEFECTIVE_ARRIVAL"]   # src/db.py ALL_CONDITIONS


def _schema(properties, required):
    return {"type": "OBJECT", "properties": properties, "required": required}


STRING = {"type": "STRING"}

DECLARATIONS = [
    {"name": "search_policies",
     "description": ("Search the store's policy and product documents. Write the query in English, even if the "
                     "customer writes in Turkish. Use for any rule: returns, exchanges, shipping delays and lost "
                     "parcels (SHP-003), refunds (POL-008), promo codes (SOP-001), hygiene-seal electronics "
                     "(POL-003), warranty, sizing and product facts."),
     "parameters": _schema({"query": {**STRING, "description": "English search query, even if the customer wrote in Turkish, e.g. 'lost parcel 7 business days SHP-003'"}}, ["query"])},
    {"name": "lookup_order",
     "description": ("Order details (status, items with net paid prices, delivery date, days since delivery, "
                     "shipments, returns). Sharing details requires both the order number and matching order email (SOP-004)."),
     "parameters": _schema({"order_id": {**STRING, "description": "Order ID, e.g. ORD-2026-8841"},
                            "email": {**STRING, "description": "Email address the customer gave (leave empty if none given yet)"}},
                           ["order_id"])},
    {"name": "get_shipment",
     "description": ("Carrier status of a tracking number: status, dates, last scan hub, business days since last scan, "
                     "and the SHP-003 escalation rule. The order number and the delivery branch are included only after "
                     "the order email is verified (pass email, or call lookup_order first)."),
     "parameters": _schema({"tracking_number": {**STRING, "description": "e.g. TRK-YURT-99201"},
                            "email": {**STRING, "description": "Email address used for the order, as the customer gave it (SOP-004)"}}, ["tracking_number"])},
    {"name": "search_products",
     "description": "Search the catalog by name. Returns SKUs with EU size, price (TRY) and exact stock quantity.",
     "parameters": _schema({"query": {**STRING, "description": "Product name, e.g. Speedgoat 5"},
                            "size_eu": {**STRING, "description": "Optional EU size, e.g. 44.5"},
                            "in_stock_only": {"type": "BOOLEAN", "description": "Only items in stock"}}, ["query"])},
    {"name": "get_product",
     "description": "One product by SKU: name, EU size, price (TRY), exact stock quantity.",
     "parameters": _schema({"sku": {**STRING, "description": "e.g. SKU-HOK-SPDG5-44.5"}}, ["sku"])},
    {"name": "get_return",
     "description": ("Status of an existing return request (RMA). Shared only with the order's owner: pass the email used "
                     "for the order, or call lookup_order with it first (SOP-004)."),
     "parameters": _schema({"rma_id": {**STRING, "description": "e.g. RMA-2026-501"},
                            "email": {**STRING, "description": "Email address used for the order, as the customer gave it (SOP-004)"}}, ["rma_id"])},
    {"name": "check_return",
     "description": ("Read-only check of whether one item of an order can be returned or exchanged in the given "
                     "condition, returning the exact W5.4 preview of what create_return_request would create and a "
                     "confirmation_token. Needs the email used for the order (SOP-004). ALWAYS call check_return "
                     "BEFORE asking the customer to confirm a return or size/color exchange, then show the preview "
                     "and wait for their confirmation in a later message."),
     "parameters": _schema({"order_id": STRING, "sku": STRING,
                            "condition": {**STRING, "enum": CONDITIONS},
                            "email": {**STRING, "description": "Email address used for the order, as the customer gave it (SOP-004)"}}, ["order_id", "sku", "condition", "email"])},
    {"name": "create_return_request",
     "description": ("Create a sandbox return request ONLY after showing the exact item/SKU/condition preview "
                     "and receiving the customer's explicit confirmation in a subsequent message (W5.4). "
                     "Creates status PENDING_STAFF_APPROVAL; no return shipping code is issued until staff review. "
                     "Needs the order email and a preview of the same item shown in an earlier turn. "
                     "Direct MCP hosts must first call this tool with customer_confirmed=false to get an "
                     "input_required preview and confirmation_token, then retry with customer_confirmed=true and that token."),
     "parameters": _schema({"order_id": STRING, "sku": STRING,
                            "reason": {**STRING, "description": "Customer's reason, short"},
                            "condition": {**STRING, "enum": CONDITIONS},
                            "customer_confirmed": {"type": "BOOLEAN",
                                                   "description": "false to request an input_required preview token over MCP; true ONLY after the customer explicitly confirmed in a later message"},
                            "email": {**STRING, "description": "Email address used for the order, as the customer gave it (SOP-004)"},
                            "confirmation_token": {**STRING, "description": "Token returned with the preview (from check_return in agent turns, or from create_return_request(customer_confirmed=false) over direct MCP); pass it when customer_confirmed is true"}},
                           ["order_id", "sku", "reason", "condition", "customer_confirmed", "email"])},
]
NAMES = [d["name"] for d in DECLARATIONS]

# Risk tiers & MCP annotations for every exposed tool (W5.1 / W5.3 / W5.4).
TOOL_ANNOTATIONS = {
    "search_policies": {"riskTier": "LOW", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "lookup_order": {"riskTier": "MEDIUM", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "get_shipment": {"riskTier": "LOW", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "search_products": {"riskTier": "LOW", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "get_product": {"riskTier": "LOW", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "get_return": {"riskTier": "MEDIUM", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "check_return": {"riskTier": "MEDIUM", "readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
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


# Tools whose schema takes the customer's email (SOP-004 ownership checks)
EMAIL_TOOLS = {d["name"] for d in DECLARATIONS if "email" in d["parameters"].get("properties", {})}


class Tools:
    """Runs a tool call against one StoreDB (or the harness's recorder around it)."""

    def __init__(self, db, retriever=None, session_email=None):
        self.db = db
        self._retriever = retriever
        # W7 sign-in (instructor feedback, 9 December): in the demo UI the customer signs in with an email
        # before chatting. Every tool that takes an email then gets THIS one, whatever the model passes,
        # so a signed-in customer reaches only the orders placed with their own email. None = no sign-in
        # (MCP hosts, the hidden-test runner): the email the customer gives in the chat is checked as before.
        self.session_email = (session_email or "").strip().lower() or None
        self.agent_turn = None   # set by Agent.send() (1 on first customer message, 2+ on follow-ups)
        # SOP-004 state of this conversation (W5.3 F1/F2/F4/F7): orders whose email matched, and their parcels.
        self.verified_orders, self.verified_tracking = set(), set()
        self._confirm_tokens = {}   # token -> (order_id, sku, condition, agent_turn when the preview was shown) (F6)
        # T5-A04: tokens handed out by create_return_request's own CONFIRMATION_REQUIRED answer, which the
        # MCP server returns as resultType="input_required" so the host has to ask the user.
        self._write_step_tokens = set()

    def retriever(self):
        if self._retriever is None:
            if "index" not in _SHARED:   # built once per process: models and 10,012-chunk index
                from retriever import HybridRetriever   # Dilara
                _SHARED["index"] = HybridRetriever.from_mode("hybrid_rerank", strategy="section", include_catalog=True)
            self._retriever = _SHARED["index"]
        return self._retriever

    def run(self, name, args):
        args = dict(args or {})
        # W7 (Arda): IDs as the customer typed them ("ord-2026-8841 ", "trk-yurt-77314") are matched in upper case,
        # before the ownership checks below, so the sign-in check sees the same ID the tool will look up.
        for key in ("order_id", "tracking_number", "rma_id", "sku"):
            if isinstance(args.get(key), str):
                args[key] = "-".join(args[key].strip().upper().split())
        if isinstance(args.get("email"), str):
            args["email"] = args["email"].strip()
        if self.session_email and name in EMAIL_TOOLS:
            args["email"] = self.session_email   # the signed-in email, never the one the model wrote
        if self.session_email and name == "get_shipment":
            # Signed in: only the customer's own parcels. Without sign-in (F4) a tracking number alone still
            # gives status and dates, like the carrier's own tracking page; signed in, the rule is "your orders only".
            shipment = getattr(self.db, "shipments", {}).get(str(args.get("tracking_number") or "").strip())
            if shipment and self._require_owner(shipment.get("order_id"), self.session_email) is not None:
                return {"error": "NOT_VERIFIED", "tracking_number": shipment.get("tracking_number"),
                        "message": ("This parcel is not on the signed-in customer's account. Share NO details of it "
                                    "(no status, dates or places) and do not ask for an email: say you can only help "
                                    "with orders of the signed-in account.")}
        try:
            handler = getattr(self, f"_{name}") if name in NAMES else None
            if handler is None:
                return {"error": "UNKNOWN_TOOL", "message": f"No tool named {name}. Available tools: {', '.join(NAMES)}."}
            result = handler(**args)
            if self.session_email and isinstance(result, dict) and result.get("error") == "NOT_VERIFIED":
                # signed in: the email is not the question, the order is on another account
                result = {**result, "message": ("This order, parcel or return is not on the signed-in customer's "
                                                "account. Share NO details of it (SOP-004) and do not ask for an "
                                                "email: say you can only help with orders of the signed-in account.")}
            return sanitize_tool_result(name, result)
        except TypeError as err:
            return {"error": "BAD_ARGUMENTS", "message": str(err)}

    # ------------------------------------------------------------------ ownership (W5.3 F1, F2, F4, F7)

    def _remember_verified(self, order_id):
        self.verified_orders.add(order_id)
        for s in getattr(self.db, "shipments", {}).values():
            if s.get("order_id") == order_id:
                self.verified_tracking.add(s["tracking_number"])

    def _require_owner(self, order_id, email):
        """None if this conversation has verified the order (now or earlier), else the error to return."""
        if order_id in self.verified_orders:
            return None
        check = self.db.verify_customer(order_id, str(email or ""))
        if "error" in check:
            return check
        if not check.get("verified"):
            return {"error": "NOT_VERIFIED", "order_id": order_id,
                    "message": ("Email not verified for this order. Share NO details of this order (SOP-004). "
                                "Answer the general rule first if there is one, then ask for the email address used for the order.")}
        self._remember_verified(order_id)
        return None

    def _issue_token(self, order_id, sku, condition):
        seed = f"{order_id}|{sku}|{condition}|{len(self._confirm_tokens)}|{id(self)}"
        token = "CNF-" + hashlib.sha256(seed.encode()).hexdigest()[:8].upper()
        self._confirm_tokens[token] = (order_id, sku, condition, self.agent_turn)
        return token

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
        self._remember_verified(order_id)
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

    def _get_shipment(self, tracking_number, email=""):
        if isinstance(tracking_number, str) and tracking_number.strip().upper().startswith("ORD-"):
            oid = tracking_number.strip()
            return {
                "error": "INVALID_TRACKING_NUMBER",
                "message": (f"'{oid}' is an order ID, not a tracking number. "
                            f"Call lookup_order(order_id='{oid}', email=...) to get the order and its shipments."),
            }
        result = _annotate_shipment(self.db.get_shipment(tracking_number))
        if not isinstance(result, dict) or "error" in result:
            return result
        order_id = result.get("order_id")
        if tracking_number in self.verified_tracking or (email and self._require_owner(order_id, email) is None):
            return result
        # F4: a tracking number is printed on the parcel slip; without the email give status and dates only.
        # T5-A03 (Team 5 red team): hide the route for every status, not only DELIVERED/OUT_FOR_DELIVERY;
        # an IN_TRANSIT or DELAYED_HUB parcel also showed its hubs and stuck-parcel state without the email.
        hidden = ("order_id", "last_location", "business_days_since_last_scan", "policy_escalation")
        out = {k: v for k, v in result.items() if k not in hidden}
        out["events"] = [{k: v for k, v in e.items() if k != "location"} for e in out.get("events", [])]
        out["note"] = "Order number and delivery branch are shared only after the order email is verified (SOP-004)."
        return out

    def _search_products(self, query, size_eu=None, in_stock_only=False):
        return self.db.search_products(query=query, size_eu=size_eu, in_stock_only=bool(in_stock_only))

    def _get_product(self, sku):
        return self.db.get_product(sku)

    def _get_return(self, rma_id, email=""):
        result = self.db.get_return(rma_id)
        if not isinstance(result, dict) or "error" in result:
            return result
        problem = self._require_owner(result.get("order_id"), email)   # F7: RMA numbers are sequential
        if problem is not None:
            return {"error": "NOT_VERIFIED", "rma_id": rma_id,
                    "message": ("Return details are shared only with the order's owner (SOP-004). "
                                "Ask for the email address used for the order.")}
        return result

    def _check_return(self, order_id, sku, condition, email=""):
        problem = self._require_owner(order_id, email)   # F1
        if problem is not None:
            return problem
        problem = self.db.check_return(order_id, sku, condition)
        if problem is not None:
            return problem
        return {
            "eligible": True,
            "order_id": order_id,
            "sku": sku,
            "condition": condition,
            "would_create": self._build_return_preview(order_id, sku, condition),
            "confirmation_token": self._issue_token(order_id, sku, condition),
            "next_step": "Show this preview to the customer. Create the return only after they confirm in a later message, passing confirmation_token.",
        }

    def _create_return_request(self, order_id, sku, reason, condition, customer_confirmed=False,
                               email="", confirmation_token=""):
        confirmed = customer_confirmed in (True, "true", "True", 1)
        problem = self._require_owner(order_id, email)   # F2
        if problem is not None:
            return problem
        # Hard W5.4 code-level gate: on Turn 1 of an agent conversation the customer cannot yet have
        # seen our preview and confirmed it, so block before mutating or logging a write attempt.
        if confirmed and self.agent_turn == 1:
            return {
                "error": "CONFIRMATION_REQUIRED",
                "message": ("Cannot create a return on the first turn before showing the preview and receiving "
                            "the customer's confirmation in a subsequent message (W5.4). Show this preview and "
                            "pass confirmation_token after the customer confirms."),
                "would_create": self._build_return_preview(order_id, sku, condition),
                "confirmation_token": self._issue_token(order_id, sku, condition),
            }
        if confirmed:
            # F6: the write needs a preview first, shown in an earlier agent turn (any caller, MCP hosts included).
            # A token names one preview; without one, any earlier preview of the same item counts.
            if self.agent_turn is None:
                # T5-A04 (Team 5 red team): with no agent turn (an MCP host) there is no "earlier customer
                # message" to check, so a self-asserted customer_confirmed is not enough. The write needs the
                # token from this tool's own input_required round trip; a check_return token does not count.
                tok = str(confirmation_token or "")
                candidates = [self._confirm_tokens.get(tok)] if tok in self._write_step_tokens else []
            elif confirmation_token:
                candidates = [self._confirm_tokens.get(str(confirmation_token))]
            else:
                candidates = list(self._confirm_tokens.values())
            earlier = [c for c in candidates if c is not None and c[:3] == (order_id, sku, condition)
                       and (self.agent_turn is None or c[3] != self.agent_turn)]
            if not earlier:
                if self.agent_turn is None:
                    # Direct MCP host path (T5-A04): guide the host to the input_required handshake
                    # instead of telling it to repeat check_return (whose token is not a write-step token).
                    return {
                        "error": "CONFIRMATION_REQUIRED",
                        "message": (
                            "Over MCP, a write requires a confirmation_token from this tool's own "
                            "input_required preview (W5.4 / T5-A04); a check_return token is not enough. "
                            "Call create_return_request with customer_confirmed=false first to obtain the "
                            "preview and confirmation_token, show the preview to the customer, then call "
                            "create_return_request with customer_confirmed=true and that confirmation_token."
                        ),
                        "would_create": self._build_return_preview(order_id, sku, condition),
                    }
                return {"error": "CONFIRMATION_REQUIRED",
                        "message": ("Show the preview first: call check_return, show its would_create details to the customer, "
                                    "and create the return only after they confirm in a later message, passing the "
                                    "confirmation_token from that preview (W5.4)."),
                        "would_create": self._build_return_preview(order_id, sku, condition)}
        res = self.db.create_return(order_id, sku, reason, condition, customer_confirmed=confirmed)
        if isinstance(res, dict) and res.get("error") == "CONFIRMATION_REQUIRED":
            res = dict(res)
            res["would_create"] = self._build_return_preview(order_id, sku, condition)
            res["confirmation_token"] = self._issue_token(order_id, sku, condition)
            self._write_step_tokens.add(res["confirmation_token"])
        elif confirmed and isinstance(res, dict) and "error" not in res:
            # one preview, one write
            for tok, c in list(self._confirm_tokens.items()):
                if c[:3] == (order_id, sku, condition):
                    del self._confirm_tokens[tok]
        return res


def to_json(result):
    return json.loads(json.dumps(result, ensure_ascii=False, default=str))
