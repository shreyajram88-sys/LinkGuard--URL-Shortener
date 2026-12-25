import ipaddress
import re
from collections.abc import Collection
from urllib.parse import quote, urlsplit, urlunsplit

import idna

MAX_URL_LENGTH = 2048
_FORBIDDEN = re.compile(r"[\x00-\x1f\x7f\\]")
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")
_DEFAULT_PORTS = {"http": 80, "https": 443}
_SAFE = "/?:@!$&'()*+,;=%-._~[]"


class UrlRejected(ValueError):
    pass


def _canonical_ip(host: str) -> str | None:
    last_label = host.rsplit(".", 1)[-1]
    # browsers treat 2130706433 and 0x7f.1 as IPv4
    looks_like_ip = ":" in host or last_label.isdigit() or last_label.startswith("0x")
    if not looks_like_ip:
        return None
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise UrlRejected("The URL has an invalid IP address.") from None
    effective = getattr(address, "ipv4_mapped", None) or address
    if not effective.is_global or effective.is_multicast:
        raise UrlRejected("Private and local network addresses are not allowed.")
    return f"[{address}]" if address.version == 6 else str(address)


def _canonical_host(host: str) -> str:
    host = host.lower().removesuffix(".")
    if ip := _canonical_ip(host):
        return ip
    if "." not in host or host.endswith(_LOCAL_SUFFIXES):
        raise UrlRejected("The URL must use a public domain name.")
    try:
        return idna.encode(host, uts46=True).decode("ascii")
    except idna.IDNAError:
        raise UrlRejected("The URL has an invalid domain name.") from None


def normalize_url(raw: str, own_hosts: Collection[str] = ()) -> str:
    url = raw.strip(" ")
    if len(url) > MAX_URL_LENGTH:
        raise UrlRejected(f"The URL is longer than {MAX_URL_LENGTH} characters.")
    if _FORBIDDEN.search(url):
        raise UrlRejected("The URL contains control characters or backslashes.")
    try:
        parts = urlsplit(url)
        port = parts.port
        host = parts.hostname
    except ValueError:
        raise UrlRejected("The URL is malformed.") from None
    if parts.scheme not in _DEFAULT_PORTS:
        raise UrlRejected("The URL must start with http:// or https://.")
    if not host:
        raise UrlRejected("The URL has no domain name.")
    if "@" in parts.netloc:
        raise UrlRejected("URLs containing a username or password are not allowed.")

    host = _canonical_host(host)
    if host in own_hosts:
        raise UrlRejected("This URL already points to this shortener.")
    netloc = host if port in (None, _DEFAULT_PORTS[parts.scheme]) else f"{host}:{port}"
    result = urlunsplit((
        parts.scheme,
        netloc,
        quote(parts.path or "/", safe=_SAFE),
        quote(parts.query, safe=_SAFE),
        quote(parts.fragment, safe=_SAFE),
    ))
    if len(result) > MAX_URL_LENGTH:
        raise UrlRejected(f"The URL is longer than {MAX_URL_LENGTH} characters.")
    return result
