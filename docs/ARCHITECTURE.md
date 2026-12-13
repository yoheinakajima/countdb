# CountDB Architecture & Mathematical Specification

## 1. Geographic DAG & Complete Partitions
Regions form a rooted directed acyclic graph (`earth` at root). Parent regions declare `complete_partitions` with an `expected_count`. When all `expected_count` children are registered in `partition_memberships`, `reconcile.py` unlocks exact bottom-up summation and $N - 1$ residual subtraction.

## 2. Entity Taxonomy & Breakdown Dimensions
Entities are dot-hierarchical (`human`, `housing_unit`, `building.footprint`, `animal.dog`, `animal.dog.pet`, `biosphere.tree`). Each `breakdown_dimension` specifies `mutually_exclusive` and `exhaustive` booleans:
- `mutually_exclusive: true, exhaustive: true` -> enables exact rollup, $K - 1$ residual subtraction, and parent-sum corroboration/conflict checks.
- `mutually_exclusive: false` -> enables upper-bound checks ($\text{bucket} \le \text{total}$) without false conflict alerts.

Subtraction and sum checks only compare figures that describe the same thing at the same time (limits in `policy/scoring_policy.json` under `reconciliation`):
- A residual (total minus the known parts) is inferred only when the total and every known part are direct counts from **one count** (the same source, or several publications of one census, all dated the census day) counted within `residual_max_clock_spread_days` (31) of each other. Parts and a total from different publications, such as a survey's age bands under a modelled national total, differ by more than the piece left over, so the gap would be reported as that piece.
- Parts and a total that agree within `conflict_relative_tolerance` corroborate each other across up to `rollup_max_clock_spread_days` (1095), but a disagreement (`breakdown_sum_mismatch` for the buckets of a breakdown, `geo_partition_mismatch` for the children of a complete partition) is reported as a conflict only when the total and its parts are **one count**, as for a residual, and the earliest part as well as the latest was counted within `sum_conflict_max_clock_spread_days` (31) of the total. Parts and a total years apart differ by the growth in between, and parts from another count (a national survey's age bands under a modelled total, provinces from one source under another source's national figure) differ from the total by definition, not by error.

Figures for one cell (the same place, kind of thing and breakdown) are reported as a `cross_source_divergence` when they differ by more than `conflict_relative_tolerance` (5%) and their uncertainty ranges do not overlap. Only figures that describe the same period are compared:
- One source's figures are compared when they share a `counted_at_end` (a revision, a second table), or when the source has exactly two figures for the cell under 300 days apart (a compendium quoting two surveys). A source with three or more dated figures for a cell publishes a series: its figures for different dates are its time series.
- Across sources, each figure is set against the other source's figure closest in time, and only when the two were counted at most `cross_source_max_clock_gap_days` (90) apart: a year of growth, people ageing from one age band into the next or a release's revisions are not a disagreement between sources. A figure for a year the other source skips is not compared. Two sources' series that follow one another without overlapping (an old table ends, a new one begins) are a series break and are not compared.
- Successive releases of one publisher are one series: two sources whose `publisher` in the source registry is the same (ignoring case and spacing), such as each year's edition of a yearbook, are compared only for the same `counted_at_end` (a revision), never across dates.
- A pair is not tested for divergence when either figure is 0 (more often a missing figure recorded as zero than a count) or both are under 100 (a few items more or fewer make a large percentage). Such figures that agree still corroborate each other.
- All disagreeing comparisons of one cell and pair of sources make one conflict, which keeps the widest divergence and a count of `comparisons`.

## 3. Scoring Equation
$$\text{Intrinsic} = \text{Authority}_{30} + \text{Methodology}_{30} + \text{Verifiability}_{15} + \text{Precision}_{10} + \text{Corroboration}_{15}$$
$$\text{Effective} = \text{Intrinsic} \times \text{FreshnessFactor}(\text{age}, \text{cadence}) \times \text{ProxyDiscount}$$
