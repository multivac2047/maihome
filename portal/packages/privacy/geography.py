"""PRIV-GEO — the adaptive geography partition (spec §5, PRIV-10).

Measured on this cohort: most PC4 postcodes contain exactly one respondent, so
a PC4 choropleth is a re-identification tool. PC2 does not rescue it either
(9 of 12 areas fail k=5). The finest publishable unit is country+PC1, and even
that only works because the regions that fail can be pooled into a remainder
that itself clears k.

The rule is general rather than a special case for today's numbers: it emits a
partition only when the partition is complete and every part is safe, and it
refuses otherwise. It therefore keeps working as the cohort grows, and it
correctly refuses the dangerous filtered views today (country=BE leaves a
remainder of 1; country=NL leaves 4).

No country margin is ever emitted alongside region counts — publishing both
lets you difference one against the other.
"""
from __future__ import annotations

from dataclasses import dataclass

from .thresholds import COHORT_FLOOR, K_CELL

OTHER = "OTHER"


@dataclass(frozen=True)
class GeoPartition:
    regions: dict[str, int]
    suppressed: bool
    reason: str

    @property
    def emitted(self) -> bool:
        return not self.suppressed


def region_partition(
    counts: dict[str, int],
    cohort_n: int,
    k: int = K_CELL,
    floor: int = COHORT_FLOOR,
    min_regions: int = 2,
) -> GeoPartition:
    """Build a complete, non-differenceable partition or suppress entirely.

    All four conditions must hold (PRIV-10):
      (a) cohort_n >= COHORT_FLOOR
      (b) every emitted region has n >= k
      (c) the pooled remainder is 0 or >= k
      (d) at least `min_regions` regions are emitted

    `counts` maps region code -> respondent count. Respondents with unusable
    geography must already be excluded by the caller; their absence is reported
    through /api/meta/data-quality as a count, never as a region.
    """
    if cohort_n < floor:
        return GeoPartition({}, True, "cohort_below_floor")

    keep = {r: n for r, n in counts.items() if n >= k}
    remainder = sum(n for r, n in counts.items() if n < k)

    if len(keep) < min_regions:
        return GeoPartition({}, True, "too_few_publishable_regions")
    if 0 < remainder < k:
        # The pooled leftover is itself identifying. Publishing the survivors
        # would let an attacker difference them against a known total.
        return GeoPartition({}, True, "remainder_below_k")

    out = dict(sorted(keep.items()))
    if remainder >= k:
        out[OTHER] = remainder
    return GeoPartition(out, False, "ok")
