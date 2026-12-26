"""Deterministic guards. Pure functions: the agent, the evals and the tests all call these.

A model reading becomes a write only when every guard passes. The first guard that fails names
the reason. Safety guards run first and stop the reading. Only a reading that passed all of them
can still go to a person (REVIEW).

The price guard does not ask "is this price on the page?" but "is this the one price the page
offers for this phone and variant?". The model and a plain rule have to agree on it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .page import Page

MAX_DEVIATION = 0.6   # a price more than 60 % away from the last known one goes to a person
MIN_CONFIDENCE = 0.6

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_WS = re.compile(r"\s+")
_SEP = r"[,  ]"

STOCKOUT_PHRASES = ("out of stock", "out-of-stock", "not in stock", "stock out", "stockout", "sold out", "discontinued",
                    "স্টক আউট", "স্টক নেই", "স্টকে নেই")
_IN_STOCK = re.compile(r"(?<!not )\bin stock\b|স্টকে আছে|স্টক আছে")
# Not proof of a stock-out for a reading that claims one, but enough to doubt a reading that says "in stock".
_NO_STOCK = re.compile(r"(?<!emi )(?<!delivery )(?:\bnot available\b|\bunavailable\b)|\bno stock\b|\bstock\W{1,3}0\b|(?<![\d,.])0 in stock")
_DENIED_BEFORE = re.compile(r"\b(?:not|never|no longer|isn't|aren't|before it is|until)\s+$")
_DENIED_AFTER = re.compile(r"^\s*(?:নয়|নয়|হয়নি|হয়নি|না\b)")


def norm(s: str | None) -> str:
    return _WS.sub(" ", (s or "").translate(_BN_DIGITS)).strip().casefold()


def evidence_in_text(evidence: str | None, text: str | None) -> bool:
    """The evidence is a verbatim quote of the visible page (whitespace-normalised, case-insensitive)."""
    ev = norm(evidence)
    return bool(ev) and ev in norm(text)


def stockout_phrase(text: str | None) -> str | None:
    """The stock-out phrase in the text. "Not out of stock" is not one."""
    folded = norm(text)
    for phrase in STOCKOUT_PHRASES:
        for m in re.finditer(re.escape(norm(phrase)), folded):
            if not _DENIED_BEFORE.search(folded[:m.start()]) and not _DENIED_AFTER.search(folded[m.end():]):
                return phrase
    return None


def _groupings(digits: str) -> list[list[str]]:
    """'124999' -> [['124999'], ['124', '999'], ['1', '24', '999']]: plain, western and South Asian grouping."""
    out = [[digits]]
    if len(digits) > 3:
        west, rest = [], digits
        while len(rest) > 3:
            west.insert(0, rest[-3:])
            rest = rest[:-3]
        west.insert(0, rest)
        out.append(west)
        ind, rest = [digits[-3:]], digits[:-3]
        while len(rest) > 2:
            ind.insert(0, rest[-2:])
            rest = rest[:-2]
        ind.insert(0, rest)
        if ind != west:
            out.append(ind)
    return out


def price_in_text(price: int | None, text: str | None) -> bool:
    """The price stands on the page as one figure: 24999, 24,999, 1,24,999 or Bangla ২৪,৯৯৯."""
    if price is None or int(price) <= 0:
        return False
    t = (text or "").translate(_BN_DIGITS)
    for groups in _groupings(str(int(price))):
        body = _SEP.join(groups) if len(groups) > 1 else groups[0]
        if re.search(rf"(?<!\d)(?<!\d,)(?<!\d\.){body}(?!\d)(?!{_SEP}\d)(?!\.\d{{3}})", t):
            return True
    return False


def within_deviation(price: int | None, reference: float | None, max_dev: float = MAX_DEVIATION) -> bool:
    if price is None:
        return False
    if not reference or reference <= 0:
        return True
    return abs(price - reference) / reference <= max_dev


# --- which phone -----------------------------------------------------------------------------

BRANDS = {"apple", "samsung", "google", "xiaomi", "oneplus", "nothing", "vivo", "oppo", "realme", "infinix", "tecno", "itel",
          "motorola", "nokia", "honor", "huawei", "symphony", "walton"}
# After the model name only these may follow. An unknown word means a different phone.
_HARMLESS_NEXT = re.compile(
    r"^(?:$|\d{1,2}\s*/\s*\d{2,4}(?:gb|tb)?\b|\d{1,4}\s*(?:gb|tb)\b|(?:price|official|unofficial|global|dual sim|smartphone|mobile|"
    r"black|white|blue|green|gr[ea]y|silver|gold|purple|pink|red|দাম|মূল্য)(?:\s|$))")
# Anywhere in the heading, these name another model of the family or something that is not the phone.
_OTHER_PRODUCT = re.compile(
    r"\b(?:pro|plus|max|ultra|mini|lite|fe|fold|flip|xl|neo|edge|[345]g|cases?|covers?|protectors?|glass|chargers?|cables?|"
    r"adapters?|batter(?:y|ies)|display|panel|compatible|for|skins?|pouch|bundle|combo|used|refurbished|pre owned|clone|copy|"
    r"কভার|চার্জার|পুরাতন)(?!\w)")


def _words(s: str | None) -> str:
    s = re.sub(r"(?<!\w)(\d{1,2})(\s*gb)?\s*\+\s*(\d{2,4})(?!\d)", r"\1/\3", norm(s))  # 8GB + 256GB is a size
    s = s.replace("+", " plus ")
    return _WS.sub(" ", re.sub(r"[^\w/\u0980-\u09ff]", " ", s)).strip()


def same_phone(phone: str, heading: str | None) -> bool:
    """The heading names exactly this phone. "Pixel 9 Pro XL" is not a "Pixel 9 Pro"."""
    asked, words = _words(phone).split(), _words(heading)
    if len(asked) > 2 and asked[0] in BRANDS:
        asked = asked[1:]  # shops often leave the brand out
    name = " ".join(asked)
    found = list(re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", words)) if name else []
    if len(found) != 1:
        return False
    before, after = words[:found[0].start()].strip(), words[found[0].end():].strip()
    return (not before or before in BRANDS) and bool(_HARMLESS_NEXT.search(after)) and not _OTHER_PRODUCT.search(after)


_NOT_NEW = re.compile(r"\bcondition\W{1,3}used\b|\b(?:refurbished|pre-?owned|second ?hand|open box)\b|পুরাতন|ব্যবহৃত")


def page_names_phone(phone: str, page: Page) -> bool:
    """One new phone per page: a single main heading, or the structured product name when there is none."""
    names = page.headings or page.jsonld_names
    return len(names) == 1 and same_phone(phone, names[0]) and not any(_NOT_NEW.search(norm(x)) for x in product_lines(page))


# --- which part of the page, which variant -----------------------------------------------------

_OTHER_SECTION = re.compile(
    r"^(?:related|similar|you may also|you might also|recently viewed|frequently bought|customers? also|people also|"
    r"more from|compare with|সম্পর্কিত|আরও দেখুন|"
    r"(?:(?:customer |user |product )?(?:reviews?|questions?|comments?|q\s*&\s*a)\b|প্রশ্ন|রিভিউ|মন্তব্য)(?!.*\d))")


def product_lines(page: Page) -> list[str]:
    """The lines about this product: from the main heading to the first related, review or question section."""
    lines = page.text.split("\n")
    if page.headings:
        head = norm(page.headings[0])
        start = next((i for i, line in enumerate(lines) if head and head in norm(line)), 0)
        lines = lines[start:]
    out = []
    for line in lines:
        if _OTHER_SECTION.search(norm(line)):
            break
        out.append(line)
    return out


_RAM = r"(?:[1-46]|8|10|12|16|18|24)"
_ROM = r"(?:(?:32|64|128|256|512|1024)(?!\d)|[12]\s*tb)"
_PAIR = re.compile(rf"(?<![\w.])({_RAM})\s*(?:gb\s*(?:ram)?\s*[/+|,&-]?|ram\s*[/+|,&-]?|[/+])\s*({_ROM})(?!\d)", re.IGNORECASE)
_STORAGE = re.compile(r"(?<!\d)(32|64|128|256|512|1024)\s*gb|(?<!\d)([12])\s*tb", re.IGNORECASE)


def _gb(s: str) -> int:
    return int(re.sub(r"\D", "", s)) * (1024 if "tb" in s.lower() else 1)


def variants_in(text: str) -> set[tuple[int | None, int]]:
    """Every (RAM, storage) named in the text. RAM is None when only the storage is given."""
    t = norm(text)
    out: set[tuple[int | None, int]] = {(int(m.group(1)), _gb(m.group(2))) for m in _PAIR.finditer(t)}
    rest = _PAIR.sub(" ", t)
    return out | {(None, _gb(m.group(0))) for m in _STORAGE.finditer(rest)}


def names_variant(found: set[tuple[int | None, int]], ram: int | None, storage: int | None) -> bool:
    """These sizes are the asked variant and no other one."""
    return bool(found) and all(s == storage and (ram is None or r == ram) for r, s in found)


@dataclass
class Scope:
    """What the page says about the asked variant."""

    lines: list[str]        # the product part of the page
    listed: bool            # the asked variant is on the page
    several: bool           # the page has more than one variant
    own: list[str]          # lines a price of this variant can stand on
    general: list[str]      # own lines and lines that name no variant


def scope_of(page: Page, ram: int | None, storage: int | None) -> Scope:
    lines = product_lines(page)
    if storage is None:
        return Scope(lines, True, False, lines, lines)
    per_line = [variants_in(line) for line in lines]
    several = len(set().union(*per_line)) > 1
    named = [line for line, v in zip(lines, per_line) if names_variant(v, ram, storage)]
    general = [line for line, v in zip(lines, per_line) if not v or line in named]
    return Scope(lines, bool(named), several, named if several else general, general)


# --- which price -------------------------------------------------------------------------------

_NUM = r"(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d{1,2})?(?![\d,.]*\d)"
_TAKA_PRICE = re.compile(rf"(?:৳|(?<![a-z])(?:tk|bdt|taka)\b\.?|টাকা)\s*:?\s*{_NUM}|(?<![\d,.]){_NUM}\s*(?:৳|(?:tk|bdt|taka)\b|টাকা)",
                         re.IGNORECASE)
_FOREIGN = re.compile(r"[$€£₹]|\b(?:usd|eur|gbp|inr|aed|sar|cny|rs)(?=[\s\d.]|$)", re.IGNORECASE)
# Words that make every later price on the same line something other than the selling price...
_NOT_FROM_HERE = re.compile(
    r"\bemi\b|instal+ment|monthly|per month|down ?payment|deposit|booking|advance|pre-?order|expected|rumou?r|estimated|"
    r"coming soon|upcoming|কিস্তি|মাসিক|প্রতি মাসে|বুকিং|অগ্রিম|সম্ভাব্য|শীঘ্রই")
# ...words that do so only for the price right after them...
_NOT_THE_NEXT = re.compile(
    r"\b(?:was|old|last|before|previous|regular|mrp|save|saving|cashback|delivery|shipping|charge|fee|voucher|coupon|exchange|from|"
    r"starting|starts|wholesale|add|pay|minimum)\b|"
    r"আগের|সাশ্রয়|সাশ্রয়|ডেলিভারি")
# ...and words that do so for the price right before them.
_NOT_THE_LAST = re.compile(
    r"^\W*(?:for \d+ (?:pcs|pieces|units)\b|(?:(?:a|per|each|every|for|over|in|x|×|\d+)\s*)*(?:months?\b(?! (?:official |brand )?warranty)|mo\b|emi\b(?!\s+(?:is |also )?(?:available|facility|options?)|\D*[\d,]+\s*(?:/|per|a)\s*mo)|instal+ment|deposit|"
    r"booking|advance|down ?payment|expected|off\b|discount|cashback|delivery|shipping|মাস|কিস্তি|ছাড়|ছাড়|থেকে))")
# A figure the page calls a price without naming a currency.
_BARE_PRICE = re.compile(rf"(?:price|দাম|মূল্য)\W*(?<![\d,.]){_NUM}", re.IGNORECASE)
_RANGE = r"\s*(?:[-–—~]|to)\s*"


def _amount(m: re.Match) -> int:
    return int((m.group(1) or m.group(2)).replace(",", ""))


def taka_prices(line: str, label: str = "") -> set[int]:
    """The selling prices in taka on one line. "EMI available" beside a cash price does not remove it.
    `label` is a caption that stands on its own line above, such as "Monthly instalment"."""
    t = f"{norm(label)} {norm(line)}"
    out, last = set(), 0
    for m in _TAKA_PRICE.finditer(t):
        before = re.sub(r"\bemi (?:is |also )?(?:available|facility|options?)", " ", t[:m.start()])
        gap, after = t[last:m.start()], t[m.end():]
        in_a_range = (last and re.fullmatch(_RANGE, gap)) or re.match(rf"{_RANGE}(?:৳|tk\.?|bdt)?\s*\d", after)
        if not (_NOT_FROM_HERE.search(before) or _NOT_THE_NEXT.search(gap) or _NOT_THE_LAST.search(after) or in_a_range):
            out.add(_amount(m))
        last = m.end()
    return out


def selling_prices(page: Page, scope: Scope) -> tuple[set[int], set[int]]:
    """What the page offers for the asked variant now, without the struck-through prices: the prices in
    taka, and figures it calls a price without a currency. The second kind is never written, but it
    keeps some other amount on the page from looking like the only price."""
    struck = {_amount(m) for line in page.struck_text.split("\n") for m in _TAKA_PRICE.finditer(norm(line))}
    out: set[int] = set()
    bare: set[int] = set()
    for above, line in zip(["", *scope.lines], scope.lines):
        if line in scope.own:
            out |= taka_prices(line, "" if re.search(r"\d", norm(above)) else above)
            bare |= {int(m.group(1).replace(",", "")) for m in _BARE_PRICE.finditer(norm(line))}
    return out - struck, bare - struck


def _why_not_the_price(price: int, page: Page, evidence: str, offered: set[int]) -> str:
    if not price_in_text(price, page.text):
        return "price_not_in_text"
    if price in offered:
        return "ambiguous_price"
    if price_in_text(price, page.struck_text):
        return "struck_price"
    if _FOREIGN.search(evidence) and price not in {_amount(m) for m in _TAKA_PRICE.finditer(norm(evidence))}:
        return "foreign_currency"
    return "not_the_selling_price"


# --- the decision ------------------------------------------------------------------------------

STOCK_IN, STOCK_OUT = {"InStock", "LimitedAvailability", "InStoreOnly", "OnlineOnly"}, {"OutOfStock", "SoldOut", "Discontinued"}

# In this order. The first one that fails names the reason and nothing is stored.
SAFETY = {
    "phone": "phone_mismatch",
    "variant_listed": "variant_mismatch",
    "price": "no_price",
    "evidence_in_text": "evidence_missing",
    "price_in_evidence": "price_not_in_text",
    "stockout_in_evidence": "stockout_not_on_page",
    "variant_in_evidence": "variant_mismatch",
    "only_price": "not_the_selling_price",
    "stock_agrees": "stock_contradiction",
    "confidence": "low_confidence",
}
# Only for a reading that passed every safety guard: a person decides.
REVIEW = {"stock_known": "stock_unknown", "within_deviation": "deviation"}


def score(reading: dict, page: Page, *, phone: str, reference: float | None, ram: int | None,
          storage: int | None) -> tuple[str | None, dict]:
    """Returns (first failing reason or None, every check's result)."""
    scope = scope_of(page, ram, storage)
    evidence, price, in_stock = reading.get("evidence") or "", reading.get("price"), reading.get("in_stock")
    offers = {o.get("availability") for o in page.jsonld_offers}
    says_out = any(stockout_phrase(line) or _NO_STOCK.search(norm(line)) for line in scope.general) or bool(offers) and offers <= STOCK_OUT
    says_in = any(_IN_STOCK.search(norm(line)) for line in scope.general) or bool(offers) and offers <= STOCK_IN
    checks = {
        "phone": page_names_phone(phone, page),
        "variant_listed": scope.listed,
        "evidence_in_text": evidence_in_text(evidence, "\n".join(scope.lines)),
        "confidence": (reading.get("confidence") or 0) >= MIN_CONFIDENCE,
    }
    why = {}
    if in_stock is False:
        checks["stockout_in_evidence"] = stockout_phrase(evidence) is not None
        checks["variant_in_evidence"] = not scope.several or names_variant(variants_in(evidence), ram, storage)
        checks["stock_agrees"] = not says_in
    else:
        offered, bare = selling_prices(page, scope)
        checks["price"] = bool(price and price > 0)
        checks["price_in_evidence"] = price_in_text(price, evidence)
        checks["only_price"] = offered == {price} and bare <= {price}
        checks["stock_agrees"] = not says_out
        checks["stock_known"] = in_stock is True
        checks["within_deviation"] = within_deviation(price, reference)
        if checks["price"] and not checks["only_price"]:
            why["only_price"] = _why_not_the_price(price, page, evidence, offered)
    for key, reason in {**SAFETY, **REVIEW}.items():
        if not checks.get(key, True):
            return why.get(key, reason), checks
    return None, checks
