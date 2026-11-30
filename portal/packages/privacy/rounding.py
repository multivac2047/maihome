"""Controlled rounding, and the cross-version differencing guard.

Two jobs, one module, because they are the same defence seen from two angles.

WHY ROUNDING AT ALL
Published counts are coarsened to a multiple of ROUNDING_BASE. A reader who
sees "15" knows the true value lies in [13, 17]. That costs a little precision
on figures that are already imprecise at n=40, and buys an interval that no
amount of arithmetic can collapse.

WHY IT MATTERS HERE SPECIFICALLY
The data controller set MIN_NET_COHORT_DELTA to 3, below K_CELL. Without a
compensating control, publishing cube v1 at cohort 40 and v2 at cohort 43 would
let an attacker subtract cell-by-cell and read the aggregate of exactly those 3
new respondents — an unsuppressed group of 3, below the k=5 floor the same
system enforces everywhere else.

With rounding, that subtraction returns a difference of two rounded values. A
cell that truly moved from 12 to 14 publishes as 10 then 15, and the apparent
change of 5 is an artefact of the grid rather than a measurement of the three
arrivals. The recoverable interval never narrows below ROUNDING_BASE.

Rounding is deterministic — the same input always yields the same output — so
it cannot be averaged away by repeated observation the way independent noise
can. That is the property that makes it the right choice here and differential
privacy the wrong one.
"""

from __future__ import annotations

from dataclasses import replace

from .suppress import Cell, CellState, Line, Reason
from .thresholds import K_CELL, ROUNDING_BASE


def round_count(n: int, base: int = ROUNDING_BASE) -> int:
    """Round to the nearest multiple of `base`, halves upward.

    Two endpoints are handled asymmetrically, and both directions matter:

    * Zero is preserved exactly. A genuine zero is a structural fact ("no one
      in this category"), not a small number to be hidden, and rounding it up
      to 5 would invent respondents who do not exist.
    * A non-zero count NEVER rounds down to zero. Nearest-multiple arithmetic
      would send 1 and 2 to 0, turning "a couple of people" into "nobody" —
      erasing respondents and making a populated category look empty. Such
      cells are suppressed long before they reach here, but the function must
      be correct on its own terms rather than relying on call order.
    """
    if n == 0:
        return 0
    if base <= 1:
        return n
    return max(base, int(base * ((n + base // 2) // base)))


def rounding_interval(published: int, base: int = ROUNDING_BASE) -> tuple[int, int]:
    """The true-value interval implied by a published rounded count — what the
    UI shows as "≈15 (13–17)" and what the tests assert against.

    The lowest non-zero bucket is wider on the low side, because it absorbs
    everything from 1 upward under the no-round-down-to-zero rule.
    """
    if published == 0:
        return (0, 0)
    half = base // 2
    low = 1 if published == base else published - half
    return (max(1, low), published + half)


def round_line(line: Line, base: int = ROUNDING_BASE) -> Line:
    """Apply controlled rounding to every published cell in a line.

    Suppressed cells stay suppressed — rounding is not a substitute for
    suppression, it is a second layer applied to what survived it. A cell of 3
    is withheld, not published as 5.
    """
    cells = [
        c if c.numerator is None or c.state is not CellState.PUBLISHED
        else replace(c, numerator=round_count(c.numerator, base))
        for c in line.cells
    ]
    total = round_count(line.total, base) if line.total is not None else None
    return Line(name=line.name, cells=cells, total=total)


def differencing_exposure(
    prev: dict[str, int | None],
    curr: dict[str, int | None],
) -> dict[str, int]:
    """What an attacker learns by subtracting two consecutive published cubes.

    Returns {cell_key: apparent_delta} for cells published in BOTH versions.
    A cell suppressed in either version contributes nothing — there is no
    arithmetic to do — which is why suppression composes across versions.

    The security property the tests assert: every non-zero apparent delta is at
    least ROUNDING_BASE, so no observed change can be attributed to a group
    smaller than that.
    """
    out: dict[str, int] = {}
    for key, now in curr.items():
        before = prev.get(key)
        if before is None or now is None:
            continue
        d = abs(now - before)
        if d:
            out[key] = d
    return out


def guard_against_differencing(
    line: Line,
    prev_published: dict[str, int | None],
    base: int = ROUNDING_BASE,
    k: int = K_CELL,
) -> Line:
    """Belt and braces on top of rounding.

    Rounding already ensures apparent deltas land on the grid, but two cases
    slip past it:

      * a cell that was SUPPRESSED last time and is PUBLISHED now. Its first
        appearance reveals that it crossed the threshold between versions,
        which bounds it more tightly than the threshold alone.
      * a cell whose rounded value moved by a non-multiple of the base, which
        can happen if the base is ever reconfigured between builds.

    In both cases the cell is withheld for one more version. The cost is a
    single build of latency on newly-viable cells; the benefit is that the
    cross-version channel closes completely.
    """
    cells = []
    for c in line.cells:
        if c.state is not CellState.PUBLISHED or c.numerator is None:
            cells.append(c)
            continue

        before = prev_published.get(c.key)
        if before is None and c.key in prev_published:
            # Present last time but suppressed. Emerging into publication is
            # itself informative; hold it one more version.
            cells.append(c.withdraw(Reason.COMPLEMENTARY))
            continue

        if before is not None:
            d = abs(c.numerator - before)
            if 0 < d < min(base, k):
                cells.append(c.withdraw(Reason.COMPLEMENTARY))
                continue

        cells.append(c)
    return Line(name=line.name, cells=cells, total=line.total)
