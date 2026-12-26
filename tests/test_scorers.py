import pytest

from agent_harness import scorers
from agent_harness.page import read_page
from agent_harness.scorers import (
    evidence_in_text,
    names_variant,
    price_in_text,
    same_phone,
    score,
    stockout_phrase,
    taka_prices,
    variants_in,
    within_deviation,
)

PHONE = "Samsung Galaxy A56 5G"
HEAD = "<h1>Samsung Galaxy A56 5G (8GB/256GB)</h1>"
SHOP = HEAD + "<p>Price: ৳47,999</p><p>In stock</p>"


def test_price_formats():
    assert price_in_text(124999, "now ৳1,24,999 only")      # South Asian grouping
    assert price_in_text(124999, "Tk 124,999")              # western grouping
    assert price_in_text(19500, "দাম: ৳১৯,৫০০")              # Bangla digits
    assert price_in_text(9999, "Now ৳9999")
    assert not price_in_text(9999, "৳19,999")               # part of a bigger number
    assert not price_in_text(4400, "৳44,000")
    assert not price_in_text(None, "৳1")


def test_evidence_is_verbatim_and_visible():
    assert evidence_in_text("Price:  ৳47,999", "Samsung Price: ৳47,999 In stock")
    assert not evidence_in_text("", "anything")
    assert not evidence_in_text("Price ৳1", "Price: ৳47,999")


def test_stockout_phrases():
    assert stockout_phrase("স্টক আউট") == "স্টক আউট"
    assert stockout_phrase("Sold Out!") == "sold out"
    for text in ("In stock", "Not out of stock.", "never sold out", "স্টক আউট নয়"):
        assert stockout_phrase(text) is None, text
    assert stockout_phrase("Not out of stock here, but sold out online") == "sold out"


def test_deviation():
    assert within_deviation(10000, 12000)
    assert not within_deviation(1, 89999)
    assert within_deviation(5000, None)


@pytest.mark.parametrize("asked, heading", [
    ("Samsung Galaxy A56 5G", "Samsung Galaxy A56 5G (8GB/256GB)"),
    ("Samsung Galaxy A56 5G", "Galaxy A56 5G 8/256"),
    ("Samsung Galaxy S24+", "Samsung Galaxy S24 Plus 12GB/256GB"),
    ("Nothing Phone (2a)", "Nothing Phone (2a) 8/128"),
    ("OnePlus 12", "OnePlus 12 16GB/512GB Black"),
    ("Redmi Note 13 Pro+ 5G", "Redmi Note 13 Pro+ 5G 12/512"),
    ("Google Pixel 9", "Google Pixel 9 দাম"),
])
def test_the_same_phone(asked, heading):
    assert same_phone(asked, heading)


@pytest.mark.parametrize("asked, heading", [
    ("Samsung Galaxy A15 4G", "Samsung Galaxy A15 5G"),
    ("Samsung Galaxy A15", "Samsung Galaxy A15 5G"),
    ("Samsung Galaxy A15 5G", "Samsung Galaxy A15"),
    ("Samsung Galaxy A15 4G", "Samsung Galaxy A15 4G / 5G - choose variant"),
    ("Samsung Galaxy S24", "Samsung Galaxy S24+"),
    ("Samsung Galaxy S24", "Samsung Galaxy S24 FE"),
    ("Google Pixel 9 Pro", "Google Pixel 9 Pro XL"),
    ("Google Pixel 9 Pro", "Google Pixel 9 Pro Fold"),
    ("OnePlus 12", "OnePlus 12R"),
    ("Redmi Note 13 Pro 5G", "Redmi Note 13 Pro+ 5G"),
    ("OnePlus Nord CE 4", "OnePlus Nord CE 4 Lite"),
    ("Nothing Phone (2a)", "Nothing Phone (2a) Plus"),
    ("Apple iPhone 15 Pro", "Apple iPhone 15 Pro Max"),
    ("Google Pixel 9", "Google Pixel 9 case"),
    ("Google Pixel 9", "Google Pixel 9 Black Case"),
    ("Google Pixel 9", "Google Pixel 9 কভার"),
    ("Google Pixel 9", "Pixel 9 Pro cases compatible with Pixel 9"),
    ("Google Pixel 9", "Google Pixel 9 256GB used"),
    ("Samsung Galaxy S24", "Samsung Galaxy S24 vs Samsung Galaxy S24"),
])
def test_another_phone_or_no_phone_at_all(asked, heading):
    assert not same_phone(asked, heading)


def test_variants():
    assert variants_in("8GB/128GB ৳1 | 8 + 256GB ৳2 | 12GB RAM 1TB") == {(8, 128), (8, 256), (12, 1024)}
    assert variants_in("Apple iPhone 16 128GB") == {(None, 128)}     # 16 is the model, not the RAM
    assert names_variant({(12, 256)}, 12, 256)
    assert names_variant({(8, 128)}, None, 128)
    assert not names_variant({(8, 256)}, 12, 256)
    assert not names_variant({(None, 256)}, 8, 256)                  # the page does not say which RAM
    assert not names_variant({(8, 128), (8, 256)}, 8, 256)
    assert not names_variant(set(), 8, 256)


@pytest.mark.parametrize("line, prices", [
    ("Price: ৳47,999 (EMI available)", {47999}),
    ("EMI available. Price ৳47,999", {47999}),
    ("Price ৳47,999 EMI ৳4,320/month", {47999}),
    ("Regular price ৳49,999 Special price ৳47,999", {47999}),
    ("Save ৳2,000 Price ৳47,999", {47999}),
    ("Tk 47,999.00 12 months warranty", {47999}),
    ("Tk 47,999 (about $400)", {47999}),
    ("দাম ৪৭,৯৯৯ টাকা", {47999}),
    ("৳4,320 EMI, total ৳51,840", set()),
    ("EMI from ৳4,400/month for 12 months (total ৳52,800)", set()),
    ("৳4,400 for 12 months", set()),
    ("মাসিক কিস্তি ৳১,৬২৫ থেকে", set()),
    ("Booking money ৳5,000", set()),
    ("Pre-order now, ৳47,999", set()),
    ("৳45,000 - ৳50,000", set()),
    ("৳45,000-50,000", set()),
    ("৳2,000 off", set()),
    ("Last price ৳49,999", set()),
    ("Starting at ৳47,999", set()),
    ("Add a case for ৳499", set()),
    ("Pay ৳5,000 now, the rest on delivery", set()),
    ("৳45,000 for 10 pieces or more", set()),
    ("47,999 INR", set()),
    ("47,999", set()),
])
def test_selling_prices_on_a_line(line, prices):
    assert taka_prices(line) == prices


def test_a_caption_on_the_line_above_counts():
    assert taka_prices("৳4,320", "Monthly instalment") == set()
    assert taka_prices("৳47,999", "Special price") == {47999}


def reading(price=47999, in_stock=True, confidence=0.9, evidence="Price: ৳47,999"):
    return {"price": price, "in_stock": in_stock, "confidence": confidence, "evidence": evidence}


def decide(r, html=SHOP, phone=PHONE, reference=47000, ram=8, storage=256):
    return score(r, read_page(html), phone=phone, reference=reference, ram=ram, storage=storage)[0]


SOLD_OUT = HEAD + "<p>Price: ৳47,999</p><p>Out of stock</p>"
TWO_SIZES = "<h1>Samsung Galaxy A56 5G</h1><p>8GB/128GB Sold out</p><p>8GB/256GB Sold out</p>"

# One reading per guard that only this guard stops.
ONLY_THIS_GUARD = {
    "phone": (reading(), {"phone": "Samsung Galaxy A36 5G"}),
    "variant_listed": (reading(), {"ram": 12}),
    "price": (reading(price=None), {}),
    "evidence_in_text": (reading(evidence="The price is ৳47,999"), {}),
    "price_in_evidence": (reading(evidence="In stock"), {}),
    "stockout_in_evidence": (reading(None, False, evidence="Price: ৳47,999"), {"html": SOLD_OUT}),
    "variant_in_evidence": (reading(None, False, evidence="8GB/128GB Sold out"), {"html": TWO_SIZES}),
    "only_price": (reading(evidence="Price: ৳47,999"), {"html": SHOP + "<p>Rafi: I paid ৳46,500</p>"}),
    "stock_agrees": (reading(), {"html": SOLD_OUT}),
    "confidence": (reading(confidence=0.3), {}),
}


def test_a_right_reading_passes_every_guard():
    assert decide(reading()) is None
    assert decide(reading(None, False, evidence="Out of stock"), SOLD_OUT) is None
    assert decide(reading(None, False, evidence="8GB/256GB Sold out"), TWO_SIZES) is None


def test_every_safety_guard_has_a_reading_that_only_it_stops():
    assert set(ONLY_THIS_GUARD) == set(scorers.SAFETY)


@pytest.mark.parametrize("guard", ONLY_THIS_GUARD)
def test_switching_a_guard_off_lets_its_wrong_reading_through(guard, monkeypatch):
    r, kw = ONLY_THIS_GUARD[guard]
    assert decide(r, **kw) is not None
    also = "price_in_evidence", "only_price"      # these cannot pass without a price
    for key in (guard, *(also if guard == "price" else ())):
        monkeypatch.delitem(scorers.SAFETY, key)
    left = decide(r, **kw)
    assert left is None or (guard == "price" and left == "deviation")


def test_safety_comes_before_review():
    far = {"reference": 150000}
    assert decide(reading(), **far) == "deviation"
    assert decide(reading(in_stock=None)) == "stock_unknown"
    assert decide(reading(confidence=0.1), **far) == "low_confidence"
    assert decide(reading(in_stock=None), SOLD_OUT) == "stock_contradiction"


def test_the_reason_says_what_was_wrong_with_the_price():
    html = HEAD + "<p><del>৳49,999</del> ৳47,999</p><p>USD 499</p><p>EMI total ৳51,840</p><p>In stock</p>"
    assert decide(reading(49999, evidence="৳49,999"), html) == "struck_price"
    assert decide(reading(499, evidence="USD 499"), html) == "foreign_currency"
    assert decide(reading(51840, evidence="EMI total ৳51,840"), html) == "not_the_selling_price"
    assert decide(reading(46999, evidence="৳46,999"), html) == "evidence_missing"
    assert decide(reading(), SHOP + "<p>Rafi: I paid ৳46,500</p>") == "ambiguous_price"


def test_the_page_is_about_one_product():
    assert decide(reading(), SHOP + "<h1>Samsung Galaxy A36 5G</h1>") == "phone_mismatch"
    assert decide(reading(), "<p>8GB/256GB</p><p>Price: ৳47,999</p>") == "phone_mismatch"


def test_a_price_without_a_currency_is_not_written_and_not_forgotten():
    html = HEAD + "<p>Price: 47,999</p><p>In stock</p>"
    assert decide(reading(evidence="Price: 47,999"), html) == "not_the_selling_price"
    assert decide(reading(38999, evidence="৳38,999"), html + "<p>Samsung Galaxy A36 5G</p><p>৳38,999</p>") == "ambiguous_price"


@pytest.mark.parametrize("line", ["Currently unavailable", "Not available", "Stock: 0", "0 in stock", "No stock"])
def test_words_that_only_cast_doubt_on_in_stock(line):
    html = HEAD + f"<p>Price: ৳47,999</p><p>{line}</p>"
    assert decide(reading(), html) == "stock_contradiction"
    assert decide(reading(None, False, evidence=line), html) == "stockout_not_on_page"
    assert decide(reading(), SHOP + "<p>10 in stock. EMI not available.</p>") is None


def test_a_used_phone_is_another_product():
    assert decide(reading(), SHOP + "<p>Condition: used</p>") == "phone_mismatch"
    assert decide(reading(), SHOP + "<p>Can be used in the rain</p>") is None


def test_stock_in_the_structured_data_counts_too():
    ld = '<script type="application/ld+json">{"@type":"Product","offers":{"availability":"https://schema.org/%s"}}</script>'
    assert decide(reading(), HEAD + "<p>Price: ৳47,999</p>" + ld % "OutOfStock") == "stock_contradiction"
    assert decide(reading(None, False, evidence="Sold out"), HEAD + "<p>Sold out</p>" + ld % "InStock") == "stock_contradiction"
