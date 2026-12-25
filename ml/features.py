import math
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

import tldextract

# bundled suffix list only, no download. Private suffixes make each github.io site its own domain
_extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None, include_psl_private_domains=True)
# anyone can publish pages on these, so the domain name says nothing about the page
SHARED_PLATFORMS = frozenset(
    (Path(__file__).parent / "shared_platforms.txt").read_text(encoding="utf-8").split())

_IP = re.compile(r"[\d.]+|\[.*\]")


def _host(url: str) -> str:
    # scheme and www say more about how a dataset was collected than about the site
    return (urlsplit(url).hostname or "").removeprefix("www.")


def registered_domain(url: str) -> str:
    host = urlsplit(url).hostname or ""
    return _extract(host).top_domain_under_public_suffix or host


def domain_text(url: str) -> str:
    return f"^{registered_domain(url)}$"


def host_text(url: str) -> str:
    return f"^{_host(url)}$"


def url_text(url: str) -> str:
    parts = urlsplit(url)
    query = f"?{parts.query}" if parts.query else ""
    return f"^{_host(url)}{parts.path.rstrip('/')}{query}$".lower()


def _entropy(text: str) -> float:
    return -sum(n / len(text) * math.log2(n / len(text)) for n in Counter(text).values())


def lexical_features(urls: list[str]) -> tuple[list[str], list[list[float]]]:
    names = ["host_length", "host_dots", "host_hyphens", "host_digits", "host_entropy", "host_is_ip",
             "longest_label", "path_length", "path_depth", "query_length", "url_digits", "url_symbols"]
    rows = []
    for url in urls:
        host, parts = _host(url), urlsplit(url)
        rest = parts.path + parts.query
        rows.append([
            len(host), host.count("."), host.count("-"), sum(c.isdigit() for c in host), _entropy(host),
            float(bool(_IP.fullmatch(host))), max(map(len, host.split("."))), len(parts.path),
            parts.path.strip("/").count("/") + bool(parts.path.strip("/")), len(parts.query),
            sum(c.isdigit() for c in rest), sum(not c.isalnum() for c in rest),
        ])
    return names, rows
