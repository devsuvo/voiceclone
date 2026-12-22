"""Bangla text normalisation for TTS.

- Bangla and English digits -> Bangla number words (integers, decimals, %, taka,
  long digit strings such as phone numbers are read digit by digit)
- common abbreviations (ডঃ, মোঃ, Dr., নং ...) -> full words
- sentence splitting on "।", "?" and "!"
- mixed Bangla + English text is passed through safely (never raises)
"""
from __future__ import annotations

import re

_ONES = (
    "শূন্য এক দুই তিন চার পাঁচ ছয় সাত আট নয় দশ "
    "এগারো বারো তেরো চৌদ্দ পনেরো ষোলো সতেরো আঠারো উনিশ বিশ "
    "একুশ বাইশ তেইশ চব্বিশ পঁচিশ ছাব্বিশ সাতাশ আটাশ ঊনত্রিশ ত্রিশ "
    "একত্রিশ বত্রিশ তেত্রিশ চৌত্রিশ পঁয়ত্রিশ ছত্রিশ সাঁইত্রিশ আটত্রিশ ঊনচল্লিশ চল্লিশ "
    "একচল্লিশ বিয়াল্লিশ তেতাল্লিশ চুয়াল্লিশ পঁয়তাল্লিশ ছেচল্লিশ সাতচল্লিশ আটচল্লিশ ঊনপঞ্চাশ পঞ্চাশ "
    "একান্ন বায়ান্ন তিপ্পান্ন চুয়ান্ন পঞ্চান্ন ছাপ্পান্ন সাতান্ন আটান্ন ঊনষাট ষাট "
    "একষট্টি বাষট্টি তেষট্টি চৌষট্টি পঁয়ষট্টি ছেষট্টি সাতষট্টি আটষট্টি ঊনসত্তর সত্তর "
    "একাত্তর বাহাত্তর তিয়াত্তর চুয়াত্তর পঁচাত্তর ছিয়াত্তর সাতাত্তর আটাত্তর ঊনআশি আশি "
    "একাশি বিরাশি তিরাশি চুরাশি পঁচাশি ছিয়াশি সাতাশি আটাশি ঊননব্বই নব্বই "
    "একানব্বই বিরানব্বই তিরানব্বই চুরানব্বই পঁচানব্বই ছিয়ানব্বই সাতানব্বই আটানব্বই নিরানব্বই"
).split()
assert len(_ONES) == 100

_BN_DIGITS = "০১২৩৪৫৬৭৮৯"
_TO_ASCII = {ord(b): str(i) for i, b in enumerate(_BN_DIGITS)}

# (pattern, replacement) - longer / more specific first
_ABBREVIATIONS: list[tuple[str, str]] = [
    (r"মোসাঃ|মোসা\.", "মোসাম্মৎ"),
    (r"মোঃ|মো\.|মোহাঃ", "মোহাম্মদ"),
    (r"ডঃ|ড\.", "ডক্টর"),
    (r"ডাঃ|ডা\.", "ডাক্তার"),
    (r"ইঞ্জিঃ|ইঞ্জি\.", "ইঞ্জিনিয়ার"),
    (r"অধ্যাঃ|অধ্যা\.", "অধ্যাপক"),
    (r"প্রফেঃ|প্রফে\.", "প্রফেসর"),
    (r"অ্যাডঃ|অ্যাড\.", "অ্যাডভোকেট"),
    (r"লিঃ|লি\.", "লিমিটেড"),
    (r"কোং", "কোম্পানি"),
    (r"কি\.\s?মি\.|কিমি", "কিলোমিটার"),
    (r"সে\.\s?মি\.", "সেন্টিমিটার"),
    (r"নং", "নম্বর"),
    (r"খ্রিঃ|খ্রি\.", "খ্রিস্টাব্দ"),
    (r"\bDr\.", "ডক্টর"),
    (r"\bMd\.", "মোহাম্মদ"),
    (r"\bMrs\.", "মিসেস"),
    (r"\bMr\.", "মিস্টার"),
    (r"\bMs\.", "মিস"),
    (r"\bNo\.(?=\s?\d)", "নম্বর"),
]
_ABBREVIATIONS_RE = [(re.compile(p), r) for p, r in _ABBREVIATIONS]

_NUMBER_RE = re.compile(r"(?<![\w.])(৳|\$)?\s?(\d[\d,]*)(?:\.(\d+))?\s?(%|টাকা)?")
_SENTENCE_END = "।?!"


def _below_thousand(n: int) -> str:
    parts = []
    if n >= 100:
        parts.append(f"{_ONES[n // 100]}শো")
        n %= 100
    if n:
        parts.append(_ONES[n])
    return " ".join(parts)


def number_to_bangla_words(n: int) -> str:
    """12345 -> 'বারো হাজার তিনশো পঁয়তাল্লিশ' (Bangla lakh / crore system)."""
    if n < 0:
        return "ঋণাত্মক " + number_to_bangla_words(-n)
    if n == 0:
        return _ONES[0]
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    if crore:
        parts.append(f"{number_to_bangla_words(crore)} কোটি")
    if lakh:
        parts.append(f"{_ONES[lakh]} লক্ষ")
    if thousand:
        parts.append(f"{_ONES[thousand]} হাজার")
    if n:
        parts.append(_below_thousand(n))
    return " ".join(parts)


def digits_to_words(digits: str) -> str:
    """'017' -> 'শূন্য এক সাত' (digit by digit)."""
    return " ".join(_ONES[int(d)] for d in digits if d.isdigit())


def _replace_number(m: re.Match) -> str:
    currency, whole, frac, suffix = m.group(1), m.group(2), m.group(3), m.group(4)
    raw = whole.replace(",", "")
    # phone numbers, ids, numbers with a leading zero: read digit by digit
    if len(raw) > 9 or (len(raw) > 1 and raw.startswith("0")):
        words = digits_to_words(raw)
    else:
        words = number_to_bangla_words(int(raw))
    if frac:
        words += " দশমিক " + digits_to_words(frac)
    if suffix == "%":
        words += " শতাংশ"
    elif suffix == "টাকা" or currency == "৳":
        words += " টাকা"
    elif currency == "$":
        words += " ডলার"
    return f" {words} "


def expand_numbers(text: str) -> str:
    text = text.translate(_TO_ASCII)                 # Bangla digits -> ASCII, one code path
    text = re.sub(r"(\d):(\d{2})\b", r"\1টা \2", text)   # 4:45 -> 4টা 45
    return _NUMBER_RE.sub(_replace_number, text)


def expand_abbreviations(text: str) -> str:
    for pattern, full in _ABBREVIATIONS_RE:
        text = pattern.sub(full + " ", text)
    return text.replace("&", " এবং ")


def normalize_bangla(text: str) -> str:
    """Full normalisation. Never raises: on any error the original text is returned."""
    try:
        out = text.replace("\u200c", "").replace("\u200d", "")   # zero-width (non-)joiners
        out = expand_abbreviations(out)
        out = expand_numbers(out)
        out = out.replace("৳", " টাকা ")
        out = re.sub(r"[ \t]+", " ", out)
        out = re.sub(r" ([।,?!;:])", r"\1", out)
        return out.strip()
    except Exception:
        return text


def split_bangla_sentences(text: str) -> list[str]:
    """Split on '।', '?' and '!' (and line breaks), keeping the punctuation."""
    sentences: list[str] = []
    for line in re.split(r"[\r\n]+", text):
        current = ""
        for ch in line:
            current += ch
            if ch in _SENTENCE_END:
                if current.strip(_SENTENCE_END + " "):
                    sentences.append(current.strip())
                    current = ""
        if current.strip(_SENTENCE_END + " "):
            sentences.append(current.strip())
    return sentences


def is_bangla(text: str) -> bool:
    """True if the text contains Bangla letters."""
    return bool(re.search(r"[\u0980-\u09FF]", text))
