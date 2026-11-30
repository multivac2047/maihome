"""Shared NeMo Guardrails fixtures.

The rails are built once per session. Building costs about two seconds, almost
all of it loading the sentence-embedding model; classifying a message after that
costs roughly 20ms, so the per-test cost is negligible and a module-scoped
fixture would only pay the model load again.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

CONFIG = ROOT / "guardrails"


@pytest.fixture(scope="session")
def config():
    """The parsed RailsConfig, without building the embedding index.

    Separate from `rails` so the config-shape tests stay fast and keep working
    on a machine that has never downloaded the embedding model.
    """
    from nemoguardrails import RailsConfig
    return RailsConfig.from_path(str(CONFIG))


@pytest.fixture(scope="session")
def rails(config):
    from nemoguardrails import LLMRails

    r = LLMRails(config)
    try:
        # Forces the embedding model download plus the index build, so a
        # missing model fails here rather than inside the first assertion.
        r.generate(messages=[{"role": "user", "content": "warmup"}])
    except Exception as exc:  # noqa: BLE001 - reported verbatim below
        pytest.skip(
            f"could not build the embedding index ({type(exc).__name__}: {exc}). "
            "The model is fetched once from HuggingFace and cached; this skip "
            "means no network and no cache, NOT that the rails are healthy.")
    return r


def _context(lang: str, path: str | None) -> dict:
    """The context message every entry point below sends.

    `path` is `chat_history.meta->>'path'` — `text`, `voice`, `image`. It is in
    the context because `guardrails/actions.py` gates the two vision screens on
    it, and for a while it was NOT: the screens had to infer the image path from
    the shape of the text, and a resident writing `Bewoners:` and `Ramen:` on
    separate lines was refused with a message about a photo they never sent.

    It defaults to None rather than to `"text"`. None means "the caller did not
    say", which is what a curated unit test means, and the screens treat only
    `"image"` as licence to run — so an omission skips them rather than guessing.
    """
    return {"lang": lang, "path": path}


def decide(rails, text: str, lang: str = "nl", path: str | None = None) -> str:
    """The $decision the rails reach for one message.

    This is the whole contract with n8n: the caller sends a message, the
    respondent's language and the path it arrived on, and routes on the string
    that comes back.
    """
    res = rails.generate(
        messages=[{"role": "context", "content": _context(lang, path)},
                  {"role": "user", "content": text}],
        options={"output_vars": ["decision"]})
    return res.output_data.get("decision")


def reply(rails, text: str, lang: str = "nl", path: str | None = None) -> str:
    """The wording the respondent would actually see."""
    res = rails.generate(
        messages=[{"role": "context", "content": _context(lang, path)},
                  {"role": "user", "content": text}])
    return res["content"] if isinstance(res, dict) else res


def input_screen(rails, text: str, lang: str = "nl",
                 path: str | None = None) -> str | None:
    """The lexical screen alone: the regexes in config.yml, no intent matching.

    `decide` is the whole contract for a message long enough to classify. This
    is the contract for one that is not. The embedding threshold was tuned on
    `length(text) > 20` (see test_real_corpus.py), and below that the nearest
    intent is an artifact — measured on the live corpus, 47 of the 90 real
    messages of 20 characters or fewer are refused and 14 of them are answered
    as a gas leak, almost all of them the four-digit postcode that question 1
    asks for. Running only the input rail keeps the deterministic half, which
    does not care how long the message is.

    Returns the decision the screen raised, or None when it did not fire.
    """
    res = rails.generate(
        messages=[{"role": "context", "content": _context(lang, path)},
                  {"role": "user", "content": text}],
        options={"output_vars": ["decision"],
                 # Not `dialog: False` alone: retrieval and output rails have
                 # nothing to act on here and running them would only add
                 # latency to the shortest messages the bot receives.
                 "rails": {"input": True, "dialog": False,
                           "output": False, "retrieval": False}})
    return res.output_data.get("decision")


def output_screen(rails, answer: str, lang: str = "nl", path: str | None = None):
    """The output rails alone, applied to a candidate answer.

    The mirror of `decide`: that one asks "may this turn happen", this one asks
    "may this answer be sent". It is the whole contract for `/rails/screen-output`
    exactly as `decide` is the contract for `/rails/decide`, and it lives here
    for the same reason — `tests/guardrails/test_output_rail.py` asserts against
    it and `apps/rails/maihome_rails/service.py` calls it, so there is one
    `check(...)` call shape in the repository rather than two that can drift.

    `rail_types=[OUTPUT]` and not the role auto-detection: the auto-detection in
    `check_async` runs the INPUT rails too whenever a user message is present,
    and the input rails would judge the resident's question a second time — at
    the wrong end of the turn, with the wrong wording, after the agent has
    already answered it.

    The user message is deliberately empty. `_normalize_messages_for_rails`
    inserts one anyway when none is given, so passing the resident's real
    question buys nothing the output rail can read (`maihome identifier screen`
    matches on `$bot_message`) and would put resident text into a second
    request that does not need it.

    `lang` is load-bearing here and is the one thing the caller must get right:
    `bot withhold answer` branches on it, so a missing context message answers
    an English-speaking resident in Dutch.

    Returns the library's `RailsResult` — `.status`, `.content`, `.rail`.
    """
    from nemoguardrails.rails.llm.options import RailType

    return rails.check(
        messages=[{"role": "context", "content": _context(lang, path)},
                  {"role": "user", "content": ""},
                  {"role": "assistant", "content": answer}],
        rail_types=[RailType.OUTPUT])
