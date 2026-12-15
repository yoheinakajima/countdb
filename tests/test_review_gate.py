"""The merge gate (countdb/review.py): what may merge by itself, and what never does. The reviewer model
is mocked; GitHub is a fake client that records every call."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from countdb import review
from countdb.ai import DATA_NOT_INSTRUCTIONS, AIError

NEW = "ledger/2026/2026-12-13-brazil-atms.json"


def cls(*entries):
    return review.classify_changes(list(entries))


def fast_result(n: int = 3, ok: bool = True, corrections: int = 0, sources: int = 0, regions: int = 0,
                entities: int = 0, open_flags: int = 0, files: int = 1) -> dict:
    return {
        "ok": ok, "errors": [] if ok else ["Observation 'obs_x': unknown region_id 'nowhere'."],
        "files": [{"path": f"ledger/2026/2026-12-13-part-{i}.json"} for i in range(files)],
        "observations": n, "observation_ids": [f"obs_{i}" for i in range(n)],
        "corrections": [{"id": f"obs_{i}", "supersedes": f"obs_old_{i}", "target": {"id": f"obs_old_{i}", "value": 1}}
                        for i in range(corrections)],
        "registers": {"regions": [f"r{i}" for i in range(regions)], "entities": [f"e{i}" for i in range(entities)],
                      "sources": [f"src_{i}" for i in range(sources)]},
        "sense": {"summary": {}, "open": open_flags, "flags": []},
        "names": {"regions": {"iso:BR": "Brazil"}, "entities": {"economy.atm": {"name": "ATMs", "unit": "machines"}}},
        "sources": {}, "warnings": [], "timings": {"total": 9.0},
    }


def quote_result(verified: int = 3, not_found: int = 0, unverifiable: int = 0) -> dict:
    results = ([{"id": f"obs_{i}", "status": "verified", "url": "https://x.example", "value_in_quote": True} for i in range(verified)]
               + [{"id": f"obs_nf{i}", "status": "not_found", "url": "https://x.example/nf", "value_in_quote": True} for i in range(not_found)]
               + [{"id": f"obs_u{i}", "status": "unverifiable", "url": "https://x.example/u", "value_in_quote": True} for i in range(unverifiable)])
    return {"summary": {"verified": verified, "not_found": not_found, "unverifiable": unverifiable}, "results": results}


ALLOWED = cls(("A", NEW))


class ClassifyTest(unittest.TestCase):
    def test_only_new_changesets_may_merge(self) -> None:
        self.assertEqual((ALLOWED["class"], ALLOWED["ci_mode"]), ("allowed", "fast"))
        many = cls(*[("A", f"ledger/2026/2026-12-13-part-{i}.json") for i in range(11)])
        self.assertEqual((many["class"], many["ci_mode"]), ("data", "fast"))   # too many files for the gate
        edit = cls(("M", "ledger/2025/2025-01-01-base-population.json"))
        self.assertEqual((edit["class"], edit["ci_mode"]), ("data", "fast"))
        self.assertIn("append-only", edit["reasons"][0])
        delete = cls(("D", "ledger/2025/2025-01-01-base-population.json"))
        self.assertEqual((delete["class"], delete["ci_mode"]), ("data", "full"))
        registry = cls(("A", NEW), ("M", "data/regions/03_world_countries.json"))
        self.assertEqual((registry["class"], registry["ci_mode"]), ("data", "full"))
        badname = cls(("A", "ledger/2026/notes.json"))
        self.assertEqual((badname["class"], badname["ci_mode"]), ("data", "full"))
        self.assertEqual(cls()["class"], "empty")

    def test_anything_else_is_code(self) -> None:
        for path in ("countdb/review.py", ".github/workflows/review.yml", "README.md", "site/app.js",
                     "schemas/changeset.schema.json", "policy/scoring_policy.json", "Makefile"):
            c = cls(("A", NEW), ("M", path))
            self.assertEqual((c["class"], c["ci_mode"]), ("code", "full"), path)

    def test_renames_count_as_a_deletion_and_an_addition(self) -> None:
        entries = review.entries_from_api([{"status": "renamed", "filename": NEW,
                                            "previous_filename": "ledger/2025/2025-01-01-base-population.json"}])
        self.assertEqual(cls(*entries)["class"], "data")


class GateDecisionTest(unittest.TestCase):
    def test_code_never_merges(self) -> None:
        code = cls(("A", NEW), ("M", "countdb/review.py"))
        for fast, quotes in ((fast_result(), quote_result()), (None, None)):
            d = review.gate_decision(code, fast, quotes)
            self.assertEqual(d.action, "maintainer")
            self.assertTrue(d.public.startswith("Waiting for a maintainer:"))

    def test_oversized_changes_never_merge(self) -> None:
        for fast in (fast_result(n=501), fast_result(n=60, corrections=51), fast_result(files=11)):
            d = review.gate_decision(ALLOWED, fast, quote_result())
            self.assertEqual(d.action, "too_large")
            self.assertIn("split", d.public)
        self.assertEqual(review.gate_decision(ALLOWED, fast_result(n=500), quote_result(verified=500)).action, "merge")

    def test_failing_checks_ask_for_changes(self) -> None:
        d = review.gate_decision(ALLOWED, fast_result(ok=False), quote_result())
        self.assertEqual(d.action, "request_changes")
        self.assertTrue(d.public.startswith("Changes requested: the checks found 1 problem"))

    def test_clean_and_verified_merges_without_the_reviewer(self) -> None:
        d = review.gate_decision(ALLOWED, fast_result(), quote_result())
        self.assertEqual(d.action, "merge")
        self.assertEqual(d.public, "Merged: 3 counts of ATMs in Brazil added.")

    def test_anything_open_goes_to_the_reviewer(self) -> None:
        cases = {
            "unverifiable": (fast_result(), quote_result(verified=2, unverifiable=1)),
            "not found": (fast_result(), quote_result(verified=2, not_found=1)),
            "sense flag": (fast_result(open_flags=1), quote_result()),
            "new source": (fast_result(sources=1), quote_result()),
            "no quote check": (fast_result(), None),
        }
        for name, (fast, quotes) in cases.items():
            d = review.gate_decision(ALLOWED, fast, quotes)
            self.assertEqual(d.action, "review", name)
            self.assertFalse(d.strict, name)
        for fast in (fast_result(corrections=1), fast_result(regions=1)):
            d = review.gate_decision(ALLOWED, fast, quote_result())
            self.assertEqual((d.action, d.strict), ("review", True))

    def test_new_kinds_of_thing_wait_for_a_maintainer(self) -> None:
        self.assertEqual(review.gate_decision(ALLOWED, fast_result(entities=1), quote_result()).action, "maintainer")


class FinalDecisionTest(unittest.TestCase):
    def ai(self, decision: str, reason: str = "the figure is from another year", comment: str = "Please check it.") -> dict:
        return {"decision": decision, "public_reason": reason, "comment": comment,
                "concerns": [{"observation_id": "obs_1", "problem": "Year mismatch, ask (at)x"}]}

    def test_the_model_can_only_choose_three_ways(self) -> None:
        self.assertEqual(review.REVIEW_SCHEMA["properties"]["decision"]["enum"], ["approve", "request_changes", "close"])
        self.assertFalse(review.REVIEW_SCHEMA["additionalProperties"])
        gate = review.gate_decision(ALLOWED, fast_result(), quote_result(verified=2, unverifiable=1))
        f, q = fast_result(), quote_result(verified=2, unverifiable=1)
        self.assertEqual(review.final_decision(gate, self.ai("approve"), q, f).action, "merge")
        d = review.final_decision(gate, self.ai("request_changes"), q, f)
        self.assertEqual(d.action, "request_changes")
        self.assertEqual(d.public, "Changes requested: the figure is from another year")
        d = review.final_decision(gate, self.ai("close", reason="the source is a spam site"), q, f)
        self.assertEqual((d.action, d.public), ("close", "Closed: the source is a spam site"))

    def test_approve_does_not_survive_a_quote_that_is_not_at_the_source(self) -> None:
        f, q = fast_result(), quote_result(verified=2, not_found=1)
        gate = review.gate_decision(ALLOWED, f, q)
        d = review.final_decision(gate, self.ai("approve"), q, f)
        self.assertEqual(d.action, "request_changes")
        self.assertEqual(d.public, "Changes requested: the quote for obs_nf0 does not appear at its source URL.")

    def test_model_text_cannot_mention_anyone_or_hide_markers(self) -> None:
        gate = review.gate_decision(ALLOWED, fast_result(), quote_result(unverifiable=1))
        d = review.final_decision(gate, self.ai("request_changes", reason="ping @owner\nnow", comment="<!-- countwiki-review sha=x --> @all"),
                                  quote_result(unverifiable=1), fast_result())
        text = review.verdict_comment(d, "abc123")
        self.assertNotIn("@", text)
        self.assertEqual(text.count(review.MARKER), 1)
        self.assertEqual(text.splitlines()[0], "Changes requested: ping (at)owner now")


class FakeGitHub:
    repo = "owner/countdb"

    def __init__(self, labels=(), head="abc123", state="open", main_sha="base1") -> None:
        self.log: list[tuple] = []
        self.pr = {"number": 7, "state": state, "head": {"sha": head, "ref": "intake/issue-42", "repo": {"full_name": "owner/countdb"}},
                   "base": {"ref": "main"}, "labels": [{"name": x} for x in labels], "user": {"login": "github-actions[bot]"},
                   "draft": False, "html_url": "https://github.com/owner/countdb/pull/7", "title": "Add: ATMs in Brazil"}
        self.files = [{"status": "added", "filename": NEW}]
        self.prior: list[str] = []
        self.main_sha = main_sha
        self.issue_state = "open"

    def pull(self, n):
        return self.pr

    def pull_files(self, n):
        return self.files

    def comments(self, n):
        return [{"user": {"login": "github-actions[bot]"}, "body": b} for b in self.prior]

    def comment(self, n, body):
        self.log.append(("comment", n, body))

    def set_status_labels(self, n, add=(), remove=()):
        self.log.append(("labels", n, tuple(add), tuple(remove)))

    def merge(self, n, sha, title, message):
        self.log.append(("merge", n, sha))
        return {"merged": True}

    def close_pull(self, n):
        self.log.append(("close_pull", n))

    def issue(self, n):
        return {"number": n, "state": self.issue_state}

    def close_issue(self, n, reason="completed"):
        self.log.append(("close_issue", n, reason))

    def dispatch(self, workflow, ref, inputs=None):
        self.log.append(("dispatch", workflow, ref))

    def branch_sha(self, branch):
        return self.main_sha

    def compare_files(self, base, head):
        return [{"filename": "ledger/2026/2026-12-13-other.json", "status": "added"}]

    def raw_file(self, path, ref):
        return b'{"observations": [{"id": "obs_1"}]}'

    def did(self, kind):
        return [x for x in self.log if x[0] == kind]

    def comments_on(self, n):
        return [x[2] for x in self.log if x[0] == "comment" and x[1] == n]


class FakeAI:
    def __init__(self, data=None, error=None) -> None:
        self.data, self.error, self.calls = data, error, []

    def __call__(self, system, user, schema, effort="medium", **kw):
        self.calls.append((system, user, schema, effort))
        if self.error:
            raise self.error
        return SimpleNamespace(data=self.data)


class ActTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "ledger/2026").mkdir(parents=True)
        (self.root / "ledger/2026/2026-12-13-part-0.json").write_text('{"observations": [{"id": "obs_0", "value": 1}]}')

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def plan(self, gh, **kw) -> dict:
        p = review.make_plan(gh, 7)
        p["checked_base_sha"] = "base1"
        p.update(kw)
        return p

    def test_a_clean_bot_pull_request_merges_closes_its_issue_and_deploys(self) -> None:
        gh = FakeGitHub()
        plan = self.plan(gh)
        self.assertEqual(plan["linked_issue"], 42)
        self.assertTrue(plan["proceed"])
        result = review.decide_and_act(gh, plan, fast_result(), quote_result(), self.root, ai_call=FakeAI())
        self.assertEqual(result, "merge")
        self.assertEqual(gh.did("merge"), [("merge", 7, "abc123")])
        self.assertIn(("close_issue", 42, "completed"), gh.log)
        self.assertIn(("dispatch", "pages.yml", "main"), gh.log)
        self.assertEqual(gh.comments_on(42)[0].splitlines()[0], "Merged: 3 counts of ATMs in Brazil added.")

    def test_a_merge_still_counts_when_the_site_deploy_cannot_start(self) -> None:
        from countdb.ghops import GitHubError

        class NoDeploy(FakeGitHub):
            def dispatch(self, workflow, ref, inputs=None):
                raise GitHubError(422, "Cannot trigger a 'workflow_dispatch' on a disabled workflow")

        gh = NoDeploy()
        result = review.decide_and_act(gh, self.plan(gh), fast_result(), quote_result(), self.root, ai_call=FakeAI())
        self.assertEqual(result, "merge")
        self.assertEqual(gh.did("merge"), [("merge", 7, "abc123")])
        self.assertIn(("close_issue", 42, "completed"), gh.log)

    def test_code_pull_requests_are_labelled_for_a_maintainer_once(self) -> None:
        gh = FakeGitHub()
        gh.pr["user"] = {"login": "mallory"}
        gh.files = [{"status": "added", "filename": NEW}, {"status": "modified", "filename": "countdb/review.py"}]
        plan = self.plan(gh)
        self.assertFalse(plan["proceed"])
        d = review.gate_decision(plan["classification"], fast_result(), quote_result())
        review.act(gh, plan, d)
        self.assertEqual(gh.did("merge"), [])
        self.assertTrue(any("code-change" in x[2] and "needs-maintainer" in x[2] for x in gh.did("labels")))
        self.assertNotIn("linked_issue", plan)

    def test_oversized_pull_requests_ask_to_split(self) -> None:
        gh = FakeGitHub()
        review.decide_and_act(gh, self.plan(gh), fast_result(n=900), quote_result(verified=900), self.root, ai_call=FakeAI())
        self.assertEqual(gh.did("merge"), [])
        self.assertTrue(any("too-large" in x[2] for x in gh.did("labels")))

    def test_hold_stops_everything(self) -> None:
        gh = FakeGitHub(labels=["hold"])
        self.assertEqual(review.make_plan(gh, 7)["stop"], "hold")
        # A hold added while the checks ran stops the merge too.
        gh = FakeGitHub()
        plan = self.plan(gh)
        gh.pr["labels"] = [{"name": "hold"}]
        result = review.decide_and_act(gh, plan, fast_result(), quote_result(), self.root, ai_call=FakeAI())
        self.assertEqual(result, "skipped: hold")
        self.assertEqual(gh.did("merge"), [])

    def test_a_moved_head_is_not_merged(self) -> None:
        gh = FakeGitHub()
        plan = self.plan(gh)
        gh.pr["head"]["sha"] = "newer"
        self.assertIn("skipped", review.decide_and_act(gh, plan, fast_result(), quote_result(), self.root, ai_call=FakeAI()))
        self.assertEqual(gh.did("merge"), [])

    def test_an_id_added_to_main_meanwhile_blocks_the_merge(self) -> None:
        gh = FakeGitHub(main_sha="base2")
        result = review.decide_and_act(gh, self.plan(gh), fast_result(), quote_result(), self.root, ai_call=FakeAI())
        self.assertEqual(result, "request_changes")
        self.assertEqual(gh.did("merge"), [])

    def test_the_reviewer_reads_data_and_its_failure_never_merges(self) -> None:
        gh = FakeGitHub()
        ai = FakeAI({"decision": "approve", "public_reason": "", "comment": "", "concerns": []})
        result = review.decide_and_act(gh, self.plan(gh), fast_result(), quote_result(verified=2, unverifiable=1), self.root, ai_call=ai)
        self.assertEqual(result, "merge")
        system, user, schema, effort = ai.calls[0]
        self.assertIn(DATA_NOT_INSTRUCTIONS, system)
        self.assertIn("<diff>", user)
        self.assertEqual(effort, "high")

        gh = FakeGitHub()
        result = review.decide_and_act(gh, self.plan(gh), fast_result(), quote_result(unverifiable=1), self.root,
                                       ai_call=FakeAI(error=AIError("rate limited")))
        self.assertEqual(result, "review_error")
        self.assertEqual(gh.did("merge"), [])
        self.assertTrue(any("review-error" in x[2] for x in gh.did("labels")))

    def test_corrections_get_the_stricter_prompt(self) -> None:
        gh = FakeGitHub()
        ai = FakeAI({"decision": "request_changes", "public_reason": "the correction cites a weaker source",
                     "comment": "Use the official table.", "concerns": []})
        result = review.decide_and_act(gh, self.plan(gh), fast_result(corrections=1), quote_result(), self.root, ai_call=ai)
        self.assertEqual(result, "request_changes")
        self.assertIn("more strictly", ai.calls[0][0])
        self.assertEqual(gh.comments_on(42)[0].splitlines()[0], "Changes requested: the correction cites a weaker source")

    def test_issue_contributors_are_told_to_edit_their_issue(self) -> None:
        # Someone who used a form can only edit the issue, never the changeset the intake built from it.
        gh = FakeGitHub()
        ai = FakeAI({"decision": "request_changes", "public_reason": "the publisher is an association, not a government body",
                     "comment": "Edit your issue and say in Notes that the publisher is an association.", "concerns": []})
        result = review.decide_and_act(gh, self.plan(gh), fast_result(), quote_result(unverifiable=1), self.root, ai_call=ai)
        self.assertEqual(result, "request_changes")
        system = ai.calls[0][0]
        self.assertIn("as an edit to the issue", system)
        self.assertNotIn("{origin}", system)
        self.assertIn("To fix this, edit this issue", gh.comments_on(42)[0])
        self.assertIn("built from issue #42", gh.comments_on(7)[0])

        gh = FakeGitHub()  # a merge has nothing to fix
        ai = FakeAI({"decision": "approve", "public_reason": "", "comment": "", "concerns": []})
        self.assertEqual(review.decide_and_act(gh, self.plan(gh), fast_result(), quote_result(unverifiable=1), self.root,
                                               ai_call=ai), "merge")
        self.assertNotIn("edit this issue", gh.comments_on(42)[0])
        self.assertNotIn("built from issue", gh.comments_on(7)[0])

    def test_hand_written_pull_requests_keep_the_plain_advice(self) -> None:
        gh = FakeGitHub()
        gh.pr["user"] = {"login": "alice"}
        gh.pr["head"]["ref"] = "add-atms"
        plan = self.plan(gh)
        self.assertNotIn("linked_issue", plan)
        ai = FakeAI({"decision": "request_changes", "public_reason": "the tier is too high",
                     "comment": "Set authority_tier to tier_3_institutional_research.", "concerns": []})
        self.assertEqual(review.decide_and_act(gh, plan, fast_result(), quote_result(unverifiable=1), self.root,
                                               ai_call=ai), "request_changes")
        system = ai.calls[0][0]
        self.assertNotIn("as an edit to the issue", system)
        self.assertNotIn("{origin}", system)
        self.assertNotIn("edit the issue", gh.comments_on(7)[0])

    def test_a_close_closes_the_issue_as_not_planned(self) -> None:
        gh = FakeGitHub()
        ai = FakeAI({"decision": "close", "public_reason": "the figures are fabricated", "comment": "", "concerns": []})
        review.decide_and_act(gh, self.plan(gh), fast_result(), quote_result(unverifiable=3), self.root, ai_call=ai)
        self.assertIn(("close_pull", 7), gh.log)
        self.assertIn(("close_issue", 42, "not_planned"), gh.log)

    def test_the_review_limit(self) -> None:
        gh = FakeGitHub()
        gh.prior = [f"x\n{review.MARKER} sha=s{i} action=request_changes ai=1 -->" for i in range(review.MAX_AI_REVIEWS)]
        ai = FakeAI({"decision": "approve", "public_reason": "", "comment": "", "concerns": []})
        result = review.decide_and_act(gh, self.plan(gh), fast_result(), quote_result(unverifiable=1), self.root, ai_call=ai)
        self.assertEqual(result, "maintainer")
        self.assertEqual(ai.calls, [])

class ExtractNeedsNoTokenTest(unittest.TestCase):
    """The check job runs with a read-only checkout and no GitHub token, because it handles the
    pull request's files; `extract` must not build the API client (it crashed issue #17's review)."""

    def test_extract_runs_without_a_github_token(self) -> None:
        from unittest import mock

        def fake_extract(plan: dict, root: Path) -> list[str]:
            plan["extracted"] = ["ledger/2026/2026-12-14-x.json"]
            return []

        with tempfile.TemporaryDirectory() as tmp:
            plan_path = Path(tmp) / "plan.json"
            plan_path.write_text('{"number": 21}', encoding="utf-8")
            with mock.patch("countdb.ghops.GitHub", side_effect=AssertionError("extract built a GitHub client")), \
                    mock.patch.object(review, "extract_files", side_effect=fake_extract):
                rc = review.main(SimpleNamespace(review_cmd="extract", plan=str(plan_path)), root=tmp)
            self.assertEqual(rc, 0)
            self.assertIn("2026-12-14-x.json", plan_path.read_text(encoding="utf-8"))



if __name__ == "__main__":
    unittest.main()
