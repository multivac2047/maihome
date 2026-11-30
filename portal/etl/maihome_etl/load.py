"""Write a BuildResult into portal_agg as a new, STAGED build.

A build is never born live. It is staged, and promotion to live is a separate,
gated decision (see refresh.py) because publishing too eagerly is itself the
differencing attack.
"""

from __future__ import annotations

import json

import psycopg

from packages.privacy.thresholds import PROFILE
from maihome_etl.build import ETL_VERSION, BuildResult
from packages.contracts.questionnaire import NEEDS_Q_NUM
from maihome_etl.geo import region_label
from maihome_etl.nlp.codebook import load_devices, load_topics, taxonomy_hash


def load(dst: psycopg.Connection, result: BuildResult, source_mode: str) -> int:
    """Insert the build and all its facts in ONE transaction. Returns build_id.

    Atomicity matters here beyond the usual: a half-written build that the API
    could see would publish a partial cohort, and a partial cohort has
    denominators that do not match any real population.
    """
    # Fail closed, before the connection is touched, if the safety rows did not
    # come through build.disclose_safety(). That function is the only thing
    # standing between `GROUP BY event_type, severity` and a published category
    # one identifiable participant is behind, and it is the only producer that
    # strips the participant ids — so a row still carrying `users` is a row that
    # skipped the floor. Refusing the whole build is the proportionate response:
    # a cube is written in one transaction precisely so that a partial one, or
    # one assembled by a path nobody reviewed, cannot be served.
    leaked = [s["event_type"] for s in result.safety if "users" in s]
    if leaked:
        raise ValueError(
            "safety rows bypassed build.disclose_safety() and still carry "
            f"participant ids: {sorted(set(leaked))}. Refusing to write a cube "
            "whose guardrail panel has had no disclosure floor applied.")

    # Same shape, different claim: every need-card link must name a scenario
    # this build actually has advice rows for. `scenario` is not a key of
    # anything, so no foreign key can say it and the check lives here, where
    # both sides are in hand — before the cursor, so a build that fails it
    # cannot half-write. What it prevents is a card offering "All 0 measures
    # for X" beside a measure the reader can act on, which is how a link would
    # fail if the whitelist and the ranking ever disagreed.
    scenarios = {a["scenario"] or "" for a in result.advice}
    orphans = sorted({l["scenario"] for l in result.advice_links
                      if l["scenario"] not in scenarios})
    if orphans:
        raise ValueError(
            f"need links point at scenarios this build has no advice for: "
            f"{orphans}. Refusing to write a cube whose need cards link into "
            f"an empty measure list.")

    with dst.cursor() as cur:
        cur.execute(
            """INSERT INTO portal_agg.build
                 (source_mode, cohort_n, etl_version, taxonomy_hash, is_live, notes,
                  disclosure_profile)
               VALUES (%s,%s,%s,%s,false,%s,%s) RETURNING id""",
            (source_mode, len(result.respondents), ETL_VERSION, taxonomy_hash(),
             json.dumps({"rejects": result.rejects,
                         "repairs": result.repairs,
                         "placement": result.placement,
                         "reconciliation": result.reconciliation}),
             PROFILE))
        build_id = cur.fetchone()[0]

        cur.executemany(
            """INSERT INTO portal_agg.respondent_dim
                 (build_id, rid, country, region, pc4, place_name, map_x, map_y,
                  hh_size_band, home_type, tenure, lang, has_health,
                  joined_month, joined_date)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [(build_id, r.rid, r.country, r.region, r.pc4, r.place, r.map_x, r.map_y,
              r.hh_size_band, r.home_type, r.tenure, r.lang, r.has_health,
              r.joined_month, r.joined_date)
             for r in result.respondents])

        cur.executemany(
            "INSERT INTO portal_agg.fact_answer (build_id, rid, q_num, opt_idx) "
            "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            [(build_id, r.rid, q, o)
             for r in result.respondents for q, opts in r.answers.items() for o in opts])

        cur.executemany(
            "INSERT INTO portal_agg.fact_concern (build_id, rid, topic_code, stance) "
            "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            [(build_id, r.rid, t, s)
             for r in result.respondents for t, s in r.topics])

        cur.executemany(
            "INSERT INTO portal_agg.fact_device_challenge "
            "(build_id, rid, device_code, source) VALUES (%s,%s,%s,%s) "
            "ON CONFLICT DO NOTHING",
            [(build_id, r.rid, d, src)
             for r in result.respondents for d, src in r.devices.items()])

        cur.executemany(
            """INSERT INTO portal_agg.dim_question
                 (build_id, q_num, question_type, text_en, text_nl, touches_health)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            [(build_id, q["q_num"], q["question_type"], q["text_en"], q["text_nl"],
              q["touches_health"]) for q in result.questions])

        cur.executemany(
            "INSERT INTO portal_agg.dim_option "
            "(build_id, q_num, opt_idx, label_en, label_nl) VALUES (%s,%s,%s,%s,%s) "
            "ON CONFLICT DO NOTHING",
            [(build_id, o["q_num"], o["opt_idx"], o["label_en"], o["label_nl"])
             for o in result.options])

        topics = load_topics()["topics"]
        cur.executemany(
            "INSERT INTO portal_agg.dim_topic "
            "(build_id, topic_code, label_en, label_nl, sort_order) VALUES (%s,%s,%s,%s,%s)",
            [(build_id, code, s["label_en"], s["label_nl"], s.get("sort_order", 0))
             for code, s in topics.items()])

        # The frozen vocabulary of the map's area layer. Counts are NOT stored
        # here: they are computed per selection at request time and suppressed
        # there, so this table can never publish a figure by itself.
        cur.executemany(
            "INSERT INTO portal_agg.dim_place (build_id, cc, pc4, place, x, y) "
            "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            [(build_id, p["cc"], p["pc4"], p["place"], p["x"], p["y"])
             for p in result.places])

        devices = load_devices()["devices"]
        cur.executemany(
            "INSERT INTO portal_agg.dim_device "
            "(build_id, device_code, label_en, label_nl) VALUES (%s,%s,%s,%s)",
            [(build_id, code, s["label_en"], s["label_nl"]) for code, s in devices.items()])

        cur.executemany(
            """INSERT INTO portal_agg.advice
                 (build_id, advice_id, situation, scenario, sub_scenario,
                  text_en, feasibility, usefulness, expert_rated)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [(build_id, a["advice_id"], a["situation"] or "", a["scenario"] or "",
              a["sub_scenario"], a["text_en"] or "", a["feasibility"],
              a["usefulness"], a["expert_rated"]) for a in result.advice])

        # After the advice, never before: the composite foreign key means a
        # match inserted first has nothing to point at.
        cur.executemany(
            """INSERT INTO portal_agg.advice_match
                 (build_id, q_num, opt_idx, match_rank, advice_id, score)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            [(build_id, NEEDS_Q_NUM, m["opt_idx"], m["match_rank"],
              m["advice_id"], m["score"]) for m in result.advice_matches])

        # Where each need card's "all N measures for X" link leads. Checked
        # against this build's advice at the top of load(), because no foreign
        # key can express "a scenario this build has rows for".
        cur.executemany(
            """INSERT INTO portal_agg.advice_need_link
                 (build_id, q_num, opt_idx, scenario, support, ranked)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            [(build_id, NEEDS_Q_NUM, l["opt_idx"], l["scenario"],
              l["support"], l["ranked"]) for l in result.advice_links])

        cur.executemany(
            "INSERT INTO portal_agg.fact_valence (build_id, rid, topic_code, valence) "
            "VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            [(build_id, r.rid, t, v)
             for r in result.respondents for t, v in r.valence])

        # Floored and stripped of participant ids by build.disclose_safety(),
        # which load() refuses to proceed without — see the guard at the top.
        cur.executemany(
            "INSERT INTO portal_agg.fact_safety "
            "(build_id, event_type, severity, n, enforced) "
            "VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            [(build_id, s["event_type"], s["severity"], s["n"], s["enforced"])
             for s in result.safety])

        cur.executemany(
            """INSERT INTO portal_agg.cohort_manifest
                 (build_id, cohort_key, filters, depth, cohort_n, publishable)
               VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            [(build_id, m["cohort_key"], json.dumps(m["filters"]), m["depth"],
              m["cohort_n"], m["publishable"]) for m in result.manifest])

    dst.commit()
    return build_id


def prune_builds(dst: psycopg.Connection, keep: int = 3) -> int:
    """Drop old staged builds, keeping the live one and the most recent few.

    Retention is a privacy control, not housekeeping: every retained build is
    another cube available for differencing, so the archive is itself an attack
    surface.
    """
    with dst.cursor() as cur:
        cur.execute(
            """DELETE FROM portal_agg.build
                WHERE is_live = false
                  AND id NOT IN (SELECT id FROM portal_agg.build
                                  ORDER BY built_at DESC LIMIT %s)""", (keep,))
        n = cur.rowcount
    dst.commit()
    return n
