"""Secret codebook: maps innocent-looking chat messages to robot intents."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
LOCAL_CODEBOOK = CONFIG_DIR / "codebook.local.json"
EXAMPLE_CODEBOOK = CONFIG_DIR / "codebook.example.json"

PHRASE_WEIGHT = 10.0

# Intent kinds
LEFT, RIGHT, CELEBRATE, SAD, AMBIGUOUS, NONE = "left", "right", "celebrate", "sad", "ambiguous", "none"


def normalize(text: str) -> str:
    """Lowercase, unify apostrophes, drop punctuation, pad with spaces for whole-word matching."""
    text = text.lower().replace("\u2019", "'").replace("\u2018", "'")
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    return " " + " ".join(text.split()) + " "


@dataclass
class Intent:
    kind: str
    scores: dict[str, float] = field(default_factory=dict)
    matches: list[str] = field(default_factory=list)


class Codebook:
    def __init__(self, data: dict):
        self.groups: dict[str, dict[str, list[str]]] = {}
        for kind in (LEFT, RIGHT, CELEBRATE, SAD):
            g = data.get(kind, {})
            self.groups[kind] = {
                "phrases": [normalize(p) for p in g.get("phrases", []) if normalize(p).strip()],
                "keywords": [normalize(k) for k in g.get("keywords", []) if normalize(k).strip()],
            }

    @classmethod
    def load(cls, path: str | Path | None = None) -> tuple["Codebook", Path]:
        p = Path(path) if path else (LOCAL_CODEBOOK if LOCAL_CODEBOOK.exists() else EXAMPLE_CODEBOOK)
        with open(p, encoding="utf-8") as f:
            return cls(json.load(f)), p

    def _score(self, msg: str, kind: str) -> tuple[float, list[str]]:
        score, hits = 0.0, []
        g = self.groups[kind]
        for p in g["phrases"]:
            if p in msg:
                score += PHRASE_WEIGHT
                hits.append(p.strip())
        for k in g["keywords"]:
            if k in msg:
                score += len(k.split())
                hits.append(k.strip())
        return score, hits

    def classify(self, text: str) -> Intent:
        msg = normalize(text)
        scores, matches = {}, {}
        for kind in (LEFT, RIGHT, CELEBRATE, SAD):
            scores[kind], matches[kind] = self._score(msg, kind)

        # Direction signals win over reactions.
        sl, sr = scores[LEFT], scores[RIGHT]
        if sl or sr:
            if sl > sr:
                return Intent(LEFT, scores, matches[LEFT])
            if sr > sl:
                return Intent(RIGHT, scores, matches[RIGHT])
            return Intent(AMBIGUOUS, scores, matches[LEFT] + matches[RIGHT])

        sc, ss = scores[CELEBRATE], scores[SAD]
        if sc or ss:
            if sc > ss:
                return Intent(CELEBRATE, scores, matches[CELEBRATE])
            if ss > sc:
                return Intent(SAD, scores, matches[SAD])
            return Intent(AMBIGUOUS, scores, matches[CELEBRATE] + matches[SAD])

        return Intent(NONE, scores, [])
