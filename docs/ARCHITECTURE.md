# CountDB Architecture & Mathematical Specification

## 1. Geographic DAG & Complete Partitions
Regions form a rooted directed acyclic graph (`earth` at root). Parent regions declare `complete_partitions` with an `expected_count`. When all `expected_count` children are registered in `partition_memberships`, `reconcile.py` unlocks exact bottom-up summation and $N - 1$ residual subtraction.

## 2. Entity Taxonomy & Breakdown Dimensions
Entities are dot-hierarchical (`human`, `housing_unit`, `building.footprint`, `animal.dog`, `animal.dog.pet`, `biosphere.tree`). Each `breakdown_dimension` specifies `mutually_exclusive` and `exhaustive` booleans:
- `mutually_exclusive: true, exhaustive: true` -> enables exact rollup, $K - 1$ residual subtraction, and parent-sum corroboration/conflict checks.
- `mutually_exclusive: false` -> enables upper-bound checks ($\text{bucket} \le \text{total}$) without false conflict alerts.

Subtraction and sum checks only compare figures that describe the same thing at the same time (limits in `policy/scoring_policy.json` under `reconciliation`):
- A residual (total minus the known parts) is inferred only when the total and every known part are direct counts from **one count** (the same source, or several publications of one census, all dated the census day) counted within `residual_max_clock_spread_days` (31) of each other. Parts and a total from different publications, such as a survey's age bands under a modelled national total, differ by more than the piece left over, so the gap would be reported as that piece.
- Parts and a total that agree within `conflict_relative_tolerance` corroborate each other across up to `rollup_max_clock_spread_days` (1095), but a disagreement is reported as a conflict only when they were counted within `sum_conflict_max_clock_spread_days` (31) of each other: parts and a total years apart differ by the growth in between.

## 3. Scoring Equation
$$\text{Intrinsic} = \text{Authority}_{30} + \text{Methodology}_{30} + \text{Verifiability}_{15} + \text{Precision}_{10} + \text{Corroboration}_{15}$$
$$\text{Effective} = \text{Intrinsic} \times \text{FreshnessFactor}(\text{age}, \text{cadence}) \times \text{ProxyDiscount}$$
