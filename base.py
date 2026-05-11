"""
Base scraper class with shared utilities for all Irish grocery scrapers.

curl_cffi vs requests
─────────────────────
curl_cffi impersonates a real Chrome TLS fingerprint at the TCP/SSL layer.
Cloudflare (Tesco) and Incapsula (Dunnes) inspect the TLS handshake — a plain
requests.Session always looks like Python regardless of User-Agent spoofing.
curl_cffi fixes this at the root, not the surface.

Install:  pip install curl-cffi
If not installed, the base falls back to plain requests (fine for Aldi/Lidl/
SuperValu which don't use fingerprint-based bot detection).
"""

import time
import random
import logging
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from typing import Optional
from datetime import datetime
from pathlib import Path

# ── curl_cffi with graceful fallback to requests ───────────────────────────────
try:
    from curl_cffi import requests as cffi_requests
    from curl_cffi.requests import Session as CurlSession
    CURL_CFFI_AVAILABLE = True
except ImportError:
    import requests as cffi_requests
    CurlSession = None
    CURL_CFFI_AVAILABLE = False

import requests as std_requests

# ── Logging setup ──────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s  %(message)s",
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(Path(__file__).parent.parent / "logs" / "scraper.log"),
    ],
)


# ── Product data model ─────────────────────────────────────────────────────────
@dataclass
class Product:
    store: str
    name: str
    price: Optional[float]
    currency: str = "EUR"
    category: Optional[str] = None
    subcategory: Optional[str] = None
    image_url: Optional[str] = None
    product_url: Optional[str] = None
    unit_price: Optional[str] = None
    nutrition: dict = field(default_factory=dict)
    scraped_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())

    def to_dict(self) -> dict:
        return asdict(self)


# ── Realistic browser headers ──────────────────────────────────────────────────
USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.4 Safari/605.1.15",
]

BASE_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-IE,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
}

IMPERSONATE_VERSION = "chrome120"


# ── Base scraper ───────────────────────────────────────────────────────────────
class BaseScraper(ABC):
    """
    Two session modes:
      use_curl_cffi=True  →  CurlSession(impersonate="chrome120")
                             Beats Cloudflare/Incapsula TLS fingerprinting.
                             Required for Tesco and Dunnes.
      use_curl_cffi=False →  standard requests.Session
                             Fine for Aldi, Lidl, SuperValu.
    """

    store_name: str = "unknown"
    base_url: str = ""
    use_curl_cffi: bool = True

    MIN_DELAY: float = 1.5
    MAX_DELAY: float = 4.0

    def __init__(self):
        self.logger = logging.getLogger(self.store_name)
        self.session = self._build_session()
        self.products: list[Product] = []

        if self.use_curl_cffi and not CURL_CFFI_AVAILABLE:
            self.logger.warning(
                "curl_cffi not installed — falling back to plain requests. "
                "This scraper may receive 403s from bot detection.\n"
                "Fix: pip install curl-cffi"
            )

    def _build_session(self):
        if self.use_curl_cffi and CURL_CFFI_AVAILABLE:
            s = CurlSession(impersonate=IMPERSONATE_VERSION)
            s.headers.update(BASE_HEADERS)
            s.headers["User-Agent"] = random.choice(USER_AGENTS)
            return s
        else:
            s = std_requests.Session()
            s.headers.update(BASE_HEADERS)
            s.headers["User-Agent"] = random.choice(USER_AGENTS)
            return s

    def warm_up(self):
        """Fetch homepage first to collect cookies before hitting category pages."""
        self.logger.info(f"Warming up session on {self.base_url} …")
        self.session.headers["User-Agent"] = random.choice(USER_AGENTS)
        try:
            resp = self.session.get(self.base_url, timeout=20)
            self.logger.info(f"Warm-up: HTTP {resp.status_code}")
            time.sleep(random.uniform(3.0, 6.0))
        except Exception as exc:
            self.logger.warning(f"Warm-up failed: {exc}")

    def get(self, url: str, allow_404: bool = False, **kwargs):
        self.session.headers["User-Agent"] = random.choice(USER_AGENTS)
        time.sleep(random.uniform(self.MIN_DELAY, self.MAX_DELAY))

        for attempt in range(1, 4):
            try:
                resp = self.session.get(url, timeout=20, **kwargs)
                if resp.status_code == 200:
                    return resp
                elif resp.status_code == 404 and allow_404:
                    return resp   # caller handles it as end-of-pagination
                elif resp.status_code == 429:
                    wait = 30 * attempt
                    self.logger.warning(f"Rate-limited on {url}. Waiting {wait}s …")
                    time.sleep(wait)
                elif resp.status_code in (403, 401):
                    mode = "curl_cffi active" if (self.use_curl_cffi and CURL_CFFI_AVAILABLE) else "curl_cffi NOT active — pip install curl-cffi"
                    self.logger.error(f"Access denied ({resp.status_code}) for {url}. [{mode}]")
                    return None
                else:
                    self.logger.warning(f"HTTP {resp.status_code} for {url} (attempt {attempt}/3)")
                    time.sleep(5 * attempt)
            except Exception as exc:
                self.logger.error(f"Request error for {url}: {exc} (attempt {attempt}/3)")
                time.sleep(10)
        return None

    @abstractmethod
    def get_categories(self) -> list[dict]:
        """Return a list of {name, url} category dicts."""

    @abstractmethod
    def scrape_category(self, category: dict) -> list[Product]:
        """Scrape all products from a single category page (with pagination)."""

    def run(self, max_categories: int | None = None) -> list[Product]:
        self.logger.info(f"Starting scrape of {self.store_name} …")
        self.warm_up()
        categories = self.get_categories()
        self.logger.info(f"Found {len(categories)} categories.")

        if max_categories:
            categories = categories[:max_categories]
            self.logger.info(f"Limiting to {max_categories} categories for this run.")

        for cat in categories:
            self.logger.info(f"  Scraping category: {cat.get('name', cat.get('url'))}")
            try:
                products = self.scrape_category(cat)
                self.products.extend(products)
                self.logger.info(f"  → {len(products)} products scraped.")
            except Exception as exc:
                self.logger.error(f"  Error scraping {cat}: {exc}", exc_info=True)

        self.logger.info(f"Finished {self.store_name}. Total products: {len(self.products)}")
        return self.products

    def save_results(self, output_dir: str | Path = "data") -> Path:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
        out_path = output_dir / f"{self.store_name}_{ts}.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump([p.to_dict() for p in self.products], f, indent=2, ensure_ascii=False)
        self.logger.info(f"Results saved → {out_path}")
        return out_path
