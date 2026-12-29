"""Refresh the market value of my sneaker collection.

Reads   data/collection.csv     one row per pair, which I maintain by hand
Writes  data/latest_prices.csv  one row per pair, which Tableau reads
        data/price_history.csv  one row per pair per run, for trends

Prices are StockX asks supplied by Packet (https://pckt.sh), from the KicksDB
team. An ask is what a seller wants, not what a buyer paid, so treat the
results as estimates.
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

LATEST_COLUMNS = ["style", "name", "size", "purchase_price", "value_2023",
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


def get_price(product, size):
    """Return (price, basis), or (None, reason) when there is no usable price."""
    if not size:
        average = product.get("avg_price")
        return (average, "average, all sizes") if average else (None, "no price")
    wanted = parse_size(size)
    if wanted is None:
        return None, "size not readable"
    for variant in product.get("variants") or []:
        if parse_size(variant.get("size", ""), variant.get("size_type") or "") == wanted:
            ask = variant.get("lowest_ask")
            return (ask, "lowest ask, my size") if ask else (None, "no asks in my size")
    return None, "size not listed"


def last_known(pair, previous):
    """The value to fall back on when today's lookup fails."""
    if previous and previous["market_value"]:
        return previous["market_value"], previous["priced_on"], previous["price_basis"]
    if pair["value_2023"]:
        return pair["value_2023"], SNAPSHOT_DATE, "2023 snapshot"
    return "", "", ""


def refresh_pair(pair, previous, products, today):
    """Build one output row. A failed lookup keeps the old value and its date."""
    row = {column: pair.get(column, "") for column in LATEST_COLUMNS}
    old_value, old_date, old_basis = last_known(pair, previous)

    product = pick_product(products, pair["style"])
    price, basis = get_price(product, pair["size"]) if product else (None, "style not found")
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
    h = {"Authorization": f"Bearer {os.environ['KICKSDB_API_KEY']}"}
    for c in read_csv(DATA / "collection.csv"):
        r = requests.get(API_URL, headers=h, timeout=30, params={"query": c["style"], "display[variants]": "true", "display[traits]": "true", "market": "US"})
        if r.status_code != 200:
            print("ROW", json.dumps({"style": c["style"], "err": r.status_code})); continue
        p = pick_product(r.json().get("data") or [], c["style"])
        out = {"style": c["style"], "size": c["size"], "found": bool(p)}
        if p:
            v = [x for x in p.get("variants") or [] if parse_size(x.get("size", ""), x.get("size_type") or "") == parse_size(c["size"])]
            out.update(title=p.get("title"), traits=p.get("traits"), min=p.get("min_price"), avg=p.get("avg_price"),
                       v=[{k: x.get(k) for k in ("id", "size", "size_type", "lowest_ask", "total_asks", "sales_count_60_days")} for x in v], sizes=[x.get("size") for x in p.get("variants") or []] if not v else None)
            if v and (v[0].get("total_asks") or 0) <= 5:
                q = requests.get(f"{API_URL}/{p['id']}/sales", headers=h, timeout=30, params={"market": "US", "limit": 3, "variant_id": v[0]["id"]})
                out["sales"] = [(d.get("variant_id") == v[0]["id"], d.get("amount"), d.get("created_at", "")[:10]) for d in q.json().get("data") or []] if q.status_code == 200 else q.status_code
        print("ROW", json.dumps(out))
        time.sleep(0.4)
    sys.exit("probe done")


if __name__ == "__main__":
    main()
