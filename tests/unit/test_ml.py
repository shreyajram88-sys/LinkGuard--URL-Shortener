import csv
import json
import random

import pytest

from app.services.risk import ModelAssessor, UnscoredAssessor, load_assessor
from ml import train
from ml.features import domain_text, host_text, lexical_features, url_text


def test_host_text_ignores_scheme_www_and_path():
    assert host_text("https://www.example.com/login?x=1") == "^example.com$"
    assert host_text("http://example.com") == "^example.com$"


def test_domain_text_keeps_only_the_registered_domain():
    assert domain_text("https://docs.example.co.uk/a") == "^example.co.uk$"
    assert domain_text("https://someone.github.io/a") == "^someone.github.io$"
    assert domain_text("http://8.8.8.8/a") == "^8.8.8.8$"


def test_url_text_keeps_the_path():
    assert url_text("https://www.example.com/login?x=1") == "^example.com/login?x=1$"


def test_lexical_features_are_numeric_and_aligned():
    names, rows = lexical_features(["https://a-b.example.com/", "http://8.8.8.8/x"])
    assert {len(row) for row in rows} == {len(names)}
    assert rows[0][names.index("host_hyphens")] == 1
    assert rows[1][names.index("host_is_ip")] == 1


def test_split_keeps_a_registered_domain_together():
    urls = [f"https://{sub}.example.co.uk/{sub}" for sub in ("a", "b", "c", "mail", "x.y")]
    assert len({train.split_of(url) for url in urls}) == 1


def test_split_is_roughly_70_10_20():
    parts = [train.split_of(f"https://site{n}.com") for n in range(5000)]
    assert 0.17 < parts.count("test") / 5000 < 0.23
    assert 0.08 < parts.count("validation") / 5000 < 0.12


def test_threshold_respects_false_positive_limit():
    labels = [0] * 1000 + [1] * 10
    scores = [n / 1000 for n in range(1000)] + [0.999] * 10
    threshold = train.threshold_at_fpr(labels, scores, 0.01)
    assert sum(s >= threshold for s in scores[:1000]) <= 10


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    folder = tmp_path_factory.mktemp("ml")
    rng = random.Random(0)
    words = ["garden", "books", "travel", "music", "coffee", "school", "metal", "river"]
    with open(folder / "urls.csv", "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(["URL", "label"])
        for n in range(1500):
            out.writerow([f"https://www.{rng.choice(words)}{rng.choice(words)}{n}.com", 1])
            out.writerow([f"http://secure-login-verify-{rng.choice(words)}{n}.xyz/account", 0])
    train.main(["--data", str(folder / "urls.csv"), "--out", str(folder / "model")])
    return folder / "model"


def test_training_writes_metrics_from_unseen_domains(trained):
    metadata = json.loads((trained / "metadata.json").read_text())
    assert metadata["shipped"] == "domain n-grams + logistic regression, one example per domain"
    assert set(metadata["candidates"]) == {
        metadata["shipped"], "host n-grams + logistic regression", "full URL n-grams + logistic regression",
        "lexical features + gradient boosting"}
    assert metadata["candidates"][metadata["shipped"]]["pr_auc"] > 0.9
    assert 0 < metadata["thresholds"]["warn"] <= metadata["thresholds"]["block"] <= 1


def test_assessor_scores_phishing_higher_and_explains_it(trained):
    assessor = load_assessor(trained)
    assert isinstance(assessor, ModelAssessor)
    bad = assessor.assess("http://secure-login-verify-river.xyz/account")
    good = assessor.assess("https://gardenbooks.com/a/deep/path?q=1")
    assert bad.score > good.score
    assert bad.action in ("warn", "block")
    assert bad.reasons and good.reasons == []
    assert good.action == "allow"
    assert bad.model_version == assessor.version


def test_shared_platforms_are_not_scored(trained):
    risk = load_assessor(trained).assess("https://docs.google.com/document/d/1/edit")
    assert (risk.score, risk.action) == (None, "allow")
    assert "google.com" in risk.reasons[0]


def test_missing_model_means_unscored(tmp_path):
    assert isinstance(load_assessor(tmp_path), UnscoredAssessor)


def test_half_installed_model_fails_loudly(trained, tmp_path):
    (tmp_path / "metadata.json").write_text((trained / "metadata.json").read_text())
    with pytest.raises(FileNotFoundError):
        load_assessor(tmp_path)
