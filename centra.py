#

"""
Centra Ireland scraper  →  centra.ie/offers
────────────────────────────────────────────
centra.ie is a Vue.js SSR site (NOT the Musgrave shop.supervalu.ie platform).
It has no online shop or full product catalogue — only a Special Offers page.

Confirmed data structure (March 2026):
  /offers page contains all current offers as SSR HTML
  Selector: .item[class*="product-id-"]
  - product ID: class "product-id-{N}"
  - variety ID: class "product-variety-id-{N}"
  - price/offer text: p.message  (e.g. "€8", "2 for €5")
  - name: .product-name
  - valid until: .offer-valid
  - image: img src = https://centra.ie/thumbnail/400x400/var/files/brandbank/{...}.jpg

No pagination — all offers are on a single page (~40 products).
No login required. Plain requests works (no Cloudflare protection).

NOTE: This scraper captures OFFERS only, not the full product range.
      For full grocery data from the Musgrave/SuperValu platform, see dunnes.py.
"""

import re
from bs4 import BeautifulSoup
from .base import BaseScraper, Product

BASE = "https://centra.ie"
OFFERS_URL = f"{BASE}/offers"


class CentraScraper(BaseScraper):
    store_name = "centra"
    base_url = BASE
    use_curl_cffi = False
    MIN_DELAY = 1.0
    MAX_DELAY = 3.0

    def get_categories(self) -> list[dict]:
        return [{"name": "Special Offers", "url": OFFERS_URL}]

    def scrape_category(self, category: dict) -> list[Product]:
        resp = self.get(OFFERS_URL)
        if not resp:
            return []

        soup = BeautifulSoup(resp.text, "lxml")
        items = soup.select(".item[class*='product-id-']")
        self.logger.info(f"Centra: found {len(items)} offer tiles")

        products = []
        for item in items:
            product = self._parse_item(item)
            if product:
                products.append(product)
        return products

    def _parse_item(self, item) -> Product | None:
        try:
            # Product ID from class e.g. "product-id-14063"
            cls = item.get("class", [])
            cls_str = " ".join(cls) if isinstance(cls, list) else str(cls)
            pid_match = re.search(r"product-id-(\d+)", cls_str)
            if not pid_match:
                return None
            product_id = pid_match.group(1)

            # Name
            name_el = item.select_one(".product-name")
            name = name_el.get_text(strip=True) if name_el else None
            if not name:
                img = item.select_one("img")
                name = img.get("alt") if img else None
            if not name:
                return None

            # Offer price — in <p class="message">
            message_el = item.select_one("p.message")
            offer_text = message_el.get_text(strip=True) if message_el else None
            price = _parse_price(offer_text)

            # Valid until — in .offer-valid
            valid_el = item.select_one(".offer-valid")
            valid_text = valid_el.get_text(strip=True) if valid_el else None

            # Image
            img_el = item.select_one("img")
            image_url = img_el.get("src") if img_el else None
            # Upgrade to full resolution
            if image_url:
                image_url = re.sub(r"/thumbnail/\d+x\d+/", "/var/files/", image_url)
                # Keep thumbnail if full resolution URL isn't predictable
                image_url = img_el.get("src")

            product_url = f"{BASE}/offers#{product_id}"

            return Product(
                store="centra",
                name=name,
                price=price,
                category="Special Offers",
                subcategory=None,
                image_url=image_url,
                product_url=product_url,
                unit_price=offer_text,   # e.g. "2 for €5", "€8"
                nutrition={},
            )
        except Exception as exc:
            self.logger.debug(f"Centra item parse error: {exc}")
            return None

    def enrich_with_nutrition(self, product: Product) -> Product:
        return product  # centra.ie offers page has no nutrition data


def _parse_price(text: str | None) -> float | None:
    """Extract a float price from offer strings like '€8', '2 for €5', '3 for €10'."""
    if not text:
        return None
    # "2 for €5" → price per unit = 5/2 = 2.50
    multi_match = re.match(r"(\d+)\s+for\s+€([\d.]+)", text, re.IGNORECASE)
    if multi_match:
        qty = int(multi_match.group(1))
        total = float(multi_match.group(2))
        return round(total / qty, 2)
    # Simple "€8" or "€2.30"
    simple_match = re.search(r"€([\d]+\.[\d]+|[\d]+)", text)
    if simple_match:
        return float(simple_match.group(1))
    return None
