"""Country normalisation, postcode validation and the PC1 roll-up.

Three defects in the source data are handled here, all measured:

1. q2 country is stored as FREE TEXT in the respondent's own language, so
   'België' (27), 'Nederland' (11) and 'Netherlands' (2) are three groups for
   two countries. Grouping by the raw string silently splits the Dutch cohort.

2. q1 postcode is an unvalidated free-text field containing '/start', a full
   Dutch sentence, and one FULL six-character postcode '1234AB'. The letters in
   a six-character Dutch postcode identify roughly twenty addresses — far more
   identifying than the PC4 the study was designed around.

3. PC1 alone cannot be interpreted without the country. Belgian and Dutch
   postcodes both span 1000-9999, and 3200 / 3500 / 3720 are valid in both
   schemes. Country must therefore be resolved BEFORE the postcode is read.

This module resolves geography to two granularities from the same input: the
PC1 roll-up used for the region partition, and the PC4 itself, which pc4.py
turns into a place and a map position. Both come from one parse so they can
never disagree about which respondent lives where.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from enum import Enum

from maihome_etl.pc4 import pc4_of

PC4_RE = re.compile(r"^\s*([1-9][0-9]{3})\s*$")
PC6_NL_RE = re.compile(r"^\s*([1-9][0-9]{3})\s*([A-Za-z]{2})\s*$")


class GeoReject(str, Enum):
    """Outcome codes. /api/meta/data-quality reports COUNTS of these and never
    the offending values themselves (PRIV-25).

    OK and RECOVERED_PC4 both mean the respondent WAS placed and differ only in
    what had to be discarded to place them. Code that tests `is not OK` to find
    exclusions therefore has to exclude RECOVERED_PC4 explicitly, or a repaired
    record is reported to the reader as a dropped one.
    """
    OK = "ok"
    RECOVERED_PC4 = "recovered_pc4"         # '1234AB' -> '1234', letters discarded
    MISSING = "missing"
    NOT_A_POSTCODE = "not_a_postcode"       # '/start', a sentence
    UNKNOWN_COUNTRY = "unknown_country"
    OUT_OF_RANGE = "out_of_range"


@dataclass(frozen=True)
class Geo:
    country: str | None       # 'BE' | 'NL'
    region: str | None        # 'BE-2', 'NL-6', ...
    pc4: str | None           # '6412'; the input to pc4.build_lookup
    reject: GeoReject


def _fold(s: str) -> str:
    """Case-fold and strip diacritics, so 'België' and 'Belgie' agree."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return s.strip().lower()


_COUNTRY = {
    "belgie": "BE", "belgium": "BE", "belgique": "BE", "be": "BE",
    "nederland": "NL", "netherlands": "NL", "holland": "NL",
    "the netherlands": "NL", "nl": "NL",
}


def normalise_country(raw: str | None) -> str | None:
    """Free-text country -> ISO-ish code. Returns None if unrecognised rather
    than guessing; an unrecognised country means the postcode cannot be safely
    interpreted at all."""
    if not raw:
        return None
    return _COUNTRY.get(_fold(raw))


def resolve(country_raw: str | None, postcode_raw: str | None) -> Geo:
    """Resolve one respondent's geography to a publishable region, or reject it.

    A rejected respondent keeps every other answer — they are excluded from the
    geography panel only, never from the cohort. Dropping a whole respondent
    because one field is malformed would bias every other figure.
    """
    country = normalise_country(country_raw)
    if country is None:
        return Geo(None, None, None, GeoReject.UNKNOWN_COUNTRY)

    if postcode_raw is None or not str(postcode_raw).strip():
        return Geo(country, None, None, GeoReject.MISSING)

    raw = str(postcode_raw).strip()

    # Full six-character Dutch postcode, e.g. '1234AB'. This used to reject the
    # respondent outright, on the grounds that the two letters narrow the
    # address to roughly twenty households and were never collected for this
    # purpose. That instinct is right and it was applied at the wrong layer:
    # discarding the LETTERS is what protects the household, and discarding the
    # PERSON on top of that protects nobody while costing the map a real home
    # and every other panel a real answer. pc4_of keeps the four digits — the
    # exact granularity the other 37 respondents gave — and the letters are
    # never stored, never logged and never leave this function.
    #
    # Anchored regexes rather than pc4_of's free-text search, deliberately:
    # pc4_of will happily pull '2020' out of a sentence about a boiler, and the
    # q1 field is unvalidated free text. The recovery is for a postcode that is
    # merely too precise, not for a string that merely contains digits.
    recovered = bool(PC6_NL_RE.match(raw))
    plain = PC4_RE.match(raw)
    pc4 = pc4_of(raw) if recovered else (plain.group(1) if plain else None)
    if not pc4:
        # '/start', free-text sentences, anything else.
        return Geo(country, None, None, GeoReject.NOT_A_POSTCODE)

    pc1 = pc4[0]
    if not ("1" <= pc1 <= "9"):
        return Geo(country, None, None, GeoReject.OUT_OF_RANGE)

    # PC1 is only meaningful once the country is known — both schemes span the
    # same numeric range.
    return Geo(country, f"{country}-{pc1}", pc4,
               GeoReject.RECOVERED_PC4 if recovered else GeoReject.OK)


def region_label(region: str) -> tuple[str, str]:
    """(en, nl) display names for a region code. Deliberately vague: these are
    broad areas, and a precise name ('Hasselt') would imply a precision the
    roll-up does not have."""
    names = {
        "BE-1": ("Brussels region", "Regio Brussel"),
        "BE-2": ("Antwerp region", "Regio Antwerpen"),
        "BE-3": ("Flemish Brabant / Limburg (BE)", "Vlaams-Brabant / Limburg (BE)"),
        "BE-4": ("Liège region", "Regio Luik"),
        "BE-5": ("Hainaut region", "Regio Henegouwen"),
        "BE-6": ("Namur / Luxembourg (BE)", "Namen / Luxemburg (BE)"),
        "BE-7": ("Hainaut west", "West-Henegouwen"),
        "BE-8": ("West Flanders", "West-Vlaanderen"),
        "BE-9": ("East Flanders", "Oost-Vlaanderen"),
        "NL-1": ("North Holland region", "Regio Noord-Holland"),
        "NL-2": ("South Holland region", "Regio Zuid-Holland"),
        "NL-3": ("Utrecht region", "Regio Utrecht"),
        "NL-4": ("Zeeland / Brabant west", "Zeeland / West-Brabant"),
        "NL-5": ("North Brabant region", "Regio Noord-Brabant"),
        "NL-6": ("Limburg (NL)", "Limburg (NL)"),
        "NL-7": ("Gelderland region", "Regio Gelderland"),
        "NL-8": ("Overijssel / Flevoland", "Overijssel / Flevoland"),
        "NL-9": ("North Netherlands", "Noord-Nederland"),
        "OTHER": ("Other areas (pooled)", "Overige gebieden (samengevoegd)"),
    }
    return names.get(region, (region, region))
