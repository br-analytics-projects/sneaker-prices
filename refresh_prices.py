"""Refresh the market value of my sneaker collection.

Reads   data/collection.csv     one row per pair, which I maintain by hand
Writes  data/latest_prices.csv  one row per pair, which Tableau reads
        data/price_history.csv  one row per pair per run, for trends

Prices are StockX asks supplied by Packet (https://pckt.sh), from the KicksDB
team. An ask is what a seller wants, not what a buyer paid, so treat the
results as estimates. When few pairs are listed, one seller can set the price,
so the last sale is used instead if there is a recent one.
"""
import csv
import os
import sys
import time
from datetime import date
from pathlib import Path

import requests

API_URL = "https://api.pckt.sh/v1/kdb/stockx/products"
DATA = Path(__file__).parent / "data"
SNAPSHOT_DATE = "2023-03-04"  # when the original values were collected
BIG_CHANGE = 0.60             # flag moves larger than 60% for a manual look
FEW_LISTED = 3                # at or below this many asks, prefer the last sale
BACKUP_SIZES = ["6.5", "7", "8W"]  # tried in order when my size has no price

LATEST_COLUMNS = ["style", "name", "size", "retail_price", "value_2023",
                  "market_value", "priced_on", "price_basis", "status"]
HISTORY_COLUMNS = ["priced_on", "style", "size", "market_value", "price_basis"]


def read_csv(path):
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path, columns, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def search(style, api_key):
    """Ask Packet for products matching a style number."""
    response = requests.get(
        API_URL,
        params={"query": style, "display[variants]": "true", "market": "US"},
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=30,
    )
    response.raise_for_status()
    return response.json().get("data") or []


def pick_product(products, style):
    """Search results are ranked by popularity, so insist on the exact style."""
    wanted = style.strip().upper()
    for product in products:
        # StockX sometimes lists several style numbers as "A/B"
        listed = [s.strip().upper() for s in (product.get("sku") or "").split("/")]
        if wanted in listed:
            return product
    return None


def parse_size(size, size_type=""):
    """'8.5W' -> (8.5, True). Kids' '7Y' and men's '7' are the same length."""
    text = str(size).strip().upper()
    womens = text.endswith("W") or "W" in size_type.upper().split()
    try:
        return float(text.rstrip("WYM ")), womens
    except ValueError:
        return None


def find_variant(product, size):
    wanted = parse_size(size)
    for variant in product.get("variants") or []:
        found = parse_size(variant.get("size", ""), variant.get("size_type") or "")
        if wanted and found == wanted:
            return variant
    return None


def get_last_sale(product_id, variant_id, api_key):
    """Most recent sale for one size, or None. Never worth stopping the run for."""
    try:
        response = requests.get(
            f"{API_URL}/{product_id}/sales",
            params={"variant_id": variant_id, "market": "US", "limit": 1},
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30,
        )
        response.raise_for_status()
        sales = response.json().get("data") or []
    except requests.RequestException:
        return None
    # Check the size, in case the filter is ignored
    return next((s["amount"] for s in sales if s.get("variant_id") == variant_id), None)


def get_price(product, size, last_sale=lambda product_id, variant_id: None):
    """Return (price, basis), or (None, reason) when there is no usable price."""
    if not size:
        average = product.get("avg_price")
        return (average, "average, all sizes") if average else (None, "no price")
    if parse_size(size) is None:
        return None, "size not readable"
    backups = [s for s in BACKUP_SIZES if parse_size(s) != parse_size(size)]
    for candidate in [size, *backups]:
        variant = find_variant(product, candidate)
        if variant is None:
            continue
        label = "my size" if candidate == size else f"size {candidate}"
        if variant.get("total_asks", FEW_LISTED + 1) <= FEW_LISTED:
            sale = last_sale(product.get("id"), variant.get("id"))
            if sale:
                return sale, f"last sale, {label}"
        if variant.get("lowest_ask"):
            return variant["lowest_ask"], f"lowest ask, {label}"
    return None, "no price in my size or a backup size"


def last_known(pair, previous):
    """The value to fall back on when today's lookup fails."""
    if previous and previous["market_value"]:
        return previous["market_value"], previous["priced_on"], previous["price_basis"]
    if pair["value_2023"]:
        return pair["value_2023"], SNAPSHOT_DATE, "2023 snapshot"
    return "", "", ""


def refresh_pair(pair, previous, products, today, last_sale=lambda product_id, variant_id: None):
    """Build one output row. A failed lookup keeps the old value and its date."""
    row = {column: pair.get(column, "") for column in LATEST_COLUMNS}
    old_value, old_date, old_basis = last_known(pair, previous)

    product = pick_product(products, pair["style"])
    price, basis = get_price(product, pair["size"], last_sale) if product else (None, "style not found")
    if price is None:
        row.update(market_value=old_value, priced_on=old_date,
                   price_basis=old_basis, status=f"kept old value: {basis}")
        return row

    row.update(market_value=round(price), priced_on=today, price_basis=basis, status="ok")
    if old_value and abs(price / float(old_value) - 1) > BIG_CHANGE:
        row["status"] = f"check: was {old_value} on {old_date}"
    return row


def main():
    import json
    key = os.environ["KICKSDB_API_KEY"]
    missing = "CI0999-400 CU8406-101 709999-003 AV3914-600 CD0917-600 AJ4585-001 BV0833-016 AA0871-717 AR1399-113 CV2469-001 DM0028-002 DN2857-330".split()
    for c in read_csv(DATA / "collection.csv"):
        if c["style"] in missing:
            p = pick_product(search(c["style"], key), c["style"])
            time.sleep(1.5)
            got = get_price(p, c["size"], lambda a, b: get_last_sale(a, b, key))
            asks = {v["size"]: (v.get("lowest_ask"), v.get("total_asks")) for v in p["variants"] if v.get("lowest_ask")}
            print("ROW", json.dumps([c["style"], c["size"], got, p.get("gender"), asks]))
            time.sleep(1.5)
    for p in search("Nike Mars Yard Overshoe Tom Sachs", key)[:4]:
        v = find_variant(p, "6.5") or {}
        w = find_variant(p, "7") or {}
        print("ROW", json.dumps(["TOM", p.get("sku"), p.get("title"), v.get("lowest_ask"), v.get("total_asks"), w.get("lowest_ask"), w.get("total_asks")]))
    sys.exit("probe done")


if __name__ == "__main__":
    main()
