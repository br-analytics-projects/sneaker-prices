"""Run with: python -m pytest"""
import refresh_prices as rp

PRODUCT = {"sku": "CU1726-500", "avg_price": 300, "variants": [
    {"size": "6.5", "size_type": "us m", "lowest_ask": 210},
    {"size": "7", "size_type": "us m", "lowest_ask": 250},
    {"size": "8", "size_type": "us m", "lowest_ask": 0}]}
PAIR = {"style": "CU1726-500", "name": "Plum", "size": "7",
        "retail_price": "100", "value_2023": "366"}


def test_ignores_popular_product_with_wrong_style():
    assert rp.pick_product([{"sku": "XX0000-000"}, PRODUCT], "cu1726-500") is PRODUCT
    assert rp.pick_product([{"sku": "XX0000-000"}], "CU1726-500") is None


def test_style_listed_with_a_second_number():
    assert rp.pick_product([{"sku": "AA1111-111/CU1726-500"}], "CU1726-500")


def test_womens_and_mens_sizes_do_not_match():
    assert rp.parse_size("7Y") == rp.parse_size("7")
    assert rp.parse_size("7W") != rp.parse_size("7")
    assert rp.parse_size("8.5", "us w") == rp.parse_size("8.5W")


def test_uses_my_size():
    assert rp.get_price(PRODUCT, "7") == (250, "lowest ask, my size")


def test_no_ask_in_my_size_uses_a_backup_size():
    assert rp.get_price(PRODUCT, "8") == (210, "lowest ask, size 6.5")


def test_no_price_anywhere():
    empty = {"variants": [{"size": "7", "lowest_ask": 0}]}
    assert rp.get_price(empty, "7")[0] is None


def test_style_number_with_a_space():
    assert rp.pick_product([{"sku": "AH7767 101"}], "AH7767-101")


def test_typical_ask_when_my_sizes_are_missing():
    asks = [{"size": s, "lowest_ask": a} for s, a in (("9", 200), ("10", 230), ("11", 900))]
    assert rp.get_price({"variants": asks}, "7") == (230, "typical ask, other sizes")
    assert rp.get_price({"variants": asks[:2]}, "7")[0] is None


def test_few_listed_uses_last_sale_when_there_is_one():
    thin = {"id": "p", "variants": [{"id": "v", "size": "7", "lowest_ask": 966, "total_asks": 3}]}
    assert rp.get_price(thin, "7", lambda p, v: 293) == (293, "last sale, my size")
    assert rp.get_price(thin, "7", lambda p, v: None) == (966, "lowest ask, my size")


def test_failed_lookup_keeps_old_value_and_date():
    row = rp.refresh_pair(PAIR, None, [], "2027-01-04")
    assert (row["market_value"], row["priced_on"]) == ("366", "2023-03-04")
    assert row["status"].startswith("kept old value")


def test_big_move_is_flagged():
    cheap = {**PRODUCT, "variants": [{"size": "7", "lowest_ask": 90}]}
    assert rp.refresh_pair(PAIR, None, [cheap], "2027-01-04")["status"].startswith("check")
    assert rp.refresh_pair(PAIR, None, [PRODUCT], "2027-01-04")["status"] == "ok"


def test_feed_row_uses_dashboard_wording():
    pair = {**PAIR, "type": "Nike Dunk Low", "color": "Purple", "purchase_date": "2020-02-07", "size": "8W"}
    row = rp.feed_row(pair, {"market_value": 123, "priced_on": "2027-01-04", "price_basis": "x"}, "2027-01-04")
    assert list(row) == rp.FEED_COLUMNS
    assert row["Purchase Price"] == "100"
    assert row["Gain/Loss"] == 23
    assert row["Size"] == "U.S. Women's Size: 8W"
    assert row["Last Refreshed"] == "2027-01-04"
