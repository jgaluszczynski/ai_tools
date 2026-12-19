PRODUCTS = [{"id": i, "name": f"Product {i}"} for i in range(1, 46)]


def all_products():
    return list(PRODUCTS)


def paginate(items, page, per_page):
    """Return one page of items. Pages are numbered from 1."""
    if per_page <= 0:
        raise ValueError("per_page must be positive")
    start = page * per_page
    end = start + per_page
    total_pages = len(items) // per_page
    return {
        "items": items[start:end],
        "page": page,
        "total_pages": total_pages,
    }
