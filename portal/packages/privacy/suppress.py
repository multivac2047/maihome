"""Primary, complement and complementary suppression (spec §5).

This is the single implementation. The API and the ETL both import it, so the
batch path and the request path can never drift — which is the reason the whole
service is one Python process rather than a Python ETL and a Node API.

Vocabulary:
  primary        n below the floor -> withdraw
  complement     n passes but N-n does not -> withdraw, because "38 of 40"
                 publishes the 2 as surely as naming them
  complementary  a line with exactly one withdrawn cell and a published total
                 lets you subtract to recover it -> withdraw a second
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum

from .thresholds import K_CELL, LINE_SUPPRESSION_CAP, ZERO_DISCLOSURE_FLOOR


class CellState(str, Enum):
    PUBLISHED = "published"          # n >= k, safe to render
    SUPPRESSED = "suppressed"        # withheld; render as hatch + lock
    STRUCTURAL_ZERO = "zero"         # a genuine 0 — safe, and NOT the same as suppressed
    LINE_UNPUBLISHABLE = "line_unpublishable"


class Reason(str, Enum):
    NONE = "none"
    BELOW_K = "below_k"
    COMPLEMENT = "complement"
    COMPLEMENTARY = "complementary"
    LINE_CAP = "line_cap"


@dataclass(frozen=True)
class Cell:
    """One publishable figure. `numerator` is None once suppressed — the value
    is destroyed rather than merely flagged, so it cannot leak by a later
    serialiser that forgets to check `state`."""
    key: str
    numerator: int | None
    denominator: int
    state: CellState = CellState.PUBLISHED
    reason: Reason = Reason.NONE
    touches_health: bool = False

    @property
    def suppressed(self) -> bool:
        return self.state in (CellState.SUPPRESSED, CellState.LINE_UNPUBLISHABLE)

    def withdraw(self, reason: Reason) -> "Cell":
        return replace(self, numerator=None, state=CellState.SUPPRESSED, reason=reason)


@dataclass
class Line:
    """A row, column or margin group evaluated together. Cells within a line are
    arithmetically related, so they must be suppressed as a set."""
    name: str
    cells: list[Cell] = field(default_factory=list)
    total: int | None = None          # published total, if this figure emits one


def suppress_line(line: Line, k: int = K_CELL,
                  zero_floor: int = ZERO_DISCLOSURE_FLOOR,
                  line_cap: float = LINE_SUPPRESSION_CAP) -> Line:
    """Apply the full algorithm to one line. Returns a new Line.

    Steps, in order (spec §5):
      1. primary        n < k
      2. complement     n >= k but (N - n) < k
      3. complementary  while exactly one cell is withdrawn and a total is
                        published, withdraw the next-smallest
      4. cascade cap    past `line_cap`, withdraw the whole line

    `line_cap` is a LEGIBILITY control, not a disclosure one: every cell it
    withdraws has already passed k, complement and complementary. It exists
    because a row that is mostly hatching looks broken. Figures that emit a
    large fixed vocabulary by design — a topic cloud over 16 topics, a monthly
    timeline — legitimately raise it to 1.0, since showing the whole vocabulary
    IS the point and the alternative (omitting absent members) is the
    zero-omission oracle. Raising it publishes strictly fewer cells than the
    disclosure rules alone would allow, never more.
    """
    cells = list(line.cells)
    N = line.total if line.total is not None else sum(
        c.numerator for c in cells if c.numerator is not None
    )

    # --- 1. primary --------------------------------------------------------
    out: list[Cell] = []
    for c in cells:
        if c.numerator is None:
            out.append(c)
        elif c.numerator == 0:
            # A true zero is safe only when the denominator is large enough that
            # it describes a POPULATION. At n=40 "nobody here chose X" names the
            # people who are absent, and intersecting that across cohorts
            # re-identifies them — demonstrated, six options to one respondent
            # each. Below the floor, zero is withdrawn with the SAME state and
            # reason as a sub-k cell so the two are indistinguishable on the wire.
            if c.denominator >= zero_floor:
                out.append(replace(c, state=CellState.STRUCTURAL_ZERO, reason=Reason.NONE))
            else:
                out.append(c.withdraw(Reason.BELOW_K))
        elif c.numerator < k:
            out.append(c.withdraw(Reason.BELOW_K))
        else:
            out.append(c)

    # --- 2. complement -----------------------------------------------------
    if N:
        out = [
            c.withdraw(Reason.COMPLEMENT)
            if (c.state is CellState.PUBLISHED
                and c.numerator is not None
                and 0 < (N - c.numerator) < k)
            else c
            for c in out
        ]

    # --- 3. complementary --------------------------------------------------
    # Only meaningful when a total is published alongside the cells; without the
    # margin there is nothing to subtract from. Default policy is to emit
    # margins OR interior, never both, so this branch is the rare case.
    if line.total is not None:

        def _residual() -> int:
            """What the margin still reveals about the withheld group: the
            total minus everything published. Zeros contribute nothing, which
            is precisely why they provide no concealment."""
            shown = sum(c.numerator for c in out
                        if c.numerator is not None and not c.suppressed)
            return line.total - shown

        while True:
            n_hidden = sum(1 for c in out if c.suppressed)
            if n_hidden == 0:
                break

            residual = _residual()
            # Two distinct failures, same remedy — withdraw one more cell:
            #  (a) exactly one cell hidden: total - published recovers it exactly.
            #  (b) the hidden GROUP sums to less than k: even spread across
            #      several cells, the margin bounds them all. Found by the
            #      back-solver on counts=[0, 0, 1, 1], total=2.
            if n_hidden > 1 and residual >= k:
                break

            # Only PUBLISHED cells can absorb the residual; a STRUCTURAL_ZERO
            # adds nothing to it. Withdrawing the smallest keeps the most
            # information available to the legitimate reader.
            candidates = [
                (c.numerator, i) for i, c in enumerate(out)
                if c.state is CellState.PUBLISHED and c.numerator is not None
            ]
            if not candidates:
                # Nothing left to hide behind. Withdraw the whole line.
                out = [
                    replace(c, numerator=None,
                            state=CellState.LINE_UNPUBLISHABLE,
                            reason=Reason.COMPLEMENTARY)
                    for c in out
                ]
                break
            _, idx = min(candidates)
            out[idx] = out[idx].withdraw(Reason.COMPLEMENTARY)

    # --- 4. cascade cap ----------------------------------------------------
    if out:
        ratio = sum(1 for c in out if c.suppressed) / len(out)
        if ratio > line_cap:
            out = [
                replace(c, numerator=None, state=CellState.LINE_UNPUBLISHABLE,
                        reason=Reason.LINE_CAP)
                for c in out
            ]

    # --- 5. withdraw the margin with the line ------------------------------
    # A withdrawn line publishes NOTHING, including its total. Emitting the
    # margin of a fully suppressed line is itself a disclosure vector: with all
    # interior cells hidden, a small published total still bounds every one of
    # them. Found by the back-solver property test on counts=[0, 1], total=1.
    total_out = line.total
    if out and all(c.state is CellState.LINE_UNPUBLISHABLE for c in out):
        total_out = None

    return Line(name=line.name, cells=out, total=total_out)


def back_solvable(line: Line, k: int = K_CELL) -> bool:
    """Can a suppressed cell be recovered by arithmetic from what was published?

    Used as the oracle in the property tests: generate arbitrary lines, suppress
    them, then assert this returns False. Recovering an exact value, or pinning
    it to an interval narrower than k, counts as a leak.
    """
    if line.total is None:
        return False
    hidden = [c for c in line.cells if c.suppressed]
    if not hidden:
        return False
    published = sum(c.numerator for c in line.cells
                    if c.numerator is not None and not c.suppressed)
    residual = line.total - published
    if len(hidden) == 1:
        # Exactly recoverable by subtraction.
        return True
    # With m hidden cells each in [0, residual], the attacker's interval for any
    # one of them is [0, residual]. Narrower than k means a meaningful bound.
    return residual < k


def apply(lines: list[Line], k: int = K_CELL) -> list[Line]:
    return [suppress_line(l, k) for l in lines]
