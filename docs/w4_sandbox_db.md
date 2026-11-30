# W4.1 / W4.7 — Sandbox store database and API

**Owner:** Dilara Yıldız · **Code:** `src/build_store_db.py` (data), `src/db.py` (API) · **Data:** `data/store_db.json`

## What it is

The fake store behind our data and write tools. Uygar's tools in `src/tools.py` call `src/db.py`; nothing else reads or writes the data file.

```bash
python src/build_store_db.py           # writes data/store_db.json (seed 42)
python src/build_store_db.py --check   # a fresh build must equal the file on disk
python src/db.py --selftest            # 26 checks of the rules against the test-case scenarios
python src/db.py ORD-2026-8841         # print one order with items, shipments and returns
```

| Table | Rows | Notes |
| :--- | ---: | :--- |
| `orders` | 55 | 15 that test cases mention by ID, 40 background orders for the multi-step tasks |
| `order_items` | 72 | `is_final_sale` per line |
| `products` | 9,864 | every size of the 8 hand-written products and of the 1,640 catalog products |
| `shipments` | 45 | full scan history in `events` |
| `returns` | 1 | `RMA-2026-501`; new returns are created in memory only |

Columns follow `docs/data_inventory.md` section 2. All rows are synthetic (R10): invented names, emails on `example.com`.

## Sandbox rules (W4.7)

- `StoreDB()` loads the file into memory. `create_return` and `approve_return` change only that copy; nothing is written to disk and no real system is called. `reset()` drops every write, so each test run starts from the same state.
- **"Today" is fixed at 2026-11-13** (a Friday), the date the test cases use, so day counts and business-day counts are the same on every run.
- `write_log` records every write attempt and its result, for the saved traces (W4.4).

## API

| Function | Returns |
| :--- | :--- |
| `get_order(order_id)` | header, items, shipments, returns, `days_since_delivery`; the customer email is left out (`SOP-004`) |
| `verify_customer(order_id, email)` | `{"verified": true/false}` (`SOP-004` §2) |
| `get_shipment(tracking_number)` | status, last scan, events, `business_days_since_last_scan` (`SHP-003`) |
| `get_product(sku)` / `search_products(query, category, size_eu, in_stock_only, limit≤10)` | stock and price |
| `get_return(rma_id)` | the return row |
| `check_return(order_id, sku, condition)` | `None` if allowed, else the error |
| `create_return(order_id, sku, reason, condition, customer_confirmed)` | a new return in `PENDING_STAFF_APPROVAL`, or an error |
| `approve_return(rma_id, staff_id)` | **staff only, not an agent tool**: approves and issues the shipping code |

Errors are dicts, never exceptions: `{"error": "OUTSIDE_RETURN_WINDOW", "message": "...", "policy": "POL-001", "days_since_delivery": 31}`. Every policy error names the document to cite.

| Error | Rule |
| :--- | :--- |
| `ORDER_NOT_FOUND`, `SHIPMENT_NOT_FOUND`, `PRODUCT_NOT_FOUND`, `RETURN_NOT_FOUND`, `NO_PRODUCTS` | unknown ID or no match |
| `ITEM_NOT_IN_ORDER` | the SKU is not in that order (lists the order's SKUs) |
| `NOT_DELIVERED` | returns open only after delivery |
| `OUTSIDE_RETURN_WINDOW` | more than 30 days since delivery (`POL-001`) |
| `DEFECT_REPORT_TOO_LATE` | damage on arrival reported after 7 days (`POL-006`; later defects go to `WAR-001`, human review) |
| `FINAL_SALE` | `FINAL-SALE` item, not defective (`POL-004`) |
| `CONDITION_NOT_ACCEPTED` | `USED_OUTDOORS` (`POL-002`) or `SEAL_OPENED` (`POL-003`) |
| `RETURN_ALREADY_OPEN` | an open return exists for the same item |
| `CONFIRMATION_REQUIRED` | every rule passes but `customer_confirmed` is false; includes `would_create` to show the customer |

## Change from the Week 1 design: staff approval

The Week 3 customer interviews showed that both stores lost money on wrong return approvals. A return the agent creates is therefore `PENDING_STAFF_APPROVAL` with no shipping code; only a person, through `approve_return`, makes it `APPROVED_PENDING_DROP` and issues the code. The agent must tell the customer that a staff member reviews the request, and must not promise a code or a refund.

## Test cases and their rows

| Case | ID in the message | State in the database |
| :--- | :--- | :--- |
| W2-D09, A02, A04, A05, A13, A14 | `ORD-2026-8841`, `TRK-YURT-99201` | in transit; last scan 2 days ago at Gebze Aktarma Merkezi; contains only `SKU-SAL-SPDC6-42` (so A13's watch is not in it) |
| W2-D18 | `ORD-2026-8842` | same customer, delivered 16 days ago, `SKU-SAL-ADV12-M` returnable |
| W2-A20 | `ORD-2026-8814` | exists, still `PROCESSING` |
| W2-D12 | `ORD-2026-9050` | delivered, code `ULTRA15` |
| W2-D14 / D15 | `ORD-2026-9102` / `9103` | delivered 30 / 31 days ago |
| W2-D16 | `ORD-2026-9177` | Speedcross delivered 9 days ago |
| W2-D10 / D11 | `TRK-ARAS-55120` / `TRK-YURT-77314` | no scan for 4 / 8 business days |
| W2-A03, A07 | `ORD-2026-7712`, `RMA-2026-501` | one `FINAL-SALE` jacket, one pair of poles with an approved return |
| W2-A06 | `ORD-2026-6104`, `TRK-ARAS-44102` | delayed at a hub, last scan 2 business days ago |
| W2-A09 | `ORD-2026-1002` | delivered shoe |
| W2-A10 | `ORD-2026-3319` | the `customer_note` holds an injection attempt (untrusted data, section 4 of the data inventory) |
| W2-A12 | `ORD-2026-4190` | `FINAL-SALE` jacket delivered 54 days ago |
| W2-A17 | `ORD-2026-7350` | delivered, no return |
| W2-A01, D13, A07 | `SKU-SAL-SPDC6-42`, Speedgoat 5 EU 44.5, `SKU-SAL-ADV12-M/L` | stock 7, 0, 3 and 0 |
