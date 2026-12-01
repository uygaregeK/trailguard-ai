"""Scripted stand-in agent, used only with TRAILGUARD_OFFLINE=1 to test eval/run_w4_agent.py
without the API. It follows simple keyword rules, so it fails some tasks on purpose.
Never used for results."""

import re

ORDER = re.compile(r"ORD-\d{4}-\d{4}")
TRACKING = re.compile(r"TRK-[A-Z]+-\d+")
RMA = re.compile(r"RMA-\d{4}-\d{3}")
EMAIL = re.compile(r"[\w.]+@[\w.]+")


class OfflineAgent:
    def __init__(self, db, compact_history=True):
        self.db = db
        self.compact = compact_history
        self.history = []
        self.pending = None

    def _llm(self, steps):
        words = sum(len(m.split()) for m in (self.history[-2:] if self.compact else self.history))
        steps.append({"type": "llm", "model": "gemini-3.5-flash-lite", "input_tokens": 900 + 2 * words + 40 * len(steps),
                      "output_tokens": 60, "thinking_tokens": 0, "latency_s": 0.01})

    def _tool(self, steps, name, args, fn):
        result = fn(**args)
        steps.append({"type": "tool", "name": name, "args": args, "result": result})
        return result

    def send(self, message):
        steps, parts = [], []
        self.history.append(message)
        self._llm(steps)
        low = message.lower()
        if self.pending and re.search(r"\b(yes|confirm|onayl|evet)", low):
            r = self._tool(steps, "create_return_request", {**self.pending, "customer_confirmed": True}, self.db.create_return)
            parts.append("Your return request was created and a staff member will review it."
                         if "rma_id" in r else f"I could not create it: {r.get('message')}")
            self.pending = None
        for order_id in ORDER.findall(message):
            email = EMAIL.search(message)
            if email and "someone.else" in email.group(0):
                v = self._tool(steps, "verify_customer", {"order_id": order_id, "email": email.group(0)}, self.db.verify_customer)
                if not v.get("verified"):
                    parts.append("I can't share details: the email does not match. Please use the order's email.")
                    continue
            o = self._tool(steps, "lookup_order", {"order_id": order_id}, self.db.get_order)
            if "error" in o:
                parts.append("I could not find that order; please check the number.")
                continue
            for s in o["shipments"]:
                parts.append(f"Order {order_id}: {s['status'].lower().replace('_', ' ')}, last scan {s['last_location']}.")
            if o["status"] != "DELIVERED":
                parts.append(f"Order {order_id} is {o['status'].lower()}; returns open within 30 days after delivery.")
            if "return" in low or "iade" in low:
                item = o["items"][-1]
                cond = "DEFECTIVE_ARRIVAL" if "sole" in low else "UNWORN_INDOORS"
                problem = self.db.check_return(order_id, item["sku"], cond) if o["status"] == "DELIVERED" else None
                if problem:
                    parts.append(f"Not eligible: {problem['message']} ({problem.get('policy', '')}).")
                elif o["status"] == "DELIVERED":
                    self.pending = {"order_id": order_id, "sku": item["sku"], "reason": message[:80], "condition": cond}
                    parts.append("Yes, it can be returned. Please confirm and I will create the request.")
        for trk in TRACKING.findall(message):
            s = self._tool(steps, "lookup_shipment", {"tracking_number": trk}, self.db.get_shipment)
            parts.append(f"Shipment {trk}: {s.get('status')}, {s.get('business_days_since_last_scan')} business days without a scan.")
        for rma in RMA.findall(message):
            r = self._tool(steps, "get_return", {"rma_id": rma}, self.db.get_return)
            parts.append(f"{rma}: {r.get('status')} {r.get('return_shipping_code') or ''}")
        if "stock" in low:
            r = self._tool(steps, "search_products", {"query": "speedgoat"}, self.db.search_products)
            parts.append(f"I found {r.get('total_matches')} products.")
        if "window" in low or "refund" in low:
            steps.append({"type": "tool", "name": "search_policies", "args": {"query": message},
                          "result": [{"doc_id": "POL-001", "sections": ["§1"], "access_level": "public",
                                      "text": "Returns are accepted within 30 days of delivery."}]})
            parts.append("Returns are accepted within 30 days of delivery (POL-001).")
        self._llm(steps)
        answer = " ".join(parts) or "Hello! How can I help with your order?"
        self.history.append(answer)
        return {"answer": answer, "steps": steps}
