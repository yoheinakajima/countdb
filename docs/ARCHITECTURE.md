# CountDB Architecture & Mathematical Specification

## 1. Geographic DAG & Complete Partitions
Regions form a rooted directed acyclic graph (`earth` at root). Parent regions declare `complete_partitions` with an `expected_count`. When all `expected_count` children are registered in `partition_memberships`, `reconcile.py` unlocks exact bottom-up summation and $N - 1$ residual subtraction.

## 2. Entity Taxonomy & Breakdown Dimensions
Entities are dot-hierarchical (`human`, `housing_unit`, `building.footprint`, `animal.dog`, `animal.dog.pet`, `biosphere.tree`). Each `breakdown_dimension` specifies `mutually_exclusive` and `exhaustive` booleans:
- `mutually_exclusive: true, exhaustive: true` -> enables exact rollup, $K - 1$ residual subtraction, and parent-sum corroboration/conflict checks.
- `mutually_exclusive: false` -> enables upper-bound checks ($	ext{bucket} \le 	ext{total}$) without false conflict alerts.

## 3. Scoring Equation
$$	ext{Intrinsic} = 	ext{Authority}_{30} + 	ext{Methodology}_{30} + 	ext{Verifiability}_{15} + 	ext{Precision}_{10} + 	ext{Corroboration}_{15}$$
$$	ext{Effective} = 	ext{Intrinsic} 	imes 	ext{FreshnessFactor}(	ext{age}, 	ext{cadence}) 	imes 	ext{ProxyDiscount}$$
