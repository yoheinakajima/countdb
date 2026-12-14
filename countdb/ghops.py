"""GitHub side of the contribution pipeline: a small REST client, the labels, and the nightly jobs
(failure issue, weekly summary, retrying reviews that errored). Used by the workflows in
.github/workflows/ with the workflow's GITHUB_TOKEN; nothing here runs contributed code.

`python -m countdb ops labels|nightly-issue|weekly|sweep` (see docs/MODERATION.md).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
BOT_LOGIN = "github-actions[bot]"

# Every label the pipeline reads or writes, with its colour and description. `ops labels` creates the
# missing ones (and fixes colours and descriptions); docs/MODERATION.md lists them.
LABELS: dict[str, tuple[str, str]] = {
    # how a contribution arrived (the issue forms and the submission API set these)
    "agent-submission": ("5319e7", "Filed by an agent through the CountWiki submission API"),
    "add-count": ("0e8a16", "A new count"),
    "wrong-figure": ("d93f0b", "A figure that looks wrong, with or without the right one"),
    "new-source": ("1d76db", "A source worth citing"),
    "new-thing": ("fbca04", "A new kind of thing to count"),
    "idea": ("c5def5", "An idea for a story, chart or feature"),
    # status, read by the submission API to show a public status
    "in-review": ("bfd4f2", "The intake or the reviewer is working on it, or a linked pull request is open"),
    "changes-requested": ("e99695", "The submitter needs to fix something (see the latest bot comment)"),
    "auto-merged": ("0e8a16", "Merged by the automation"),
    "rejected": ("b60205", "Closed by the reviewer, with a reason"),
    # automation control
    "hold": ("000000", "Maintainer: stop all automation on this issue or pull request"),
    "needs-maintainer": ("d4c5f9", "Waits for a maintainer (code, registries, new kinds, or the automation gave up)"),
    "code-change": ("5319e7", "Changes files outside the ledger: never merged automatically"),
    "too-large": ("e99695", "Over the size cap for automatic review: split it"),
    "checks-failed": ("b60205", "The deterministic checks failed"),
    "review-error": ("fef2c0", "The AI review could not run; the nightly job retries it"),
    "triaged": ("c2e0c6", "Answered by the intake"),
    # operations
    "nightly-failure": ("b60205", "The nightly full validation, build or tests failed"),
    "weekly-summary": ("ededed", "Weekly contribution summary"),
    # other issue forms
    "conflict": ("f9d0c4", "A discrepancy between figures"),
    "count-request": ("c5def5", "A request for something to be counted"),
}


class GitHubError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"GitHub API {status}: {message}")
        self.status = status


class GitHub:
    def __init__(self, repo: str | None = None, token: str | None = None, api: str = API) -> None:
        self.repo = repo or os.environ.get("GITHUB_REPOSITORY", "")
        self.token = token or os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN", "")
        self.api = api.rstrip("/")
        if not self.repo or not self.token:
            raise GitHubError(0, "GITHUB_REPOSITORY and GH_TOKEN (or GITHUB_TOKEN) must be set")

    # ---- transport ----
    def request(self, method: str, path: str, data: Any = None, accept: str = "application/vnd.github+json",
                raw: bool = False) -> Any:
        url = path if path.startswith("http") else f"{self.api}{path}"
        body = None if data is None else json.dumps(data).encode()
        req = urllib.request.Request(url, data=body, method=method, headers={
            "Authorization": f"Bearer {self.token}",
            "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "countwiki-automation",
            **({"Content-Type": "application/json"} if body is not None else {}),
        })
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    payload = resp.read()
                    if raw:
                        return payload
                    return json.loads(payload) if payload else None
            except urllib.error.HTTPError as exc:
                text = exc.read().decode("utf-8", "replace")[:500]
                if exc.code in (502, 503, 504) and attempt < 2:
                    time.sleep(2 + 3 * attempt)
                    continue
                raise GitHubError(exc.code, text) from None
            except urllib.error.URLError as exc:
                if attempt < 2:
                    time.sleep(2 + 3 * attempt)
                    continue
                raise GitHubError(0, str(exc.reason)) from None
        raise GitHubError(0, "unreachable")

    def paginate(self, path: str, limit: int = 3000) -> list[Any]:
        out: list[Any] = []
        sep = "&" if "?" in path else "?"
        page = 1
        while len(out) < limit:
            chunk = self.request("GET", f"{path}{sep}per_page=100&page={page}")
            items = chunk.get("items", []) if isinstance(chunk, dict) else chunk
            if not items:
                break
            out.extend(items)
            if len(items) < 100:
                break
            page += 1
        return out[:limit]

    # ---- repository objects ----
    def r(self, suffix: str) -> str:
        return f"/repos/{self.repo}{suffix}"

    def pull(self, n: int) -> dict[str, Any]:
        return self.request("GET", self.r(f"/pulls/{n}"))

    def pull_files(self, n: int) -> list[dict[str, Any]]:
        return self.paginate(self.r(f"/pulls/{n}/files"))

    def issue(self, n: int) -> dict[str, Any]:
        return self.request("GET", self.r(f"/issues/{n}"))

    def comments(self, n: int) -> list[dict[str, Any]]:
        return self.paginate(self.r(f"/issues/{n}/comments"))

    def comment(self, n: int, body: str) -> None:
        self.request("POST", self.r(f"/issues/{n}/comments"), {"body": body[:65000]})

    def add_labels(self, n: int, labels: list[str]) -> None:
        if labels:
            self.request("POST", self.r(f"/issues/{n}/labels"), {"labels": labels})

    def remove_label(self, n: int, label: str) -> None:
        try:
            self.request("DELETE", self.r(f"/issues/{n}/labels/{urllib.parse.quote(label)}"))
        except GitHubError as exc:
            if exc.status != 404:
                raise

    def set_status_labels(self, n: int, add: list[str] = (), remove: list[str] = ()) -> None:  # type: ignore[assignment]
        for label in remove:
            if label not in add:
                self.remove_label(n, label)
        self.add_labels(n, list(add))

    def close_issue(self, n: int, reason: str = "completed") -> None:
        """reason: completed or not_planned (pull requests: just closed)."""
        data: dict[str, Any] = {"state": "closed"}
        if reason in ("completed", "not_planned"):
            data["state_reason"] = reason
        self.request("PATCH", self.r(f"/issues/{n}"), data)

    def close_pull(self, n: int) -> None:
        self.request("PATCH", self.r(f"/pulls/{n}"), {"state": "closed"})

    def merge(self, n: int, sha: str, title: str, message: str) -> dict[str, Any]:
        return self.request("PUT", self.r(f"/pulls/{n}/merge"),
                            {"sha": sha, "merge_method": "squash", "commit_title": title[:250], "commit_message": message})

    def dispatch(self, workflow: str, ref: str, inputs: dict[str, str] | None = None) -> None:
        self.request("POST", self.r(f"/actions/workflows/{workflow}/dispatches"), {"ref": ref, "inputs": inputs or {}})

    def branch_sha(self, branch: str) -> str:
        return self.request("GET", self.r(f"/commits/{urllib.parse.quote(branch, safe='')}"))["sha"]

    def compare_files(self, base: str, head: str) -> list[dict[str, Any]]:
        return self.request("GET", self.r(f"/compare/{base}...{head}")).get("files", [])

    def raw_file(self, path: str, ref: str) -> bytes:
        return self.request("GET", self.r(f"/contents/{urllib.parse.quote(path)}?ref={urllib.parse.quote(ref)}"),
                            accept="application/vnd.github.raw", raw=True)

    def open_pulls(self) -> list[dict[str, Any]]:
        return self.paginate(self.r("/pulls?state=open"), limit=500)

    def find_pull_for_branch(self, branch: str) -> dict[str, Any] | None:
        owner = self.repo.split("/")[0]
        pulls = self.request("GET", self.r(f"/pulls?state=open&head={urllib.parse.quote(owner + ':' + branch)}"))
        return pulls[0] if pulls else None

    def create_pull(self, head: str, base: str, title: str, body: str) -> dict[str, Any]:
        return self.request("POST", self.r("/pulls"), {"head": head, "base": base, "title": title[:250], "body": body})

    def update_pull(self, n: int, title: str, body: str) -> None:
        self.request("PATCH", self.r(f"/pulls/{n}"), {"title": title[:250], "body": body})

    def commit_files(self, branch: str, base_sha: str, files: dict[str, bytes], message: str) -> str:
        """Commit files on top of base_sha and point branch at the commit (created or force-moved),
        through the Git Data API: no checkout, and the commit is the Actions bot's."""
        base = self.request("GET", self.r(f"/git/commits/{base_sha}"))
        items = []
        for path, content in files.items():
            blob = self.request("POST", self.r("/git/blobs"),
                                {"content": base64.b64encode(content).decode(), "encoding": "base64"})
            items.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
        tree = self.request("POST", self.r("/git/trees"), {"base_tree": base["tree"]["sha"], "tree": items})
        commit = self.request("POST", self.r("/git/commits"), {"message": message, "tree": tree["sha"], "parents": [base_sha]})
        try:
            self.request("PATCH", self.r(f"/git/refs/heads/{branch}"), {"sha": commit["sha"], "force": True})
        except GitHubError as exc:
            if exc.status not in (404, 422):
                raise
            self.request("POST", self.r("/git/refs"), {"ref": f"refs/heads/{branch}", "sha": commit["sha"]})
        return commit["sha"]

    def create_issue(self, title: str, body: str, labels: list[str]) -> dict[str, Any]:
        return self.request("POST", self.r("/issues"), {"title": title, "body": body, "labels": labels})

    def update_issue(self, n: int, body: str | None = None, state: str | None = None) -> None:
        data: dict[str, Any] = {}
        if body is not None:
            data["body"] = body
        if state is not None:
            data["state"] = state
        self.request("PATCH", self.r(f"/issues/{n}"), data)

    def search_count(self, query: str) -> int:
        q = urllib.parse.quote(f"repo:{self.repo} {query}")
        return int(self.request("GET", f"/search/issues?q={q}&per_page=1").get("total_count", 0))

    def search(self, query: str, limit: int = 100) -> list[dict[str, Any]]:
        q = urllib.parse.quote(f"repo:{self.repo} {query}")
        return self.paginate(f"/search/issues?q={q}", limit=limit)

    def ensure_labels(self) -> list[str]:
        """Create the pipeline's labels that are missing; returns the names created."""
        have = {lab["name"]: lab for lab in self.paginate(self.r("/labels"))}
        created = []
        for name, (color, desc) in LABELS.items():
            if name not in have:
                try:
                    self.request("POST", self.r("/labels"), {"name": name, "color": color, "description": desc})
                    created.append(name)
                except GitHubError as exc:
                    if exc.status != 422:  # created meanwhile by another run
                        raise
        return created


def labels_of(item: dict[str, Any]) -> set[str]:
    return {(lab["name"] if isinstance(lab, dict) else str(lab)) for lab in item.get("labels") or []}


def bot_comments(gh: GitHub, n: int, marker: str) -> list[dict[str, Any]]:
    return [c for c in gh.comments(n)
            if (c.get("user") or {}).get("login") == BOT_LOGIN and marker in (c.get("body") or "")]


# ---------------------------------------------------------------------------------------------
# Nightly jobs

NIGHTLY_TITLE = "Nightly full check failed"


def nightly_issue(gh: GitHub, status: dict[str, str], details: str, run_url: str) -> str:
    """Open (or update) the one open issue labelled nightly-failure when a step failed; close it
    when every step passed again."""
    failed = {k: v for k, v in status.items() if v not in ("success", "skipped")}
    existing = gh.search("is:issue is:open label:nightly-failure", limit=5)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if not failed:
        for issue in existing:
            gh.comment(issue["number"], f"Passing again: the nightly run of {today} passed every step ({run_url}).")
            gh.close_issue(issue["number"], "completed")
        return "passing"
    table = "\n".join(f"| {k} | {v} |" for k, v in status.items())
    body = (f"The nightly full check of {today} failed: {', '.join(failed)}.\n\n"
            f"| step | result |\n|---|---|\n{table}\n\nRun: {run_url}\n\n"
            f"<details><summary>Log excerpt</summary>\n\n```\n{details[-30000:]}\n```\n</details>\n\n"
            "This issue is updated by each failing nightly run and closed by the next passing one "
            "(.github/workflows/nightly.yml, docs/MODERATION.md).")
    if existing:
        n = existing[0]["number"]
        gh.update_issue(n, body=body)
        gh.comment(n, f"Still failing on {today}: {', '.join(failed)} ({run_url}).")
        return f"updated #{n}"
    created = gh.create_issue(NIGHTLY_TITLE, body, ["nightly-failure"])
    return f"opened #{created['number']}"


def weekly_summary(gh: GitHub, days: int = 7, extra: str = "") -> str:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
    counts = {
        "merged automatically": gh.search_count(f"is:pr is:merged merged:>={since} label:auto-merged"),
        "merged (all)": gh.search_count(f"is:pr is:merged merged:>={since}"),
        "closed by the reviewer": gh.search_count(f"is:pr is:closed closed:>={since} label:rejected"),
        "changes requested (open)": gh.search_count("is:pr is:open label:changes-requested"),
        "waiting for a maintainer (open)": gh.search_count("is:open label:needs-maintainer"),
        "open pull requests": gh.search_count("is:pr is:open"),
        "submission issues opened": gh.search_count(f"is:issue created:>={since} label:agent-submission"),
        "issues opened": gh.search_count(f"is:issue created:>={since}"),
        "open issues": gh.search_count("is:issue is:open"),
    }
    rows = "\n".join(f"| {k} | {v} |" for k, v in counts.items())
    body = (f"Contributions in the week since {since}.\n\n| | count |\n|---|---|\n{rows}\n\n{extra}\n\n"
            "Written by .github/workflows/nightly.yml every Monday; close it when read.")
    created = gh.create_issue(f"Weekly summary: week from {since}", body, ["weekly-summary"])
    return f"opened #{created['number']}"


def sweep_review_errors(gh: GitHub, ref: str, limit: int = 20) -> list[int]:
    """Re-run the gate on open pull requests, and the intake on open issues, whose automated step
    errored (an API outage or rate limit)."""
    done = []
    for item in gh.search("is:open label:review-error -label:hold", limit=limit):
        if item.get("pull_request"):
            gh.dispatch("review.yml", ref, {"pr": str(item["number"])})
        else:
            gh.dispatch("intake.yml", ref, {"issue": str(item["number"])})
        done.append(item["number"])
    return done


def build_parser(p: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    p = p or argparse.ArgumentParser(prog="countdb ops")
    sub = p.add_subparsers(dest="ops_cmd", required=True)
    sub.add_parser("labels", help="Create the pipeline's missing labels")
    ni = sub.add_parser("nightly-issue", help="Open, update or close the nightly-failure issue")
    ni.add_argument("--status", required=True, help="JSON object: step -> outcome (success, failure, ...)")
    ni.add_argument("--log", default=None, help="A log file whose tail goes in the issue")
    ni.add_argument("--run-url", default="")
    wk = sub.add_parser("weekly", help="Open the weekly summary issue")
    wk.add_argument("--extra-file", default=None, help="Markdown to append (e.g. the sense check counts)")
    sw = sub.add_parser("sweep", help="Re-run the review of pull requests labelled review-error")
    sw.add_argument("--ref", default="main")
    return p


def main(args: argparse.Namespace) -> int:
    gh = GitHub()
    if args.ops_cmd == "labels":
        created = gh.ensure_labels()
        print(f"Labels: created {len(created)} ({', '.join(created) or 'none missing'}).")
    elif args.ops_cmd == "nightly-issue":
        details = Path(args.log).read_text(encoding="utf-8", errors="replace") if args.log and Path(args.log).exists() else ""
        print(nightly_issue(gh, json.loads(args.status), details, args.run_url))
    elif args.ops_cmd == "weekly":
        extra = Path(args.extra_file).read_text(encoding="utf-8") if args.extra_file and Path(args.extra_file).exists() else ""
        print(weekly_summary(gh, extra=extra))
    elif args.ops_cmd == "sweep":
        print(f"Re-dispatched reviews: {sweep_review_errors(gh, args.ref)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(build_parser().parse_args()))
