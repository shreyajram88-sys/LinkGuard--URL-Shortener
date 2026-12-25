from app.services.cache import MISS, LinkCache


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def test_unknown_key_is_a_miss():
    assert LinkCache(2).get("a") is MISS


def test_returns_stored_link():
    cache = LinkCache(2)
    cache.put("a", "link")
    assert cache.get("a") == "link"


def test_evicts_least_recently_used():
    cache = LinkCache(2)
    cache.put("a", 1)
    cache.put("b", 2)
    cache.get("a")
    cache.put("c", 3)
    assert cache.get("b") is MISS
    assert cache.get("a") == 1


def test_missing_code_is_remembered_until_ttl():
    clock = Clock()
    cache = LinkCache(2, missing_ttl=5, clock=clock)
    cache.put_missing("x")
    assert cache.get("x") is None
    clock.now = 5
    assert cache.get("x") is MISS


def test_missing_codes_do_not_evict_real_links():
    cache = LinkCache(1)
    cache.put("a", 1)
    for i in range(10):
        cache.put_missing(f"x{i}")
    assert cache.get("a") == 1


def test_invalidate_clears_both_kinds():
    cache = LinkCache(2)
    cache.put("a", 1)
    cache.put_missing("b")
    cache.invalidate("a")
    cache.invalidate("b")
    assert cache.get("a") is MISS and cache.get("b") is MISS


def test_zero_size_disables_caching():
    cache = LinkCache(0)
    cache.put("a", 1)
    cache.put_missing("b")
    assert cache.get("a") is MISS and cache.get("b") is MISS


def test_fill_started_before_an_invalidation_is_discarded():
    cache = LinkCache(2)
    epoch = cache.epoch
    cache.invalidate("a")  # link disabled while the database read was in flight
    cache.fill("a", "stale", epoch)
    assert cache.get("a") is MISS


def test_fill_stores_links_and_missing_codes():
    cache = LinkCache(2)
    cache.fill("a", "link", cache.epoch)
    cache.fill("b", None, cache.epoch)
    assert cache.get("a") == "link"
    assert cache.get("b") is None
