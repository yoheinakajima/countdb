"""Comparison pairs (data/comparisons.json): the registry's schema, what validate says about it, and the loader.
They run on a made-up state or a tiny copy of the repository, so each test takes milliseconds."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from countdb.build_site import comparison_rows
from countdb.loader import RepositoryState, load_repository
from countdb.validate import SchemaChecker, validate_repository

REPO_ROOT = Path(__file__).resolve().parent.parent
REGISTRY = REPO_ROOT / "data" / "comparisons.json"


def comparison_errors(report) -> list[str]:
    return [e for e in report.errors if "comparisons.json" in e]


class TestComparisonRegistry(unittest.TestCase):
    def test_the_committed_registry_matches_its_schema(self) -> None:
        pairs = json.loads(REGISTRY.read_text(encoding="utf-8"))
        checker = SchemaChecker(REPO_ROOT)
        checker("comparison_list", REGISTRY, pairs)
        self.assertEqual(checker.errors, [])
        self.assertIn(["gn.airfield", "infrastructure.airport"], [p["things"] for p in pairs])
        self.assertEqual(len({frozenset(p["things"]) for p in pairs}), len(pairs))
        # The site carries every note in core.json, which the first view loads: keep it to a few KB.
        self.assertLess(len(json.dumps(pairs, separators=(",", ":"), ensure_ascii=False)), 6_000)

    def test_the_schema_rejects_a_lone_kind_an_extra_field_and_a_bare_note(self) -> None:
        checker = SchemaChecker(REPO_ROOT)
        checker("comparison_list", REGISTRY, [
            {"things": ["gn.cave"], "note": "Only one kind is named in this pair."},
            {"things": ["gn.cave", "geo.cave"], "note": "Both lists of caves, counted differently.", "source": "x"},
            {"things": ["gn.cave", "geo.cave"], "note": "short"},
        ])
        self.assertEqual([e.split("]")[0] for e in checker.errors], ["data/comparisons.json[0", "data/comparisons.json[1",
                                                                     "data/comparisons.json[2"])

    def test_validate_names_unknown_kinds_a_kind_paired_with_itself_and_repeats(self) -> None:
        entities = {eid: {"id": eid} for eid in ("gn.cave", "geo.cave", "gn.lake")}
        note = "A note long enough to pass the schema."
        state = RepositoryState(root=REPO_ROOT, policy={}, schemas={}, entities=entities, comparisons=[
            {"things": ["gn.cave", "geo.cave"], "note": note},
            {"things": ["geo.cave", "gn.cave"], "note": note},  # the same pair the other way round
            {"things": ["gn.lake", "geo.lake"], "note": note},  # geo.lake is not a kind here
            {"things": ["gn.lake", "gn.lake"], "note": note},
        ])
        errors = comparison_errors(validate_repository(state))
        self.assertEqual(len(errors), 3, errors)
        self.assertIn("[1] repeats the pair geo.cave / gn.cave", errors[0])
        self.assertIn("[2] names unknown entity 'geo.lake'", errors[1])
        self.assertIn("[3] must name two different kinds", errors[2])
        # The build passes on only the pairs whose two kinds exist.
        self.assertEqual([r[:2] for r in comparison_rows(state)], [["gn.cave", "geo.cave"], ["geo.cave", "gn.cave"]])

    def test_the_loader_reads_and_schema_checks_the_registry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("schemas", "policy"):
                shutil.copytree(REPO_ROOT / name, root / name)
            (root / "data").mkdir()
            pairs = [{"things": ["a.b", "c.d"], "note": "Two made-up kinds counted two ways."}]
            (root / "data" / "comparisons.json").write_text(json.dumps(pairs), encoding="utf-8")
            seen = []
            state = load_repository(root, check_file=lambda kind, fp, payload: seen.append((kind, fp.name)))
            self.assertEqual(state.comparisons, pairs)
            self.assertIn(("comparison_list", "comparisons.json"), seen)
            self.assertEqual(len(comparison_errors(validate_repository(state))), 2)  # neither kind is registered


if __name__ == "__main__":
    unittest.main()
