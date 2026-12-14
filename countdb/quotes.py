"""Quote check (`python -m countdb quotes`): does each new observation's quote appear at its source?

For every observation of the changed ledger files, the check fetches the citation's `direct_url`, or
the cited source's `url` when there is none (each distinct URL once per run), and looks for the
observation's `citation.verbatim_excerpt` in it. Both sides are normalised the same way: HTML tags
dropped and entities decoded, Unicode compatibility forms folded (no-break and thin spaces, full-width
digits), curly quotes and dashes made plain, case folded, runs of whitespace made one space, and
thousands separators between digits removed (1,234 / 1 234 / 1'234 all read 1234). A quote elided
with "..." matches when its pieces appear in order.

Each observation gets one of three results:
- verified: the quote is in the document;
- not_found: the document was fetched and read, and the quote is not in it;
- unverifiable: the check could not read the document. That is not a failure: the source may be a
  zip, a spreadsheet or a scanned PDF, too large, rendered by JavaScript, unreachable, or it may refuse
  automated access (HTTP 401/403/429/451, a bot challenge, a login page, robots.txt). A refusal is
  respected and never worked around: no retries with another identity, no proxies, no caches.

Text, HTML, CSV and JSON are read; PDF too when `pdftotext` (poppler-utils) is installed. Requests
send `User-Agent: CountWiki-quote-check/1.0 (+https://countwiki.com)`, honour robots.txt, time out
after 20 seconds, read at most 10 MB, and go only to public internet addresses (a URL that resolves
to a private, loopback or link-local address is not fetched).
"""

from __future__ import annotations

import argparse
import html
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Iterable

USER_AGENT = "CountWiki-quote-check/1.0 (+https://countwiki.com)"
ROBOTS_AGENT = "CountWiki-quote-check"
TIMEOUT = 20.0
MAX_BYTES = 10_000_000
MAX_URLS = 40
MAX_WORKERS = 6

VERIFIED, NOT_FOUND, UNVERIFIABLE = "verified", "not_found", "unverifiable"
BLOCKING_STATUSES = {401, 403, 407, 429, 451}


@dataclass
class Document:
    url: str
    ok: bool                    # read and turned into text
    kind: str | None = None     # html, text, csv, json, pdf
    texts: list[str] = field(default_factory=list)  # normalised haystacks (variants of one text)
    reason: str = ""            # why it is unverifiable, or a note (e.g. truncated)
    truncated: bool = False
    looks_blocked: bool = False  # a challenge or login page served with HTTP 200
    final_url: str | None = None
    size: int = 0


# ---------------------------------------------------------------------------------------------
# Normalisation

_PUNCT = str.maketrans({
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'", "´": "'", "`": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"', "″": '"', "«": '"', "»": '"',
    "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "―": "-", "−": "-",
    "­": None, "​": None, "‌": None, "‍": None, "⁠": None, "﻿": None,
})
_TAG_RE = re.compile(r"<[a-zA-Z/!][^<>]{0,2000}>")
_WS_RE = re.compile(r"\s+")
# A separator between digits followed by exactly three digits: 1,234 / 1 234 / 1'234 / 1_234.
_THOUSANDS_RE = re.compile(r"(?<=\d)[ ,'_](?=\d{3}(?!\d))")
_HYPHEN_BREAK_RE = re.compile(r"(?<=\w)-[ \t]*\r?\n\s*(?=\w)")
_ELLIPSIS_RE = re.compile(r"\s*\[?\s*(?:\.\s*){3,}\]?\s*")


def normalize(text: str, dehyphenate: bool = False) -> str:
    s = html.unescape(text)
    s = unicodedata.normalize("NFKC", s)  # no-break and thin spaces, full-width digits, the ellipsis character
    s = s.translate(_PUNCT)
    s = s.casefold()
    if dehyphenate:  # a word split across a line break in a PDF
        s = _HYPHEN_BREAK_RE.sub("", s)
    s = _WS_RE.sub(" ", s)
    s = _THOUSANDS_RE.sub("", s)
    return s.strip()


def strip_tags(text: str) -> str:
    return _TAG_RE.sub(" ", text)


def _delimited(text: str) -> str:
    """A CSV or TSV line read as words: delimiters as spaces, quotes dropped."""
    return re.sub(r"[,;\t|]", " ", text.replace('"', ""))


def contains_quote(haystack: str, quote: str) -> bool:
    """quote and haystack already normalised. An elided quote ("a ... b") matches its pieces in order."""
    if not quote:
        return False
    if quote in haystack:
        return True
    pieces = [p for p in _ELLIPSIS_RE.split(quote) if p.strip()]
    if len(pieces) < 2:
        return False
    pos = 0
    for piece in pieces:
        i = haystack.find(piece.strip(), pos)
        if i < 0:
            return False
        pos = i + len(piece.strip())
    return True


def quote_forms(quote: str, kind: str | None) -> list[str]:
    forms = {normalize(quote), normalize(strip_tags(quote))}
    if kind == "csv":
        forms.add(normalize(_delimited(quote)))
    return [f for f in forms if f]


def find_quote(quote: str, doc: Document) -> bool:
    forms = quote_forms(quote, doc.kind)
    return any(contains_quote(h, q) for h in doc.texts for q in forms)


def value_in_quote(value: Any, quote: str) -> bool | None:
    """Whether the observation's value is written in its quote (as digits, or in thousands,
    millions or billions). A hint for the reviewer, not a check."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    q = normalize(quote)
    nums = set(re.findall(r"\d+(?:[.,]\d+)?", q))
    if not nums:
        return False
    if float(value).is_integer() and str(int(value)) in {n for n in nums}:
        return True
    for n in nums:
        try:
            x = float(n.replace(",", "."))
        except ValueError:
            continue
        if x == value:
            return True
        for scale, words in ((1e3, ("thousand", "k")), (1e6, ("million", "mn", "m")), (1e9, ("billion", "bn", "b"))):
            if abs(x * scale - value) <= max(0.5, abs(value) * 0.005) and any(w in q for w in words):
                return True
    return False


# ---------------------------------------------------------------------------------------------
# Turning a response into text

class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "svg", "head"}
    INLINE = {"a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "em", "font", "i", "kbd", "mark", "q",
              "s", "samp", "small", "span", "strong", "sub", "sup", "time", "u", "var", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.title: list[str] = []
        self.in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "title":
            self.in_title = True
        if tag in self.SKIP:
            self.skip += 1
        elif tag not in self.INLINE:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag not in self.INLINE:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title.append(data)
        if not self.skip:
            self.parts.append(data)


def html_to_text(markup: str) -> tuple[str, str]:
    """(visible text, title) of an HTML page."""
    p = _TextExtractor()
    try:
        p.feed(markup)
        p.close()
    except Exception:  # HTMLParser is lenient; a pathological page falls back to dropping tags
        return strip_tags(markup), ""
    return "".join(p.parts), "".join(p.title)


def _flatten_json(obj: Any, out: list[str], key: str = "") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            _flatten_json(v, out, str(k))
    elif isinstance(obj, list):
        for v in obj:
            _flatten_json(v, out, key)
    elif obj is not None:
        out.append(f"{key}: {obj}" if key else str(obj))


def pdftotext_available() -> bool:
    return shutil.which("pdftotext") is not None


def pdf_to_texts(body: bytes, timeout: float = 60.0) -> list[str]:
    """Text of a PDF in reading order and in layout order (tables keep their rows)."""
    exe = shutil.which("pdftotext")
    if not exe:
        raise ValueError("PDF and pdftotext (poppler-utils) is not installed")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "doc.pdf"
        src.write_bytes(body)
        texts = []
        for extra in ([], ["-layout"]):
            r = subprocess.run([exe, "-q", "-enc", "UTF-8", "-nopgbrk", *extra, str(src), "-"],
                               capture_output=True, timeout=timeout)
            if r.returncode == 0:
                texts.append(r.stdout.decode("utf-8", errors="replace"))
        if not any(t.strip() for t in texts):
            raise ValueError("PDF with no text layer (a scan?)")
        return texts


_CHALLENGE_MARKERS = ("cf-browser-verification", "challenge-platform", "cf_chl_", "just a moment...",
                      "attention required! | cloudflare", "verify you are human", "are you a robot",
                      "captcha", "access denied", "enable javascript and cookies to continue")
_LOGIN_PATH_RE = re.compile(r"/(login|signin|sign-in|sso|auth|account/login)(/|$|\?)", re.I)


def _sniff_kind(content_type: str, url: str, body: bytes) -> str | None:
    ct = content_type.split(";")[0].strip().lower()
    path = urllib.parse.urlparse(url).path.lower()
    if ct in ("text/html", "application/xhtml+xml"):
        return "html"
    if ct in ("text/csv", "application/csv", "text/tab-separated-values", "text/x-csv"):
        return "csv"
    if ct in ("application/json", "text/json") or ct.endswith("+json"):
        return "json"
    if ct == "application/pdf":
        return "pdf"
    if ct.startswith("text/"):
        return "csv" if path.endswith((".csv", ".tsv")) else "text"
    if ct in ("", "application/octet-stream", "binary/octet-stream", "application/force-download"):
        head = body[:1024].lstrip()
        if head.startswith(b"%PDF"):
            return "pdf"
        if path.endswith((".csv", ".tsv")):
            return "csv"
        if path.endswith(".json") or head[:1] in (b"{", b"["):
            return "json"
        if head[:1] == b"<":
            return "html"
        if b"\x00" not in body[:4096] and path.endswith((".txt", "")):
            return "text"
    return None


def _decode(body: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w.-]+)", content_type, re.I)
    enc = m.group(1) if m else None
    if not enc:
        meta = re.search(rb"<meta[^>]+charset=[\"']?([\w.-]+)", body[:4096], re.I)
        enc = meta.group(1).decode("ascii", "ignore") if meta else "utf-8"
    try:
        return body.decode(enc, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


def document_from_body(url: str, body: bytes, content_type: str, truncated: bool = False,
                       final_url: str | None = None) -> Document:
    """Read a fetched response into normalised text variants (also used by the tests' fixtures)."""
    kind = _sniff_kind(content_type, final_url or url, body)
    doc = Document(url=url, ok=False, kind=kind, truncated=truncated, final_url=final_url or url, size=len(body))
    if kind is None:
        doc.reason = f"unsupported content type ({content_type.split(';')[0] or 'unknown'})"
        return doc
    if kind == "pdf":
        if truncated:
            doc.reason = f"PDF larger than {MAX_BYTES // 1_000_000} MB"
            return doc
        try:
            raw_texts = pdf_to_texts(body)
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            doc.reason = str(exc) if isinstance(exc, ValueError) else f"pdftotext failed ({exc})"
            return doc
        doc.texts = sorted({normalize(t, dehyphenate=d) for t in raw_texts for d in (False, True)})
        doc.ok = True
        return doc
    text = _decode(body, content_type)
    variants = [text]
    if kind == "html":
        visible, title = html_to_text(text)
        variants = [visible]
        low = (title + " " + visible[:3000]).lower()
        if any(m in low for m in _CHALLENGE_MARKERS) or _LOGIN_PATH_RE.search(urllib.parse.urlparse(final_url or url).path):
            doc.looks_blocked = True
        if len(visible.strip()) < 600 and len(text) > 20_000:
            doc.reason = "the page's text is rendered by JavaScript"
    elif kind == "json":
        try:
            flat: list[str] = []
            _flatten_json(json.loads(text), flat)
            variants.append("\n".join(flat))
        except ValueError:
            pass
    elif kind == "csv":
        variants.append(_delimited(text))
    else:
        variants.append(strip_tags(text))
    doc.texts = sorted({normalize(v) for v in variants} - {""})
    doc.ok = True
    return doc


# ---------------------------------------------------------------------------------------------
# Fetching

class _Refused(Exception):
    pass


def is_public_address(host: str) -> bool:
    """Whether every address the host resolves to is a public internet address."""
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False
    if not infos:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            return False
        if not ip.is_global or ip.is_multicast:
            return False
    return True


def _check_url(url: str, allow_private: bool) -> None:
    parts = urllib.parse.urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise _Refused("not an http(s) URL")
    if not allow_private and not is_public_address(parts.hostname):
        raise _Refused("does not resolve to a public internet address")


class _GuardedRedirects(urllib.request.HTTPRedirectHandler):
    max_redirections = 5

    def __init__(self, allow_private: bool) -> None:
        self.allow_private = allow_private

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        _check_url(newurl, self.allow_private)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener(allow_private: bool) -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_GuardedRedirects(allow_private))


def _read_capped(resp: Any, max_bytes: int, deadline: float) -> tuple[bytes, bool]:
    chunks: list[bytes] = []
    total = 0
    while True:
        if time.monotonic() > deadline:
            raise TimeoutError("timed out while reading")
        chunk = resp.read(65536)
        if not chunk:
            return b"".join(chunks), False
        chunks.append(chunk)
        total += len(chunk)
        if total > max_bytes:
            return b"".join(chunks)[:max_bytes], True


def _request(url: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,text/plain,text/csv,application/json,application/pdf;q=0.9,*/*;q=0.1",
        "Accept-Encoding": "identity",
    })


class RobotsCache:
    def __init__(self, allow_private: bool = False, timeout: float = TIMEOUT) -> None:
        self.allow_private = allow_private
        self.timeout = timeout
        self._parsers: dict[str, urllib.robotparser.RobotFileParser | bool] = {}

    def allowed(self, url: str) -> bool:
        parts = urllib.parse.urlparse(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._parsers:
            self._parsers[origin] = self._load(origin)
        rp = self._parsers[origin]
        if isinstance(rp, bool):
            return rp
        return rp.can_fetch(ROBOTS_AGENT, url)

    def _load(self, origin: str) -> urllib.robotparser.RobotFileParser | bool:
        try:
            with _opener(self.allow_private).open(_request(origin + "/robots.txt"), timeout=self.timeout) as resp:
                body, _ = _read_capped(resp, 512_000, time.monotonic() + self.timeout)
        except urllib.error.HTTPError as exc:
            return exc.code not in (401, 403)  # as RobotFileParser.read: 401/403 forbid all, other errors allow all
        except (urllib.error.URLError, OSError, TimeoutError, _Refused, ValueError):
            return True  # robots.txt unreachable: fetch the page itself, which can still refuse
        rp = urllib.robotparser.RobotFileParser()
        rp.parse(body.decode("utf-8", errors="replace").splitlines())
        return rp


def fetch_document(url: str, allow_private: bool = False, timeout: float = TIMEOUT, max_bytes: int = MAX_BYTES,
                   robots: RobotsCache | None = None) -> Document:
    try:
        _check_url(url, allow_private)
        if robots is not None and not robots.allowed(url):
            return Document(url=url, ok=False, reason="robots.txt asks automated clients not to fetch it")
        deadline = time.monotonic() + timeout
        with _opener(allow_private).open(_request(url), timeout=timeout) as resp:
            body, truncated = _read_capped(resp, max_bytes, deadline)
            ctype = resp.headers.get("Content-Type", "")
            final = resp.geturl()
    except _Refused as exc:
        return Document(url=url, ok=False, reason=str(exc))
    except urllib.error.HTTPError as exc:
        server = (exc.headers.get("Server", "") if exc.headers else "").lower()
        mitigated = exc.headers.get("cf-mitigated") if exc.headers else None
        if exc.code in BLOCKING_STATUSES or (exc.code == 503 and ("cloudflare" in server or mitigated)):
            return Document(url=url, ok=False, reason=f"the site refuses automated access (HTTP {exc.code})")
        return Document(url=url, ok=False, reason=f"HTTP {exc.code}")
    except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
        reason = getattr(exc, "reason", exc)
        return Document(url=url, ok=False, reason=f"fetch failed ({reason})")
    return document_from_body(url, body, ctype, truncated=truncated, final_url=final)


# ---------------------------------------------------------------------------------------------
# The check

def observation_url(obs: dict[str, Any], sources: dict[str, dict[str, Any]]) -> str | None:
    cit = obs.get("citation") if isinstance(obs.get("citation"), dict) else {}
    url = cit.get("direct_url") or (sources.get(cit.get("source_id")) or {}).get("url")
    return url if isinstance(url, str) and url else None


def check_observations(
    observations: Iterable[tuple[str, dict[str, Any]]],
    sources: dict[str, dict[str, Any]],
    fetcher: Callable[[str], Document] | None = None,
    max_urls: int = MAX_URLS,
    allow_private: bool = False,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """observations: (ledger file, observation) pairs. sources: source id -> source (for its url).
    fetcher(url) -> Document; the default fetches over the network as described above."""
    log = log or (lambda m: print(m, file=sys.stderr, flush=True))
    items = [(rel, o) for rel, o in observations if isinstance(o, dict)]
    urls: list[str] = []
    for _, o in items:
        u = observation_url(o, sources)
        if u and u not in urls:
            urls.append(u)
    fetch_list, skipped = urls[:max_urls], set(urls[max_urls:])
    if fetcher is None:
        robots = RobotsCache(allow_private=allow_private)
        fetcher = lambda u: fetch_document(u, allow_private=allow_private, robots=robots)  # noqa: E731
    t0 = time.perf_counter()
    docs: dict[str, Document] = {}
    if fetch_list:
        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(fetch_list))) as ex:
            for u, d in zip(fetch_list, ex.map(fetcher, fetch_list)):
                docs[u] = d
    results = []
    for rel, o in items:
        cit = o.get("citation") if isinstance(o.get("citation"), dict) else {}
        quote = cit.get("verbatim_excerpt") if isinstance(cit.get("verbatim_excerpt"), str) else ""
        url = observation_url(o, sources)
        res: dict[str, Any] = {"id": o.get("id"), "file": rel, "url": url, "value_in_quote": value_in_quote(o.get("value"), quote)}
        if not quote:
            res.update(status=UNVERIFIABLE, reason="no quote")
        elif not url:
            res.update(status=UNVERIFIABLE, reason="no URL: neither citation.direct_url nor the source's url")
        elif url in skipped:
            res.update(status=UNVERIFIABLE, reason=f"more than {max_urls} distinct URLs in one change; not fetched")
        else:
            doc = docs[url]
            if not doc.ok:
                res.update(status=UNVERIFIABLE, reason=doc.reason or "could not read the document")
            elif find_quote(quote, doc):
                res.update(status=VERIFIED, reason=f"found in the {doc.kind} document")
            elif doc.looks_blocked:
                res.update(status=UNVERIFIABLE, reason="the site served a bot challenge or login page")
            elif doc.truncated:
                res.update(status=UNVERIFIABLE, reason=f"not in the first {MAX_BYTES // 1_000_000} MB of the document")
            elif doc.reason:
                res.update(status=UNVERIFIABLE, reason=doc.reason)
            else:
                res.update(status=NOT_FOUND, reason=f"the {doc.kind} document was read and does not contain the quote")
        results.append(res)
    summary = {s: sum(1 for r in results if r["status"] == s) for s in (VERIFIED, NOT_FOUND, UNVERIFIABLE)}
    summary["observations"] = len(results)
    summary["urls"] = len(urls)
    summary["seconds"] = round(time.perf_counter() - t0, 2)
    log(f"Quote check: {summary['observations']} observations, {summary['urls']} URLs: "
        f"{summary[VERIFIED]} verified, {summary[NOT_FOUND]} not found, {summary[UNVERIFIABLE]} unverifiable "
        f"({summary['seconds']:.1f}s).")
    return {
        "summary": summary,
        "results": results,
        "documents": [{"url": u, "ok": d.ok, "kind": d.kind, "reason": d.reason, "bytes": d.size,
                       "truncated": d.truncated} for u, d in docs.items()],
        "user_agent": USER_AGENT,
        "pdf_supported": pdftotext_available(),
    }


def load_sources_for(root: Path, payloads: Iterable[Any]) -> dict[str, dict[str, Any]]:
    """data/sources plus the sources the given changesets register (without --fastcheck, sources
    registered only by other changesets are unknown and their observations unverifiable)."""
    from countdb.loader import LICENCES_FILES, iter_data_files, load_structured_file
    out: dict[str, dict[str, Any]] = {}
    for fp in iter_data_files(root / "data" / "sources"):
        if fp.name in LICENCES_FILES:  # the licence overlay and public filter, not source lists
            continue
        for s in load_structured_file(fp):
            out[s["id"]] = s
    for p in payloads:
        for s in (p.get("sources") or []) if isinstance(p, dict) else []:
            if isinstance(s, dict) and isinstance(s.get("id"), str):
                out[s["id"]] = s
    return out


def summary_markdown(result: dict[str, Any]) -> str:
    s = result["summary"]
    lines = [f"### Quote check: {s[VERIFIED]} verified, {s[NOT_FOUND]} not found, {s[UNVERIFIABLE]} unverifiable", ""]
    shown = [r for r in result["results"] if r["status"] != VERIFIED][:50]
    if shown:
        lines += ["| observation | result | why |", "|---|---|---|"]
        lines += [f"| `{r['id']}` | {r['status']} | {r['reason']} |" for r in shown]
    return "\n".join(lines) + "\n"


def build_parser(p: argparse.ArgumentParser | None = None) -> argparse.ArgumentParser:
    p = p or argparse.ArgumentParser(prog="countdb quotes", description=__doc__.splitlines()[0])
    p.add_argument("files", nargs="*", help="Ledger files whose observations to check")
    p.add_argument("--fastcheck", default=None, help="The fast check's JSON (sources come from its registries)")
    p.add_argument("--max-urls", type=int, default=MAX_URLS)
    p.add_argument("--json", dest="json_out", default=None, help="Write the result as JSON to this file")
    p.add_argument("--github", action="store_true", help="Print GitHub annotations and a job summary")
    return p


def main(args: argparse.Namespace, root: Path | str = ".") -> int:
    root = Path(root).resolve()
    files = list(args.files)
    fast = json.loads(Path(args.fastcheck).read_text(encoding="utf-8")) if args.fastcheck else None
    if not files and fast:
        files = [f["path"] for f in fast.get("files", [])]
    payloads: dict[str, Any] = {}
    for f in files:
        fp = Path(f) if Path(f).is_absolute() else root / f
        try:
            payloads[f] = json.loads(fp.read_bytes())
        except (OSError, ValueError) as exc:
            print(f"[WARN] {f}: not readable ({exc})", file=sys.stderr)
    sources = load_sources_for(root, payloads.values())
    if fast:
        sources.update(fast.get("sources") or {})
    observations = [(rel, o) for rel, p in payloads.items()
                    for o in ((p.get("observations") or []) if isinstance(p, dict) else [])]
    result = check_observations(observations, sources, max_urls=args.max_urls)
    for r in result["results"]:
        if r["status"] != VERIFIED:
            print(f"[{r['status'].upper()}] {r['id']}: {r['reason']} ({r['url']})")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    if args.github:
        for r in result["results"]:
            if r["status"] == NOT_FOUND:
                print(f"::warning file={r['file']}::quote not found at {r['url']} ({r['id']})")
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write(summary_markdown(result))
    return 0


if __name__ == "__main__":
    sys.exit(main(build_parser().parse_args()))
