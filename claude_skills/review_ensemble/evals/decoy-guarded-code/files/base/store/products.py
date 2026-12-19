from dataclasses import dataclass, field


@dataclass
class Product:
    sku: str
    price_cents: int
    reviews: list = field(default_factory=list)  # list of ints 1..5
