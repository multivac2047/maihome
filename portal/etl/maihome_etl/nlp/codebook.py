"""Deterministic text classification against the frozen taxonomy.

No model, no network, no download. That is a design decision, not a shortcut:

* The corpus is 129 genuine free-text messages from 40 respondents, ~95% Dutch,
  mean length short. Neural topic models at that size produce clusters that
  look meaningful and are not.
* A rule file is auditable. A reviewer can read topics.yaml and know exactly
  what the portal can say. No embedding matrix offers that.
* Every emitted label is hand-written and hand-translated, so no
  respondent-authored language ever reaches the screen (PRIV-07, PRIV-08).

Classification is respondent-level: a topic counts a respondent once no matter
how many times they mention it, so one voluble participant cannot manufacture
a trend.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

TAXONOMY_DIR = Path(__file__).resolve().parents[2] / "taxonomy"


def _norm(s: str) -> str:
    """Lower-case, strip diacritics, collapse whitespace. Dutch text arrives
    with and without diacritics depending on the keyboard used."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().lower()


@lru_cache(maxsize=1)
def load_topics() -> dict:
    return yaml.safe_load((TAXONOMY_DIR / "topics.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_stances() -> dict:
    return yaml.safe_load((TAXONOMY_DIR / "stance_patterns.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_devices() -> dict:
    return yaml.safe_load((TAXONOMY_DIR / "devices.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_valence() -> dict:
    return yaml.safe_load((TAXONOMY_DIR / "valence.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_advice_whitelist() -> dict:
    return yaml.safe_load((TAXONOMY_DIR / "advice_whitelist.yaml").read_text(encoding="utf-8"))


def taxonomy_hash() -> str:
    """Digest of every taxonomy file, recorded on each build. If a label changes
    the hash changes, so a published figure can always be traced to the exact
    wording that produced it."""
    import hashlib
    h = hashlib.sha256()
    for name in sorted(p.name for p in TAXONOMY_DIR.glob("*.yaml")):
        h.update((TAXONOMY_DIR / name).read_bytes())
    return h.hexdigest()[:16]


@dataclass(frozen=True)
class Classification:
    topics: frozenset[str]
    stance: str          # 'asserted_defect' | 'info_request' | 'neutral'
    devices: frozenset[str]
    valence: str = "neutral"   # 'positive' | 'neutral' | 'negative' — LOW CONFIDENCE


def score_valence(text: str) -> str:
    """Lexicon polarity with crude negation handling.

    Deliberately coarse and deliberately three-valued: a numeric score would
    imply a precision this cannot support. A term within three tokens after a
    negator flips sign, which handles "niet warm" and "geen problemen" but will
    misread longer Dutch constructions. There is no annotated set here to
    measure against, so no accuracy figure is quoted anywhere in the product.
    """
    v = load_valence()
    t = _norm(text)
    if not t:
        return "neutral"
    toks = re.findall(r"[\w']+", t)
    negators = set(v["negators"]["nl"] + v["negators"]["en"])
    neg_terms = v["negative"]["nl"] + v["negative"]["en"]
    pos_terms = v["positive"]["nl"] + v["positive"]["en"]

    def hits(terms):
        out = []
        for term in terms:
            idx = t.find(term)
            while idx != -1:
                out.append(len(re.findall(r"[\w']+", t[:idx])))
                idx = t.find(term, idx + 1)
        return out

    def flipped(pos_in_tokens: int) -> bool:
        window = toks[max(0, pos_in_tokens - 3):pos_in_tokens]
        return any(w in negators for w in window)

    score = 0
    for i in hits(neg_terms):
        score += 1 if flipped(i) else -1
    for i in hits(pos_terms):
        score += -1 if flipped(i) else 1
    return "positive" if score > 0 else "negative" if score < 0 else "neutral"


def classify(text: str) -> Classification:
    """Classify one message. Unmatched text yields empty topics and a neutral
    stance — it is counted in the denominator but contributes to no bar."""
    t = _norm(text)
    if not t:
        return Classification(frozenset(), "neutral", frozenset())

    topics = {
        code
        for code, spec in load_topics()["topics"].items()
        if any(p in t for p in spec.get("patterns_nl", []) + spec.get("patterns_en", []))
    }

    devices = {
        code
        for code, spec in load_devices()["devices"].items()
        if any(p in t for p in spec.get("patterns", []))
    }

    # Stance precedence: a stated defect outranks a question, because "my
    # bathroom is full of mould, what can I do?" is a defect report that
    # happens to end in a question mark. Ordering matters here.
    st = load_stances()["stances"]
    defect_pats = st["asserted_defect"]["nl"] + st["asserted_defect"]["en"]
    ask_pats = st["info_request"]["nl"] + st["info_request"]["en"]

    if any(p in t for p in defect_pats):
        stance = "asserted_defect"
    elif any(p in t for p in ask_pats):
        stance = "info_request"
    else:
        stance = "neutral"

    return Classification(frozenset(topics), stance, frozenset(devices),
                          score_valence(text))


def is_advice_allowed(scenario: str, situation: str = "") -> bool:
    """Whitelist gate for synthetic_advice. Excludes the civil-defence content
    that would otherwise top a feasibility ranking.

    Two independent tests, because the scenario NAME missed 180 rows: see
    `exclude_situation_patterns` in advice_whitelist.yaml. `situation` defaults
    to empty so a caller that only has a scenario still gets the older, weaker
    gate rather than a TypeError.
    """
    wl = load_advice_whitelist()
    s = _norm(scenario)
    if any(p in s for p in wl["exclude_patterns"]):
        return False
    loc = _norm(situation)
    return not any(p in loc for p in wl.get("exclude_situation_patterns") or [])


def all_topic_codes() -> set[str]:
    return set(load_topics()["topics"].keys())


def all_device_codes() -> set[str]:
    return set(load_devices()["devices"].keys())
