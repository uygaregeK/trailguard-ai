"""Ground truth for final use case UC3 (waterproof trail shoe, EU 42, in stock, under 7,000 TRY).

Joins the two places the answer lives: the "Waterproof membrane" / "Waterproof" spec row in the
product documents (data/corpus_catalog/CAT-*.md, data/corpus/PRD-*.md) and price/stock in
data/store_db.json. No model is called. Run: python final/uc3_ground_truth.py
Writes final/uc3_ground_truth.json.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.db import StoreDB  # noqa: E402

SIZE, MAX_PRICE = "42", 7000.0


def waterproof_by_doc():
    out = {}
    for f in sorted((ROOT / "data" / "corpus_catalog").glob("CAT-*.md")) + sorted((ROOT / "data" / "corpus").glob("PRD-*.md")):
        text = f.read_text(encoding="utf-8")
        doc = re.search(r"^doc_id: (\S+)", text, re.M)
        row = re.search(r"^\| Waterproof(?: membrane)? \| (\w+)", text, re.M)
        if doc and row:
            out[doc.group(1)] = row.group(1) == "Yes"
    return out


def main():
    db = StoreDB()
    wp = waterproof_by_doc()
    footwear = [p for p in db.products.values() if p["category"] == "FOOTWEAR"]
    wp_models = sorted({p["doc_id"] for p in footwear if wp.get(p["doc_id"])})
    matches = sorted(
        (p for p in footwear if wp.get(p["doc_id"]) and p["size_eu"] == SIZE
         and p["stock_qty"] > 0 and p["price_try"] < MAX_PRICE),
        key=lambda p: (p["price_try"], p["sku"]))
    result = {
        "query": {"waterproof": True, "size_eu": SIZE, "in_stock": True, "max_price_try_exclusive": MAX_PRICE},
        "catalog_skus": len(db.products),
        "footwear_skus": len(footwear),
        "waterproof_footwear_models": len(wp_models),
        "matching_skus": len(matches),
        "cheapest_3": [{k: p[k] for k in ("sku", "name", "price_try", "stock_qty", "doc_id")} for p in matches[:3]],
        "all_matches": [{k: p[k] for k in ("sku", "name", "price_try", "stock_qty", "doc_id")} for p in matches],
        "not_waterproof_core_models": [d for d in ("PRD-001", "PRD-002", "PRD-003") if wp.get(d) is False],
    }
    out = ROOT / "final" / "uc3_ground_truth.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{result['matching_skus']} matching SKUs out of {result['catalog_skus']}; "
          f"{result['waterproof_footwear_models']} waterproof shoe models")
    for p in result["cheapest_3"]:
        print(f"  {p['sku']}  {p['name']}  {p['price_try']:.0f} TRY  stock {p['stock_qty']}  ({p['doc_id']})")
    print(f"wrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
