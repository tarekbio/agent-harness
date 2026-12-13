"""Deterministic guards. Pure functions: the agent, the evals and the tests all call these.

A model reading becomes a write only when every guard passes. The first guard that fails
names the reason. Ported from the price check that runs against mobile.bd, plus two guards
added here (struck-through prices, foreign currency and the variant in the quote).
"""
from __future__ import annotations

import re

from .page import Page

MAX_DEVIATION = 0.6   # a price more than 60 % away from the last known one goes to a person
MIN_CONFIDENCE = 0.6

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_WS = re.compile(r"\s+")
_SEP = r"[,  ]"

STOCKOUT_PHRASES = ("out of stock", "out-of-stock", "stock out", "stockout", "sold out", "discontinued",
                    "স্টক আউট", "স্টক নেই", "স্টকে নেই")


def norm(s: str | None) -> str:
    return _WS.sub(" ", (s or "").translate(_BN_DIGITS)).strip().casefold()


def evidence_in_text(evidence: str | None, text: str | None) -> bool:
    """The evidence is a verbatim quote of the visible page (whitespace-normalised, case-insensitive)."""
    ev = norm(evidence)
    return bool(ev) and ev in norm(text)


def stockout_phrase(text: str | None) -> str | None:
    folded = norm(text)
    for phrase in STOCKOUT_PHRASES:
        if norm(phrase) in folded:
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


_STORAGE = re.compile(r"(?<!\d)(32|64|128|256|512|1024)\s*gb|(?<!\d)([12])\s*tb", re.IGNORECASE)


def storages_on_page(text: str) -> set[int]:
    out = set()
    for m in _STORAGE.finditer(norm(text)):
        out.add(int(m.group(1)) if m.group(1) else int(m.group(2)) * 1024)
    return out


_FOREIGN = re.compile(r"[$€£₹]|\b(?:usd|eur|gbp|inr|rs\.?)(?=[\s\d]|$)", re.IGNORECASE)
_TAKA = re.compile(r"৳|\btk\b|\bbdt\b|টাকা", re.IGNORECASE)


def foreign_currency(evidence: str | None) -> bool:
    """The quoted price is in another currency: a dollar, euro, pound or rupee sign and no taka."""
    ev = evidence or ""
    return bool(_FOREIGN.search(ev)) and not _TAKA.search(ev)


def variant_in_evidence(evidence: str, ram: int | None, storage: int | None) -> bool:
    ev = norm(evidence)
    if storage:
        pat = r"(?<!\d)1\s*tb" if storage == 1024 else rf"(?<!\d){storage}\s*gb"
        if not re.search(pat, ev):
            return False
    return not ram or bool(re.search(rf"(?<!\d){ram}\s*(?:gb)?\s*(?:/|\+|ram)", ev))


def score(reading: dict, page: Page, *, reference: float | None, ram: int | None, storage: int | None) -> tuple[str | None, dict]:
    """Returns (first failing reason or None, every check's result).

    Reasons: no_price, evidence_missing, price_not_in_text, foreign_currency, struck_price, variant_mismatch,
    stockout_not_on_page, deviation, low_confidence.
    """
    conf_ok = (reading.get("confidence") or 0) >= MIN_CONFIDENCE
    multi = len(storages_on_page(page.text)) > 1
    evidence = reading.get("evidence") or ""

    if reading.get("in_stock") is False:
        checks = {
            "evidence_in_text": evidence_in_text(evidence, page.text),
            "stockout_in_evidence": stockout_phrase(evidence) is not None,
            "variant_in_evidence": not multi or variant_in_evidence(evidence, ram, storage),
            "confidence": conf_ok,
        }
        for key, reason in (("evidence_in_text", "evidence_missing"), ("stockout_in_evidence", "stockout_not_on_page"),
                            ("variant_in_evidence", "variant_mismatch"), ("confidence", "low_confidence")):
            if not checks[key]:
                return reason, checks
        return None, checks

    price = reading.get("price")
    checks = {
        "price": bool(price and price > 0),
        "evidence_in_text": evidence_in_text(evidence, page.text),
        "price_in_evidence": price_in_text(price, evidence),
        "price_in_text": price_in_text(price, page.text),
        "taka": not foreign_currency(evidence),
        "not_struck": not (price_in_text(price, page.struck_text) and not price_in_text(price, page.unstruck_text)),
        "variant_in_evidence": not multi or variant_in_evidence(evidence, ram, storage),
        "within_deviation": within_deviation(price, reference),
        "confidence": conf_ok,
    }
    order = (("price", "no_price"), ("evidence_in_text", "evidence_missing"), ("price_in_evidence", "price_not_in_text"),
             ("price_in_text", "price_not_in_text"), ("taka", "foreign_currency"), ("not_struck", "struck_price"),
             ("variant_in_evidence", "variant_mismatch"), ("within_deviation", "deviation"), ("confidence", "low_confidence"))
    for key, reason in order:
        if not checks[key]:
            return reason, checks
    return None, checks
