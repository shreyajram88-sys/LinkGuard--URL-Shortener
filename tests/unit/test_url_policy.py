import pytest

from app.services.url_policy import UrlRejected, normalize_url

OWN = {"lnk.example"}


@pytest.mark.parametrize("raw,expected", [
    ("https://Example.COM/Path?Q=1#Frag", "https://example.com/Path?Q=1#Frag"),
    ("  http://example.com  ", "http://example.com/"),
    ("https://example.com:443/a", "https://example.com/a"),
    ("http://example.com:8080/a", "http://example.com:8080/a"),
    ("https://bücher.de/x", "https://xn--bcher-kva.de/x"),
    ("https://example.com./x", "https://example.com/x"),
    ("https://example.com/a b", "https://example.com/a%20b"),
    ("https://example.com/a%20b", "https://example.com/a%20b"),
    ("http://8.8.8.8/x", "http://8.8.8.8/x"),
])
def test_normalizes_valid_urls(raw, expected):
    assert normalize_url(raw, OWN) == expected


@pytest.mark.parametrize("raw", [
    "", "example.com", "javascript:alert(1)", "data:text/html,hi", "ftp://example.com",
    "https://", "https://paypal.com@evil.example/", "https://user:pw@example.com/",
    "https://example.com/\r\nSet-Cookie:x=1", "https://exa\tmple.com/", "https://example.com\\@evil.com/",
    "http://localhost/", "http://app.localhost/", "http://127.0.0.1/", "http://192.168.1.1/admin",
    "http://169.254.169.254/latest", "http://[::1]/", "http://[::ffff:10.0.0.1]/",
    "http://2130706433/", "http://0x7f.1/", "http://intranet/", "http://printer.local/",
    "https://example.com:99999/", "https://LNK.example/abc", "https://-bad-.com/",
    "https://example.com/" + "a" * 2048,
])
def test_rejects_unsafe_or_malformed_urls(raw):
    with pytest.raises(UrlRejected):
        normalize_url(raw, OWN)
