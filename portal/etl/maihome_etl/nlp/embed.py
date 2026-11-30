"""Match a questionnaire need to the advice library by meaning, at build time.

WHAT THIS REPLACES. The example measure on a need card used to be
`WHERE scenario = <hand-mapped bucket> ORDER BY advice_id LIMIT 1 OFFSET n`.
Both halves of that were arbitrary. The offset is obvious; the bucket less so,
but the hand-built need->scenario table was itself a source of mismatches — it
put "Inefficient heating/cooling or insulation" in `Heating Spaces`, whose first
eligible row is "Leave the bathroom sink faucet running ... to utilize the warm
water's heat". The corpus is human- and AI-validated, so the defect was never
the text. It was the CHOOSING.

So the choice is now made by cosine similarity between the need label and the
advice, computed once per build and frozen into `portal_agg.advice_match`. The
API reads a row; it never embeds anything and never loads a model.

TWO DECISIONS, NOT ONE. The card carries an example AND a link to "all N
measures for <scenario>", and they are different questions: which single row
best illustrates this need, and which part of the library should a reader be
sent to browse. The first version of this module answered only the first and
let the link fall out of it — the link went wherever the winning row happened
to be filed. That is measurably wrong, because one row's filing is not evidence
about a set: the closest row to "Too noisy / poor sound insulation" is
"Place heavy furniture ... against walls that face noisy areas outside", filed
under `Air Quality Concerns`, so the noise card linked to 30 rows of air-quality
advice while a scenario called `Comfort and Noise` sat unreachable beside it.
Worse on "I want to use less water", whose winner is a shower-time row under
`Appliances and Light`: the link led to 360 rows of lighting and appliance
advice, 14 of which (4%) mention water, in place of the 200-row `Water Use` set
where 183 (92%) do. `link_scenario()` therefore answers the second question
from the RANKING rather than from the winner — see (4) below.

FIVE THINGS MEASURED BEFORE THIS SHAPE WAS PICKED. (1)-(3) on build 28 with
4,850 rows, (4) on build 30 and (5) on build 31, both with 4,670:

1. WHAT TO EMBED on the advice side. Four candidates, judged on the top-1 hit
   for each of the ten substantive q6 needs:

     text_en alone          4 of 10 on topic. "Not enough natural daylight"
                            drew "Close blinds or shades during the day", which
                            is the opposite of the need.
     scenario + text_en     6 of 10. Daylight drew "Limit the use of candles".
     situation + scenario + sub_scenario + text_en   8 of 10, and daylight drew
                            "Consider using natural light during the day by
                            opening curtains or blinds". THIS ONE.
     situation + scenario + sub_scenario alone       unusable: every row in a
                            scenario scores identically, so the tie-break is
                            arbitrary again — the defect we are removing.

   The corpus's own metadata is the strongest topical signal it has, and the
   suggestion text is what discriminates within a topic. Neither alone does the
   job.

2. WHETHER TO KEEP THE HAND MAPPING as a prefilter. Ranking over the whole
   corpus beat ranking inside the mapped bucket on 7 of the 9 needs the mapping
   covered, tied on 1, and lost narrowly on 1 ("use less water", where the
   global winner was about hot water and the bucket winner about a low-flow
   aerator — the aerator is the global runner-up). Mean best cosine 0.622
   global against 0.555 prefiltered. The tenth need, "Too noisy / poor sound
   insulation", was mapped to None because no scenario covers noise; ranking
   over the corpus finds "Place heavy furniture ... against walls that face
   noisy areas outside. This can help dampen sound" at 0.603. The mapping is
   deleted.

3. WHERE TO PUT THE FLOOR, AND WHAT IT DOES NOT DO. q6 also carries three
   non-substantive options ("All of the above", "None of the above", "I prefer
   not to share"), which have no measure and must not draw one. Their best
   cosines are 0.220, 0.232 and 0.269; the ten real needs range 0.490 to 0.789.
   RELEVANCE_FLOOR sits at 0.40, roughly midway across a gap of 0.22. A z-score
   against each need's own corpus-wide mean was tried first and is useless
   here: the refusal labels score z 3.6-4.5, higher than most real needs,
   because they are far from everything.

   What the floor separates is therefore REFUSAL LABELS FROM NEEDS, because
   that is the only thing it was calibrated against. An earlier version of this
   paragraph claimed more — that "a question option the corpus has nothing for
   shows no example rather than a bad one" — and that is a different and larger
   job. A refusal label is far from everything. A need the library does not
   cover is not far from everything, because it is still about housing. The
   floor cannot tell the second one apart, and does not.

   Build 32 holds exactly one option of that second kind: idx 5, "Could be more
   accessible or comfortable." It clears the floor at 0.4899 — lowest of the
   ten, 0.09 above the floor, 0.046 below the next lowest (0.5362, idx 0) — and
   draws a Corridor / Cooling Spaces sun-shading measure, as do all five of its
   stored ranks (0.4899 down to 0.4639). The feasibility mask of (5) does not
   touch it: every one of those five is feasibility 8 or better. The comfort
   half of the label is answered narrowly; the accessibility half is not
   answered at all, because there is nothing to find. Of 4,670 rows, 0 match
   wheelchair|mobility|grab rail|grab bar|handrail|ramp|step-free|walker|
   rollator|stairlift|threshold, and the 4 containing "accessib" all mean
   "within reach" ("Keep appliances and chargers ... near an accessible
   outlet"). Asked alone, "Could be more accessible." peaks at 0.3678, BELOW
   the floor; "Could be more comfortable." peaks at 0.4745, on the same row the
   compound label picks. The compound label clears the floor because half of it
   is covered.

   Not a regression — the retired offset gave this need "Place a bowl of water
   near your electric heater", cosine 0.2792 — but a control that does not
   cover the case its old description claimed.

   FOUR SECOND SIGNALS WERE MEASURED FOR THAT CASE AND NONE SURVIVES, which is
   why the floor is unchanged and idx 5 is pinned by a test instead
   (`test_advice_matching.py::test_the_half_covered_need_still_clears_the_floor`):

     top-K scenario or sub_scenario span   idx 5's top 5 already spans three
       sub_scenarios. Only its scenario is degenerate, and so is idx 1's
       (0.7893) and idx 7's (0.6286), both of which are right.
     margin over the need's own corpus mean   idx 5 sits at z 3.10, level with
       idx 0 and above idx 8 (3.08), idx 1 (2.91) and idx 9 (2.75), and below
       all three refusal labels (3.52, 4.43, 3.56). The same failure as the
       z-score above, scoped differently.
     mass above the floor   idx 5 has 90 illustrative rows over 0.40 against a
       minimum of 196 for the others, 14 over 0.45 against 49. It does
       separate, but it measures how BROAD a topic is in the corpus rather than
       whether the need is answered — air quality has 2,715 rows over the floor
       — so any cut is a threshold fitted to one point.
     splitting a compound label on "or"   also fires on idx 4, whose match is
       good ("Too noisy." alone peaks at 0.3855, below the floor), and it needs
       a hand-written decomposition of every label: the hand mapping that (2)
       deleted, returning in another form.

   The remedy is corpus content, not arithmetic. No ranking over a library with
   no accessibility advice in it can produce an accessibility measure. Raising
   the floor to exclude idx 5 leaves 0.046 of headroom under idx 0 and is a fit
   to a single point.

4. HOW WIDE THE VOTE FOR THE LINK IS, and what it counts. LINK_K = 20 rows,
   one vote each, plurality wins.

     K = 5, which is what the match table stores, is decided by one or two
           rows and reproduces the defect: "Too noisy" links to
           `Air Quality Concerns` on 2 votes, "use less water" to
           `Appliances and Light` on 3.
     K = 20 puts every need on a clear plurality (weakest 6 of 20) and lands
           the three needs whose topic the library names outright on that
           name: `Water Use` 9, `Comfort and Noise` 8, `Air Quality` 16.
     K > 25 stops adding information and starts diluting. The corpus holds a
           dozen near-synonymous 30-row energy scenarios, and "My home
           consumes too much energy" walks across them as K grows —
           `Energy Use Concerns` at 15-20, `Energy Use and Bills` at 25,
           `Energy Consumption Habits` at 40+. None of those is wrong, which
           is the point: past the plurality the choice is arbitrary again.

   Two alternatives were measured and rejected. Weighting each vote by its
   cosine picks the SAME scenario for all ten needs, so the simpler rule
   stands. Picking the scenario with the highest mean cosine over its whole
   set scores better on that metric and is topically worse — it sends
   "Not enough natural daylight" to `Air Quality Concerns` (0.4504) rather
   than to the lighting rows (0.3797), because mean cosine over a whole
   scenario rewards small tight sets. It is a check on this rule, not its
   objective.

   Only rows at or above the floor vote, for the same reason a below-floor
   winner shows no card at all. On build 30 that filter changes nothing: all
   20 rows of every need's window clear 0.40.

5. WHETHER THE CORPUS'S OWN FEASIBILITY SCORE SHOULD GATE THE EXAMPLE. It
   should, as an eligibility mask, on the example only.

   The portal shows a measure on the need card and then, one click later,
   shows its own numbers for that same row on `/measures`. On build 31 that
   read: "Smart energy management (thermostats, sensors)" was illustrated by
   advice 5152, which the measures page scores 2/10 feasible and 3/10 useful —
   the lowest usefulness of the 30 rows the card's own link leads to. Not an
   ETL mis-map (the source row carries those numbers) and not a tie-break
   artefact either: ranks 1-6 for that need are all feasibility 2-3, because
   the smart-thermostat corner of the corpus is scored low as a family. The
   cosine was doing its job and the result still contradicted the next page.

     THE SWEEP. Floors of 2 through 9 on build 31 change exactly ONE of the ten
     needs, and from 4 upwards they change it to the same row every time: idx 8
     moves from 5152 (cos 0.6814, f 2, u 3) to 5149 (cos 0.6666, f 10, u 9),
     "Check the weather and adjust your thermostat if a warm or cool day is
     expected" — same scenario, same topic, 0.0148 of cosine. The other nine
     winners already sit at feasibility 9 or 10 and do not move at any floor
     below 10. At 10 the mask starts costing relevance: only 890 rows survive
     and four needs change. MIN_FEASIBILITY is therefore 5.0 — the scale's
     midpoint, taken because the outcome is insensitive across 4-9 and a
     principled number beats one fitted to the single need that moves.

     USEFULNESS IS NOT FLOORED, and that is measured too. min(feasibility,
     usefulness) >= 5 additionally moves "Not enough natural daylight indoors"
     off "Consider using natural light during the day by opening curtains or
     blinds" (u 4) and onto "Limit the use of candles or incense in the
     evening" — which is exactly the answer measurement (1) rejected
     scenario+text_en for producing. A usefulness floor undoes (1).

     THE MASK DOES NOT TOUCH THE LINK VOTE, which is why `rank_needs` carries
     two masks rather than one. (4) asks where a topic LIVES in the library and
     a quality score is not evidence about that: 25 of the 30 rows in
     `Energy Optimization` are feasibility <= 3, so masking the vote moves idx
     8's link off the scenario that names its topic (13 of 20 votes) and onto
     `Appliances and Light` (7 of 20) — while the winning row stays filed under
     Energy Optimization. A reader browsing that set sees every score for
     themselves; the card is the only place the portal picks one row out and
     holds it up. Measured: with the mask on the example alone, all ten links
     and their margins are bit-identical to build 31.

WHAT IS NOT USED FOR RANKING: feasibility and usefulness. They are model
output, 88% of the corpus sits at 9-10, and sorting by them sorts a habit.
MIN_FEASIBILITY is a mask and not a rank key — it decides which rows may be
held up as an example, never which of the survivors wins, and among those that
clear it the order is cosine and nothing else. (5) is the measurement.

COST. Embedding 4,670 documents takes about 80 seconds. `refresh()` rebuilds on
every watermark move, so paying that per refresh would be absurd — the advice
corpus is static reference content that changes only when the researcher
replaces it. Vectors are therefore cached on disk under a digest of the exact
document string, and a build whose corpus has not changed loads them without
importing fastembed at all. Measured: 131s for the first build, 1.5s for the
next one, and `fastembed` absent from sys.modules in the second.

FAILING. If the corpus HAS changed and the model cannot be loaded, this raises
and the build fails. That is deliberate and it is safe here: `refresh()` never
takes the portal down on a failed build — the live cube stays exactly where it
was, the breaker backs off, and `make status` names the error. A build that
quietly dropped every example measure instead would be a silent regression, and
the operator would find out from the dashboard rather than from the log.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]

# Pinned. The vector cache is keyed on the document text, NOT on the model, so
# changing this line without deleting the cache would silently mix two vector
# spaces. MODEL_TAG is folded into the cache key to make that impossible.
MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
MODEL_TAG = "mMiniLM-L12-v2"
EMBED_DIM = 384

# Same model the guardrails already download, so this adds no new artefact and
# no network access. The rails service pins the same directory in its unit file.
MODEL_CACHE = Path(os.environ.get("FASTEMBED_CACHE_PATH", ROOT / "var" / "fastembed"))
VECTOR_CACHE = ROOT / "var" / "advice_embeddings.npz"

# Presentation, not relevance: the example renders inside a small card beside a
# count. Shorter than 60 characters is a fragment, longer than 240 overflows.
# This is the one filter inherited unchanged from the code being replaced.
MIN_TEXT_LEN, MAX_TEXT_LEN = 60, 240

# See (3) in the module docstring. Measured, not guessed — against the three
# refusal labels, which is the whole of what it is known to separate. It is not
# a coverage test: idx 5 clears it at 0.4899 with nothing in the library about
# the accessibility half of the need. Read (3) before moving this number.
RELEVANCE_FLOOR = 0.40

# The API renders rank 1. The rest are stored so a reviewer can see what came
# second without re-running the model — which is the only cheap way to judge
# whether a match is a real fit or the least-bad of a bad field.
TOP_K = 5

# How many of the need's closest rows vote on which scenario the card links to.
# Wider than TOP_K on purpose — see (4) in the module docstring. The two numbers
# answer different questions and there is no reason for them to agree.
LINK_K = 20

# The corpus's own feasibility score, used as an ELIGIBILITY floor on the
# example and nowhere else — see (5). The scale's midpoint: below it the
# portal's model calls a measure more infeasible than feasible, and `/measures`
# shows that number one click from the card that held the row up. Measured
# insensitive between 4 and 9, so this is the principled point in a flat range
# rather than a fit. Usefulness deliberately has no equivalent.
MIN_FEASIBILITY = 5.0


def advice_document(row: dict) -> str:
    """The string that represents one advice row in vector space.

    Metadata first, then the suggestion. Also the cache key, so any edit here
    invalidates every cached vector — deliberately, because a build must never
    mix documents built under two different conventions.
    """
    return ". ".join(x for x in (
        (row.get("situation") or "").strip(),
        (row.get("scenario") or "").strip(),
        (row.get("sub_scenario") or "").replace("_", " ").strip(),
        (row.get("text_en") or "").strip(),
    ) if x)


def _key(document: str) -> str:
    return hashlib.sha256(f"{MODEL_TAG}\x00{document}".encode("utf-8")).hexdigest()


def _load_cache() -> dict[str, np.ndarray]:
    if not VECTOR_CACHE.exists():
        return {}
    try:
        with np.load(VECTOR_CACHE) as z:
            return {k: z[k] for k in z.files}
    except Exception:
        # A truncated or half-written cache is a performance problem, not a
        # correctness one: throw it away and re-embed rather than fail a build.
        return {}


def _save_cache(vectors: dict[str, np.ndarray]) -> None:
    """Write, then rename. A build killed mid-write must not leave a cache that
    `_load_cache` accepts as complete."""
    VECTOR_CACHE.parent.mkdir(parents=True, exist_ok=True)
    tmp = VECTOR_CACHE.with_suffix(".npz.tmp")
    # np.savez given a PATH appends ".npz" unless the name already ends in it,
    # so savez(".npz.tmp") silently writes ".npz.tmp.npz" and the rename below
    # then fails on a file that was never created. Handing it an open file
    # object turns that off. Cost one failed build to find.
    with tmp.open("wb") as fh:
        np.savez(fh, **vectors)
    tmp.replace(VECTOR_CACHE)


def _embed_uncached(documents: list[str]) -> np.ndarray:
    """Run the model. Imported here so a build that hits the cache never pays
    the import, and a machine without the model can still rebuild everything
    else."""
    from fastembed import TextEmbedding

    model = TextEmbedding(MODEL_NAME, cache_dir=str(MODEL_CACHE))
    raw = np.asarray(list(model.embed(documents, batch_size=64)), dtype=np.float32)
    # fastembed 0.8.0 mean-pools this model and does NOT normalise, so a raw dot
    # product is not a cosine — norms come back around 5. Checked, not assumed.
    return raw / np.linalg.norm(raw, axis=1, keepdims=True)


def embed_documents(documents: list[str]) -> np.ndarray:
    """Unit vectors for `documents`, in order, using the disk cache.

    The cache accumulates and is never pruned. Replacing the corpus therefore
    leaves the previous corpus's vectors behind, which costs disk and nothing
    else — it is content-addressed, so a stale entry can never be returned for a
    document that does not hash to it. Deleting the file is always safe; the
    next build pays 80 seconds and writes a clean one.
    """
    if not documents:
        return np.zeros((0, EMBED_DIM), dtype=np.float32)
    cache = _load_cache()
    keys = [_key(d) for d in documents]
    missing = sorted({k: d for k, d in zip(keys, documents) if k not in cache}.items())
    if missing:
        fresh = _embed_uncached([d for _k, d in missing])
        cache.update({k: v for (k, _d), v in zip(missing, fresh)})
        _save_cache(cache)
    return np.stack([cache[k] for k in keys])


def link_scenario(scores: np.ndarray, order: np.ndarray, scenarios: list[str],
                  floor: float = RELEVANCE_FLOOR) -> dict | None:
    """Which scenario a need card should send a reader to, given its ranking.

    `scores` is one need's cosine against every advice row and `order` the
    indices of its closest, best first.

    A plurality vote over the need's closest rows: the scenario holding most of
    them wins. Not the winning row's own scenario, because how ONE row was filed
    says nothing about where the topic lives — the corpus files a
    noise-dampening suggestion under `Air Quality Concerns` and a shower-length
    one under `Appliances and Light`, and both of those were live links.

    Ties break on the closest row the scenario holds, then on the name, so the
    result is a property of the vectors and never of row order.

    Returns {scenario, support, ranked} — the winner, its votes, and how many
    rows voted, so the margin is on the record beside the decision.
    """
    votes: dict[str, list[float]] = {}
    for j in order:
        scen = (scenarios[j] or "").strip()
        # A row below the floor is not about this need, and a row with no
        # scenario names no browsable set: neither gets a say.
        if not scen or scores[j] < floor:
            continue
        votes.setdefault(scen, []).append(float(scores[j]))
    if not votes:
        return None
    winner = sorted(votes, key=lambda s: (-len(votes[s]), -max(votes[s]), s))[0]
    return {"scenario": winner, "support": len(votes[winner]),
            "ranked": sum(len(v) for v in votes.values())}


def rank_needs(need_labels: dict[int, str], advice_ids: list[int],
               documents: list[str], scenarios: list[str], eligible: list[bool],
               illustrative: list[bool] | None = None,
               top_k: int = TOP_K, link_k: int = LINK_K,
               floor: float = RELEVANCE_FLOOR) -> tuple[list[dict], list[dict]]:
    """Rank the eligible advice against each need label by cosine.

    TWO MASKS, because the card asks the two questions in the module docstring.
    `eligible` gates both answers — it carries the length filter, and a row the
    card cannot render is no use as an example and names no set worth browsing.
    `illustrative` gates the EXAMPLE alone, and carries the feasibility floor of
    (5): a row the portal's own model calls infeasible must not be held up as
    the illustration of a resident's need, but it still counts towards where
    that need's topic lives, because a quality score is not evidence about that.
    Passing None keeps the single-mask behaviour.

    Neither gates what is EMBEDDED: every row is embedded so the cache stays
    whole across builds whose length filter or whitelist has moved.

    Returns (matches, links). `matches` is [{opt_idx, match_rank, advice_id,
    score}], ranks 1..top_k, best first — the example measure and its
    runners-up. `links` is [{opt_idx, scenario, support, ranked}] — where that
    need's card sends a reader to browse, voted over the top `link_k` rows.
    A need whose best ILLUSTRATIVE match is below `floor` appears in neither:
    the API reads the link through a join on the match, so a link with no
    example beside it would never be rendered anyway.
    """
    if not need_labels or not advice_ids:
        return [], []
    need_idx = sorted(need_labels)
    # One call so both sides share the cache and the same model instance.
    both = embed_documents([need_labels[i] for i in need_idx] + documents)
    nv, av = both[:len(need_idx)], both[len(need_idx):]

    mask = np.asarray(eligible, dtype=bool)
    sims = nv @ av.T
    sims[:, ~mask] = -1.0

    # `sims` decides the link, `shown` the example. Same numbers, narrower mask.
    shown = sims
    if illustrative is not None:
        shown = sims.copy()
        shown[:, ~np.asarray(illustrative, dtype=bool)] = -1.0

    matches: list[dict] = []
    links: list[dict] = []
    for row, opt_idx in enumerate(need_idx):
        order = np.argsort(-shown[row])[:top_k]
        if not len(order) or shown[row][order[0]] < floor:
            # Nothing in the library comes near this LABEL — which on the
            # evidence means a refusal option, not an uncovered need; see (3).
            # Say nothing: an unrelated measure under a resident's stated
            # problem is exactly the failure this module exists to remove.
            continue
        for rank, j in enumerate(order, start=1):
            if shown[row][j] < floor:
                break
            matches.append({"opt_idx": opt_idx, "match_rank": rank,
                            "advice_id": advice_ids[j],
                            "score": round(float(shown[row][j]), 4)})
        # Its own window over the wider mask, so the vote is unchanged by
        # whatever the example was allowed to be.
        link = link_scenario(sims[row], np.argsort(-sims[row])[:link_k],
                             scenarios, floor)
        if link:
            links.append({"opt_idx": opt_idx, **link})
    return matches, links
