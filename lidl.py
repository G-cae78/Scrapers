##
#//
#//  Untitled.swift
#//  iCart
#//
#//  Created by George Anayo-Ezikeoha on 13/03/2026.

"""
Lidl Ireland scraper  →  lidl.ie
──────────────────────────────────
Lidl's shop is Nuxt 3 SSR. Product data is embedded in the initial HTML as:

  <script id="__NUXT_DATA__" type="application/json">[[...], {...}, ...]</script>

This is @nuxt/devalue array format — a flat array where objects and arrays
store integer indices as values pointing to other positions in the array.
At runtime the browser reconstructs window.__NUXT__ from this, but requests
only sees the raw HTML so we must walk the array ourselves.

Array structure (confirmed March 2026):
  arr[1]  = {data:2, state:..., ...}         ← root NUXT object
  arr[3]  = {fixQueryParams:4, "$xxx":5}     ← data dict (dynamic key)
  arr[5]  = {numFound:N, offset:N, items:N, fetchsize:N, ...}  ← search result (all values are indices)
  arr[arr[5].items]  = [idx, idx, ...]        ← array of item index pointers
  arr[item_idx]      = {gridbox:N, ...}
  arr[gridbox_N]     = {data:N, ...}
  arr[data_N]        = {title:N, price:N, image_V1:N, canonicalPath:N, ...}

Search URL: https://www.lidl.ie/q/search?q=*&offset=N&fetchsize=48
  → numFound=630 total products, paginate via offset
  → Only /q/search works; /c/ category URLs return 404

No Cloudflare — plain requests works fine.
"""

import re
import json
from bs4 import BeautifulSoup
from .base import BaseScraper, Product

BASE = "https://www.lidl.ie"
SEARCH_URL = f"{BASE}/q/search"
FETCH_SIZE = 48


class LidlScraper(BaseScraper):
    store_name = "lidl_ireland"
    base_url = BASE
    use_curl_cffi = False
    MIN_DELAY = 1.5
    MAX_DELAY = 3.5

    def get_categories(self) -> list[dict]:
        return [{"name": "All Products", "url": f"{SEARCH_URL}?q=*"}]

    def scrape_category(self, category: dict) -> list[Product]:
        products = []
        offset = 0

        while True:
            url = f"{SEARCH_URL}?q=*&offset={offset}&fetchsize={FETCH_SIZE}"
            resp = self.get(url)
            if not resp:
                break

            search = _extract_nuxt_search(resp.text)
            if not search:
                self.logger.warning(f"Lidl: no __NUXT_DATA__ at offset={offset}")
                break

            arr      = search["arr"]
            sr       = search["sr"]
            num_found = arr[sr["numFound"]]
            items_arr = arr[sr["items"]]  # list of item indices

            if not items_arr:
                break

            for item_idx in items_arr:
                product = _parse_item(arr, item_idx, self.logger)
                if product:
                    products.append(product)

            offset += len(items_arr)
            self.logger.info(f"  Lidl: {offset}/{num_found}")

            if offset >= num_found:
                break

        return products

    def enrich_with_nutrition(self, product: Product) -> Product:
        return product


# ── Devalue array helpers ──────────────────────────────────────────────────────

def _extract_nuxt_search(html: str) -> dict | None:
    """
    Parse <script id="__NUXT_DATA__"> devalue array and return:
      { arr: [...], sr: {numFound:idx, offset:idx, items:idx, ...} }
    Returns None if the tag is missing or unparseable.
    """
    soup = BeautifulSoup(html, "lxml")
    tag = soup.find("script", id="__NUXT_DATA__")
    if not tag:
        return None

    try:
        arr = json.loads(tag.string or "")
    except (json.JSONDecodeError, TypeError):
        return None

    if not isinstance(arr, list) or len(arr) < 6:
        return None

    # arr[3] = {fixQueryParams: 4, "$dynamicKey": 5}
    data_dict = arr[3] if isinstance(arr[3], dict) else None
    if not data_dict:
        return None

    # The search result is under the non-fixQueryParams key
    sr_ref = next((v for k, v in data_dict.items() if k != "fixQueryParams"), None)
    if sr_ref is None:
        return None

    sr = arr[sr_ref] if isinstance(arr[sr_ref], dict) else None
    if not sr or "items" not in sr or "numFound" not in sr:
        return None

    return {"arr": arr, "sr": sr}


def _resolve(arr: list, idx):
    """Resolve one level — return the value at arr[idx], or idx if not an int."""
    if not isinstance(idx, int) or idx < 0 or idx >= len(arr):
        return idx
    return arr[idx]


def _parse_item(arr: list, item_idx: int, logger) -> Product | None:
    try:
        item = arr[item_idx]
        if not isinstance(item, dict):
            return None

        gb = _resolve(arr, item.get("gridbox"))
        if not isinstance(gb, dict):
            return None

        data = _resolve(arr, gb.get("data"))
        if not isinstance(data, dict):
            return None

        # Title
        name = _resolve(arr, data.get("title"))
        if not isinstance(name, str) or not name.strip():
            name = _resolve(arr, data.get("fullTitle"))
        if not isinstance(name, str) or not name.strip():
            return None

        # Price — price object has a "price" key pointing to the float index
        price_obj = _resolve(arr, data.get("price"))
        price = None
        unit_price = None
        if isinstance(price_obj, dict):
            raw_price = _resolve(arr, price_obj.get("price"))
            if isinstance(raw_price, (int, float)) and raw_price > 0:
                price = float(raw_price)
            pkg_obj = _resolve(arr, price_obj.get("packaging"))
            if isinstance(pkg_obj, dict):
                pkg_text = _resolve(arr, pkg_obj.get("text"))
                if isinstance(pkg_text, str) and pkg_text:
                    unit_price = pkg_text

        # Image — prefer image_V1.image
        img_v1 = _resolve(arr, data.get("image_V1"))
        image_url = None
        if isinstance(img_v1, dict):
            image_url = _resolve(arr, img_v1.get("image"))
            if not isinstance(image_url, str):
                image_url = None
        if not image_url:
            img_list = _resolve(arr, data.get("imageList"))
            if isinstance(img_list, list) and img_list:
                image_url = _resolve(arr, img_list[0])
                if not isinstance(image_url, str):
                    image_url = None

        # Product URL
        canonical = _resolve(arr, data.get("canonicalPath"))
        product_url = f"{BASE}{canonical}" if isinstance(canonical, str) and canonical else None

        # Category
        category = _resolve(arr, data.get("category"))
        if not isinstance(category, str):
            category = "General"

        # Brand
        brand_obj = _resolve(arr, data.get("brand"))
        brand = None
        if isinstance(brand_obj, dict):
            brand = _resolve(arr, brand_obj.get("name"))
            if not isinstance(brand, str):
                brand = None

        return Product(
            store="lidl_ireland",
            name=name,
            price=price,
            category=category,
            subcategory=brand,
            image_url=image_url,
            product_url=product_url,
            unit_price=unit_price,
        )
    except Exception as exc:
        logger.debug(f"Lidl item parse error: {exc}")
        return None
