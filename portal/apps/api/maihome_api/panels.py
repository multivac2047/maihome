"""Panel computation — the only place aggregates become wire format.

Every figure leaves here already suppressed and rounded. Nothing downstream is
permitted to re-derive a numerator, which is why suppressed cells carry None
rather than a flagged value: a serialiser that forgets to check `state` still
cannot leak.

Order is load-bearing: suppress FIRST, then round. Rounding a 3 up to 5 and
publishing it would be a disclosure dressed as caution.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from packages.privacy.geography import region_partition
from packages.privacy.rounding import round_count, round_line, rounding_interval
from packages.privacy.suppress import Cell, CellState, Line, suppress_line
from packages.privacy.thresholds import (
    COHORT_FLOOR, K_CELL, K_HEALTH, LINE_SUPPRESSION_CAP, PCT_MIN_DENOM,
    ROUNDING_BASE, WILSON_Z,
)
from packages.privacy.wilson import wilson_interval

FILTER_DIMENSIONS = ("country", "region", "hh_size_band", "home_type", "tenure")


@dataclass
class Figure:
    key: str
    title_en: str
    title_nl: str
    cells: list[dict]
    denominator: int
    suppressed: bool = False
    reason: str = ""
    note_en: str = ""
    note_nl: str = ""


PC4_RE = re.compile(r"^[1-9][0-9]{3}$")

# A single request may name at most this many postcode areas. The cohort holds
# 29, so no legitimate selection comes close; the cap exists so a caller cannot
# turn one query into an arbitrarily long IN-list, and so the audit trail's
# record of what was asked for stays a readable line rather than a paragraph.
MAX_AREAS = 200


def parse_areas(raw: str | None) -> list[str]:
    """'2200,3500' -> ['2200', '3500']. Raises ValueError on anything else.

    Validated against the same shape the database CHECKs, not merely bound as a
    parameter. Binding stops injection; it does not stop a caller enumerating
    junk to discover which strings the cube contains, and a 400 on a malformed
    code is a cheaper answer than a query.
    """
    if not raw:
        return []
    codes = sorted({p.strip() for p in raw.split(",") if p.strip()})
    bad = [c for c in codes if not PC4_RE.match(c)]
    if bad:
        raise ValueError(f"not four-digit postcode areas: {bad[:5]}")
    if len(codes) > MAX_AREAS:
        raise ValueError(f"at most {MAX_AREAS} areas per request")
    return codes


def cohort_predicate(filters: dict, areas: list[str] | None = None,
                     prefix: str = "f") -> tuple[str, dict]:
    """Build the WHERE fragment for a cohort. Dimensions are whitelisted, so no
    user string ever reaches SQL as an identifier.

    `prefix` namespaces the bound parameters. It exists because the personas
    query needs TWO predicates in one statement — the persona's own cohort and
    the page's current selection — and both would otherwise bind `f0` and
    `areas`. Merging those dicts silently keeps one set of values for both
    clauses, which is not a query error and would have produced confidently
    wrong lift figures rather than a crash.

    `areas` narrows the same predicate to a set of PC4 postcodes — the areas a
    housing association actually owns. It is ORTHOGONAL to the whitelisted
    dimensions and does not count against MAX_FILTER_DEPTH, because it is not a
    third attribute of a person: it is a subset of the geography dimension that
    is already there, at a finer grain. Composing it is intersective, so it can
    only ever shrink a cohort, and the caller must recompute cohort_n and
    re-check COHORT_FLOOR on the result — a selection that lands on two people
    must suppress exactly as a two-person region does.

    The residual risk it does add is differencing: a caller may ask for {A, B}
    and then {A}, and subtract. That is the same channel region selection opens,
    bounded the same way — every published cell still passes k, complementary
    suppression and rounding under the association profile — and the areas
    requested are written to portal_auth.query_log, so a caller walking the
    lattice leaves a trail rather than a gap.
    """
    bad = set(filters) - set(FILTER_DIMENSIONS)
    if bad:
        raise ValueError(f"unknown filter dimension: {sorted(bad)}")
    clauses, params = [], {}
    for i, (dim, val) in enumerate(sorted(filters.items())):
        clauses.append(f"r.{dim} = %({prefix}{i})s")  # dim whitelisted, value bound
        params[f"{prefix}{i}"] = val
    if areas:
        bad_areas = [a for a in areas if not PC4_RE.match(a)]
        if bad_areas:
            raise ValueError(f"not four-digit postcode areas: {bad_areas[:5]}")
        clauses.append(f"r.pc4 = ANY(%({prefix}areas)s)")
        params[f"{prefix}areas"] = list(areas)
    if not clauses:
        return "TRUE", {}
    return " AND ".join(clauses), params


def _emit(line: Line, labels: dict, denom: int) -> list[dict]:
    """Serialise a suppressed+rounded line. `pct` is DERIVED here and nowhere
    else, and is omitted entirely below PCT_MIN_DENOM — "50%" of 4 people is a
    statement about two individuals wearing the costume of a statistic."""
    out = []
    for c in line.cells:
        published = c.state in (CellState.PUBLISHED, CellState.STRUCTURAL_ZERO)
        n = c.numerator if published else None
        item = {
            "key": c.key,
            "label_en": labels.get(c.key, (c.key, c.key))[0],
            "label_nl": labels.get(c.key, (c.key, c.key))[1],
            "n": n,
            "denominator": denom,
            "state": c.state.value,
            "reason": c.reason.value,
        }
        if n is not None and denom >= PCT_MIN_DENOM and denom > 0:
            item["pct"] = round(n / denom, 4)
            lo, hi = wilson_interval(min(n, denom), denom, WILSON_Z)
            item["ci_low"], item["ci_high"] = round(lo, 4), round(hi, 4)
        if n:
            lo, hi = rounding_interval(n)
            item["approx_low"], item["approx_high"] = lo, hi
        out.append(item)
    return out


# Options that are refusals or absences rather than answers. They are still
# counted in the denominator — a respondent who selected "none of the above"
# did answer — but they must not rank as a resident NEED, which is what
# happened when "None of the above." came out top of the needs chart.
#
# Matched against the WHOLE label, never as a substring. A refusal is a label
# that says nothing ELSE; one that opens with the same words and then goes on to
# name something is an answer. Substring matching on "i don't know" deleted q8's
# "I don't know what I could do." — chosen by 4 of 30, two of whom chose nothing
# else and so appeared in no bar at all while still sitting in the denominator.
# That option is not a refusal but the knowledge barrier the measures library
# exists to close, and it was the only thing that pattern ever removed here.
#
# The cost of equality is that a reworded refusal in a future build would slip
# through and rank as a need. That is what tests/api/test_non_substantive.py
# pins: it classifies the live build's entire option vocabulary and fails if the
# set of refusals changes, so a questionnaire edit is caught rather than shipped.
NON_SUBSTANTIVE = frozenset({
    "none of the above", "geen van bovenstaande", "geen van bovenstaande opties",
    "geen van deze", "geen van het bovenstaande",
    "all of the above", "al het bovenstaande", "alle bovenstaande",
    "i prefer not to share", "prefer not to say", "ik wil het liever niet delen",
    "ik deel dit liever niet", "dat deel ik liever niet",
    "i don't know", "ik weet het niet", "weet ik niet",
    "i don't know, or i prefer not to share", "ik weet het niet / wil niet delen",
})

# Trailing punctuation is questionnaire house style, not meaning: the same
# refusal ships as "I prefer not to share" on q2 and "I prefer not to share." on
# q6. The apostrophe fold is defensive — every label in the current build uses
# the ASCII form, and a typographic one arriving later must not silently turn a
# refusal back into a published need.
_TRAILING_PUNCT = re.compile(r"[\s.!…]+$")


def _normalise_label(label: str) -> str:
    text = (label or "").replace("’", "'").lower()
    return _TRAILING_PUNCT.sub("", " ".join(text.split()))


def is_substantive(label: str) -> bool:
    return _normalise_label(label) not in NON_SUBSTANTIVE


def counts_note(k: int) -> tuple[str, str]:
    """The caption under a figure, generated from the controls actually in force.

    Two independent controls, so two independent clauses. Rounding keys on
    ROUNDING_BASE and withholding on `k`; they read as one number under the
    association profile only because both happen to be 5 there, and this used to
    interpolate K_CELL into the rounding sentence on that coincidence.

    Neither clause may be stated when its control is off. "Rounded to the nearest
    1, groups smaller than 1 withheld" is not merely vacuous under the research
    profile — it is false, because nothing is withheld, and it contradicts
    /api/meta/methodology, which tells the same reader every figure is a true
    count. The exact wording here mirrors that endpoint's counts_policy so the
    two cannot drift apart, the same way geography_rationale_en already branches.
    """
    rounding = (
        (f"Counts are rounded to the nearest {ROUNDING_BASE}.",
         f"Aantallen zijn afgerond op veelvouden van {ROUNDING_BASE}.")
        if ROUNDING_BASE > 1 else
        ("Every figure is a true count of people; nothing is rounded.",
         "Elk cijfer is een werkelijk aantal personen; er wordt niets afgerond.")
    )
    withholding = (
        (f"Groups smaller than {k} are withheld.",
         f"Groepen kleiner dan {k} worden niet getoond.")
        if k > 1 else
        ("No group is withheld for being small.",
         "Geen enkele groep wordt achtergehouden omdat die klein is.")
    )
    return (f"{rounding[0]} {withholding[0]}", f"{rounding[1]} {withholding[1]}")


def question_figure(rows: list[tuple], labels: dict, denom: int, q_num: int,
                    title_en: str, title_nl: str, touches_health: bool,
                    drop_non_substantive: bool = False,
                    line_cap: float = LINE_SUPPRESSION_CAP) -> Figure:
    """One question's answer distribution.

    Multi-select answers do not partition the cohort — a respondent may pick
    several — so no total is published for them. That is not a limitation: a
    published margin is precisely what makes complementary suppression
    necessary, so omitting it removes a whole class of back-solving.
    """
    k = K_HEALTH if touches_health else K_CELL

    # Zero-fill from the FROZEN vocabulary. Building cells from the observed
    # GROUP BY rows alone makes the emitted key set equal to the support set,
    # which is a zero/non-zero oracle no amount of numerator suppression can
    # close. `labels` is the full option list for this question, so it is the
    # vocabulary — the data was always in hand at the defect site.
    observed = {str(o): int(n) for o, n in rows}
    vocabulary = list(labels.keys()) if labels else list(observed.keys())
    keys = [key for key in vocabulary
            if not drop_non_substantive or is_substantive(labels.get(key, ("", ""))[0])]
    cells = [Cell(key=key, numerator=observed.get(key, 0), denominator=denom)
             for key in keys]
    line = round_line(suppress_line(Line(f"q{q_num}", cells, total=None), k=k,
                                    line_cap=line_cap))
    note_en, note_nl = counts_note(k)
    return Figure(
        key=f"q{q_num}", title_en=title_en, title_nl=title_nl,
        cells=_emit(line, labels, denom), denominator=denom,
        note_en=note_en, note_nl=note_nl,
    )


def geography_figure(counts: dict, cohort_n: int, labels: dict) -> Figure:
    """PRIV-10. Emits a complete partition or nothing at all.

    No country margin is ever published alongside region counts — publishing
    both lets one be differenced against the other.
    """
    part = region_partition(counts, cohort_n)
    if part.suppressed:
        return Figure(
            key="geography", title_en="Where respondents live",
            title_nl="Waar respondenten wonen", cells=[], denominator=cohort_n,
            suppressed=True, reason=part.reason,
            note_en=("Geography cannot be shown for this selection without "
                     "identifying individuals."),
            note_nl=("Geografie kan voor deze selectie niet worden getoond zonder "
                     "personen identificeerbaar te maken."))

    cells = [Cell(key=r, numerator=n, denominator=cohort_n)
             for r, n in part.regions.items()]
    line = round_line(suppress_line(Line("geo", cells, total=None)))
    return Figure(
        key="geography", title_en="Where respondents live",
        title_nl="Waar respondenten wonen",
        cells=_emit(line, labels, cohort_n), denominator=cohort_n,
        note_en=("Areas are shown at the first postcode digit within each country. "
                 "Finer detail would identify individuals at this sample size."),
        note_nl=("Gebieden worden getoond op het eerste postcodecijfer per land. "
                 "Fijnere detaillering zou personen identificeerbaar maken."))


def places_payload(vocabulary: list[tuple], counts: dict, cohort_n: int) -> list[dict]:
    """The map's per-postcode layer: [{cc, pc4, place, x, y, n, state}].

    `vocabulary` is EVERY placed postcode in the build — [(cc, pc4, place, x, y)]
    — and `counts` is {(cc, pc4): n} for the current selection. The two are
    separate on purpose. Emitting only the postcodes the selection touches makes
    the key set equal the support set, which is the zero-omission oracle that
    re-identified six respondents here once already: a reader who sees Kerkrade
    vanish when they filter to "lives alone" has learned something about the one
    person in Kerkrade that no amount of numerator suppression conceals. So the
    vocabulary is fixed by the build and only `n` varies.

    Counts pass through the same suppression and rounding as every other cell.
    Under the research profile that is the identity function and every area is
    drawn with its true count, which is the controller's recorded decision; under
    the association profile a postcode holding fewer than K_CELL people comes
    back with n = None, and most areas here do.
    """
    cells = [Cell(key=f"{cc}:{pc}", numerator=int(counts.get((cc, pc), 0)),
                  denominator=cohort_n)
             for cc, pc, _place, _x, _y in vocabulary]
    # line_cap=1.0: the vocabulary is emitted whole by design, exactly as the
    # topic cloud is. Withdrawing the line for looking sparse would replace a
    # complete map with no map, and every cell it withdraws has already passed k.
    line = round_line(suppress_line(Line("places", cells, total=None), line_cap=1.0))
    by_key = {c.key: c for c in line.cells}
    out = []
    for cc, pc, place, x, y in vocabulary:
        c = by_key[f"{cc}:{pc}"]
        published = c.state in (CellState.PUBLISHED, CellState.STRUCTURAL_ZERO)
        out.append({"cc": cc, "pc4": pc, "place": place,
                    "x": float(x), "y": float(y),
                    "n": c.numerator if published else None,
                    "state": c.state.value, "reason": c.reason.value})
    return out


def concerns_figure(rows: list[tuple], labels: dict, denom: int) -> Figure:
    """Concerns raised in conversations — NOT sentiment.

    Three signals per topic: a respondent asserting a defect, one asking an
    unresolved question, one mentioning it neutrally. Mean valence over 129
    messages, 39% of them questions, would be fabrication — a neutral question
    about bathroom mould scoring "neutral" tells an asset owner nothing.
    """
    by_topic: dict[str, dict[str, int]] = {}
    for topic, stance, n in rows:
        by_topic.setdefault(topic, {})[stance] = int(n)

    cells = []
    for topic, stances in by_topic.items():
        for stance in ("asserted_defect", "info_request", "neutral"):
            cells.append(Cell(key=f"{topic}|{stance}",
                              numerator=stances.get(stance, 0), denominator=denom))
    line = round_line(suppress_line(Line("concerns", cells, total=None)))
    return Figure(
        key="concerns", title_en="Concerns raised in conversations",
        title_nl="Zorgen uit gesprekken",
        cells=_emit(line, labels, denom), denominator=denom,
        # The tail of this note is scoped to the portal for the same reason
        # `free_text_policy_*` in main.py is, and the two must move together:
        # the messages ARE stored — that is the study corpus — and only their
        # absence from what is published here can be promised.
        note_en=("Counts are respondents, not messages, so one talkative "
                 "participant cannot look like a trend. Derived from a fixed "
                 "list of topics; no conversation text is published here — the "
                 "messages stay in the study database."),
        note_nl=("Aantallen zijn respondenten, geen berichten, zodat één "
                 "spraakzame deelnemer geen trend lijkt. Afgeleid van een vaste "
                 "lijst onderwerpen; hier wordt geen gesprekstekst gepubliceerd "
                 "— de berichten blijven in de onderzoeksdatabase."))


def cohort_is_publishable(cohort_n: int) -> bool:
    return cohort_n >= COHORT_FLOOR


def cumulative_series(by_day: list[tuple], base: int = ROUNDING_BASE,
                      k: int = K_CELL) -> list[dict]:
    """Zero-filled daily running total, rounded to `base`.

    `by_day` is [(date, count), ...] ascending. Returns one point per calendar
    day between the first and last, inclusive.

    THIS IS A DISCLOSURE CONTROL, not a formatting choice. A per-day COUNT is
    unpublishable for this cohort: sign-ups land on 5 days across a 42-day
    window (13, 1, 18, 6, 2 people), so two cells fall under K_CELL and the 37
    empty days publish an exact zero that brackets every respondent's join
    window — the zero-omission oracle.

    A running total fixes the small-cell and the zero problem, but rounding it
    alone does NOT hide a single-person day, and believing otherwise was a bug
    caught by test_a_single_person_day_is_not_representable. Deterministic
    rounding only conceals an increment that does not cross a boundary: adding
    one person on 15 May takes the true total from 32 to 33, which rounds
    30 -> 35 and puts a visible step on that person's join date.

    So the curve is gated on the INCREMENT, not merely rounded. The published
    value may change only on a day where at least `k` people have accumulated
    since the last change; smaller increments carry forward and roll into the
    next qualifying day. No step in the published series therefore ever
    corresponds to fewer than k people, whatever the underlying dates.

    The trailing residual is absorbed into the LAST qualifying step rather than
    emitted as a final one, so the curve still ends on the true rounded cohort
    size without a small step appearing at the end to announce it.
    """
    if not by_day:
        return []
    lo, hi = by_day[0][0], by_day[-1][0]
    counts: dict = {}
    for d, n in by_day:
        counts[d] = counts.get(d, 0) + n

    out: list[dict] = []
    running = committed = 0
    last_change = 0
    day = lo
    while day <= hi:
        running += counts.get(day, 0)
        if running - committed >= k:
            committed = running
            last_change = len(out)
        out.append({"d": day.isoformat(), "n": round_count(committed, base)})
        day += timedelta(days=1)

    # Absorb whatever is left over into the last real step.
    final = round_count(running, base)
    for i in range(last_change, len(out)):
        out[i]["n"] = final
    return out
