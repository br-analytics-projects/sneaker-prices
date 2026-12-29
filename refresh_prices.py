"""Refresh the market value of my sneaker collection.

Reads   data/collection.csv     one row per pair, which I maintain by hand
Writes  data/latest_prices.csv  one row per pair, which Tableau reads
        data/price_history.csv  one row per pair per run, for trends
        data/tableau_feed.csv   what the dashboards read, with their field names

Prices are StockX asks supplied by Packet (https://pckt.sh), from the KicksDB
team. An ask is what a seller wants, not what a buyer paid, so treat the
results as estimates. When few pairs are listed, one seller can set the price,
so the last sale is used instead if there is a recent one.
"""
import csv
import os
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

API_URL = "https://api.pckt.sh/v1/kdb/stockx/products"
DATA = Path(__file__).parent / "data"
SNAPSHOT_DATE = "2023-03-04"  # when the original values were collected
BIG_CHANGE = 0.60             # flag moves larger than 60% for a manual look
FEW_LISTED = 3                # at or below this many asks, prefer the last sale
MIN_SIZES = 3                 # sizes with asks needed for a typical price
BACKUP_SIZES = ["6.5", "7", "8W"]  # tried in order when my size has no price

LATEST_COLUMNS = ["style", "name", "size", "retail_price", "value_2023",
                  "market_value", "priced_on", "price_basis", "status"]
# The first nine match the original spreadsheet exactly. Renaming one breaks the dashboards.
FEED_COLUMNS = ["Type", "Name", "Color", "Style", "Size", "Purchase Date", "Purchase Price",
                "Market Value", "Gain/Loss", "Last Refreshed"]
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
    wanted = style.strip().upper().replace(" ", "-")
    for product in products:
        # StockX sometimes lists several style numbers as "A/B"
        listed = [s.strip().upper().replace(" ", "-") for s in (product.get("sku") or "").split("/")]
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
        few_listed = variant.get("total_asks", FEW_LISTED + 1) <= FEW_LISTED
        if few_listed:
            sale = last_sale(product.get("id"), variant.get("id"))
            if sale:
                return sale, f"last sale, {label}"
        # One or two sellers in a size I don't own say little about my pair
        if variant.get("lowest_ask") and not (few_listed and candidate != size):
            return variant["lowest_ask"], f"lowest ask, {label}"
    asks = [v["lowest_ask"] for v in product.get("variants") or [] if v.get("lowest_ask")]
    if len(asks) >= MIN_SIZES:
        return statistics.median(asks), "typical ask, other sizes"
    return None, "too few listed in any size"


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


def size_label(size):
    """'8.5W' -> "U.S. Women's Size: 8.5W", the wording the dashboards show."""
    kind = {"W": "Women's Size", "Y": "Grade School Sizes"}.get(size[-1:].upper(), "Men's Size")
    return f"U.S. {kind}: {size}"


def feed_row(pair, row, refreshed_on):
    """Join a pair's own details to its price, using the dashboards' field names."""
    return {
        "Type": pair["type"], "Name": pair["name"], "Color": pair["color"],
        "Style": pair["style"], "Size": size_label(pair["size"]),
        "Purchase Date": pair["purchase_date"],
        "Purchase Price": pair["retail_price"],  # retail, shown under the original name
        "Market Value": row["market_value"],
        "Gain/Loss": int(row["market_value"]) - int(pair["retail_price"]),
        "Last Refreshed": refreshed_on,  # date of this run, the same on every row
    }


def main():
    api_key = os.environ.get("KICKSDB_API_KEY")
    if not api_key:
        sys.exit("Set KICKSDB_API_KEY first. See README.md.")

    # GitHub runs on UTC, which is already tomorrow on a Pacific evening
    today = datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()
    collection = read_csv(DATA / "collection.csv")
    previous = {(r["style"], r["size"]): r for r in read_csv(DATA / "latest_prices.csv")}

    latest = []
    for pair in collection:
        try:
            products = search(pair["style"], api_key)
        except requests.HTTPError as error:
            # A bad key or used-up credits will fail for every pair, so stop here
            if error.response.status_code in (401, 403, 426, 429):
                sys.exit(f"Packet refused the request: {error}. No files were changed.")
            products = []
        except requests.RequestException:
            products = []
        row = refresh_pair(pair, previous.get((pair["style"], pair["size"])), products, today,
                           lambda product_id, variant_id: get_last_sale(product_id, variant_id, api_key))
        latest.append(row)
        print(f"{row['style']:<12} {str(row['market_value']):>6}  {row['status']}")
        time.sleep(0.5)

    fresh = [row for row in latest if row["priced_on"] == today]
    print(f"\n{len(fresh)} of {len(latest)} pairs priced today")
    if len(fresh) < len(latest) / 2:
        sys.exit("Fewer than half the pairs were priced, so no files were changed.")

    # Drop rows already written today so a second run does not double count
    history = [r for r in read_csv(DATA / "price_history.csv") if r["priced_on"] != today]
    history += [{column: row[column] for column in HISTORY_COLUMNS} for row in fresh]
    write_csv(DATA / "latest_prices.csv", LATEST_COLUMNS, latest)
    write_csv(DATA / "price_history.csv", HISTORY_COLUMNS, history)
    write_csv(DATA / "tableau_feed.csv", FEED_COLUMNS,
              [feed_row(pair, row, today) for pair, row in zip(collection, latest)])


if __name__ == "__main__":
    main()
