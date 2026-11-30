"""Who may register and log in to the housing-association portal.

============================================================================
  EDIT THIS FILE TO ADD OR REMOVE AN ORGANISATION
============================================================================
The portal gates access to aggregated resident data. Only people at the
partner organisations listed below -- plus the one personal address at the
bottom -- may create an account OR sign in. Everyone else is refused at both
the register and the login endpoint.

TO ADD an organisation
    Add a line to ALLOWED_DOMAINS with the organisation's *email* domain (the
    part after the @ in a real staff email address) and a comment naming the
    org. An address is admitted if its domain equals that value OR is a
    sub-domain of it -- so `tiwos.nl` also admits `afdeling.tiwos.nl`.

TO REMOVE an organisation
    Delete its line. People at that domain can no longer register or sign in.
    (Existing sessions keep working until they expire.)

TO ADD one specific person (not a whole organisation)
    Add their exact address, lower-cased, to ALLOWED_ADDRESSES.

Use the EMAIL domain, which is not always the website domain: Weller's
website is weller.nl but their staff mail is wellernet.nl. When in doubt,
read the domain off a real staff email address, not a homepage.

AFTER EDITING, restart the API for the change to take effect.
============================================================================
"""
from __future__ import annotations


# --- Partner organisations: allowed EMAIL domains -------------------------
# One entry per organisation. An email is permitted when its domain EQUALS one
# of these, or is a SUB-DOMAIN of one ("...ends in '.' + the domain").
ALLOWED_DOMAINS: tuple[str, ...] = (
    "tiwos.nl",        # Tiwos (Tilburgse Woonstichting) -- Tilburg, NL
    "wellernet.nl",    # Weller -- Heerlen, NL   (email domain is wellernet.nl, NOT weller.nl)
    "wonen-zuid.nl",   # Wonen Zuid -- Roermond, NL
    "wil.be",          # Wonen in Limburg (WiL) -- Belgium
    "leefgoed.be",     # Leef Goed (Woonmaatschappij LeefGoed) -- Belgium
    "saamolimburg.be", # Saamo Limburg -- Belgium (social-work partner). NOTE the
                       # email domain is saamolimburg.be, NOT saamo.be.
    "grensregio.eu",   # Interreg Vlaanderen-Nederland -- programme secretariat
    "tue.nl",          # TU Eindhoven -- the research institution running the study.
                       # Opened as a WHOLE DOMAIN on the controller's explicit
                       # instruction (2026-08-14): any @tue.nl address may register.
                       # Sub-domains such as student.tue.nl are admitted too, by the
                       # same rule that applies to every entry in this list.

    # "interregvlaned.eu",  # DISABLED -- add if Interreg staff email from the
    #                       # newer programme domain. grensregio.eu is the
    #                       # confirmed one; this domain could not be confirmed.
)

# --- Named individuals: allowed EXACT addresses ---------------------------
# Whole-address exceptions not covered by any partner domain above. Lower-case;
# matched exactly against the normalised (stripped + lower-cased) email.
ALLOWED_ADDRESSES: tuple[str, ...] = (
    "safaee.pa@gmail.com",       # Parsa Safaee -- the data controller
    # The three below are now ALSO covered by the "tue.nl" domain entry above, so
    # they are redundant for matching. Kept on purpose: they name the core team, so
    # if the tue.nl domain is ever narrowed again these three do not silently lose
    # access.
    "p.safaee@tue.nl",           # Parsa Safaee -- TU/e institutional address
    "study-pi@university.example",    # study PI
    "co-investigator@university.example",        # co-investigator
)


# ==========================================================================
#  Matching logic below this line. A non-developer does not need to edit it.
# ==========================================================================

# Normalise the human-edited lists once at import: lower-case and drop any
# stray surrounding whitespace or leading/trailing dots. A typo in the config
# above (a leading dot, a stray space) therefore cannot silently create an
# entry that never matches anything.
_ALLOWED_DOMAINS: tuple[str, ...] = tuple(
    d.strip().lower().strip(".") for d in ALLOWED_DOMAINS if d.strip())
_ALLOWED_ADDRESSES: frozenset[str] = frozenset(
    a.strip().lower() for a in ALLOWED_ADDRESSES if a.strip())


def email_is_permitted(email: str) -> bool:
    """True iff `email` may register and log in under the portal's domain policy.

    Deliberately tight -- this gates who can reach aggregated resident data, so
    a lookalike domain must never slip through:

      * Normalised the SAME way register/login store it (strip surrounding
        whitespace, then lower-case), so the value checked here and the value
        written to portal_auth.account.email_norm always agree.

      * Any non-ASCII character is refused up front. No allowed address or
        domain contains one, so a non-ASCII rune can only be a homoglyph / IDN
        confusable (e.g. a Cyrillic 'а' that renders like a Latin 'a'). This is
        checked BEFORE case-folding on purpose: str.lower() folds a few
        non-ASCII runes to ASCII (U+212A KELVIN SIGN -> 'k'), which could
        otherwise smuggle a confusable past the domain comparison.

      * Exactly one '@', a non-empty local part and a non-empty domain.
        `x@tiwos.nl@evil.com` (two '@') and `@tiwos.nl` (empty local) are both
        refused.

      * The domain is the text after the single '@'. It is permitted only when
        it EQUALS an allowed domain or ends in "." + an allowed domain. Plain
        string comparison is what blocks the lookalikes:
          - x@tiwos.nl.evil.com   -> domain tiwos.nl.evil.com  -> no match
          - x@eviltiwos.nl        -> domain eviltiwos.nl        -> no match
          - x@wil.be.attacker.com -> domain wil.be.attacker.com -> no match
          - x@tiwos.nl.  (trailing dot) -> not equal to tiwos.nl -> no match
    """
    if not isinstance(email, str):
        return False
    stripped = email.strip()
    if not stripped.isascii():
        return False
    norm = stripped.lower()
    if norm.count("@") != 1:
        return False
    local, _, domain = norm.partition("@")
    if not local or not domain:
        return False
    if norm in _ALLOWED_ADDRESSES:
        return True
    return any(domain == d or domain.endswith("." + d) for d in _ALLOWED_DOMAINS)
