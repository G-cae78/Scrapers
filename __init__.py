#

from .tesco    import TescoScraper
from .dunnes   import DunnesScraper, SuperValuScraper
from .centra   import CentraScraper   # centra.ie/offers
from .aldi     import AldiScraper
from .lidl     import LidlScraper

__all__ = [
    "TescoScraper",
    "DunnesScraper",
    "SuperValuScraper",
    "CentraScraper",
    "AldiScraper",
    "LidlScraper",
]
