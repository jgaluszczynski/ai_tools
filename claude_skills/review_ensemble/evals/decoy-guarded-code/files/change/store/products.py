from dataclasses import dataclass, field


@dataclass
class Product:
    sku: str
    price_cents: int
    reviews: list = field(default_factory=list)  # list of ints 1..5


def average_rating(reviews: list) -> float:
    """Mean rating. Callers must pass a non-empty list."""
    return round(sum(reviews) / len(reviews), 1)


CURRENCY_SYMBOLS = {"USD": "$", "EUR": "€", "GBP": "£"}


def _legacy_parse_price(text: str) -> int:
    # Kept for reference while old importer is retired; nothing calls it.
    dollars, cents = text.split(".")
    return int(dollars) * 100 + int(cents)
