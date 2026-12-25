from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

from app.services.clicks import ClickBuffer


class Metrics:
    def __init__(self, clicks: ClickBuffer):
        self.registry = CollectorRegistry()
        self.requests = Histogram(
            "linkguard_request_seconds", "Request duration", ["method", "route", "status"],
            registry=self.registry,
            buckets=(.0005, .001, .0025, .005, .01, .025, .05, .1, .25, .5, 1, 2.5))
        self._redirect_labels = {"method": "GET", "route": "/{code}", "status": "302"}
        self.redirects = Counter(
            "linkguard_redirects", "Short link visits", ["outcome"], registry=self.registry)
        self.cache = Counter(
            "linkguard_cache_lookups", "Link cache lookups", ["result"], registry=self.registry)
        self.submissions = Counter(
            "linkguard_submissions", "Submitted links by risk decision", ["action"], registry=self.registry)
        Gauge("linkguard_click_queue_size", "Clicks waiting to be saved",
              registry=self.registry).set_function(lambda: len(clicks))
        Gauge("linkguard_clicks_dropped", "Clicks lost since startup",
              registry=self.registry).set_function(lambda: clicks.dropped)

    def average_redirect_ms(self) -> float | None:
        count = self.registry.get_sample_value("linkguard_request_seconds_count", self._redirect_labels)
        if not count:
            return None
        total = self.registry.get_sample_value("linkguard_request_seconds_sum", self._redirect_labels)
        return round(total / count * 1000, 2)
