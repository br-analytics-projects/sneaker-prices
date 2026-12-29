"""Run with: python -m pytest"""
import refresh_prices as rp

PRODUCT = {"sku": "CU1726-500", "avg_price": 300, "variants": [
    {"size": "6.5", "size_type": "us m", "lowest_ask": 210},
    {"size": "7", "size_type": "us m", "lowest_ask": 250},
    {"size": "8", "size_type": "us m", "lowest_ask": 0}]}
PAIR = {"style": "CU1726-500", "name": "Plum", "size": "7",
        "purchase_price": "100", "value_2023": "366"}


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


def test_zero_ask_is_not_a_price():
    assert rp.get_price(PRODUCT, "8") == (None, "no asks in my size")


def test_failed_lookup_keeps_old_value_and_date():
    row = rp.refresh_pair(PAIR, None, [], "2027-01-04")
    assert (row["market_value"], row["priced_on"]) == ("366", "2023-03-04")
    assert row["status"].startswith("kept old value")


def test_big_move_is_flagged():
    cheap = {**PRODUCT, "variants": [{"size": "7", "lowest_ask": 90}]}
    assert rp.refresh_pair(PAIR, None, [cheap], "2027-01-04")["status"].startswith("check")
    assert rp.refresh_pair(PAIR, None, [PRODUCT], "2027-01-04")["status"] == "ok"
