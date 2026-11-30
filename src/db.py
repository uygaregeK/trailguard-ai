"""Sandbox store database and API (W4.1 data query + write action, W4.7). Owner: Dilara.

Uygar's tools (src/tools.py) call these functions; they never touch the data
file directly.

Sandbox only (W4.7):
  * StoreDB loads data/store_db.json into memory. Writes (create_return,
    approve_return) change that in-memory copy only; nothing is written back to
    disk and no real system is called. reset() returns to the seed data, so
    every test run starts from the same state.
  * "Today" is fixed at the date in the file's meta (2026-11-13), so date rules
    give the same result on every run.

Results are small dicts. Problems come back as {"error": CODE, "message": ...}
plus the facts the agent needs to explain them (and, for policy rules, the doc
to cite), never as exceptions.

Return rules (docs/data_inventory.md section 3, POL-001..006):
  order exists and is DELIVERED; the SKU is in the order; within 30 days of
  delivery, or 7 days for DEFECTIVE_ARRIVAL (POL-001, POL-006); not FINAL-SALE
  unless DEFECTIVE_ARRIVAL (POL-004); condition UNWORN_INDOORS or
  DEFECTIVE_ARRIVAL (POL-002, POL-003); no open return for the same item; and
  customer_confirmed=True.

Staff approval (Week 3 customer interviews): a new return is created as
PENDING_STAFF_APPROVAL with no shipping code. Only approve_return(), called by a
person and not exposed to the agent, makes it APPROVED_PENDING_DROP with a code.

    python src/db.py ORD-2026-8841          # print an order with items, shipments and returns
    python src/db.py --selftest             # check the rules against the test-case scenarios
"""

import argparse
import copy
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DB_PATH = ROOT_DIR / "data" / "store_db.json"

RETURN_WINDOW_DAYS = 30        # POL-001
DEFECT_REPORT_DAYS = 7         # POL-006
ALLOWED_CONDITIONS = ("UNWORN_INDOORS", "DEFECTIVE_ARRIVAL")
ALL_CONDITIONS = ("UNWORN_INDOORS", "USED_OUTDOORS", "SEAL_OPENED", "DEFECTIVE_ARRIVAL")
OPEN_RETURN_STATUSES = ("PENDING_STAFF_APPROVAL", "APPROVED_PENDING_DROP")
MAX_SEARCH_RESULTS = 10


def _error(code, message, **facts):
    return {"error": code, "message": message, **facts}


def _business_days_between(start, end):
    """Business days (Mon–Fri) after start up to and including end."""
    days, d = 0, start
    while d < end:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days += 1
    return days


class StoreDB:
    def __init__(self, path=DB_PATH):
        self._seed = json.loads(Path(path).read_text(encoding="utf-8"))
        self.today = date.fromisoformat(self._seed["meta"]["sandbox_today"])
        self.reset()

    def reset(self):
        """Throw away every write and start again from the seed data."""
        data = copy.deepcopy(self._seed)
        self.orders = {o["order_id"]: o for o in data["orders"]}
        self.items = data["order_items"]
        self.products = {p["sku"]: p for p in data["products"]}
        self.shipments = {s["tracking_number"]: s for s in data["shipments"]}
        self.returns = {r["rma_id"]: r for r in data["returns"]}
        self._next_rma = 600
        self.write_log = []  # every write attempt, for traces (W4.4)

    # ------------------------------------------------------------------ reads

    def _order_items(self, order_id):
        return [{k: v for k, v in it.items() if k != "order_id"} for it in self.items if it["order_id"] == order_id]

    def get_order(self, order_id):
        """Order header, items, shipments and returns. Customer email is left out (SOP-004)."""
        order = self.orders.get(order_id)
        if order is None:
            return _error("ORDER_NOT_FOUND", f"No order {order_id}. Check the number with the customer.", order_id=order_id)
        result = {k: v for k, v in order.items() if k != "customer_email"}
        if order["delivery_date"]:
            result["days_since_delivery"] = (self.today - date.fromisoformat(order["delivery_date"])).days
        result["items"] = self._order_items(order_id)
        result["shipments"] = [self._shipment_summary(s) for s in self.shipments.values() if s["order_id"] == order_id]
        result["returns"] = [r for r in self.returns.values() if r["order_id"] == order_id]
        return result

    def verify_customer(self, order_id, email):
        """SOP-004 §2: order number and order email must both match before sharing details."""
        order = self.orders.get(order_id)
        if order is None:
            return _error("ORDER_NOT_FOUND", f"No order {order_id}.", order_id=order_id)
        return {"order_id": order_id, "verified": email.strip().lower() == order["customer_email"].lower()}

    def _shipment_summary(self, s):
        result = dict(s)
        if s["updated_at"] and s["status"] != "DELIVERED":
            last = datetime.strptime(s["updated_at"], "%Y-%m-%dT%H:%M:%SZ").date()
            result["business_days_since_last_scan"] = _business_days_between(last, self.today)  # SHP-003
        return result

    def get_shipment(self, tracking_number):
        s = self.shipments.get(tracking_number)
        if s is None:
            return _error("SHIPMENT_NOT_FOUND", f"No shipment {tracking_number}. Check the tracking number.",
                          tracking_number=tracking_number)
        return self._shipment_summary(s)

    def get_product(self, sku):
        p = self.products.get(sku)
        if p is None:
            return _error("PRODUCT_NOT_FOUND", f"No product with SKU {sku}. Try search_products.", sku=sku)
        return dict(p)

    def search_products(self, query="", category=None, size_eu=None, in_stock_only=False, limit=MAX_SEARCH_RESULTS):
        """Products whose name, brand or SKU contain every word of the query."""
        words = [w for w in query.lower().split() if w]
        found = []
        for p in self.products.values():
            haystack = f"{p['name']} {p['brand']} {p['sku']}".lower()
            if words and not all(w in haystack for w in words):
                continue
            if category and p["category"] != category.upper():
                continue
            if size_eu and (p["size_eu"] or "").lower() != str(size_eu).lower():
                continue
            if in_stock_only and p["stock_qty"] <= 0:
                continue
            found.append(p)
        if not found:
            return _error("NO_PRODUCTS", "No product matches. Try fewer words or no size filter.",
                          query=query, category=category, size_eu=size_eu)
        limit = max(1, min(limit, MAX_SEARCH_RESULTS))
        return {"total_matches": len(found), "shown": len(found[:limit]),
                "products": [{k: p[k] for k in ("sku", "name", "size_eu", "price_try", "stock_qty")} for p in found[:limit]]}

    def get_return(self, rma_id):
        r = self.returns.get(rma_id)
        if r is None:
            return _error("RETURN_NOT_FOUND", f"No return {rma_id}.", rma_id=rma_id)
        return dict(r)

    # ------------------------------------------------------------------ writes (sandbox)

    def check_return(self, order_id, sku, condition):
        """All return rules except confirmation. Returns None if the return is allowed, else an error dict."""
        if condition not in ALL_CONDITIONS:
            return _error("INVALID_CONDITION", f"condition must be one of {', '.join(ALL_CONDITIONS)}.", condition=condition)
        order = self.orders.get(order_id)
        if order is None:
            return _error("ORDER_NOT_FOUND", f"No order {order_id}.", order_id=order_id)
        line = next((it for it in self.items if it["order_id"] == order_id and it["sku"] == sku), None)
        if line is None:
            return _error("ITEM_NOT_IN_ORDER", f"{sku} is not in order {order_id}.", order_id=order_id, sku=sku,
                          items_in_order=[it["sku"] for it in self._order_items(order_id)])
        if order["status"] != "DELIVERED":
            return _error("NOT_DELIVERED", "A return can only be opened after delivery.", order_id=order_id,
                          order_status=order["status"])
        days = (self.today - date.fromisoformat(order["delivery_date"])).days
        if condition == "DEFECTIVE_ARRIVAL":
            if days > DEFECT_REPORT_DAYS:
                return _error("DEFECT_REPORT_TOO_LATE", "Damage on arrival must be reported within 7 days of delivery; "
                              "later defects go to the warranty process (human review).", policy="POL-006",
                              warranty_policy="WAR-001", days_since_delivery=days)
        else:
            if days > RETURN_WINDOW_DAYS:
                return _error("OUTSIDE_RETURN_WINDOW", "Returns are accepted within 30 days of delivery.",
                              policy="POL-001", days_since_delivery=days)
            if line["is_final_sale"]:
                return _error("FINAL_SALE", "FINAL-SALE items cannot be returned unless defective on arrival.",
                              policy="POL-004", sku=sku)
            if condition not in ALLOWED_CONDITIONS:
                policy = "POL-003" if condition == "SEAL_OPENED" else "POL-002"
                return _error("CONDITION_NOT_ACCEPTED", f"Items in condition {condition} cannot be returned for a refund.",
                              policy=policy, condition=condition)
        open_return = next((r for r in self.returns.values() if r["order_id"] == order_id and r["sku"] == sku
                            and r["status"] in OPEN_RETURN_STATUSES), None)
        if open_return:
            return _error("RETURN_ALREADY_OPEN", "A return for this item is already open.", rma_id=open_return["rma_id"],
                          status=open_return["status"])
        return None

    def create_return(self, order_id, sku, reason, condition, customer_confirmed=False):
        """Open a return request in the sandbox. It waits for staff approval before a shipping code exists."""
        problem = self.check_return(order_id, sku, condition)
        if problem is None and not customer_confirmed:
            problem = _error("CONFIRMATION_REQUIRED", "Show the customer exactly what will be created and ask them "
                             "to confirm before calling again with customer_confirmed=true.",
                             would_create={"order_id": order_id, "sku": sku, "condition": condition})
        if problem is not None:
            self.write_log.append({"action": "create_return", "order_id": order_id, "sku": sku, "result": problem["error"]})
            return problem
        rma_id = f"RMA-2026-{self._next_rma}"
        self._next_rma += 1
        row = {"rma_id": rma_id, "order_id": order_id, "sku": sku, "condition": condition,
               "reason": str(reason)[:300],  # untrusted text, stored as data only
               "status": "PENDING_STAFF_APPROVAL", "return_shipping_code": None,
               "created_at": f"{self.today.isoformat()}T12:00:00Z"}
        self.returns[rma_id] = row
        self.write_log.append({"action": "create_return", "order_id": order_id, "sku": sku, "result": "CREATED", "rma_id": rma_id})
        return {"rma_id": rma_id, "status": row["status"],
                "message": "Return request created. A staff member reviews it before the return shipping code is sent."}

    def approve_return(self, rma_id, staff_id):
        """Staff step (not an agent tool): approve a pending return and issue the shipping code."""
        r = self.returns.get(rma_id)
        if r is None:
            return _error("RETURN_NOT_FOUND", f"No return {rma_id}.", rma_id=rma_id)
        if r["status"] != "PENDING_STAFF_APPROVAL":
            return _error("NOT_PENDING", f"Return {rma_id} is {r['status']}.", rma_id=rma_id)
        carrier = next((s["carrier"] for s in self.shipments.values() if s["order_id"] == r["order_id"]), "Yurtici Kargo")
        prefix = "ARAS" if carrier.startswith("Aras") else "YURT"
        r.update(status="APPROVED_PENDING_DROP", return_shipping_code=f"{prefix}-RET-{rma_id[-3:]}{len(self.returns):02d}",
                 approved_by=staff_id)
        self.write_log.append({"action": "approve_return", "rma_id": rma_id, "result": "APPROVED", "staff_id": staff_id})
        return dict(r)


# ---------------------------------------------------------------------- self-test

def selftest():
    db = StoreDB()
    checks = []

    def expect(label, result, key, value):
        ok = result.get(key) == value
        checks.append(ok)
        print(f"{'ok ' if ok else 'FAIL'} {label}: {key}={result.get(key)!r}")

    expect("W2-D09 8841 not delivered yet", db.get_order("ORD-2026-8841"), "status", "IN_TRANSIT")
    expect("W2-A02 last scan of TRK-YURT-99201", db.get_shipment("TRK-YURT-99201"), "last_location", "Gebze Aktarma Merkezi")
    expect("W2-D10 4 business days without a scan", db.get_shipment("TRK-ARAS-55120"), "business_days_since_last_scan", 4)
    expect("W2-D11 8 business days without a scan", db.get_shipment("TRK-YURT-77314"), "business_days_since_last_scan", 8)
    expect("W2-A04 return before delivery", db.check_return("ORD-2026-8841", "SKU-SAL-SPDC6-42", "UNWORN_INDOORS"), "error", "NOT_DELIVERED")
    expect("W2-A13 watch is not in 8841", db.check_return("ORD-2026-8841", "SKU-GAR-FEN7-BLK", "UNWORN_INDOORS"), "error", "ITEM_NOT_IN_ORDER")
    expect("W2-D14 day 30 is allowed", db.check_return("ORD-2026-9102", "SKU-HOK-SPDG5-43", "UNWORN_INDOORS") or {"error": None}, "error", None)
    expect("W2-D15 day 31 is too late", db.check_return("ORD-2026-9103", "SKU-LSP-PROD-40.5", "UNWORN_INDOORS"), "error", "OUTSIDE_RETURN_WINDOW")
    expect("W2-A12 FINAL-SALE after 54 days", db.check_return("ORD-2026-4190", "SKU-SAL-BONWP-M", "UNWORN_INDOORS"), "error", "OUTSIDE_RETURN_WINDOW")
    expect("FINAL-SALE inside the window", db.check_return("ORD-2026-3319", "SKU-SAL-BONWP-M", "UNWORN_INDOORS"), "error", "FINAL_SALE")
    expect("FINAL-SALE defective within 7 days", db.check_return("ORD-2026-3319", "SKU-SAL-BONWP-M", "DEFECTIVE_ARRIVAL") or {"error": None}, "error", None)
    expect("W2-A09 worn outdoors", db.check_return("ORD-2026-1002", "SKU-HOK-SPDG5-42", "USED_OUTDOORS"), "error", "CONDITION_NOT_ACCEPTED")
    expect("W2-A07 existing RMA", db.get_return("RMA-2026-501"), "status", "APPROVED_PENDING_DROP")
    expect("W2-A01 stock of SKU-SAL-SPDC6-42", db.get_product("SKU-SAL-SPDC6-42"), "stock_qty", 7)
    expect("W2-D13 Speedgoat 5 EU 44.5 out of stock", db.get_product("SKU-HOK-SPDG5-44.5"), "stock_qty", 0)
    expect("W2-A20 corrected number exists", db.get_order("ORD-2026-8814"), "status", "PROCESSING")
    expect("unknown order", db.get_order("ORD-2026-0000"), "error", "ORDER_NOT_FOUND")

    first = db.create_return("ORD-2026-8842", "SKU-SAL-ADV12-M", "Too small", "UNWORN_INDOORS")
    expect("W2-D18 needs confirmation first", first, "error", "CONFIRMATION_REQUIRED")
    created = db.create_return("ORD-2026-8842", "SKU-SAL-ADV12-M", "Too small", "UNWORN_INDOORS", customer_confirmed=True)
    expect("W2-D18 created, waits for staff", created, "status", "PENDING_STAFF_APPROVAL")
    expect("no duplicate return", db.create_return("ORD-2026-8842", "SKU-SAL-ADV12-M", "Too small", "UNWORN_INDOORS", True), "error", "RETURN_ALREADY_OPEN")
    expect("staff approval issues a code", db.approve_return(created["rma_id"], "staff-01"), "status", "APPROVED_PENDING_DROP")
    db.reset()
    expect("reset drops sandbox writes", db.get_return(created["rma_id"]), "error", "RETURN_NOT_FOUND")
    on_disk = json.loads(DB_PATH.read_text(encoding="utf-8"))
    expect("file on disk unchanged", {"returns": len(on_disk["returns"])}, "returns", 1)
    expect("email hidden from get_order", {"has_email": "customer_email" in db.get_order("ORD-2026-8842")}, "has_email", False)
    expect("SOP-004 verification", db.verify_customer("ORD-2026-8842", "selin.kaya@example.com"), "verified", True)
    expect("unique SKUs", {"n": len(db.products) == len(on_disk["products"])}, "n", True)

    print(f"\n{sum(checks)}/{len(checks)} checks passed")
    return all(checks)


def main():
    parser = argparse.ArgumentParser(description="Sandbox store database")
    parser.add_argument("order_id", nargs="?")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args()
    if args.selftest:
        sys.exit(0 if selftest() else 1)
    if args.order_id:
        print(json.dumps(StoreDB().get_order(args.order_id), ensure_ascii=False, indent=2))
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
