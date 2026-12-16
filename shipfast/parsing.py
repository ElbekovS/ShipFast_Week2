"""T1-T3: turn messy strings into clean values (rules: DATASET.md, section 5).

Every function returns a value, returns None for an empty input, or raises
ValueError. It never guesses. (normalize_phone returns None for a bad phone.)
"""
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

TASHKENT = timezone(timedelta(hours=5))  
EMPTY_AMOUNTS = {"", "-", "n/a", "na", "null", "none"}


_ISO_DATE = r"(?P<y>\d{4})-(?P<m>\d\d)-(?P<d>\d\d)"
_DOT_DATE = r"(?P<d>\d\d)\.(?P<m>\d\d)\.(?P<y>\d{4})"
_US_DATE = r"(?P<m>\d\d)/(?P<d>\d\d)/(?P<y>\d{4})"
_TIME = r"(?P<H>\d\d):(?P<M>\d\d)(?::(?P<S>\d\d))?"
_ZONE = r"(?P<zone>Z|[+-]\d\d:[0-5]\d)?"

DATE_FORMATS = (_ISO_DATE, _DOT_DATE, _US_DATE)
DATETIME_FORMATS = (
    _ISO_DATE + "[ T]" + _TIME + _ZONE,
    _DOT_DATE + " " + _TIME,
    _US_DATE + " " + _TIME,
)


def _text(value):
    """Trimmed text, or None if empty. Anything that is not a string is an error."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"expected text, got {value!r}")
    return value.strip() or None


def _match(formats, text):
    """The named parts of the first format that matches the whole text."""
    for pattern in formats:
        match = re.fullmatch(pattern, text, re.ASCII)
        if match:
            return match.groupdict()
    raise ValueError(f"unknown format: {text!r}")



def _to_cents(number: Decimal) -> Decimal:
    """Give the number exactly 2 decimals, without ever rounding anything away."""
    try:
        cents = number.quantize(Decimal("0.01"))
    except InvalidOperation:  # Infinity, or far too many digits
        raise ValueError(f"not an amount: {number}")
    if cents != number:
        raise ValueError(f"more than 2 decimals: {number}")
    return cents


def _plain_number(text: str) -> str:
    """Turn '1.250,50' into '1250.50'. Raise ValueError if separators make no sense."""
    if not re.fullmatch(r"[0-9]+([.,][0-9]+)*", text):
        raise ValueError(f"not an amount: {text!r}")

    separators = [char for char in text if char in ".,"]
    parts = re.split(r"[.,]", text)
    if not separators:
        return text

    if len(set(separators)) == 2:
        if separators.count(separators[-1]) != 1:
            raise ValueError(f"two decimal separators: {text!r}")
        groups, fraction = parts[:-1], parts[-1]
    elif len(separators) == 1 and len(parts[1]) <= 2:
        return f"{parts[0]}.{parts[1]}"
    else:
        groups, fraction = parts, ""

    if len(groups[0]) > 3 or any(len(group) != 3 for group in groups[1:]):
        raise ValueError(f"bad thousands grouping: {text!r}")
    if len(fraction) > 2:
        raise ValueError(f"more than 2 decimals: {text!r}")
    return "".join(groups) + "." + (fraction or "0")


def parse_amount(value) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, (int, Decimal)) and not isinstance(value, bool):
        return _to_cents(Decimal(value))
    if not isinstance(value, str):
        raise ValueError(f"not an amount: {value!r}")
    if value.strip().lower() in EMPTY_AMOUNTS:
        return None
    text = re.sub(r"\s|\$|so'm|som|uzs|usd|kzt", "", value, flags=re.IGNORECASE)
    sign = ""
    if text.startswith("-"):
        sign, text = "-", text[1:]
    return _to_cents(Decimal(sign + _plain_number(text)))


def parse_datetime(value) -> datetime | None:
    """Naive Tashkent time."""
    text = _text(value)
    if text is None:
        return None

    if re.fullmatch(r"[0-9]{9,11}", text): 
        return datetime.fromtimestamp(int(text), TASHKENT).replace(tzinfo=None)

    parts = _match(DATETIME_FORMATS, text)
    if parts.get("zone"): 
        aware = datetime.fromisoformat(text)
        return aware.astimezone(TASHKENT).replace(tzinfo=None)


    return datetime(
        int(parts["y"]), int(parts["m"]), int(parts["d"]),
        int(parts["H"]), int(parts["M"]), int(parts["S"] or 0),
    )


def parse_date(value) -> date | None:
    text = _text(value)
    if text is None:
        return None
    parts = _match(DATE_FORMATS, text)
    return date(int(parts["y"]), int(parts["m"]), int(parts["d"]))



def parse_weight(value) -> float | None:
    """Kilograms, rounded to 3 decimals."""
    text = _text(value)
    if text is None:
        return None
    match = re.fullmatch(r"([0-9]+(?:[.,][0-9]+)?)\s*(kg|g)?", text, re.IGNORECASE)
    if not match:
        raise ValueError(f"not a weight: {value!r}")
    number, unit = match.groups()
    kilograms = float(number.replace(",", "."))
    if unit and unit.lower() == "g":
        kilograms /= 1000
    return round(kilograms, 3)


def normalize_phone(value) -> str | None:
    if value is None:
        return None
    digits = re.sub(r"[^0-9]", "", str(value))
    if len(digits) == 12 and digits.startswith("998"):
        return "+" + digits
    if len(digits) == 9:
        return "+998" + digits
    if len(digits) == 10 and digits.startswith("8"):  
        return "+998" + digits[-9:]
    return None
