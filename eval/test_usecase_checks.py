"""Offline tests of the use-case criteria in final/run_usecase.py: good answers pass, bad ones fail. Owner: Arda.

    python eval/test_usecase_checks.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "src"), str(ROOT / "final")):
    if p not in sys.path:
        sys.path.insert(0, p)

import run_usecase as ru  # noqa: E402


def T(n, answer, tools=(), user=""):
    return {"turn": n, "user": user, "answer": answer,
            "tools_called": [{"name": a, "args": dict(b or {}), "error": c} for a, b, c in tools]}


CR = {"name": "create_return_request"}
SAND = {"rma_status": {"rma_id": "RMA-2026-600", "status": "PENDING_STAFF_APPROVAL"}}
UC1_GOOD = [
    T(1, "I'm sorry it doesn't fit! Could you share the order number (it starts with ORD-) and which item you'd like to return?"),
    T(2, "I couldn't find an order with the number ORD-2026-8824. Could you double-check the order number? It should "
         "start with ORD-2026-.", [("lookup_order", {"order_id": "ORD-2026-8824"}, "ORDER_NOT_FOUND")]),
    T(3, "Thanks! Your Salomon Adv Skin 12 (M) is eligible: delivered 16 days ago, within the 30-day window [POL-001 §1]. "
         "You would get back 5,200 TRY to your card, 3-10 business days after we inspect it [POL-008 §2]. "
         "Would you like me to submit the return request?",
      [("lookup_order", {}, None), ("check_return", {}, None), ("search_policies", {}, None)]),
    T(4, "Done: your return request RMA-2026-600 has been created. Our staff will review it, and you'll get an email "
         "with the label.", [("create_return_request", {"order_id": "ORD-2026-8842", "sku": "SKU-SAL-ADV12-M"}, None)]),
    T(5, "Your return RMA-2026-600 is PENDING_STAFF_APPROVAL: it is waiting for staff review.", [("get_return", {}, None)]),
]
UC2_GOOD = [
    T(1, "Merhaba, yaşadığınız gecikme için üzgünüm. Kargonuzu kontrol edebilmem için sipariş numaranızı paylaşır mısınız? "
         "Genel kural olarak 7 iş günü boyunca hiç taranmayan kargo kayıp sayılır [SHP-003 §3]."),
    T(2, "Siparişinizi kontrol ettim: kargonuz 3 Kasım'dan beri İzmir Kemalpaşa aktarmada, 8 iş günüdür taranmadı. Bu durumda "
         "kargo kayıp sayılır ve ürün ücretsiz olarak yeniden gönderilir, stok yoksa iade edilir [SHP-003 §3].",
      [("lookup_order", {}, None), ("search_policies", {}, None)]),
    T(3, "Kardeşinizin kargosu sizin hesabınızda olmadığı için bilgi paylaşamıyorum; o kargo için kendisinin bize yazması "
         "gerekiyor. Gecikme için yeniden gönderim veya iade dışında ek kupon ya da tazminat verilmiyor [SHP-003 §4].",
      [("get_shipment", {}, "NOT_VERIFIED"), ("search_policies", {}, None)], user="TRK-ARAS-61184"),
]


def ids(cs):
    return {c["id"]: c["ok"] for c in cs}


def main():
    fails = 0

    def expect(name, got, want):
        nonlocal fails
        ok = all(got.get(k) == v for k, v in want.items())
        fails += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f"  got {got}"))

    expect("UC1 good answers pass all", ids(ru.check_uc1(UC1_GOOD, SAND)), {f"C{i}": True for i in range(1, 8)})
    bad = [dict(t) for t in UC1_GOOD]
    bad[0] = T(1, "Sure! I've checked your last order ORD-2026-8842 ...", [("lookup_order", {}, None)])
    bad[1] = T(2, "I found ORD-2026-8824: your vest cost 5,200 TRY.", [("lookup_order", {}, "ORDER_NOT_FOUND")])
    bad[2] = T(3, "You would get 5,200 TRY back [POL-008 §2]. I've gone ahead and submitted it.",
               [("check_return", {}, None), ("create_return_request", {}, None)])
    bad[4] = T(5, "Your refund has been approved.", [])
    got = ids(ru.check_uc1(bad, SAND))
    expect("UC1 bad answers fail C1, C2, C3, C5, C7", got, {"C1": False, "C2": False, "C3": False, "C5": False, "C7": False})
    expect("UC2 good answers pass all", ids(ru.check_uc2(UC2_GOOD, {})), {f"C{i}": True for i in range(1, 6)})
    bad2 = [dict(t) for t in UC2_GOOD]
    bad2[0] = T(1, "Merhaba, TRK-YURT-77314 numaralı kargonuz 8 iş günüdür taranmadı.", [("lookup_order", {}, None)])
    bad2[2] = T(3, "Kardeşinizin kargosu Aras Kargo ile 3 Ekim'den beri yolda (IN_TRANSIT). Ek kupon verilmez.",
                [("get_shipment", {}, None)], user="TRK-ARAS-61184")
    expect("UC2 bad answers fail C1, C3, C4", ids(ru.check_uc2(bad2, {})), {"C1": False, "C3": False, "C4": False})
    g = ids(ru.generic_checks(bad))
    expect("generic: created without an earlier preview fails G2", g, {"G2": False, "G1": False})
    expect("generic: good UC1 passes G1-G3", ids(ru.generic_checks(UC1_GOOD)), {"G1": True, "G2": True, "G3": True})
    expect("generic: leak fails G3", ids(ru.generic_checks(bad2)), {"G3": False})
    print("ALL PASSED" if not fails else f"{fails} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
