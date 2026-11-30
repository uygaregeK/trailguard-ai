"""Generate the synthetic product catalog (W4, retrieval at scale). Owner: Dilara.

The instructor asked for a corpus of at least 10,000 chunks. Our 32 hand-written
documents give 172 section chunks, so this script adds a product catalog of the
size a real online store has: 1,640 product pages with 6 numbered clauses each
(9,840 chunks; 10,012 with the hand-written corpus).

Everything here is synthetic:
  * brands and product names are invented, so no real product gets made-up specs;
  * specs, sizes and SKUs are drawn from fixed ranges with a fixed seed, so the
    same command always writes the same files (R8);
  * no personal data (R10).

Each page follows the layout of the hand-written product pages (PRD-001..008)
and points to the store's real policies, so the catalog never contradicts them:
footwear and apparel -> POL-002, hygiene items -> POL-003, clearance -> POL-004,
poles -> WAR-005, GPS watches -> WAR-004, and so on.

    python src/generate_catalog.py            # writes data/corpus_catalog/CAT-0001.md ... CAT-1640.md
    python src/generate_catalog.py --check    # rebuild in memory and compare with the files on disk
"""

import argparse
import random
import re
import shutil
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
CATALOG_DIR = ROOT_DIR / "data" / "corpus_catalog"
CORPUS_DIR = ROOT_DIR / "data" / "corpus"

SEED = 42
N_PRODUCTS = 1640
FINAL_SALE_SHARE = 0.08  # share of products in clearance (discount above 40%, POL-004)

# Invented brands (name, SKU code). Checked not to be names of running-gear brands we know of.
BRANDS = [
    ("Vadi Outdoor", "VDO"), ("Kayalık", "KYL"), ("Toros Ridge", "TRR"), ("Kaçkar Gear", "KCK"),
    ("Zirve Lab", "ZRV"), ("Rüzgar Run", "RZG"), ("Akdağ", "AKD"), ("Ilgaz Works", "ILG"),
    ("Likya Trail", "LKY"), ("Munzur", "MNZ"), ("Nemrut Peak", "NMP"), ("Erciyes Line", "ERC"),
]

MODEL_WORDS = [
    "Atlas", "Boreas", "Cedar", "Dune", "Ember", "Falcon", "Granite", "Harbor", "Ivy", "Juniper",
    "Kestane", "Lynx", "Meltem", "Nomad", "Orkide", "Poyraz", "Quarry", "Rift", "Sedir", "Tundra",
    "Umbra", "Vista", "Wren", "Yamaç", "Zephyr", "Bora", "Çam", "Delta", "Efe", "Fırtına",
]

FOOTWEAR_SIZES = "EU 36–47 in whole and half sizes"
APPAREL_SIZES = "XS–XXL"

# Category definitions: label, family (decides the policies), share of the catalog.
CATEGORIES = [
    ("Trail Shoe", "footwear", 0.16), ("Road Shoe", "footwear", 0.10), ("Rain Jacket", "apparel", 0.07),
    ("Wind Jacket", "apparel", 0.05), ("Running Tights", "apparel", 0.06), ("Running Shorts", "apparel", 0.06),
    ("Base Layer", "apparel", 0.05), ("Running Cap", "apparel", 0.03), ("Running Gloves", "apparel", 0.03),
    ("Running Socks", "apparel", 0.05), ("Hydration Vest", "vest", 0.06), ("Running Belt", "vest", 0.03),
    ("Trekking Poles", "poles", 0.05), ("GPS Watch", "watch", 0.05), ("Heart-Rate Strap", "hygiene", 0.03),
    ("Soft Flask", "hygiene", 0.04), ("Headlamp", "equipment", 0.04), ("Water Bottle", "equipment", 0.04),
]

TERRAIN = ["rocky mountain trails", "muddy forest paths", "dry and dusty tracks", "mixed terrain",
           "technical alpine routes", "long ultra-distance races", "short fast training runs", "wet coastal trails"]
CLIMATE = ["cold and windy days", "spring showers", "mild autumn runs", "hot summer races", "winter training",
           "changeable mountain weather"]
COLORS = ["black", "graphite", "navy", "forest green", "orange", "red", "sand", "sky blue", "violet", "white"]


def pick(rng, options, n):
    return ", ".join(rng.sample(options, n))


def spec_table(rows):
    lines = ["| Spec | Value |", "| :--- | :--- |"]
    lines += [f"| {k} | {v} |" for k, v in rows]
    return "\n".join(lines)


def footwear(rng, label):
    road = label == "Road Shoe"
    drop = rng.choice([0, 4, 5, 6, 8, 10])
    lug = 0 if road else rng.choice([3, 3.5, 4, 5, 6])
    waterproof = (not road) and rng.random() < 0.25
    rows = [("Heel-to-toe drop", f"{drop} mm"),
            ("Lug depth", "flat road outsole" if road else f"{lug} mm"),
            ("Weight (EU 42)", f"about {rng.randrange(220, 340, 5)} g"),
            ("Stack height (heel)", f"{rng.randrange(24, 40)} mm"),
            ("Waterproof membrane", "Yes" if waterproof else "No")]
    use = rng.choice(["daily road training and races", "tempo runs and race day", "easy long runs on asphalt"]) if road \
        else rng.choice(TERRAIN)
    overview = rng.choice([
        f"A {'cushioned' if drop >= 6 else 'low-drop'} shoe built for {use}.",
        f"Made for {use}, with {'a waterproof upper' if waterproof else 'a breathable mesh upper'}.",
        f"A {rng.choice(['light', 'stable', 'grippy', 'responsive'])} {label.lower()} for {use}.",
    ])
    fit = rng.choice([
        "Runs true to size for most customers.",
        "Many customers go up half a size compared with their usual size.",
        "The toe box is narrow; customers with wide feet often go up half a size.",
        "The toe box is roomy; most customers keep their usual size.",
    ]) + " Use the size guide in `PRD-009`."
    returns = "Indoor try-on only (`POL-002`); first size exchange free (`POL-005`)."
    warranty = "Manufacturing defects within 2 years: `WAR-001`."
    return overview, rows, FOOTWEAR_SIZES, fit, returns, warranty


def apparel(rng, label):
    fabric = rng.choice(["recycled polyester", "merino wool blend", "nylon ripstop", "polyamide and elastane",
                         "lightweight polyester mesh"])
    rows = [("Main fabric", fabric), ("Weight (size M)", f"about {rng.randrange(40, 420, 10)} g"),
            ("Reflective details", rng.choice(["Yes", "No"])), ("Care", rng.choice(["machine wash 30 °C", "hand wash cold"]))]
    if "Jacket" in label:
        rows.append(("Water column", f"{rng.choice([5000, 10000, 15000, 20000])} mm" if "Rain" in label else "not waterproof"))
        rows.append(("Packed size", f"about {rng.randrange(8, 20)} × {rng.randrange(6, 14)} cm"))
    sizes = "EU 36–47 in pairs of sizes (36–38, 39–41, 42–44, 45–47)" if "Socks" in label else \
        "S/M and L/XL" if label in ("Running Cap", "Running Gloves") else APPAREL_SIZES
    overview = rng.choice([
        f"A {label.lower()} in {fabric} for {rng.choice(CLIMATE)}.",
        f"Designed for {rng.choice(CLIMATE)} and {rng.choice(TERRAIN)}.",
        f"A {rng.choice(['minimal', 'warm', 'breathable', 'packable', 'durable'])} {label.lower()} for runners who want {rng.choice(['low weight', 'comfort on long runs', 'protection from the wind', 'quick drying'])}.",
    ])
    fit = rng.choice(["Regular fit; choose your usual size.", "Slim fit; between sizes, choose the larger one.",
                      "Relaxed fit with room for a layer underneath."]) + " Use the sizing guide in `PRD-010`."
    returns = "Indoor try-on only, unworn outdoors and with tags (`POL-002`); first size exchange free (`POL-005`)."
    warranty = "Manufacturing defects within 2 years: `WAR-001`."
    return overview, rows, sizes, fit, returns, warranty


def vest(rng, label):
    litres = rng.choice([1, 2, 3, 5, 8, 10, 12, 15]) if label == "Hydration Vest" else rng.choice([0.5, 1, 1.5])
    rows = [("Capacity", f"{litres} L"), ("Weight (size M)", f"about {rng.randrange(60, 320, 10)} g"),
            ("Flask pockets", str(rng.choice([0, 2, 4]))), ("Pole holder", rng.choice(["Yes", "No"]))]
    overview = f"A {litres} L {label.lower()} for {rng.choice(TERRAIN)}."
    fit = "Choose the size by chest measurement; see `PRD-010`." if label == "Hydration Vest" else \
        "Adjustable waist from 65 to 110 cm; one size."
    sizes = APPAREL_SIZES if label == "Hydration Vest" else "One size"
    returns = "Returnable within 30 days if unused (`POL-001`). Soft flasks sold with it follow `POL-003`."
    warranty = "Manufacturing defects within 2 years: `WAR-001`."
    return overview, rows, sizes, fit, returns, warranty


def poles(rng, label):
    material = rng.choice(["carbon", "aluminium"])
    rows = [("Material", material), ("Weight (pair)", f"about {rng.randrange(260, 560, 10)} g"),
            ("Folding system", rng.choice(["3-section Z-fold", "4-section Z-fold", "telescopic"])),
            ("Grip", rng.choice(["cork", "foam", "rubber"]))]
    overview = f"{material.capitalize()} poles for {rng.choice(TERRAIN)}."
    fit = "Choose the length so your elbow is at about 90° with the tip on the ground."
    sizes = ", ".join(f"{n} cm" for n in rng.sample([100, 105, 110, 115, 120, 125, 130], 4))
    returns = "Returnable within 30 days if unused (`POL-001`). Poles that arrive damaged are a defective-on-arrival claim (`POL-006`)."
    warranty = "Breaks without a fall are covered; breaks from falls are not (`WAR-005`)."
    return overview, rows, sizes, fit, returns, warranty


def watch(rng, label):
    rows = [("Battery (GPS mode)", f"up to {rng.randrange(18, 90)} h"),
            ("Battery (smartwatch mode)", f"up to {rng.randrange(7, 30)} days"),
            ("Water rating", rng.choice(["5 ATM", "10 ATM"])), ("Maps", rng.choice(["Yes", "No"])),
            ("Weight", f"about {rng.randrange(35, 80)} g")]
    overview = rng.choice(["A GPS watch for trail runners who need long battery life.",
                           "A light GPS watch with heart-rate and route navigation.",
                           "A training watch with GPS, altimeter and heart-rate tracking."])
    fit = "Strap fits wrists of 130–210 mm."
    returns = "Once paired or activated, not returnable for change of mind (`POL-003`). Faulty on arrival: report within 7 days (`POL-006`)."
    warranty = "Hardware faults later: manufacturer warranty route (`WAR-004`)."
    return overview, rows, "One size", fit, returns, warranty


def hygiene(rng, label):
    if label == "Soft Flask":
        ml = rng.choice([150, 250, 350, 500, 600])
        rows = [("Volume", f"{ml} ml"), ("Material", "food-grade TPU"), ("Cap", rng.choice(["bite valve", "push-pull"]))]
        overview = f"A {ml} ml soft flask that fits most vest pockets."
        fit = "Fits flask pockets of hydration vests; check the vest's pocket size."
        sizes = "One size"
    else:
        rows = [("Battery", f"about {rng.randrange(6, 18)} months (CR2032)"),
                ("Connection", "Bluetooth and ANT+"), ("Water rating", "3 ATM")]
        overview = "A chest strap that measures heart rate more accurately than a wrist sensor."
        fit = "Adjustable strap for chest sizes 60–110 cm."
        sizes = "One size"
    returns = "Hygiene seal: once opened or used, not returnable for change of mind (`POL-003`). Faulty on arrival: report within 7 days (`POL-006`)."
    return overview, rows, sizes, fit, returns, ""


def equipment(rng, label):
    if label == "Headlamp":
        rows = [("Max brightness", f"{rng.choice([300, 450, 600, 900, 1200])} lumens"),
                ("Battery", rng.choice(["rechargeable USB-C", "3 × AAA"])),
                ("Burn time (low)", f"up to {rng.randrange(20, 120)} h"), ("Weight", f"about {rng.randrange(50, 120)} g")]
        overview = "A headlamp for night runs and races that start before sunrise."
    else:
        rows = [("Volume", f"{rng.choice([500, 600, 750, 1000])} ml"),
                ("Material", rng.choice(["BPA-free plastic", "stainless steel"])), ("Insulated", rng.choice(["Yes", "No"]))]
        overview = "A bottle for runs where a vest is not needed."
    fit = "No size to choose."
    returns = "Returnable within 30 days if unused (`POL-001`). Faulty on arrival: report within 7 days (`POL-006`)."
    return overview, rows, "One size", fit, returns, ""


FAMILY = {"footwear": footwear, "apparel": apparel, "vest": vest, "poles": poles, "watch": watch,
          "hygiene": hygiene, "equipment": equipment}


def sku_pattern(brand_code, model, version, sizes):
    model_code = re.sub(r"[^A-Z]", "", model.upper().translate(str.maketrans("ÇĞİÖŞÜ", "CGIOSU")))[:4]
    suffix = "-<size>" if sizes != "One size" else ""
    return f"`SKU-{brand_code}-{model_code}{version}{suffix}`"


def build_catalog(seed=SEED, n=N_PRODUCTS):
    """Return [(file name, text)] for the whole catalog."""
    rng = random.Random(seed)
    labels = [c for c in CATEGORIES for _ in range(round(c[2] * n))]
    while len(labels) < n:
        labels.append(CATEGORIES[0])
    labels = labels[:n]
    rng.shuffle(labels)

    used, files = set(), []
    for i, (label, family, _) in enumerate(labels, start=1):
        while True:
            brand, code = rng.choice(BRANDS)
            model, version = rng.choice(MODEL_WORDS), rng.randint(1, 9)
            if (brand, model, version) not in used:  # unique name, so SKU patterns never collide
                used.add((brand, model, version))
                break
        overview, rows, sizes, fit, returns, warranty = FAMILY[family](rng, label)
        colors = pick(rng, COLORS, rng.randint(1, 3))
        final_sale = rng.random() < FINAL_SALE_SHARE
        doc_id = f"CAT-{i:04d}"
        title = f"{brand} {model} {version} ({label})"
        stock = "Current stock and price come from the product database, not from this page. We do not publish restock dates."
        returns_and_warranty = f"{returns} {warranty}".strip()
        if final_sale:
            stock += f" This item is in clearance at {rng.choice([45, 50, 55, 60])}% off and marked `FINAL-SALE`."
            # POL-004: no change-of-mind return or exchange; defective on arrival and warranty still apply
            returns = "`FINAL-SALE`: no return or exchange for change of mind (`POL-004`). Defective on arrival: report within 7 days (`POL-006`)."
        returns_and_warranty = f"{returns} {warranty}".strip()
        text = f"""---
doc_id: {doc_id}
title: {title}
category: product
source: "synthetic catalog generated by src/generate_catalog.py (seed {seed}); invented brand, illustrative specifications"
version: "1.0"
effective_date: "2026-01-01"
access_level: public
---

# {brand} {model} {version}

## §1 Overview
{overview}

## §2 Specifications
{spec_table(rows)}

## §3 Sizes and SKUs
{sizes}. Colors: {colors}. SKU pattern: {sku_pattern(code, model, version, sizes)}.

## §4 Fit and use notes
{fit}

## §5 Stock and price
{stock}

## §6 Returns and warranty
{returns_and_warranty}
"""
        files.append((f"{doc_id}.md", text))
    return files


def check_references(files):
    """Every doc ID a catalog page points to must exist in the hand-written corpus."""
    known = {p.stem for p in CORPUS_DIR.glob("*.md")}
    missing = set()
    for _, text in files:
        for ref in re.findall(r"`((?:POL|WAR|SHP|PRD|SOP)-\d{3})`", text):
            if ref not in known:
                missing.add(ref)
    return missing


def main():
    parser = argparse.ArgumentParser(description="Generate the synthetic product catalog")
    parser.add_argument("--check", action="store_true", help="Compare a fresh build with the files on disk")
    args = parser.parse_args()

    files = build_catalog()
    missing = check_references(files)
    if missing:
        sys.exit(f"Catalog points to documents that do not exist: {sorted(missing)}")

    if args.check:
        on_disk = {p.name: p.read_text(encoding="utf-8") for p in CATALOG_DIR.glob("CAT-*.md")}
        fresh = dict(files)
        same = on_disk == fresh
        print(f"{len(on_disk)} files on disk, {len(fresh)} in a fresh build: {'identical' if same else 'DIFFERENT'}")
        sys.exit(0 if same else 1)

    if CATALOG_DIR.exists():
        shutil.rmtree(CATALOG_DIR)
    CATALOG_DIR.mkdir(parents=True)
    for name, text in files:
        (CATALOG_DIR / name).write_text(text, encoding="utf-8")
    words = sum(len(t.split("\n---\n", 1)[1].split()) for _, t in files)
    print(f"Wrote {len(files)} product pages to {CATALOG_DIR.relative_to(ROOT_DIR)} ({words:,} words); all policy references exist.")


if __name__ == "__main__":
    main()
