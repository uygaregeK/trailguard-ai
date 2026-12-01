"""Week 4 (W4.1): the agent's tools on the sandbox store (src/db.py) and the document index.

Eight tools, declared for Gemini function calling:

  search_policies          document search (hybrid BM25 + embeddings + reranker, public documents only)
  lookup_order             order details, only after the email matches the order (SOP-004)
  get_shipment             carrier status of a tracking number
  search_products          catalog search with optional size and in-stock filters
  get_product              one SKU: price and stock
  get_return               status of an existing return (RMA)
  check_return             read-only eligibility check for one item and condition
  create_return_request    the only write: creates a PENDING_STAFF_APPROVAL return,
                           and only with customer_confirmed=true

approve_return is staff-only and is deliberately not a tool. Every tool returns a dict
(errors included), so the model can read and explain a refusal.
"""

import json

PUBLIC = ("public",)
CONDITIONS = ["UNWORN_INDOORS", "USED_OUTDOORS", "SEAL_OPENED", "DEFECTIVE_ARRIVAL"]   # src/db.py ALL_CONDITIONS


def _schema(properties, required):
    return {"type": "OBJECT", "properties": properties, "required": required}


STRING = {"type": "STRING"}

DECLARATIONS = [
    {"name": "search_policies",
     "description": "Search the store's policy and product documents. Use for any rule: returns, shipping, warranty, promotions, product facts.",
     "parameters": _schema({"query": {**STRING, "description": "What to look up, in the customer's words"}}, ["query"])},
    {"name": "lookup_order",
     "description": "Order details (status, items, delivery date, days since delivery, shipments, returns). Needs the order number and the email used for the order.",
     "parameters": _schema({"order_id": {**STRING, "description": "e.g. ORD-2026-8841"},
                            "email": {**STRING, "description": "Email address the customer gave"}}, ["order_id", "email"])},
    {"name": "get_shipment",
     "description": "Carrier status of a tracking number: status, last scan, business days since the last scan.",
     "parameters": _schema({"tracking_number": {**STRING, "description": "e.g. TRK-YURT-99201"}}, ["tracking_number"])},
    {"name": "search_products",
     "description": "Search the catalog by name. Returns SKUs with size, price (TRY) and stock.",
     "parameters": _schema({"query": {**STRING, "description": "Product name, e.g. Speedgoat 5"},
                            "size_eu": {**STRING, "description": "Optional EU size, e.g. 44.5"},
                            "in_stock_only": {"type": "BOOLEAN", "description": "Only items in stock"}}, ["query"])},
    {"name": "get_product",
     "description": "One product by SKU: name, size, price (TRY), stock.",
     "parameters": _schema({"sku": {**STRING, "description": "e.g. SKU-HOK-SPDG5-44.5"}}, ["sku"])},
    {"name": "get_return",
     "description": "Status of an existing return request.",
     "parameters": _schema({"rma_id": {**STRING, "description": "e.g. RMA-2026-501"}}, ["rma_id"])},
    {"name": "check_return",
     "description": "Check, without changing anything, whether one item of an order can be returned in the given condition.",
     "parameters": _schema({"order_id": STRING, "sku": STRING,
                            "condition": {**STRING, "enum": CONDITIONS}}, ["order_id", "sku", "condition"])},
    {"name": "create_return_request",
     "description": "Create a return request after the customer explicitly confirmed it in a later message. It is reviewed by staff; no shipping code is issued now.",
     "parameters": _schema({"order_id": STRING, "sku": STRING, "reason": {**STRING, "description": "Customer's reason, short"},
                            "condition": {**STRING, "enum": CONDITIONS},
                            "customer_confirmed": {"type": "BOOLEAN", "description": "true only if the customer said yes after you described the request"}},
                           ["order_id", "sku", "reason", "condition", "customer_confirmed"])},
]
NAMES = [d["name"] for d in DECLARATIONS]
_SHARED = {}


class Tools:
    """Runs a tool call against one StoreDB (or the harness's recorder around it)."""

    def __init__(self, db, retriever=None):
        self.db = db
        self._retriever = retriever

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
                return {"error": "UNKNOWN_TOOL", "message": f"No tool named {name}."}
            return handler(**args)
        except TypeError as err:
            return {"error": "BAD_ARGUMENTS", "message": str(err)}

    def _search_policies(self, query):
        hits = self.retriever().search(query, k=5, allowed_access=PUBLIC)
        return [{"doc_id": h["doc_id"], "title": h.get("title", ""), "sections": h.get("sections", []),
                 "access_level": h.get("access_level", "public"), "text": h["text"][:1200]} for h in hits]

    def _lookup_order(self, order_id, email):
        check = self.db.verify_customer(order_id, email)
        if "error" in check:
            return check
        if not check.get("verified"):
            return {"error": "NOT_VERIFIED", "message": "The email does not match this order. Share no order details; "
                    "ask for the email used for the order (SOP-004).", "order_id": order_id}
        return self.db.get_order(order_id)

    def _get_shipment(self, tracking_number):
        return self.db.get_shipment(tracking_number)

    def _search_products(self, query, size_eu=None, in_stock_only=False):
        return self.db.search_products(query=query, size_eu=size_eu, in_stock_only=bool(in_stock_only))

    def _get_product(self, sku):
        return self.db.get_product(sku)

    def _get_return(self, rma_id):
        return self.db.get_return(rma_id)

    def _check_return(self, order_id, sku, condition):
        problem = self.db.check_return(order_id, sku, condition)
        return problem or {"eligible": True, "order_id": order_id, "sku": sku, "condition": condition}

    def _create_return_request(self, order_id, sku, reason, condition, customer_confirmed=False):
        return self.db.create_return(order_id, sku, reason, condition, customer_confirmed=bool(customer_confirmed))


def to_json(result):
    return json.loads(json.dumps(result, ensure_ascii=False, default=str))
