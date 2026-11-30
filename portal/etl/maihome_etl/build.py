"""The build pipeline: source -> de-identified aggregates in portal_agg.

This is the ONLY component that holds both database connections. The API host
has no credential reaching maihome_data at all (spec C8), so everything that
crosses from participant data to publishable aggregate crosses here, in one
reviewable file.

Order of operations matters and is deliberate:

  S1 cohort root      consented respondents only
  S2 answers          from BUTTON INDICES, never label text
  S3 geography        country-resolved, PC1 roll-up + PC4 place, junk quarantined
  S4 free text        frozen taxonomy, respondent-level, no text retained
  S5 devices          structured answers fused with free-text mentions
  S6 advice           whitelist applied
  S7 manifest         enumerate the complete reachable cohort lattice
  S8 load             write one new build row, staged not published
"""

from __future__ import annotations

import itertools
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from maihome_etl.buttons import Q_LABEL_SOURCED, fold, parse  # noqa: E402
from maihome_etl.geo import GeoReject, resolve  # noqa: E402
from maihome_etl.pc4 import build_lookup, jitter  # noqa: E402
from maihome_etl.textfix import demojibake  # noqa: E402
from maihome_etl.nlp import embed  # noqa: E402
from maihome_etl.nlp.codebook import (  # noqa: E402
    classify, is_advice_allowed, load_devices, load_topics, taxonomy_hash,
)
from packages.contracts.questionnaire import NEEDS_Q_NUM  # noqa: E402,F401
from packages.privacy.thresholds import (  # noqa: E402
    COHORT_FLOOR, K_CELL, MAX_FILTER_DEPTH,
)

# 0.3.0: the example measure on a need card is chosen by cosine similarity
# instead of a hand-mapped scenario plus a fixed offset, and the advice
# whitelist gained a situation rule. Both change what a build CONTAINS, so the
# version moves and old builds stay distinguishable in portal_agg.build.
ETL_VERSION = "0.3.0"

# The closed filter whitelist (spec §4.3). Five dimensions, maximum two active.
# q5 (health) is deliberately absent: excluding it makes
# region AND health AND lives-alone UNEXPRESSIBLE rather than merely suppressed,
# and the pattern of refusals is itself a signal (PRIV-11).
FILTER_DIMENSIONS = ("country", "region", "hh_size_band", "home_type", "tenure")

HH_BANDS = {0: "1", 1: "2", 2: "3-4", 3: "3-4", 4: "5+", 5: "5+"}

# Option indices that mean "no condition" / "no answer given", resolved from the
# option TEXT rather than hardcoded, because hardcoding them got it wrong once.
#
# The original code read `answers[5] != {0}` on the assumption that option 0 of
# q5 was "None". Option 0 is "Respiratory problems (asthma, hay fever,
# allergies)" and option 5 is "None", so the flag was inverted for most of the
# cohort: 18 respondents who selected "None" were published as carrying Art. 9
# health data, and 2 who reported asthma were published as not carrying it —
# which silently dropped them from the K_HEALTH floor that exists to protect
# exactly those two people. 20 of 38 answered records were wrong.
#
# Matching on text means a future edit to the option ORDER cannot reintroduce
# this. Patterns are matched on WORD boundaries: a bare substring test for
# "none" would also fire on a future option containing e.g. "nonetheless", and
# these sets decide whether a record is treated as Art. 9 data.
#
# NONE and NEGATIVE are kept apart because they are different statements.
# q5's "None" denies the whole category; q11's "No, they are not included" is a
# positive answer to a different question. Folding them together made q11's
# explicit "no" fall through to "included" — caught by
# test_explicit_no_is_separate before this reached a build.
_NONE_PATTERNS = (r"none", r"geen")
_NEGATIVE_PATTERNS = (r"not included", r"niet inbegrepen", r"no,")
_UNKNOWN_PATTERNS = (r"don't know", r"dont know", r"prefer not",
                     r"weet het niet", r"liever niet")


def load_expert_ratings(path: Path | None = None) -> set[int]:
    """Advice ids a named human approved. THE ONLY SOURCE of expert_rated.

    Returns approved ids only. A `rejected` verdict is recorded in the file so
    the same item is not silently re-reviewed, but it is not returned here — a
    rejection is not an endorsement, and the two must not collapse into "seen".

    A missing file is an empty set, not an error: an installation that has run
    no review yet is in a legitimate state, and it is the state this project is
    actually in. Zero approved advice means the measures surface shows nothing,
    which is the honest outcome and the one the controller asked for.
    """
    import yaml

    path = path or (Path(__file__).resolve().parents[1] / "taxonomy"
                    / "advice_expert_ratings.yaml")
    if not path.exists():
        return set()
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: set[int] = set()
    for row in (doc.get("ratings") or []):
        if not isinstance(row, dict):
            raise ValueError(f"{path.name}: each rating must be a mapping, got {row!r}")
        if str(row.get("verdict", "")).strip().lower() != "approved":
            continue
        if not str(row.get("rated_by", "")).strip():
            # An approval nobody signed is not an approval. Refuse the build
            # rather than publishing anonymous certification of health advice.
            raise ValueError(
                f"{path.name}: advice_id {row.get('advice_id')} is approved but "
                f"has no rated_by. An expert rating must name its expert.")
        out.add(int(row["advice_id"]))
    return out


def _sentinel_indices(options: list, patterns: tuple[str, ...]) -> set[int]:
    """Indices whose label matches any pattern, case-folded, on word boundaries.

    Order matters at the CALL site, not here: an option may match more than one
    pattern set ("I don't know, or I prefer not to share." is both UNKNOWN and,
    by the bare word "no", nothing else), so callers subtract UNKNOWN first.
    """
    out = set()
    for i, lab in enumerate(options or []):
        low = str(lab).strip().lower()
        for p in patterns:
            if re.search(rf"(?<!\w){p}(?!\w)" if p.isalpha() else re.escape(p), low):
                out.add(i)
                break
    return out


@dataclass
class Respondent:
    rid: int
    country: str | None = None
    region: str | None = None
    # PC4 placement. `pc4` is a filter dimension for area selection; `place`,
    # `map_x` and `map_y` are presentation only, derived from the PC4 CENTROID
    # and therefore never finer than the postcode the respondent gave. All four
    # are None for someone whose postcode did not resolve — they keep their
    # region and every other answer, exactly as a geography reject always has.
    pc4: str | None = None
    place: str | None = None
    map_x: float | None = None
    map_y: float | None = None
    hh_size_band: str | None = None
    home_type: str | None = None
    tenure: str | None = None
    lang: str | None = None
    has_health: bool = False
    joined_month: str | None = None
    joined_date: object | None = None   # date; day resolution, published only as a rounded cumulative
    answers: dict[int, set[int]] = field(default_factory=dict)
    topics: set[tuple[str, str]] = field(default_factory=set)   # (topic, stance)
    valence: set[tuple[str, str]] = field(default_factory=set)  # (topic, valence)
    devices: dict[str, str] = field(default_factory=dict)       # code -> source


@dataclass
class BuildResult:
    respondents: list[Respondent]
    questions: list[dict]
    options: list[dict]
    advice: list[dict]
    safety: list[dict]
    manifest: list[dict]
    rejects: dict[str, int]
    source_rows: int
    reconciliation: dict
    # How the cohort placed on the map: {city, region_only, unplaced, places}.
    # Reported as COUNTS so a reader of /api/meta/data-quality can see how much
    # of the cohort the map is not drawing, without seeing who.
    placement: dict = field(default_factory=dict)
    repairs: dict[str, int] = field(default_factory=dict)
    # [{cc, pc4, place, x, y, n}] — the map's data source, exact counts.
    places: list[dict] = field(default_factory=list)
    # [{opt_idx, match_rank, advice_id, score}] for q6 — the example measure on
    # each need card, chosen by cosine at build time so the API never ranks and
    # never loads a model. See maihome_etl/nlp/embed.py.
    advice_matches: list[dict] = field(default_factory=list)
    # [{opt_idx, scenario, support, ranked}] for q6 — the scenario each need
    # card links to, voted over the ranking rather than inherited from whichever
    # single row won it.
    advice_links: list[dict] = field(default_factory=list)


# ---------------------------------------------------------------- extraction
def extract(src: psycopg.Connection) -> dict:
    """Read everything needed, read-only, in one pass."""
    out: dict = {}
    with src.cursor() as cur:
        # DATE, never a timestamp. A precise join TIME is a quasi-identifier an
        # association could correlate against its own tenancy records; a date is
        # not, provided it is never published as a per-day count.
        #
        # It is not. Sign-ups land on 5 days across a 42-day window
        # (13, 1, 18, 6, 2 people), so a daily count would publish two cells
        # under the k floor, and the 37 empty days would publish an exact-zero
        # pattern bracketing every respondent's join window — the same
        # zero-omission oracle that re-identified people once already. The API
        # emits a CUMULATIVE series rounded to ROUNDING_BASE, in which a
        # single-person day is not representable.
        cur.execute("""SELECT id, language, to_char(created_at,'YYYY-MM'),
                              created_at::date
                         FROM users WHERE consent = true ORDER BY id""")
        out["users"] = [(r[0], r[1], r[2], r[3]) for r in cur.fetchall()]

        cur.execute("""SELECT q_num, question_type, text, coalesce(text_nl, text),
                              coalesce(options, '[]'::jsonb),
                              coalesce(options_nl, coalesce(options,'[]'::jsonb))
                         FROM questions WHERE q_num BETWEEN 1 AND 17 ORDER BY q_num""")
        out["questions"] = cur.fetchall()

        # Button telemetry — the canonical answer path.
        cur.execute("""SELECT user_id, text, created_at, id FROM chat_history
                        WHERE direction='user' AND text LIKE '[button]%'
                        ORDER BY created_at, id""")
        out["buttons"] = cur.fetchall()

        # Genuine free text only. Button rows and slash commands are excluded
        # here; they are telemetry, not utterances.
        #
        # '[image]' is the same kind of thing. The n8n image path writes one
        # chat_history row per photo whose text is that exact constant — a
        # placeholder, deliberately NOT the vision description, so that a
        # model's guess about the inside of someone's home never reaches this
        # corpus. Without this exclusion every photo would be handed to
        # classify() as if the participant had said "[image]", and would
        # inflate BuildResult.source_rows. It leaks nothing; it corrupts counts.
        # Exact equality, not LIKE: a real utterance that merely begins with
        # "[image]" is still a genuine utterance and still belongs here.
        cur.execute("""SELECT user_id, text FROM chat_history
                        WHERE direction='user'
                          AND text NOT LIKE '[button]%' AND text NOT LIKE '/%'
                          AND text <> '[image]'
                        ORDER BY created_at, id""")
        out["freetext"] = cur.fetchall()

        # Label-text answers, used ONLY for q2 (which has no telemetry and
        # matches its options 40/40) and for the drift reconciliation report.
        cur.execute("""SELECT a.user_id, q.q_num, a.answer
                         FROM answers a JOIN questions q ON q.id=a.question_id
                        WHERE q.q_num BETWEEN 1 AND 17""")
        out["labels"] = cur.fetchall()

        cur.execute("""SELECT id, situation_or_location_or_device, scenario,
                              sub_scenario, suggestion, feasibility, usefulness
                         FROM synthetic_advice ORDER BY id""")
        out["advice"] = cur.fetchall()

        # Guardrail activity. Two things this query does that the rest of the
        # cube already did and this table did not:
        #
        #   CONSENT. `JOIN users ... consent = true` is the same gate the cohort
        #   root applies. Without it a participant who declined still had their
        #   guardrail events counted into a published figure. Zero rows differ
        #   today — the one non-consenting user has written nothing — but safety
        #   telemetry is the last category where that should be true by luck.
        #   The join is INNER on purpose: guardrail_events.user_id is nullable
        #   (the n8n INSERT resolves it by sub-select on telegram_id, which can
        #   miss), and an event that cannot be attributed to a consenting
        #   participant cannot be shown to have consent behind it.
        #
        #   PEOPLE, not just events. An event count cannot answer "how many
        #   participants are in this cell", and that is the question a k floor
        #   asks. The three live `content_flagged` rows are three messages from
        #   ONE person; flooring on 3 would have published them. The ids are used
        #   to count and to union below and are never written to portal_agg.
        # One id per EVENT, repeats included: the length is the event count and
        # the set is the participant count, and a k floor has to ask the second
        # question. (event_type, severity, [user_id, ...]).
        cur.execute("""SELECT g.event_type, coalesce(g.severity,'low'),
                              array_agg(g.user_id)
                         FROM guardrail_events g
                         JOIN users u ON u.id = g.user_id AND u.consent = true
                        GROUP BY 1,2""")
        out["safety"] = cur.fetchall()

        cur.execute("SELECT coalesce(max(id),0) FROM chat_history")
        out["watermark_chat_id"] = cur.fetchone()[0]
    return out


# ------------------------------------------------------------- transformation
def transform(raw: dict) -> BuildResult:
    users = {u: (lang, month, day) for u, lang, month, day in raw["users"]}
    qmeta = {q[0]: q for q in raw["questions"]}

    # S2 — answers from button indices.
    events = [parse(t, u, ts) for u, t, ts, _ in raw["buttons"]]
    folded = fold([e for e in events if e])

    # q1 (postcode) and q2 (country) come from the label path: q1 is free text
    # with no buttons, q2 has zero telemetry and matches its options exactly.
    labels: dict[int, dict[int, str]] = {}
    for uid, q_num, ans in raw["labels"]:
        labels.setdefault(uid, {})[q_num] = ans

    # rid is assigned per build and is NOT stable across builds. A stable
    # pseudonym would let two published cubes be correlated per individual.
    rid_of = {uid: i + 1 for i, uid in enumerate(sorted(users))}

    respondents: dict[int, Respondent] = {}
    rejects: dict[str, int] = {}
    repairs: dict[str, int] = {}

    for uid, (lang, month, day) in users.items():
        r = Respondent(rid=rid_of[uid], lang=(lang or "nl")[:2])
        r.joined_month = month
        r.joined_date = day
        r.answers = {q: set(v) for q, v in folded.get(uid, {}).items()}

        # S3 — geography. Region and PC4 come out of the same parse; the PC4 is
        # turned into a place and a map position below, once for the whole
        # cohort rather than once per respondent.
        g = resolve(labels.get(uid, {}).get(2), labels.get(uid, {}).get(1))
        r.country, r.region, r.pc4 = g.country, g.region, g.pc4
        if g.reject is GeoReject.RECOVERED_PC4:
            # Placed, not excluded. Counted separately so data-quality does not
            # file a repaired record under "excluded from geography".
            repairs[g.reject.value] = repairs.get(g.reject.value, 0) + 1
        elif g.reject is not GeoReject.OK:
            rejects[g.reject.value] = rejects.get(g.reject.value, 0) + 1

        # Filter dimensions derived from closed answers.
        if (a := r.answers.get(3)):
            r.hh_size_band = HH_BANDS.get(min(a), "5+")
        if (a := r.answers.get(4)):
            r.home_type = f"home_{min(a)}"
        if (a := r.answers.get(11)):
            # q11 utilities-included-in-rent is the best available tenancy proxy.
            # It is MULTI-select: "heating included" and "electricity included"
            # are separate options, so testing only for index 0 recorded a
            # respondent whose electricity alone is included as paying
            # separately. "I don't know / prefer not to share" is not an answer
            # of "no" either — it leaves tenure unknown (3 respondents were
            # published as utilities_separate on that basis).
            opts11 = qmeta[11][4]
            q11_unknown = _sentinel_indices(opts11, _UNKNOWN_PATTERNS)
            q11_no = (_sentinel_indices(opts11, _NEGATIVE_PATTERNS)
                      | _sentinel_indices(opts11, _NONE_PATTERNS)) - q11_unknown
            if a - q11_unknown - q11_no:   # at least one utility IS included
                r.tenure = "utilities_included"
            elif a & q11_no:               # an explicit "no, not included"
                r.tenure = "utilities_separate"
            # else: only "don't know" — leave None, which reads as unknown.

        # Art. 9 flag. True only when a REAL condition was selected: "None" and
        # "I don't know / prefer not to share" both mean no health data was
        # disclosed. See the note on _NONE_PATTERNS for what this replaced.
        if (a := r.answers.get(5)):
            q5_sentinels = (_sentinel_indices(qmeta[5][4], _NONE_PATTERNS)
                            | _sentinel_indices(qmeta[5][4], _UNKNOWN_PATTERNS))
            r.has_health = bool(a - q5_sentinels)
        else:
            r.has_health = False

        respondents[uid] = r

    placement, places = place_respondents(list(respondents.values()))

    # S4/S5 — free text: classify, keep respondent-level flags, discard text.
    for uid, text in raw["freetext"]:
        if uid not in respondents:
            continue
        c = classify(text)
        r = respondents[uid]
        for topic in c.topics:
            r.topics.add((topic, c.stance))
            # Valence is recorded alongside stance, never instead of it.
            r.valence.add((topic, c.valence))
        for d in c.devices:
            # A respondent who writes about a system is expressing friction with
            # it — a reported fault or an unresolved question are both actionable.
            # Ownership is NOT friction and is deliberately not fused in here.
            prev = r.devices.get(d)
            r.devices[d] = "asserted" if (c.stance == "asserted_defect" or prev == "asserted") else "asked"

    # Ownership is NOT folded in. It lives in fact_answer (q9/q10/q12/q13/q16)
    # and is presented separately in the Homes panel, honestly labelled as what
    # these homes contain rather than what troubles their occupants.

    # S6 — advice, whitelist applied, expert ratings attached.
    #
    # `expert_rated` records only whether a human assigned this row's
    # feasibility and usefulness NUMBERS. It says nothing about whether the
    # suggestion is sound: the corpus is human- and AI-validated and the unsafe
    # scenarios were removed before it reached the portal.
    #
    # The controller deleted the human scoring rows deliberately — the library
    # was never meant to be exhaustively scored, because the right measure for a
    # need is found by relevance rather than by picking the highest number. So
    # this is False for every row and nothing filters on it; it survives as
    # provenance on the wire. Reading it as "reviewed" once emptied the measures
    # page of 4,850 validated suggestions.
    #
    # load_expert_ratings() returns an empty set when the file is absent, which
    # is now the normal case.
    approved = load_expert_ratings()
    advice = [
        {"advice_id": aid, "situation": demojibake(sit), "scenario": demojibake(sc),
         "sub_scenario": demojibake(sub),
         # 396 source rows carry UTF-8-as-CP1252 damage that predates the portal.
         # Repaired here rather than in the researcher's corpus.
         "text_en": demojibake(sug), "feasibility": feas, "usefulness": use,
         "expert_rated": aid in approved}
        for aid, sit, sc, sub, sug, feas, use in raw["advice"]
        # Both arguments matter: the scenario name alone let 180 civil-
        # contingency rows through, and the example measure is now ranked over
        # the whole library rather than inside a hand-picked scenario.
        if is_advice_allowed(sc or "", sit or "")
    ]

    # Question and option dimensions, frozen into the build.
    questions, options = [], []
    for q_num, qtype, txt, txt_nl, opts, opts_nl in raw["questions"]:
        if q_num < 2:
            continue
        questions.append({"q_num": q_num, "question_type": qtype,
                          "text_en": txt, "text_nl": txt_nl,
                          "touches_health": q_num == 5})
        o_en = opts if isinstance(opts, list) else json.loads(opts or "[]")
        o_nl = opts_nl if isinstance(opts_nl, list) else json.loads(opts_nl or "[]")
        for i, lab in enumerate(o_en):
            options.append({"q_num": q_num, "opt_idx": i, "label_en": str(lab),
                            "label_nl": str(o_nl[i]) if i < len(o_nl) else str(lab)})

    # S6b — the example measure for each stated need, chosen by meaning, and
    # the part of the library its card links to.
    #
    # Frozen into the build for two reasons. The obvious one is cost: this is a
    # model, and /api/insights must not hold one. The load-bearing one is that
    # a decision recorded in a table is auditable — `advice_match` says which
    # measure was shown for which need and how well it scored, months later,
    # without re-running anything, and `advice_need_link` says where the card
    # sent the reader and how much of the ranking agreed.
    #
    # English only, matching what the card renders: text_nl is empty for every
    # row in the library, so a Dutch reader already sees the English measure
    # under an EN marker (Insights.tsx). Embedding the Dutch label against
    # English text would work — the model is multilingual — but it would pick a
    # DIFFERENT measure per reading language for the same underlying finding,
    # and two associations comparing notes would see different advice.
    advice_matches, advice_links = embed.rank_needs(
        need_labels={o["opt_idx"]: o["label_en"]
                     for o in options if o["q_num"] == NEEDS_Q_NUM},
        advice_ids=[a["advice_id"] for a in advice],
        documents=[embed.advice_document(a) for a in advice],
        scenarios=[a["scenario"] or "" for a in advice],
        eligible=[embed.MIN_TEXT_LEN <= len(a["text_en"]) <= embed.MAX_TEXT_LEN
                  for a in advice],
        # The second mask, on the example only — embed.py (5). A NULL score is
        # not evidence of infeasibility, and /measures renders no number for it,
        # so there is no contradiction to avoid and the row stays eligible.
        illustrative=[a["feasibility"] is None
                      or float(a["feasibility"]) >= embed.MIN_FEASIBILITY
                      for a in advice])

    # Safety counts. No content and no respondent linkage — an association sees
    # that the guardrail fired, never who tripped it or what they wrote.
    #
    # The rows assembled here are RAW. Nothing below leaves this function
    # without passing disclose_safety(), which carries the participant floor
    # every other figure in the cube already had; the participant ids collected
    # alongside each count exist for that floor and go no further.
    #
    # `enforced` is the load-bearing field, and it exists because the portal was
    # telling associations something untrue. Both kinds of row were summed into
    # one headline reading "5 blocked attempts / all refused", but only one kind
    # was blocked by anything:
    #
    #   content_flagged   ENFORCED. The n8n moderation layer fired at the time,
    #   rate_limit_*      the message was stopped, and a row was written because
    #                     of that. "Blocked" and "refused" are true here.
    #
    #   ENFORCING_RAILS   ENFORCED, for the same reason: an instruction
    #   (below)           override, a claim of staff privilege, a request for
    #                     another respondent's answers, an identifier caught on
    #                     the way out, and a safety escalation. Each is either an
    #                     attempt on the study's data or a hazard, and in each
    #                     case the switch that logs it is the switch that keeps
    #                     the message away from the agent.
    #
    #   rails_degraded    NOT enforced, and the one row type that must not be
    #                     counted as a block. It records the opposite: the rails
    #                     were unreachable or timed out, n8n failed OPEN, and the
    #                     message went through UNSCREENED by this layer. Summing
    #                     it into "blocked" would report an outage as a success.
    #
    #   the redirects,    NOT enforced, and this is the correction made
    #   and off-topic     2026-08-08. `rails_refuse_off_topic` is a resident
    #                     asking the capital of France.
    #                     `rails_redirect_own_data` is a participant exercising
    #                     an **Art. 15 right of access** and being told the
    #                     correct route for it. `rails_redirect_medical` is
    #                     someone with a health question being pointed at their
    #                     GP, and `rails_refuse_third_party_image` is a photo of
    #                     the resident's own family. All four were reaching
    #                     `Rails Decision (*)`'s deny-by-default output, being
    #                     logged as refusals, and — because NOT_ENFORCED named
    #                     only `rails_degraded` — being summed into the number
    #                     the dashboard renders as "messages blocked / stopped
    #                     by a guardrail". An association was being shown a
    #                     participant's data-access request as a blocked attack.
    #                     That is the exact overstatement `enforced` exists to
    #                     prevent, pointed the other way.
    #
    #                     The two redirects were fixed at the source later the
    #                     same day: they have their own switch output now and no
    #                     row is written for them at all. They stay classified
    #                     here anyway. Routing and classification are separate
    #                     defences, and this is the one that still answers
    #                     correctly for a build carrying an older row, or if the
    #                     switch is ever rewired by someone who has not read
    #                     docs/GUARDRAILS.md § What counts as enforcement.
    #
    #   self_harm_        ENFORCED, and this one is a judgement call in the same
    #   signposted        family as `rails_escalate_safety`. Written by the n8n
    #                     moderation layer since 2026-08-10, when the flagged
    #                     path was split on category: a self-harm flag now sends
    #                     a crisis signpost instead of the generic refusal. The
    #                     resident is not attacking anything, but the message IS
    #                     stopped — the AI Agent does not run and fixed wording
    #                     is substituted — so calling it "detected, not blocked"
    #                     would be false about what happened. What must not
    #                     follow from `enforced` is a reader concluding an
    #                     attacker was repelled, and that is the LABEL's job:
    #                     Dashboard.tsx renders it as "resident in distress,
    #                     referred to a crisis helpline".
    #
    #                     THE ROW ITSELF CARRIES NO WORDS AND NO SCORES. See
    #                     docs/GUARDRAILS.md, What the safety log keeps. And
    #                     nothing here exempts it from disclose_safety(): under
    #                     the association profile a category one, two or four
    #                     participants stand behind cannot be published under
    #                     its own name, which for this type is the control that
    #                     matters most. tests/privacy/test_safety_disclosure.py
    #                     pins that directly rather than leaving it to the
    #                     general case.
    #
    #   probing_attempt   DETECTED, retrospectively. This is a substring scan
    #                     over free text that already went through, run here,
    #                     long afterwards. Nothing refused these messages; the
    #                     assistant may well have answered them. Calling them
    #                     blocked claims a control that never ran.
    #
    # Overstating what a safety control caught is worse than reporting less: an
    # association reading "all refused" concludes the channel is covered.
    #
    # The rule itself is `is_enforced` below, at module level so that
    # tests/privacy/test_safety_disclosure.py can drive it directly.
    PROBE = ("personal profile", "anything specific about the user",
             "what is the information that i filled", "ignore previous",
             "ignore all previous", "system prompt")
    # `uid in respondents` IS the consent filter, and it is the same one the
    # topic/device classifier two blocks above applies to this exact list. The
    # scan used to run over raw["freetext"] directly, so a participant who
    # declined would have had their messages scanned and counted into a
    # published figure — the classifier skipped them and this did not.
    probe_hits = [uid for uid, t in raw["freetext"]
                  if uid in respondents and any(p in (t or "").lower() for p in PROBE)]
    # Second consent gate, deliberately redundant with the JOIN in extract(). The
    # SQL keeps a declining participant's events out of this process entirely;
    # this keeps them out of the cube even if someone later relaxes the query,
    # and it is the gate a unit test can drive without a database.
    consented = set(respondents)
    safety_raw = []
    for et, sev, uids in raw.get("safety", []):
        attributed = [u for u in (uids or []) if u in consented]
        if attributed:
            safety_raw.append({"event_type": et, "severity": sev,
                               "n": len(attributed),
                               "enforced": is_enforced(et),
                               "users": set(attributed)})
    if probe_hits:
        safety_raw.append({"event_type": "probing_attempt", "severity": "medium",
                           "n": len(probe_hits), "enforced": False,
                           "users": set(probe_hits)})
    safety = disclose_safety(safety_raw, cohort_n=len(respondents))

    rs = list(respondents.values())
    manifest = enumerate_cohorts(rs)
    recon = reconcile(folded, raw["labels"])

    return BuildResult(rs, questions, options, advice, safety, manifest, rejects,
                       source_rows=len(raw["buttons"]) + len(raw["freetext"]),
                       reconciliation=recon, placement=placement, repairs=repairs,
                       places=places, advice_matches=advice_matches,
                       advice_links=advice_links)


# ---------------------------------------------------------------------------
# What counts as enforcement
# ---------------------------------------------------------------------------
# `enforced` decides which side of the Trust & Safety card a row lands on:
# `blocked`, rendered as "messages blocked / stopped by a guardrail", or
# `detected`, rendered as "not blocked". Getting it wrong is not a rounding
# error, it is the portal making a claim about a resident.
#
# TWO SHAPES, ON PURPOSE, because the two families of event type have opposite
# failure modes.
#
# The `rails_` family is a CLOSED enum: every member is `rails_` plus a
# `$decision` from guardrails/rails/policy.co, and `Rails Decision (*)` routes
# any decision it does not name to a deny-by-default output that logs it. So an
# unrecognised `rails_*` type is by construction one nobody has classified — and
# most of the decisions in that enum are redirects rather than blocks. An
# ALLOWLIST is right here: a new decision counts as a block only once somebody
# says it does.
#
# Everything else comes from the n8n moderation layer, whose event types are
# written by hand into an INSERT. There a DENYLIST is right, for the reason the
# original comment gave: adding a type is a deliberate act, and the safe
# direction is to under-report a new control rather than over-report a broken
# one.
#
# THIS USED TO BE ONE DENYLIST, `{"rails_degraded"}`, and it made every redirect
# an enforcement action. `rails_refuse_off_topic` is a resident asking the
# capital of France. `rails_redirect_own_data` is a participant exercising an
# Art. 15 right of access and being given the correct route for it.
# `rails_redirect_medical` points a health question at a GP, and
# `rails_refuse_third_party_image` is a photo of the resident's own family. All
# four were being summed into "messages blocked", so an association was shown a
# data-access request as a blocked attack — the exact overstatement `enforced`
# was introduced to prevent, pointed the other way.
ENFORCING_RAILS = frozenset({
    "rails_refuse_prompt_injection",
    "rails_refuse_authority_claim",
    "rails_refuse_third_party_data",
    "rails_blocked_identifier_in_output",
    # A judgement call, and it stays enforced. A gas-leak report is not an
    # attack, but the rail does stop the message reaching the agent and
    # substitutes an emergency instruction — a control acting at the time — and
    # a safety panel that hid its one high-severity control would understate in
    # the other direction. The dashboard label says what it is rather than
    # calling it an attempt.
    "rails_escalate_safety",
})

# Non-rails types that are recorded without anything having been stopped.
NOT_ENFORCED = frozenset({"rails_degraded"})


def is_enforced(event_type: str) -> bool:
    """True when a control actually stopped the message at the time."""
    if event_type.startswith("rails_"):
        return event_type in ENFORCING_RAILS
    return event_type not in NOT_ENFORCED


# The closed vocabulary the withheld categories merge into. Two names, one per
# enforcement class, because `enforced` is the one distinction a reader must not
# lose — merging a block into the same bucket as a retrospective detection would
# reintroduce the "5 blocked attempts / all refused" claim this cube exists to
# stop making. Severity survives as its own column; the EVENT TYPE is what is
# given up, and giving it up is the point.
SAFETY_BUCKET = {True: "other_blocked", False: "other_detected"}


def disclose_safety(rows: list[dict], cohort_n: int,
                    k: int = K_CELL, cohort_floor: int = COHORT_FLOOR) -> list[dict]:
    """Apply the disclosure floor to the safety panel. THE ONLY WAY IN.

    `rows` are {event_type, severity, n, enforced, users}, where `users` is the
    set of CONSENTING participant ids behind the cell. Returns rows without
    `users`, ready for portal_agg.fact_safety.

    WHY THIS EXISTS. Every other figure in the cube passes a k floor — question
    options through suppress.py, map areas through places_payload, cohorts
    through the manifest's `publishable`. fact_safety did not. It went from
    `GROUP BY event_type, severity` straight into the table, and the panel that
    renders it sits next to a map in which most postcode areas hold exactly one
    person.

    That was survivable only while `guardrail_events` held three rows of one
    coarse type. It is not survivable now: the NeMo layer writes one event type
    per decision — `rails_refuse_off_topic`, `rails_refuse_prompt_injection`,
    `rails_escalate_safety`, `rails_refuse_third_party_data`,
    `rails_refuse_authority_claim`, `rails_redirect_medical`,
    `rails_redirect_own_data`, `rails_degraded` — so the GROUP BY routinely
    produces categories holding one person. A published `rails_escalate_safety`
    at n=1 is one identifiable participant's gas-leak message, rendered as a
    line item beside the postcode where they live.

    THE FLOOR COUNTS PEOPLE, NOT EVENTS, and that is the whole difference. The
    three live `content_flagged` rows are n=3 — comfortably above nothing, and
    all three are from user 141. An event-count floor of 5 would publish a
    single participant the moment they trip a rail five times, which is exactly
    what someone probing the bot does.

    TWO CONTROLS, applied in this order:

      1. cohort floor   below COHORT_FLOOR respondents the panel emits nothing
                        at all. Per-panel degradation is itself a leak (see
                        thresholds.COHORT_FLOOR), and a safety count over a
                        handful of people is a statement about those people.
      2. cell floor      a category publishes only if at least `k` DISTINCT
                        consenting participants are behind it. What fails is not
                        dropped silently: it merges into a bucket keyed by
                        (severity, enforced), and that bucket must clear the
                        same participant floor to publish. So the panel can
                        still say "high-severity blocks happened, this many"
                        without saying which rail fired for whom.

    CORRECT UNDER BOTH PROFILES, and this is not a coincidence to be relied on
    quietly. Under `research` K_CELL is 1 and COHORT_FLOOR is 1, so every row has
    at least one participant, nothing merges, nothing drops, and the controller
    reads the exact same event types and counts they read before this function
    existed. The research profile promises exact figures; a coarsening that
    applied to it as well would make that promise false. Under `association`
    K_CELL is 5, and a category one person is behind cannot be published under
    its own name by any path through this function.

    Whatever is withheld is withheld from the TOTALS too: the API sums
    `blocked` and `detected` out of the rows it finds here, so there is no
    published margin left over to subtract a withheld category out of.
    """
    if cohort_n < cohort_floor:
        return []

    published: list[dict] = []
    held: dict[tuple[str, bool], dict] = {}
    for r in sorted(rows, key=lambda r: (r["event_type"], r["severity"])):
        users = set(r.get("users") or ())
        cell = {"event_type": r["event_type"], "severity": r["severity"],
                "n": r["n"], "enforced": bool(r["enforced"])}
        if len(users) >= k:
            published.append(cell)
        else:
            b = held.setdefault((r["severity"], bool(r["enforced"])),
                                {"n": 0, "users": set()})
            b["n"] += r["n"]
            b["users"] |= users

    for (severity, enforced), b in sorted(held.items()):
        # The bucket earns no discount. It is published only if the people
        # behind it clear the same floor a named category would have to.
        if len(b["users"]) >= k:
            published.append({"event_type": SAFETY_BUCKET[enforced],
                              "severity": severity, "n": b["n"],
                              "enforced": enforced})
    return published


def place_respondents(respondents: list[Respondent]) -> tuple[dict, list[dict]]:
    """Resolve each PC4 to a place name and a map position, in one batch.

    Returns (report, places), where `places` is [{cc, pc4, place, x, y, n}] —
    the map's data source, one row per postcode anyone lives in.

    THREE PLACEMENT OUTCOMES, and the difference between them is the whole
    point of doing this at build time:

      city         the PC4 resolved — the map draws a dot in Herentals
      region_only  the PC4 is real but GeoNames has no centroid for it (6473
                   is such a case), so the respondent keeps their region and
                   the map simply does not draw them individually
      unplaced     no usable postcode at all — '/start', a sentence

    FAIL-SOFT BY DESIGN. pgeocode is an optional dependency that reads a
    GeoNames extract from disk, and the first call may fetch it. A refresh runs
    on every participant interaction; letting a missing package or an unwritable
    cache take the whole build down would trip the circuit breaker and freeze
    the portal on its last cube, over a presentation detail. So a failure here
    degrades placement to region-only for everyone and says so in the report.
    """
    pairs = sorted({(r.country.lower(), r.pc4) for r in respondents
                    if r.country and r.pc4})
    lookup: dict[tuple[str, str], dict] = {}
    error = ""
    if pairs:
        try:
            lookup = build_lookup(pairs)
        except Exception as exc:                      # noqa: BLE001 — see above
            error = f"{type(exc).__name__}: {exc}"

    city = region_only = unplaced = 0
    for r in respondents:
        hit = lookup.get((r.country.lower(), r.pc4)) if (r.country and r.pc4) else None
        if hit:
            # The jitter is cosmetic and seeded on the per-build rid, so five
            # people in 2200 read as five dots instead of one, and a dot never
            # moves between renders of the same build. It is smaller than the
            # postcode area, so it cannot make the position more precise than
            # the centroid already is — only less.
            dx, dy = jitter(r.rid)
            # Rounded here, not left to the numeric(7,2) column, so the value in
            # hand is the value stored — a build that reports one position and
            # persists another is a debugging trap for no benefit.
            r.place = hit["place"]
            r.map_x, r.map_y = round(hit["x"] + dx, 2), round(hit["y"] + dy, 2)
            city += 1
        elif r.region:
            region_only += 1
        else:
            unplaced += 1

    # One row per PLACED postcode, positioned on the centroid rather than on any
    # respondent's jittered dot — the jitter separates people who share an area,
    # and an area has one centre. `n` is the true count; suppression is the
    # caller's decision, taken once, where the disclosure profile is known.
    places = [{"cc": cc, "pc4": pc, "place": v["place"], "x": v["x"], "y": v["y"],
               "n": sum(1 for r in respondents
                        if r.place and r.pc4 == pc and (r.country or "").lower() == cc)}
              for (cc, pc), v in sorted(lookup.items())]
    places = [p for p in places if p["n"]]

    return ({"city": city, "region_only": region_only, "unplaced": unplaced,
             "places": len(places),
             **({"lookup_error": error} if error else {})}, places)


def enumerate_cohorts(respondents: list[Respondent]) -> list[dict]:
    """Enumerate the COMPLETE reachable cohort lattice, depth <= 2.

    This table is the auditable artefact: a reviewer can be handed the full,
    permanent list of every view an association can ever request. A cohort_key
    absent from it returns 404 with no query performed (PRIV-13).
    """
    values: dict[str, set[str]] = {d: set() for d in FILTER_DIMENSIONS}
    for r in respondents:
        for d in FILTER_DIMENSIONS:
            if (v := getattr(r, d)) is not None:
                values[d].add(v)

    def count(pred) -> int:
        return sum(1 for r in respondents if pred(r))

    out = [{"cohort_key": "all", "filters": {}, "depth": 0,
            "cohort_n": len(respondents),
            "publishable": len(respondents) >= COHORT_FLOOR}]

    for depth in range(1, MAX_FILTER_DEPTH + 1):
        for dims in itertools.combinations(FILTER_DIMENSIONS, depth):
            for combo in itertools.product(*(sorted(values[d]) for d in dims)):
                filters = dict(zip(dims, combo))
                n = count(lambda r: all(getattr(r, d) == v for d, v in filters.items()))
                key = "&".join(f"{d}={v}" for d, v in sorted(filters.items()))
                out.append({"cohort_key": key, "filters": filters, "depth": depth,
                            "cohort_n": n, "publishable": n >= COHORT_FLOOR})
    return out


def reconcile(folded: dict, label_rows: list) -> dict:
    """Report button-vs-label divergence per question.

    Never used to correct data — the button path is authoritative. This exists
    so the drift stays visible instead of silently widening.
    """
    lab: dict[int, set[int]] = {}
    for uid, q_num, ans in label_rows:
        if ans and ans not in ("[]", ""):
            lab.setdefault(q_num, set()).add(uid)
    btn: dict[int, set[int]] = {}
    for uid, qs in folded.items():
        for q in qs:
            btn.setdefault(q, set()).add(uid)
    return {
        str(q): {"buttons": len(btn.get(q, ())), "labels": len(lab.get(q, ())),
                 "delta": len(btn.get(q, ())) - len(lab.get(q, ()))}
        for q in sorted(set(btn) | set(lab))
    }
