"""The workflows parse, and keep the security rules of docs/MODERATION.md: untrusted code never runs
where a secret or a write token is, and contribution text never reaches a shell as code."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

import yaml

from countdb.ghops import LABELS

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
TEMPLATES = ROOT / ".github" / "ISSUE_TEMPLATE"
WRITE_SCOPES = {"contents", "pull-requests", "issues", "actions", "pages", "id-token", "statuses", "checks"}


def load(path: Path) -> dict:
    doc = yaml.safe_load(path.read_text())
    if True in doc:  # PyYAML reads the key `on` as the boolean True
        doc["on"] = doc.pop(True)
    return doc


def workflows() -> dict[str, dict]:
    return {p.name: load(p) for p in sorted(WORKFLOWS.glob("*.yml"))}


def triggers(doc: dict) -> set[str]:
    on = doc["on"]
    return {on} if isinstance(on, str) else set(on)


def job_permissions(doc: dict, job: dict) -> dict:
    perms = job.get("permissions", doc.get("permissions"))
    if perms is None:
        return {"*": "default"}
    if isinstance(perms, str):
        return {"*": perms}
    return perms


class WorkflowTest(unittest.TestCase):
    def test_every_workflow_and_template_parses(self) -> None:
        docs = workflows()
        self.assertEqual(set(docs), {"ci.yml", "full-check.yml", "intake.yml", "nightly.yml", "pages.yml", "review.yml"})
        for name, doc in docs.items():
            self.assertIn("jobs", doc, name)
            for job_id, job in doc["jobs"].items():
                self.assertTrue("steps" in job or "uses" in job, f"{name}:{job_id}")
        for p in TEMPLATES.glob("*.yml"):
            self.assertIsInstance(yaml.safe_load(p.read_text()), dict, p.name)

    def test_untrusted_text_never_reaches_a_shell(self) -> None:
        # Titles, bodies, branch names and comments are attacker-controlled; expanded into `run:` they
        # are code. They may reach a script only through env and a file.
        bad = re.compile(r"\$\{\{\s*github\.(event\.(issue|pull_request|comment|review|head_commit)\.(title|body|head\.ref|label)"
                         r"|head_ref|event\.pull_request\.head\.ref)")
        for name, doc in workflows().items():
            for job_id, job in doc["jobs"].items():
                for step in job.get("steps", []):
                    self.assertIsNone(bad.search(step.get("run", "")), f"{name}:{job_id}: {step.get('name')}")

    def test_secrets_only_where_no_pull_request_code_runs(self) -> None:
        for name, doc in workflows().items():
            text = (WORKFLOWS / name).read_text()
            if "secrets.ANTHROPIC_API_KEY" not in text:
                continue
            self.assertNotIn("pull_request", triggers(doc) - {"pull_request_target"}, name)
            for job_id, job in doc["jobs"].items():
                for step in job.get("steps", []):
                    if step.get("uses", "").startswith("actions/checkout"):
                        ref = str((step.get("with") or {}).get("ref", ""))
                        self.assertEqual(ref, "${{ github.event.repository.default_branch }}", f"{name}:{job_id}")

    def test_review_never_checks_out_or_runs_the_pull_request(self) -> None:
        doc = load(WORKFLOWS / "review.yml")
        self.assertEqual(triggers(doc), {"pull_request_target", "workflow_dispatch"})
        self.assertEqual(doc["permissions"], {})
        text = (WORKFLOWS / "review.yml").read_text()
        for needle in ("github.event.pull_request.head.sha", "github.event.pull_request.head.ref", "refs/pull/"):
            self.assertNotIn(needle, text)
        # Only these jobs may write, and the PR's files reach them only as artifacts of JSON files.
        writers = {j for j, job in doc["jobs"].items() if any(v == "write" for v in job_permissions(doc, job).values())}
        self.assertEqual(writers, {"plan", "decide"})
        for job_id in ("check", "quotes"):
            perms = job_permissions(doc, doc["jobs"][job_id])
            self.assertEqual(perms, {"contents": "read"}, job_id)
            self.assertNotIn("secrets.", yaml.safe_dump(doc["jobs"][job_id]))

    def test_intake_quote_fetching_has_no_secrets_or_write_token(self) -> None:
        doc = load(WORKFLOWS / "intake.yml")
        self.assertEqual(doc["permissions"], {})
        job = doc["jobs"]["quotes"]
        self.assertEqual(job_permissions(doc, job), {"contents": "read"})
        self.assertNotIn("secrets.", yaml.safe_dump(job))

    def test_contribution_checks_run_without_secrets(self) -> None:
        doc = load(WORKFLOWS / "ci.yml")
        self.assertIn("pull_request", triggers(doc))
        self.assertNotIn("pull_request_target", triggers(doc))
        self.assertNotIn("secrets.", (WORKFLOWS / "ci.yml").read_text())
        self.assertNotIn("secrets.", (WORKFLOWS / "full-check.yml").read_text())
        for job_id, job in doc["jobs"].items():
            perms = job_permissions(doc, job)
            self.assertFalse(any(v == "write" for v in perms.values()), job_id)

    def test_full_run_on_main_and_nightly(self) -> None:
        ci = load(WORKFLOWS / "ci.yml")
        self.assertIn("push", triggers(ci))
        self.assertEqual(ci["jobs"]["full"]["uses"], "./.github/workflows/full-check.yml")
        nightly = load(WORKFLOWS / "nightly.yml")
        self.assertIn("schedule", triggers(nightly))
        self.assertEqual(nightly["jobs"]["full"]["uses"], "./.github/workflows/full-check.yml")

    def test_pages_deploys_from_main_and_on_dispatch(self) -> None:
        doc = load(WORKFLOWS / "pages.yml")
        self.assertEqual(triggers(doc), {"push", "workflow_dispatch"})
        self.assertEqual(doc["on"]["push"]["branches"], ["main"])
        text = (WORKFLOWS / "pages.yml").read_text()
        self.assertIn("actions/deploy-pages", text)
        self.assertIn("countwiki.com", text)

    def test_bot_merges_dispatch_the_deploy(self) -> None:
        # GITHUB_TOKEN pushes trigger no workflow, so the gate dispatches pages.yml and review.yml itself.
        self.assertIn('dispatch("pages.yml"', (ROOT / "countdb" / "review.py").read_text())
        self.assertIn('dispatch("review.yml"', (ROOT / "countdb" / "intake.py").read_text())
        doc = load(WORKFLOWS / "review.yml")
        self.assertEqual(doc["jobs"]["decide"]["permissions"].get("actions"), "write")

    def test_every_label_used_is_created(self) -> None:
        used = set()
        for p in TEMPLATES.glob("*.yml"):
            used |= set(yaml.safe_load(p.read_text()).get("labels") or [])
        for p in (ROOT / "countdb").glob("*.py"):
            used |= set(re.findall(r'"(in-review|changes-requested|auto-merged|rejected|hold|needs-maintainer|code-change|'
                                   r'too-large|checks-failed|review-error|triaged|nightly-failure|weekly-summary)"', p.read_text()))
        self.assertEqual(used - set(LABELS), set())
        for required in ("agent-submission", "add-count", "wrong-figure", "new-source", "new-thing", "idea",
                         "in-review", "changes-requested", "hold"):
            self.assertIn(required, LABELS)

    def test_user_facing_text_says_countwiki(self) -> None:
        for p in list(TEMPLATES.glob("*.yml")) + [ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md"]:
            self.assertNotIn("CountDB", p.read_text(), p.name)
        for p in WORKFLOWS.glob("*.yml"):
            self.assertNotIn("CountDB", str(load(p).get("name", "")), p.name)


if __name__ == "__main__":
    unittest.main()
