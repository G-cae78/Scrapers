

"""
Aldi Ireland scraper  →  aldi.ie
─────────────────────────────────
URL patterns (confirmed live March 2026):
  Category listing  :  https://www.aldi.ie/products/{slug}/k/{id}
  Subcategory       :  https://www.aldi.ie/products/{slug}/{sub}/k/{id}
  Pagination        :  ?page=2
  Product detail    :  https://www.aldi.ie/product/{product-slug}

Tile selector: div.product-tile  (data-test="product-tile")
Name          : tile['title'] attribute  (most reliable)
Price         : .base-price:not(.base-price--on-sale) OR first .base-price
Unit price    : .product-tile__comparison-price
Image         : img srcset first URL
"""

import re
import json
from bs4 import BeautifulSoup
from .base import BaseScraper, Product

BASE = "https://www.aldi.ie"

# Top-level grocery categories with confirmed k/ IDs (live March 2026)
GROCERY_CATEGORIES = [
    {"name": "Fresh Food",       "url": f"{BASE}/products/fresh-food/k/1588161416978075"},
    {"name": "Frozen Food",      "url": f"{BASE}/products/frozen-food/k/1588161416978076"},
    {"name": "Food Cupboard",    "url": f"{BASE}/products/food-cupboard/k/1588161416978077"},
    {"name": "Dairy & Eggs",     "url": f"{BASE}/products/dairy-eggs/k/1588161416978078"},
    {"name": "Bakery & Bread",   "url": f"{BASE}/products/bakery-bread/k/1588161416978079"},
    {"name": "Drinks",           "url": f"{BASE}/products/drinks/k/1588161416978080"},
    {"name": "Health & Beauty",  "url": f"{BASE}/products/health-beauty/k/1588161418944162"},
    {"name": "Household",        "url": f"{BASE}/products/household/k/1588161418944164"},
    {"name": "Baby",             "url": f"{BASE}/products/baby/k/1588161418944165"},
    {"name": "Pet",              "url": f"{BASE}/products/pet/k/1588161418944166"},
]


class AldiScraper(BaseScraper):
    store_name = "aldi_ireland"
    base_url = BASE
    MIN_DELAY = 1.5
    MAX_DELAY = 3.5

    # ── Categories ─────────────────────────────────────────────────────────────
    def get_categories(self) -> list[dict]:
        """
        Discover live categories by scraping the homepage nav.
        Falls back to the hard-coded list if the nav can't be parsed.
        The nav links follow the pattern /products/{slug}/k/{id}.
        """
        resp = self.get(BASE)
        if resp:
            cats = self._discover_from_nav(resp.text)
            if cats:
                self.logger.info(f"Discovered {len(cats)} Aldi categories from nav.")
                return cats

        self.logger.info("Using hard-coded Aldi category list.")
        return GROCERY_CATEGORIES

    def _discover_from_nav(self, html: str) -> list[dict]:
        soup = BeautifulSoup(html, "lxml")
        cats = []
        seen = set()
        for a in soup.select("a[href*='/products/']"):
            href = a.get("href", "")
            # Only top-level categories: /products/{slug}/k/{id}  (3 path segments)
            path = href.split("?")[0].rstrip("/")
            parts = [p for p in path.split("/") if p]
            if len(parts) == 3 and parts[2].startswith("k"):
                url = href if href.startswith("http") else f"{BASE}{href}"
                name = a.get_text(strip=True)
                if url not in seen and name and len(name) > 1:
                    # Skip seasonal / non-grocery categories
                    if any(skip in url for skip in ["specialbuys", "easter", "christmas"]):
                        continue
                    cats.append({"name": name, "url": url})
                    seen.add(url)
        return cats

    # ── Listing page ───────────────────────────────────────────────────────────
    def scrape_category(self, category: dict) -> list[Product]:
        products = []
        page = 1
        base_url = category["url"]
        category_name = category["name"]

        while True:
            url = base_url if page == 1 else f"{base_url}?page={page}"
            resp = self.get(url)
            if not resp:
                break

            soup = BeautifulSoup(resp.text, "lxml")
            # Confirmed selector: div.product-tile with data-test="product-tile"
            tiles = soup.select("div.product-tile")
            if not tiles:
                break

            for tile in tiles:
                product = self._parse_tile(tile, category_name)
                if product:
                    products.append(product)

            # Pagination: next page link ?page=N
            next_link = soup.select_one("a[class*='base-pagination'][href*='page=']")
            if not next_link or page >= 50:
                break
            page += 1

        return products

    # ── Tile parser ────────────────────────────────────────────────────────────
    def _parse_tile(self, tile, category: str) -> Product | None:
        try:
            # Name is most reliably in the title attribute on the wrapper div
            name = tile.get("title")
            if not name:
                name_el = tile.select_one("[class*='product-tile__name'], h3, h4")
                name = name_el.get_text(strip=True) if name_el else None
            if not name:
                return None

            # Price — prefer non-sale base-price, then any base-price
            # Structure: <p class="base-price base-price--on-sale">Save 40%€0.59€0.99</p>
            # We want the current/sale price (first number after any text)
            price_el = tile.select_one(".base-price")
            price = _parse_first_price(price_el.get_text(strip=True)) if price_el else None

            # Unit price — e.g. "(€0.59/1 Each)"
            unit_el = tile.select_one(".product-tile__comparison-price")
            unit_price = unit_el.get_text(strip=True) if unit_el else None

            # Image — srcset has multiple sizes, grab the first URL
            img_el = tile.select_one("img")
            image_url = None
            if img_el:
                srcset = img_el.get("srcset", "")
                image_url = srcset.split(" ")[0] if srcset else img_el.get("src")

            # Product URL
            link_el = tile.select_one("a[href]")
            product_url = None
            if link_el:
                href = link_el["href"]
                product_url = href if href.startswith("http") else f"{BASE}{href}"

            return Product(
                store="aldi_ireland",
                name=name,
                price=price,
                category=category,
                image_url=image_url,
                product_url=product_url,
                unit_price=unit_price,
            )
        except Exception as exc:
            self.logger.debug(f"Error parsing Aldi tile: {exc}")
            return None

    # ── Product detail (nutrition) ─────────────────────────────────────────────
    def enrich_with_nutrition(self, product: Product) -> Product:
        if not product.product_url:
            return product
        resp = self.get(product.product_url)
        if not resp:
            return product

        soup = BeautifulSoup(resp.text, "lxml")
        nutrition = {}

        for script in soup.select('script[type="application/ld+json"]'):
            try:
                data = json.loads(script.string or "{}")
                if isinstance(data, list):
                    data = data[0]
                n = data.get("nutrition", {})
                if n:
                    nutrition = {k: v for k, v in n.items() if k != "@type"}
                    break
            except (json.JSONDecodeError, AttributeError):
                pass

        if not nutrition:
            table = soup.select_one("[class*='nutrition'], table")
            if table:
                for row in table.select("tr"):
                    cells = row.select("td, th")
                    if len(cells) >= 2:
                        key = cells[0].get_text(strip=True)
                        val = cells[1].get_text(strip=True)
                        if key:
                            nutrition[key] = val

        product.nutrition = nutrition
        return product


# ── Helpers ────────────────────────────────────────────────────────────────────
def _parse_first_price(raw: str) -> float | None:
    """
    Aldi price strings look like 'Save 40%€0.59€0.99' — we want
    the first euro price (the current/sale price).
    """
    match = re.search(r"€\s*([\d]+\.[\d]+|[\d]+)", raw)
    if match:
        return float(match.group(1))
    match = re.search(r"[\d]+\.[\d]+|[\d]+", raw.replace(",", "."))
    return float(match.group()) if match else None
