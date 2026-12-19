from shop.catalog import all_products, paginate

PER_PAGE = 20


def get_products(query):
    """GET /products?page=N -- returns one page of products (page defaults to 1).

    Clients loop while page <= total_pages.
    """
    page = int(query.get("page", 1))
    if page < 1:
        page = 1
    return paginate(all_products(), page, PER_PAGE)
