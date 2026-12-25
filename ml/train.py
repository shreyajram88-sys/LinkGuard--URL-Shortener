"""Train and evaluate the phishing model: python -m ml.train --data path/to/urls.csv

Expects the PhiUSIIL columns: URL, and label where 1 is legitimate and 0 is phishing.
"""
import argparse
import csv
import hashlib
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import joblib
import numpy as np
import sklearn
import tldextract
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline

from app.services.url_policy import UrlRejected, normalize_url
from ml.features import SHARED_PLATFORMS, domain_text, host_text, lexical_features, registered_domain, url_text

ROOT = Path(__file__).resolve().parent.parent
WARN_FPR = 0.01
BLOCK_FPR = 0.001

# bundled suffix list only, no download
_registered = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)


def split_of(url: str) -> str:
    # hash the registered domain so pages from one site never land on both sides
    host = urlsplit(url).hostname or ""
    domain = _registered(host).top_domain_under_public_suffix or host
    bucket = int(hashlib.sha256(domain.encode()).hexdigest(), 16) % 10
    return "test" if bucket < 2 else "validation" if bucket == 2 else "train"


def threshold_at_fpr(labels, scores, limit: float) -> float:
    negatives = np.sort(np.asarray(scores)[np.asarray(labels) == 0])[::-1]
    allowed = math.floor(limit * len(negatives))
    return min(1.0, float(np.nextafter(negatives[allowed], np.inf)))


def ngram_model():
    return make_pipeline(
        TfidfVectorizer(analyzer="char", ngram_range=(2, 4), min_df=3, max_features=60_000,
                        sublinear_tf=True, dtype=np.float32),
        LogisticRegression(C=4, max_iter=500))


def one_per_domain(urls, labels):
    # otherwise a few heavily abused hosts supply thousands of near-identical rows
    domains = {}
    for url, label in zip(urls, labels):
        if registered_domain(url) not in SHARED_PLATFORMS:
            text = domain_text(url)
            domains[text] = min(label, domains.get(text, 1))
    return list(domains), np.array(list(domains.values()))


CANDIDATES = {
    "domain n-grams + logistic regression, one example per domain": (
        ngram_model, lambda urls: [domain_text(u) for u in urls]),
    "host n-grams + logistic regression": (ngram_model, lambda urls: [host_text(u) for u in urls]),
    "full URL n-grams + logistic regression": (ngram_model, lambda urls: [url_text(u) for u in urls]),
    "lexical features + gradient boosting": (
        lambda: HistGradientBoostingClassifier(random_state=0),
        lambda urls: np.array(lexical_features(urls)[1], dtype=np.float32)),
}
SHIPPED = "domain n-grams + logistic regression, one example per domain"


def load(path: Path):
    seen, rejected = {}, 0
    with open(path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            try:
                seen[normalize_url(row["URL"])] = 1 - int(row["label"])
            except UrlRejected:
                rejected += 1
    return list(seen), np.array(list(seen.values())), rejected


def describe(urls, labels):
    """How well trivial giveaways separate the classes. High gaps mean a biased dataset."""
    def share(test, label):
        return round(float(np.mean([test(urlsplit(u)) for u, y in zip(urls, labels) if y == label])), 3)
    checks = {
        "has a path or query": lambda p: p.path != "/" or bool(p.query),
        "uses https": lambda p: p.scheme == "https",
        "starts with www": lambda p: p.netloc.startswith("www."),
    }
    return {name: {"legitimate": share(test, 0), "phishing": share(test, 1)} for name, test in checks.items()}


def evaluate(labels, scores, thresholds):
    result = {"pr_auc": round(float(average_precision_score(labels, scores)), 4)}
    for name, threshold in thresholds.items():
        flagged = scores >= threshold
        result[name] = {"recall": round(float(flagged[labels == 1].mean()), 4),
                        "false_positive_rate": round(float(flagged[labels == 0].mean()), 5)}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "models")
    args = parser.parse_args(argv)

    urls, labels, rejected = load(args.data)
    splits = np.array([split_of(u) for u in urls])
    parts = {name: ([u for u, s in zip(urls, splits) if s == name], labels[splits == name])
             for name in ("train", "validation", "test")}
    everyday = {name: [normalize_url(line) for line in (ROOT / "ml" / f"{name}.txt").read_text().splitlines()]
                for name in ("known_good", "known_good_holdout")}

    results, shipped = {}, None
    for name, (build, transform) in CANDIDATES.items():
        if name == SHIPPED:
            texts, targets = one_per_domain(*parts["train"])
        else:
            texts, targets = transform(parts["train"][0]), parts["train"][1]
        model = build().fit(texts, targets)

        def score(some_urls):
            scores = model.predict_proba(transform(some_urls))[:, 1]
            if name == SHIPPED:  # the app never flags these
                scores[[registered_domain(u) in SHARED_PLATFORMS for u in some_urls]] = 0
            return scores

        validation = score(parts["validation"][0])
        thresholds = {"warn": threshold_at_fpr(parts["validation"][1], validation, WARN_FPR),
                      "block": threshold_at_fpr(parts["validation"][1], validation, BLOCK_FPR)}
        results[name] = evaluate(parts["test"][1], score(parts["test"][0]), thresholds)
        for list_name, links in everyday.items():
            good_scores = score(links)
            results[name][f"{list_name}_flagged"] = {
                "warned_or_blocked": int((good_scores >= thresholds["warn"]).sum()),
                "blocked": int((good_scores >= thresholds["block"]).sum()), "of": len(links)}
        if name == SHIPPED:
            shipped = model, thresholds
        print(name, json.dumps(results[name]))

    model, thresholds = shipped
    args.out.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, args.out / "model.joblib", compress=3)
    digest = hashlib.sha256((args.out / "model.joblib").read_bytes()).hexdigest()
    metadata = {
        "version": f"domain-lr-{digest[:8]}", "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "sklearn": sklearn.__version__, "shipped": SHIPPED, "thresholds": thresholds,
        "rows": {name: len(part[0]) for name, part in parts.items()} | {"rejected": rejected},
        "phishing_share": round(float(labels.mean()), 3),
        "dataset_bias": describe(urls, labels), "candidates": results,
    }
    (args.out / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    print("dataset bias", json.dumps(metadata["dataset_bias"]))


if __name__ == "__main__":
    main()
