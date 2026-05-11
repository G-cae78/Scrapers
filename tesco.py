"""
Tesco Ireland scraper  →  tesco.ie
────────────────────────────────────
URL format (confirmed March 2026):
  https://www.tesco.ie/groceries/en-IE/shop/{department}/{subcategory}?page=N
  e.g. /shop/fresh-food/fresh-fruit?page=1

  Old format /shop/{slug}/all is DEAD (404).
  No ?count= param needed — Tesco always returns 24 per page.

Selector: li[data-testid] where data-testid is a numeric product ID
Pagination: ?page=N, check for next-page link in HTML
"""

import re
from bs4 import BeautifulSoup
from .base import BaseScraper, Product

BASE      = "https://www.tesco.ie"
GROCERIES = f"{BASE}/groceries/en-IE"

CATEGORIES = [
    # Fresh Food
    {"name": "Fresh Fruit",                       "url": "/shop/fresh-food/fresh-fruit"},
    {"name": "Fresh Vegetables",                  "url": "/shop/fresh-food/fresh-vegetables"},
    {"name": "Fresh Salad",                       "url": "/shop/fresh-food/fresh-salad-coleslaw-and-sandwich-fillers"},
    {"name": "Fresh Meat & Poultry",              "url": "/shop/fresh-food/fresh-meat-and-poultry"},
    {"name": "Chilled Fish & Seafood",            "url": "/shop/fresh-food/chilled-fish-and-sea-food"},
    {"name": "Milk, Butter & Eggs",               "url": "/shop/fresh-food/milk-butter-and-eggs"},
    {"name": "Cheese",                            "url": "/shop/fresh-food/cheese"},
    {"name": "Yoghurts",                          "url": "/shop/fresh-food/yoghurts"},
    {"name": "Dairy Free & Alternatives",         "url": "/shop/fresh-food/dairy-free-and-dairy-alternatives"},
    {"name": "Cooked Meats & Dips",              "url": "/shop/fresh-food/cooked-meats-antipasti-and-dips"},
    {"name": "Ready Meals",                       "url": "/shop/fresh-food/ready-meals"},
    {"name": "Fresh Pizza & Pasta",               "url": "/shop/fresh-food/fresh-pizza-pasta-and-garlic-bread"},
    {"name": "Chilled Desserts",                  "url": "/shop/fresh-food/chilled-desserts"},
    {"name": "Juices & Smoothies",               "url": "/shop/fresh-food/juices-and-smoothies"},
    # Bakery
    {"name": "Bakery",                            "url": "/shop/bakery/all"},
    # Frozen
    {"name": "Frozen Food",                       "url": "/shop/frozen-food/all"},
    # Food Cupboard
    {"name": "Food Cupboard",                     "url": "/shop/food-cupboard/all"},
    # Drinks
    {"name": "Drinks",                            "url": "/shop/drinks/all"},
    # Household
    {"name": "Household",                         "url": "/shop/household/all"},
    # Health & Beauty
    {"name": "Health & Beauty",                   "url": "/shop/health-and-beauty/all"},
    # Baby
    {"name": "Baby & Toddler",                    "url": "/shop/baby-and-toddler/all"},
    # Pet
    {"name": "Pet",                               "url": "/shop/pet/all"},
]


class TescoScraper(BaseScraper):
    store_name = "tesco_ireland"
    base_url   = GROCERIES
    use_curl_cffi = True
    MIN_DELAY  = 2.0
    MAX_DELAY  = 5.0

    def get_categories(self) -> list[dict]:
        return [
            {"name": c["name"], "url": f"{GROCERIES}{c['url']}"}
            for c in CATEGORIES
        ]

    def scrape_category(self, category: dict) -> list[Product]:
        products = []
        page     = 1
        base_url = category["url"]
        cat_name = category["name"]

        while True:
            url  = f"{base_url}?page={page}"
            resp = self.get(url, allow_404=True)
            # Tesco returns 404 on the page AFTER the last one — stop cleanly
            if not resp or resp.status_code == 404:
                break

            soup  = BeautifulSoup(resp.text, "lxml")
            tiles = [
                t for t in soup.select("li[data-testid]")
                if (t.get("data-testid") or "").isdigit()
            ]

            if not tiles:
                break

            for tile in tiles:
                p = self._parse_tile(tile, cat_name)
                if p:
                    products.append(p)

            next_link = soup.select_one(
                'a[aria-label*="next" i], a[data-auto="next-page"]'
            )
            if not next_link or page >= 150:
                break
            page += 1

        return products

    def _parse_tile(self, tile, category: str) -> "Product | None":
        try:
            product_id = tile.get("data-testid")
            if not product_id or not product_id.isdigit():
                return None

            inner = tile.get_text(" ", strip=True)

            # Name: text before rating / "More like this" / first price
            m = re.match(
                r"^(.*?)(?:\s+\d+\.\d+\s+\(|\s+More like this|\s+€)", inner
            )
            name = m.group(1).strip() if m else None
            if not name or len(name) < 3:
                img  = tile.select_one("img")
                name = img.get("alt") if img else None
            if not name:
                return None

            # Prices
            prices     = re.findall(r"€([\d]+\.[\d]+|[\d]+)", inner)
            price      = float(prices[0]) if prices else None
            unit_match = re.search(r"€[\d.]+/\w+", inner)
            unit_price = (
                unit_match.group(0) if unit_match
                else (f"€{prices[1]}" if len(prices) > 1 else None)
            )

            img_el    = tile.select_one("img")
            image_url = img_el.get("src") if img_el else None

            return Product(
                store       = "tesco_ireland",
                name        = name,
                price       = price,
                category    = category,
                image_url   = image_url,
                product_url = f"{GROCERIES}/products/{product_id}",
                unit_price  = unit_price,
            )
        except Exception as exc:
            self.logger.debug(f"Tesco tile error: {exc}")
            return None

    def enrich_with_nutrition(self, product: "Product") -> "Product":
        return product
