#

"""
Dunnes Stores scraper  →  dunnesstoresgrocery.com
SuperValu scraper      →  shop.supervalu.ie

BOTH run on the Musgrave mi9cloud platform and embed all product data as:
  window.__PRELOADED_STATE__.departments.productCardDictionary
in the initial HTML — a JSON dict keyed by SKU, no JS execution needed.

Confirmed product fields (March 2026):
  name, price (e.g. "€1.69"), unitPrice (e.g. "€0.28 each"),
  image.cell (CDN URL), sku, brand

Dunnes:    rsid=258,  base=dunnesstoresgrocery.com
SuperValu: rsid=5550, base=shop.supervalu.ie

All products load on page 1 — no pagination needed.
"""

import re
import json
from bs4 import BeautifulSoup
from .base import BaseScraper, Product

# ── Dunnes ─────────────────────────────────────────────────────────────────────

DUNNES_BASE = "https://www.dunnesstoresgrocery.com"
DUNNES_RSID = "258"

DUNNES_CATEGORIES = [
    {"name": "Fresh Fruit",            "slug": "fresh-fruit-id-50066"},
    {"name": "Fresh Vegetables",       "slug": "fresh-vegetables-id-47183"},
    {"name": "Fresh Meat & Poultry",   "slug": "fresh-meat-poultry-id-47181"},
    {"name": "Chilled Fish & Seafood", "slug": "chilled-fish-seafood-id-50101"},
    {"name": "Chilled Food",           "slug": "chilled-food-id-47173"},
    {"name": "Bakery",                 "slug": "bakery-id-47171"},
    {"name": "Food Cupboard",          "slug": "food-cupboard-id-47177"},
    {"name": "Frozen Food",            "slug": "frozen-food-id-47185"},
    {"name": "Drinks",                 "slug": "drinks-id-47175"},
    {"name": "Nourish",                "slug": "nourish-id-47193"},
    {"name": "Baby",                   "slug": "baby-id-47169"},
    {"name": "Toiletries",             "slug": "toiletries-id-47201"},
    {"name": "Household & Cleaning",   "slug": "household-cleaning-id-47189"},
    {"name": "Pet Care",               "slug": "pet-care-id-47195"},
]


class DunnesScraper(BaseScraper):
    store_name = "dunnes_stores"
    base_url = DUNNES_BASE
    use_curl_cffi = True
    MIN_DELAY = 2.0
    MAX_DELAY = 4.5

    def get_categories(self) -> list[dict]:
        return [
            {"name": c["name"],
             "url": f"{DUNNES_BASE}/sm/delivery/rsid/{DUNNES_RSID}/categories/{c['slug']}"}
            for c in DUNNES_CATEGORIES
        ]

    def scrape_category(self, category: dict) -> list[Product]:
        resp = self.get(category["url"])
        if not resp:
            return []
        state = _extract_preloaded_state(resp.text)
        if not state:
            self.logger.warning(f"No __PRELOADED_STATE__ for {category['url']}")
            return []
        return _parse_musgrave_products(
            state, store="dunnes_stores",
            base_url=DUNNES_BASE, rsid=DUNNES_RSID,
            category=category["name"], logger=self.logger
        )

    def enrich_with_nutrition(self, product: Product) -> Product:
        return product  # Nutrition in description HTML — skip for now


# ── SuperValu (Centra replacement) ─────────────────────────────────────────────

SV_BASE = "https://shop.supervalu.ie"
SV_RSID = "5550"

SV_CATEGORIES = [
    {"name": "Fruit & Vegetables",    "id": "O100001"},
    {"name": "Meat, Poultry & Fish",  "id": "O100002"},
    {"name": "Dairy, Eggs & Chilled", "id": "O100003"},
    {"name": "Bakery",                "id": "O100004"},
    {"name": "Food Cupboard",         "id": "O100005"},
    {"name": "Frozen",                "id": "O100006"},
    {"name": "Drinks",                "id": "O100007"},
    {"name": "Health & Beauty",       "id": "O100009"},
    {"name": "Household",             "id": "O100010"},
    {"name": "Baby & Toddler",        "id": "O100011"},
    {"name": "Pet",                   "id": "O100012"},
]


class SuperValuScraper(BaseScraper):
    """SuperValu — same Musgrave __PRELOADED_STATE__ platform as Dunnes."""
    store_name = "supervalu"
    base_url = SV_BASE
    use_curl_cffi = False
    MIN_DELAY = 1.5
    MAX_DELAY = 3.5

    def _cat_url(self, name: str, cat_id: str) -> str:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        return f"{SV_BASE}/sm/delivery/rsid/{SV_RSID}/categories/{slug}-id-{cat_id}"

    def get_categories(self) -> list[dict]:
        return [
            {"name": c["name"], "url": self._cat_url(c["name"], c["id"])}
            for c in SV_CATEGORIES
        ]

    def scrape_category(self, category: dict) -> list[Product]:
        resp = self.get(category["url"])
        if not resp:
            return []
        state = _extract_preloaded_state(resp.text)
        if not state:
            self.logger.warning(f"No __PRELOADED_STATE__ for {category['url']}")
            return []
        return _parse_musgrave_products(
            state, store="supervalu",
            base_url=SV_BASE, rsid=SV_RSID,
            category=category["name"], logger=self.logger
        )

    def enrich_with_nutrition(self, product: Product) -> Product:
        return product


# ── Shared Musgrave helpers ────────────────────────────────────────────────────

def _extract_preloaded_state(html: str) -> dict | None:
    """
    Extract window.__PRELOADED_STATE__ JSON from page HTML.
    Both Dunnes and SuperValu embed it in a <script> tag like:
      window.__PRELOADED_STATE__={"additionalCharges":...};
    """
    # Find the script tag containing the state
    soup = BeautifulSoup(html, "lxml")
    for script in soup.select("script:not([src])"):
        text = script.string or ""
        if "__PRELOADED_STATE__" not in text:
            continue
        # Extract from the assignment
        m = re.search(r"window\.__PRELOADED_STATE__\s*=\s*(\{)", text)
        if not m:
            continue
        start = m.start(1)
        # Find the matching closing brace
        json_str = _extract_balanced_braces(text, start)
        if json_str:
            try:
                return json.loads(json_str)
            except json.JSONDecodeError:
                pass
    return None


def _extract_balanced_braces(text: str, start: int) -> str | None:
    """Extract a complete JSON object starting at `start` index."""
    depth = 0
    in_string = False
    escape_next = False
    for i in range(start, len(text)):
        ch = text[i]
        if escape_next:
            escape_next = False
            continue
        if ch == "\\" and in_string:
            escape_next = True
            continue
        if ch == '"' and not escape_next:
            in_string = not in_string
            continue
        if in_string:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def _parse_musgrave_products(state: dict, store: str, base_url: str,
                              rsid: str, category: str, logger) -> list[Product]:
    """Parse products from __PRELOADED_STATE__.departments.productCardDictionary."""
    product_dict = state.get("departments", {}).get("productCardDictionary", {})
    if not product_dict:
        logger.warning(f"Empty productCardDictionary for {store}/{category}")
        return []

    products = []
    for sku, p in product_dict.items():
        try:
            name = p.get("name")
            if not name:
                continue

            # Price comes as "€1.69" string
            price = _parse_euro(p.get("price", ""))
            unit_price = p.get("unitPrice")  # already formatted e.g. "€0.28 each"

            # Image: .image.cell is the thumbnail CDN URL
            image_url = (p.get("image") or {}).get("cell")

            brand = p.get("brand") or None

            # Build product URL
            name_slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            product_url = f"{base_url}/sm/delivery/rsid/{rsid}/product/{name_slug}-id-{sku}"

            products.append(Product(
                store=store,
                name=name,
                price=price,
                category=category,
                subcategory=brand,
                image_url=image_url,
                product_url=product_url,
                unit_price=unit_price,
            ))
        except Exception as exc:
            logger.debug(f"Error parsing {store} product {sku}: {exc}")

    return products


def _parse_euro(raw: str) -> float | None:
    if not raw:
        return None
    m = re.search(r"[\d]+\.[\d]+|[\d]+", str(raw).replace(",", "."))
    return float(m.group()) if m else None
