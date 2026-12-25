from app.services.rate_limit import RateLimiter, client_key


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def test_blocks_after_capacity_then_refills():
    clock = Clock()
    limiter = RateLimiter(capacity=2, window_seconds=60, clock=clock)
    assert limiter.retry_after("a") == 0
    assert limiter.retry_after("a") == 0
    assert limiter.retry_after("a") == 30
    clock.now = 30
    assert limiter.retry_after("a") == 0


def test_clients_have_independent_buckets():
    limiter = RateLimiter(1, 60)
    limiter.retry_after("a")
    assert limiter.retry_after("b") == 0


def test_number_of_tracked_clients_is_bounded():
    limiter = RateLimiter(1, 60, max_clients=3)
    for i in range(10):
        limiter.retry_after(str(i))
    assert len(limiter) == 3


def test_forwarded_header_ignored_without_trusted_proxy():
    assert client_key("9.9.9.9", "1.2.3.4", 0) == "9.9.9.9"


def test_uses_address_appended_by_trusted_proxy_not_spoofed_prefix():
    assert client_key("10.0.0.1", "6.6.6.6, 1.2.3.4", 1) == "1.2.3.4"


def test_malformed_forwarded_header_falls_back_to_peer():
    assert client_key("10.0.0.1", "garbage", 1) == "10.0.0.1"


def test_ipv6_addresses_share_a_64_bucket():
    assert client_key("2001:db8::1", None, 0) == client_key("2001:db8::ffff", None, 0)
