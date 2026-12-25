import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

import joblib

from ml.features import SHARED_PLATFORMS, domain_text, registered_domain

Action = Literal["allow", "warn", "block"]


@dataclass(frozen=True, slots=True)
class Risk:
    score: float | None
    action: Action
    reasons: list[str] = field(default_factory=list)
    model_version: str | None = None


class Assessor(Protocol):
    version: str | None

    def assess(self, url: str) -> Risk: ...


class UnscoredAssessor:
    # no trained model available
    version = None

    def assess(self, url: str) -> Risk:
        return Risk(score=None, action="allow")


class ModelAssessor:
    def __init__(self, pipeline, metadata: dict):
        self.version = metadata["version"]
        self._warn = metadata["thresholds"]["warn"]
        self._block = metadata["thresholds"]["block"]
        self._vectorizer, self._classifier = (step for _, step in pipeline.steps)
        self._ngrams = self._vectorizer.get_feature_names_out()

    def assess(self, url: str) -> Risk:
        domain = registered_domain(url)
        if domain in SHARED_PLATFORMS:
            return Risk(None, "allow", [f"Anyone can publish on {domain}, so its name can't be scored."], self.version)
        row = self._vectorizer.transform([domain_text(url)])
        score = float(self._classifier.predict_proba(row)[0, 1])
        action = "block" if score >= self._block else "warn" if score >= self._warn else "allow"
        reasons = [] if action == "allow" else self._explain(row)
        return Risk(round(score, 4), action, reasons, self.version)

    def _explain(self, row) -> list[str]:
        contributions = row.multiply(self._classifier.coef_[0]).tocoo()
        ranked = sorted(zip(contributions.data, contributions.col), reverse=True)
        parts = []
        for weight, column in ranked:
            text = self._ngrams[column].strip("^$")
            if weight > 0 and len(text) > 1 and not any(text in p or p in text for p in parts):
                parts.append(text)
        if not parts:
            return ["The domain name as a whole resembles known phishing sites."]
        quoted = ", ".join(f"“{part}”" for part in parts[:3])
        return [f"Parts of the domain name are common in phishing sites: {quoted}"]


def load_assessor(model_dir: Path) -> Assessor:
    if not (model_dir / "metadata.json").exists():
        return UnscoredAssessor()
    metadata = json.loads((model_dir / "metadata.json").read_text())
    # joblib files can run code when loaded, so only use models you trained yourself
    return ModelAssessor(joblib.load(model_dir / "model.joblib"), metadata)
