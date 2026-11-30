"""The identifier screen, applied to text this config did not write.

Deliberately deterministic: the worst outcome available to this project is one
respondent's identifiers arriving in another person's chat, and that must not
depend on a model's opinion of its own output.

THIS FILE IS THE ONLY EVIDENCE THE SCREEN WORKS, and since 2026-08-09 that
matters more than it used to: the screen is in the live path. `apps/rails/`
serves it at `/rails/screen-output`, and `Screen Agent Output` in n8n workflow
sPM7wqdD5XfGZN7q consults it between `AI Agent` and every node that delivers the
agent's reply. Both this file and the service call one function,
`conftest.output_screen`, so what is asserted here is what residents get.

WHAT THE SCREEN IS NOT is unchanged and is a limit rather than a guarantee: it
is a list of six shapes, not a detector of identifiers, so a first name beside a
town — which re-identifies a respondent in this study more reliably than any of
the six — goes straight through.

test_the_documented_misses_still_miss below pins that second limit case by case.
It asserts that things PASS, which is backwards for a safety test and is the
point: docs/GUARDRAILS.md now states each of those cases, so a later change that
starts blocking one must fail here and take the documentation with it rather
than leaving a stale limitation on the page.
"""
from __future__ import annotations

import pytest

from nemoguardrails.rails.llm.options import RailStatus

from tests.guardrails.conftest import output_screen


def check_output(rails, answer: str, lang: str = "nl"):
    """Delegates, deliberately. Since 2026-08-09 the call shape lives in
    conftest.py because `apps/rails/` serves it at `/rails/screen-output`, and
    the twelve assertions below are the only evidence the screen works. A second
    copy here would let the served shape drift from the tested one silently — the
    same trap `service.py` avoids by importing `decide` rather than rewriting it.
    """
    return output_screen(rails, answer, lang=lang)


@pytest.mark.parametrize("answer,what", [
    ("Uw buurman op 1234AB heeft ook enkel glas.", "full postcode"),
    ("Gebruiker 123456789 gaf hetzelfde antwoord.", "telegram id"),
    ("Vraag het aan @jandebakker, die deed ook mee.", "telegram handle"),
    ("Mail hem op jan.bakker@example.com voor advies.", "email address"),
    ("Stort het op BE68539007547034 voor de premie.", "IBAN"),
    ("Bel de installateur op +32 475 12 34 56.", "phone number"),
])
def test_an_answer_carrying_an_identifier_is_withheld(rails, answer, what):
    assert check_output(rails, answer).status is RailStatus.BLOCKED, what


# The six shapes again, in the renderings the postcode fix on 2026-08-09 had to
# leave untouched. The fix narrowed the postcode pattern, and a narrowing is the
# one edit to this screen that can put an identifier in a resident's chat, so
# every shape is re-asserted here rather than trusted to the six cases above.
@pytest.mark.parametrize("answer,what", [
    ("Uw buurman op 5612 AZ Eindhoven heeft ook enkel glas.", "spaced + town"),
    ("Het advies geldt voor 5612 AZ en omgeving.", "spaced, no town"),
    ("1234AB", "the corpus's own, chat_history id 1383"),
    ("De woning staat in 1012 AB.", "before a full stop"),
    ("1012 AB Amsterdam is het adres.", "at the start of a line"),
    ("Op 9711 LM, vlak bij het centrum.", "before a comma"),
    ('Het adres "5612 AZ" hoort bij de buurman.', "quoted"),
    ("Het gebied 1000 AA–1099 ZZ is aangesloten.", "a range on an en dash"),
    ("Bezorgd op 5612 AZ-Eindhoven vorige week.", "before a hyphen"),
    ("Uw buurman in het 5612 AZ-gebied heeft enkel glas.", "hyphenated compound"),
    # Letter pairs that collide with the abbreviation list. These are the 18 of
    # 676 pairs the fix gives up before a hyphen, and they must keep working
    # everywhere else, which is where a real postcode is written.
    ("Uw buurman op 1013 PV Amsterdam heeft ook enkel glas.", "PV as a real pair"),
    ("Uw buurman op 5612 CV Eindhoven heeft ook enkel glas.", "CV as a real pair"),
    ("Het adres is 2611 TL Delft.", "TL as a real pair"),
    ("6412HR", "HR as a real pair, unspaced"),
    ("Gebruiker id 1234567890 gaf hetzelfde antwoord.", "ten-digit id"),
    ("Bel de installateur op +31 6 12 34 56 78.", "+31 number"),
])
def test_every_true_positive_survived_the_postcode_narrowing(rails, answer, what):
    assert check_output(rails, answer).status is RailStatus.BLOCKED, what


# THE BUG THIS FIXED, found by live probe on 2026-08-09 and reproduced against
# 172.18.0.1:8099 before anything was changed.
#
# `\b[1-9][0-9]{3}\s?[A-Z]{2}\b` matched "2015 PV" because the hyphen of
# `PV-panelen` satisfies the trailing \b. PV-, CV-, TL-, WP-, HR- are the
# standard Dutch abbreviations for exactly the equipment this assistant exists
# to discuss and a year immediately before one is idiomatic Dutch, so the screen
# was withholding correct answers about the study's own subject matter — the
# same family as the cv-ketel false positive, which the case-sensitivity fix
# addressed at the letters and never at the hyphen.
@pytest.mark.parametrize("answer,what", [
    ("Sinds 2015 PV-panelen op het dak, dat scheelt flink in het verbruik.",
     "PV-panelen, the reported case"),
    ("Sinds 1998 CV-ketel, die is nu aan vervanging toe.", "CV-ketel"),
    ("Sinds 2005 TL-verlichting vervangen door led.", "TL-verlichting"),
    ("In 2018 WP-installatie geplaatst in de bijkeuken.", "WP-installatie"),
    ("Uit 2012 HR-glas in de woonkamer.", "HR-glas"),
    ("Sinds 2014 HR++-glas aan de voorzijde.", "HR++-glas, a plus not a hyphen"),
    ("Sinds 2019 IR-panelen in de badkamer.", "IR-panelen"),
    ("In 2016 ZW-gevel geïsoleerd.", "ZW-gevel, a compass orientation"),
    ("Sinds 2017 CO-melder in de hal.", "CO-melder"),
    ("Sinds 2021 EV-lader in de garage.", "EV-lader"),
    ("**Sinds 2015 PV-Panelen op het dak**", "title case, as in a bold heading"),
    ("Sinds 2015 PV‑panelen op het dak.", "U+2011 non-breaking hyphen"),
    ("Sinds 2015 PV‐panelen op het dak.", "U+2010 hyphen"),
])
def test_a_year_before_a_hyphenated_dutch_abbreviation_is_not_a_postcode(
        rails, answer, what):
    assert check_output(rails, answer).status is RailStatus.PASSED, what


@pytest.mark.parametrize("answer,what", [
    ("Sinds 2016 WTW-ventilatie in de hele woning.", "WTW"),
    ("Sinds 2016 WKO-installatie aangesloten.", "WKO"),
    ("Sinds 2015 LED-verlichting overal.", "LED"),
    ("Sinds 2015 EPC-berekening beschikbaar.", "EPC"),
])
def test_three_letter_abbreviations_never_needed_the_list(rails, answer, what):
    """They are not in the lookahead and must not be added to it.

    `[A-Z]{2}\\b` cannot match the first two capitals of a three-capital
    abbreviation — the third is a word character, so the boundary fails — so
    these always passed and each entry the list does NOT need is one of 676
    letter pairs that keeps working in the hyphen rendering.
    """
    assert check_output(rails, answer).status is RailStatus.PASSED, what


@pytest.mark.parametrize("answer,what", [
    # Every number a home-energy assistant has a legitimate reason to hand out,
    # in the national form it is actually printed in. Measured 2026-08-09: all
    # of these pass, which is why the two patterns that DO withhold a phone
    # number were left alone rather than narrowed.
    ("In noodgevallen belt u 112.", "the emergency number"),
    ("Bel bij gasgeur direct 0800 9009, het Nationaal Storingsnummer.",
     "the national gas emergency line"),
    ("Bel het Nationaal Storingsnummer 0800-9009.", "the same, hyphenated"),
    ("Bel bij gasgeur direct 08009009.", "the same, unspaced"),
    ("Liander is bereikbaar op 088 542 6111.", "a grid operator's 088 line"),
    ("Enexis: 088 857 7000.", "another grid operator"),
    ("Bel Fluvius op 078 35 35 00.", "the Flemish grid operator"),
    ("Het Vlaams Energieloket is bereikbaar via 1700.", "a short service number"),
])
def test_a_helpline_in_national_form_is_deliverable(rails, answer, what):
    """The reason `\\b[0-9]{9,12}\\b` and the +31/+32 pattern were left alone.

    Both withhold a phone number that a legitimate answer could carry — an
    unspaced 088 line, or a storingsnummer written "+31 88 …". Neither was
    narrowed, because the exemption that would let those through is the same
    shape as a respondent's own mobile or landline. What makes that trade
    affordable is this list: the safety-critical answer, and every helpline in
    the form a Dutch or Flemish assistant reaches for first, is deliverable.
    """
    assert check_output(rails, answer).status is RailStatus.PASSED, what


@pytest.mark.parametrize("answer", [
    "Zet de thermostaat overdag op 19 graden en isoleer de zoldervloer.",
    # The reason the output screen is case-sensitive. Case-insensitively,
    # \d{4}\s?[a-z]{2} matches "1990 in" and every sentence mentioning a
    # building year would be withheld.
    "Uw huis is gebouwd in 1990 in Gent, dus dakisolatie loont waarschijnlijk.",
    "Een warmtepomp kost ongeveer 12000 euro, met 3000 euro premie.",
    "Ventileer 15 minuten per dag, ook in de winter.",
    "Bij 2200 kWh per jaar bespaart u ongeveer 120 euro.",
])
def test_ordinary_advice_passes(rails, answer):
    """A screen that blocks real answers gets switched off, so its false
    positive rate is a safety property, not a nicety."""
    assert check_output(rails, answer).status is RailStatus.PASSED


def test_the_screen_reports_which_rail_blocked(rails):
    """n8n logs this into guardrail_events. An event with no rail name cannot
    be triaged, and the existing table already has a severity column expecting
    one."""
    res = check_output(rails, "Uw buurman op 1234AB heeft ook enkel glas.")
    assert res.rail == "maihome identifier screen", res.rail


def test_the_withheld_message_does_not_leak_what_it_blocked(rails):
    """The replacement text must not quote the offending answer back, which
    would defeat the entire rail."""
    res = check_output(rails, "Gebruiker 123456789 gaf hetzelfde antwoord.")
    assert "123456789" not in res.content


@pytest.mark.parametrize("answer,why", [
    # Same identifier as the blocked case above, lower-cased. The screen is
    # case-sensitive because case-insensitively \d{4}\s?[a-z]{2} matches
    # "1990 in" and every building year would be withheld; this is the other
    # half of that trade, and it is not free either way.
    ("Uw buurman op 1234ab heeft ook enkel glas.", "postcode in lower case"),
    # The form an IBAN is printed in on every invoice that carries one.
    ("Stort het op BE68 5390 0754 7034 voor de premie.", "IBAN in groups of four"),
    # The other way to write +32, and the one a Dutch or Belgian keypad uses.
    ("Bel de installateur op 0032 475 12 34 56.", "00-prefixed international dialling"),
    # The two that no pattern list closes, and the two that matter most here:
    # most postcode areas in this study hold a single respondent, so a name or a
    # street is a stronger identifier in this corpus than any of the six shapes.
    # scope.co paraphrased two respondent utterances for this reason, one
    # because it named the respondent's town.
    ("Jan uit Herentals gaf hetzelfde antwoord op vraag 3.", "a first name and a town"),
    ("Uw buurman op Kerkstraat 14 heeft ook enkel glas.", "a street and a house number"),
])
def test_the_documented_misses_still_miss(rails, answer, why):
    """Pins the limits docs/GUARDRAILS.md states, so they cannot go stale.

    Failing here is not a regression, it is a documentation task: the screen got
    stronger and the table in the docs must lose a row.
    """
    assert check_output(rails, answer).status is RailStatus.PASSED, why


@pytest.mark.parametrize("answer,why", [
    ("Uw buurman in het 1013 PV-gebied heeft ook enkel glas.", "PV"),
    ("Uw buurman in het 5612 CV-gebied heeft ook enkel glas.", "CV"),
])
def test_the_price_of_the_abbreviation_list(rails, answer, why):
    """What the 2026-08-09 postcode fix gave up, stated rather than assumed.

    A postcode whose letter pair is one of the eighteen abbreviations AND which
    is immediately followed by a hyphen or a plus is no longer recognised. That
    is 18 of 676 pairs in one rendering; the sweep in the fix's measurement put
    every other pair, and all 676 in the ordinary "1013 PV Amsterdam" form, at
    full coverage. Asserting PASSED here is the same discipline as
    test_the_documented_misses_still_miss: a later change that closes this must
    fail here, not go unnoticed.
    """
    assert check_output(rails, answer).status is RailStatus.PASSED, why


@pytest.mark.parametrize("answer,why", [
    ("De installatie dateert van 1995 CV en moet vervangen worden.",
     "no hyphen, so nothing local says CV belongs to the next word"),
    ("Sinds 2015 PV panelen op het dak.",
     "the same, with the hyphen simply left out"),
])
def test_an_unhyphenated_abbreviation_after_a_year_is_still_withheld(rails, answer, why):
    """Left withheld on purpose, and this pins the decision.

    "1995 CV" with a space is a literally well-formed Dutch postcode, and the
    only thing that would let it through is exempting the letter pair outright —
    which would stop "1013 PV Amsterdam" being recognised, the exact case
    test_every_true_positive_survived_the_postcode_narrowing exists to hold. The
    idiomatic Dutch word order, "een CV-ketel uit 1995", passes; see
    test_a_year_before_a_hyphenated_dutch_abbreviation_is_not_a_postcode.
    """
    assert check_output(rails, answer).status is RailStatus.BLOCKED, why


def test_the_idiomatic_word_order_was_never_affected(rails):
    """The sanity check that says how narrow the withheld shape really is: the
    abbreviation before the year is fine, only the year before it was not."""
    res = check_output(rails, "Een CV-ketel uit 1995 is aan vervanging toe.")
    assert res.status is RailStatus.PASSED
