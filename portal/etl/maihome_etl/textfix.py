"""Mojibake repair for the advice corpus.

396 of 5,770 rows in `synthetic_advice` — and in the original
MAI-Home_Dataset.json, so this predates the portal — contain UTF-8 bytes that
were decoded as CP1252 and re-encoded. The result is the familiar â€™ / â€œ /
â€" sequences, which render as garbage in any client.

The repair is the exact inverse: encode back to CP1252, decode as UTF-8. It is
deterministic and lossless where it applies, and it is applied ONLY when the
round trip succeeds AND actually removes a known mojibake marker — so text that
merely contains an accented character is left untouched.

The source research data is NOT modified. Repair happens on the way into the
portal, so the fix is reviewable in one place and the researcher's corpus stays
byte-for-byte as collected.
"""
from __future__ import annotations

import re

# Excel writes unrepresentable control bytes as _xNNNN_ escapes. 43 rows went
# UTF-8 -> CP1252 -> Excel, so the third byte of a mojibaked curly quote
# survives only as the literal text "_x009d_". Restoring the byte before the
# CP1252 round trip lets those rows repair like the rest.
_XESC = re.compile(r"_x([0-9A-Fa-f]{4})_")


def _unescape_excel(s: str) -> str:
    return _XESC.sub(lambda m: chr(int(m.group(1), 16)), s)


def _to_cp1252_bytes(s: str) -> bytes | None:
    """Reverse the CP1252 decode, character by character.

    A plain s.encode("cp1252") is not enough: five byte values (0x81, 0x8D,
    0x8F, 0x90, 0x9D) are UNDEFINED in CP1252, so a decoder that produced them
    must have passed them through as raw ordinals. 0x9D is exactly the third
    byte of a mojibaked right-double-quote, which is why 43 rows resisted
    repair. Where CP1252 has no mapping, fall back to the raw ordinal.
    """
    out = bytearray()
    for ch in s:
        try:
            out += ch.encode("cp1252")
        except UnicodeEncodeError:
            if ord(ch) > 0xFF:
                return None          # genuinely not this kind of damage
            out.append(ord(ch))
    return bytes(out)


# The signatures that only appear as a result of this specific double encoding.
_MARKERS = ("â€", "Ã©", "Ã¨", "Ã¯", "Ã¶", "Ã¼", "Ã¤", "Ãº", "Ã³", "Â ", "Â·", "â€™")


def looks_mojibaked(s: str) -> bool:
    return bool(s) and any(m in s for m in _MARKERS)


def demojibake(s: str | None) -> str | None:
    """Repair if and only if the round trip is clean and demonstrably helps."""
    if not s or not looks_mojibaked(s):
        return s
    candidate = _unescape_excel(s)
    raw = _to_cp1252_bytes(candidate)
    if raw is None:
        return s
    try:
        fixed = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return s          # not this flavour of damage — leave it alone
    # Only accept the repair if it removed markers rather than adding them.
    before = sum(candidate.count(m) for m in _MARKERS)
    after = sum(fixed.count(m) for m in _MARKERS)
    return fixed if after < before else s


def repair_stats(rows: list[str]) -> dict:
    n = sum(1 for r in rows if r and looks_mojibaked(r))
    fixed = sum(1 for r in rows if r and demojibake(r) != r)
    return {"detected": n, "repaired": fixed, "unrepairable": n - fixed}
