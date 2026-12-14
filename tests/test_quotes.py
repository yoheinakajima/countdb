"""The quote check (countdb/quotes.py): local fixtures and a local server only, never the network."""

from __future__ import annotations

import http.server
import threading
import unittest
from pathlib import Path

from countdb import quotes as q

FIX = Path(__file__).resolve().parent / "fixtures" / "quotes"
TYPES = {"html": "text/html; charset=utf-8", "csv": "text/csv", "json": "application/json", "txt": "text/plain"}


def fixture_doc(name: str, url: str | None = None) -> q.Document:
    url = url or f"https://example.org/{name}"
    return q.document_from_body(url, (FIX / name).read_bytes(), TYPES[name.rsplit(".", 1)[1]])


def minimal_pdf(text: str) -> bytes:
    """A one-page PDF whose only content is one line of Helvetica text."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def observation(oid: str, quote: str, url: str | None = "https://example.org/page.html", value: float = 181234,
                source_id: str = "src_x") -> tuple[str, dict]:
    cit = {"source_id": source_id, "locator": "p. 1", "verbatim_excerpt": quote}
    if url:
        cit["direct_url"] = url
    return ("ledger/2026/2026-12-13-x.json", {"id": oid, "value": value, "citation": cit})


class NormalisationTest(unittest.TestCase):
    def test_number_formats_spaces_case_and_entities(self) -> None:
        self.assertEqual(q.normalize("181,234"), "181234")
        self.assertEqual(q.normalize("181 234"), "181234")
        self.assertEqual(q.normalize("181&#8239;234"), "181234")      # narrow no-break space
        self.assertEqual(q.normalize("181 234"), "181234")       # no-break space
        self.assertEqual(q.normalize("1'234'567"), "1234567")
        self.assertEqual(q.normalize("12.5 million"), "12.5 million")  # decimals stay
        self.assertEqual(q.normalize("In 2023, 180 cars"), "in 2023, 180 cars")
        self.assertEqual(q.normalize("&ldquo;ATMs&rdquo; &mdash; Up"), '"atms" - up')
        self.assertEqual(q.normalize("  Many\n\t SPACES "), "many spaces")

    def test_elided_quotes_match_in_order(self) -> None:
        hay = q.normalize("At the end of 2023 there were 181 234 automated teller machines in service")
        self.assertTrue(q.contains_quote(hay, q.normalize("At the end of 2023 ... automated teller machines")))
        self.assertTrue(q.contains_quote(hay, q.normalize("At the end of 2023 … in service")))
        self.assertFalse(q.contains_quote(hay, q.normalize("in service ... At the end of 2023")))

    def test_value_in_quote(self) -> None:
        self.assertTrue(q.value_in_quote(181234, "there were 181 234 ATMs"))
        self.assertTrue(q.value_in_quote(234_400_000, "The herd reached 234.4 million head"))
        self.assertTrue(q.value_in_quote(1_200_000, "about 1.2 million people"))
        self.assertFalse(q.value_in_quote(5, "there were 181,234 ATMs"))
        self.assertFalse(q.value_in_quote(181234, "no number here at all"))


class DocumentTest(unittest.TestCase):
    def test_html_text_drops_scripts_and_markup(self) -> None:
        doc = fixture_doc("page.html")
        self.assertTrue(doc.ok)
        self.assertEqual(doc.kind, "html")
        self.assertTrue(q.find_quote("there were 181,234 automated teller machines (“ATMs”) in service", doc))
        self.assertTrue(q.find_quote("Data are provisional & subject to revision.", doc))
        self.assertTrue(q.find_quote("North 12,345", doc))            # table cells
        self.assertFalse(q.find_quote("There were 999 ATMs", doc))   # only in a script

    def test_csv_json_and_text(self) -> None:
        self.assertTrue(q.find_quote("South,2023,98 765", fixture_doc("table.csv")))
        self.assertTrue(q.find_quote('South,2023,"98 765"', fixture_doc("table.csv")))
        self.assertTrue(q.find_quote("North 2023 12345", fixture_doc("table.csv")))
        doc = fixture_doc("data.json")
        self.assertTrue(q.find_quote('"registered_vehicles": 119800000', doc))
        self.assertTrue(q.find_quote("registered_vehicles: 119800000", doc))
        self.assertTrue(q.find_quote("The cattle herd reached 234.4 million head on 31 December 2023",
                                     fixture_doc("notes.txt")))

    def test_challenge_pages_and_unknown_types(self) -> None:
        self.assertTrue(fixture_doc("challenge.html").looks_blocked)
        doc = q.document_from_body("https://example.org/a.zip", b"PK\x03\x04....", "application/zip")
        self.assertFalse(doc.ok)
        self.assertIn("unsupported", doc.reason)

    @unittest.skipUnless(q.pdftotext_available(), "pdftotext (poppler-utils) is not installed")
    def test_pdf_text(self) -> None:
        doc = q.document_from_body("https://example.org/r.pdf", minimal_pdf("The fleet had 1,234,567 vehicles in 2023."),
                                   "application/pdf")
        self.assertTrue(doc.ok, doc.reason)
        self.assertTrue(q.find_quote("the fleet had 1 234 567 vehicles", doc))

    def test_pdf_without_pdftotext_is_unverifiable(self) -> None:
        orig = q.shutil.which
        q.shutil.which = lambda name: None
        try:
            doc = q.document_from_body("https://example.org/r.pdf", minimal_pdf("x"), "application/pdf")
        finally:
            q.shutil.which = orig
        self.assertFalse(doc.ok)
        self.assertIn("pdftotext", doc.reason)


class CheckObservationsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.calls: list[str] = []
        docs = {
            "https://example.org/page.html": lambda u: fixture_doc("page.html", u),
            "https://example.org/notes.txt": lambda u: fixture_doc("notes.txt", u),
            "https://example.org/challenge": lambda u: q.document_from_body(u, (FIX / "challenge.html").read_bytes(), "text/html"),
            "https://example.org/blocked": lambda u: q.Document(url=u, ok=False, reason="the site refuses automated access (HTTP 403)"),
        }

        def fetch(url: str) -> q.Document:
            self.calls.append(url)
            return docs[url](url)
        self.fetch = fetch

    def run_check(self, observations, sources=None, **kw):
        return q.check_observations(observations, sources or {}, fetcher=self.fetch, log=lambda m: None, **kw)

    def test_three_results(self) -> None:
        r = self.run_check([
            observation("obs_ok", "there were 181,234 automated teller machines"),
            observation("obs_missing", "there were 181,999 automated teller machines"),
            observation("obs_blocked", "anything at all here", url="https://example.org/blocked"),
            observation("obs_challenge", "anything at all here", url="https://example.org/challenge"),
            observation("obs_no_url", "anything at all here", url=None),
        ])
        status = {x["id"]: x["status"] for x in r["results"]}
        self.assertEqual(status, {"obs_ok": "verified", "obs_missing": "not_found", "obs_blocked": "unverifiable",
                                  "obs_challenge": "unverifiable", "obs_no_url": "unverifiable"})
        self.assertEqual(r["summary"]["verified"], 1)
        self.assertEqual(r["summary"]["not_found"], 1)
        self.assertEqual(r["summary"]["unverifiable"], 3)
        self.assertEqual(r["user_agent"], "CountWiki-quote-check/1.0 (+https://countwiki.com)")

    def test_each_url_is_fetched_once_and_the_source_url_is_the_fallback(self) -> None:
        sources = {"src_notes": {"url": "https://example.org/notes.txt"}}
        r = self.run_check([
            observation("obs_a", "there were 181,234 automated teller machines"),
            observation("obs_b", "up from 180,012 a year earlier"),
            observation("obs_c", "The cattle herd reached 234.4 million head", url=None, source_id="src_notes", value=234_400_000),
        ], sources)
        self.assertEqual(sorted(self.calls), ["https://example.org/notes.txt", "https://example.org/page.html"])
        self.assertTrue(all(x["status"] == "verified" for x in r["results"]), r["results"])

    def test_url_cap(self) -> None:
        r = self.run_check([
            observation("obs_a", "there were 181,234 automated teller machines"),
            observation("obs_b", "The cattle herd reached 234.4 million head", url="https://example.org/notes.txt"),
        ], max_urls=1)
        self.assertEqual(self.calls, ["https://example.org/page.html"])
        self.assertEqual(r["results"][1]["status"], "unverifiable")
        self.assertIn("distinct URLs", r["results"][1]["reason"])


class _Handler(http.server.BaseHTTPRequestHandler):
    agents: list[str] = []
    hits: dict[str, int] = {}

    def log_message(self, *args) -> None:  # quiet
        pass

    def do_GET(self) -> None:
        type(self).agents.append(self.headers.get("User-Agent", ""))
        type(self).hits[self.path] = type(self).hits.get(self.path, 0) + 1
        routes = {
            "/robots.txt": (200, "text/plain", b"User-agent: *\nDisallow: /private/\n"),
            "/page.html": (200, "text/html; charset=utf-8", (FIX / "page.html").read_bytes()),
            "/private/page.html": (200, "text/html", (FIX / "page.html").read_bytes()),
            "/blocked": (403, "text/html", b"Forbidden"),
            "/limited": (429, "text/plain", b"Too many requests"),
            "/gone": (404, "text/plain", b"Not found"),
            "/archive.zip": (200, "application/zip", b"PK\x03\x04" + b"\x00" * 100),
            "/big.txt": (200, "text/plain", b"filler " * 400 + b"the figure is 42 widgets"),
        }
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/page.html")
            self.end_headers()
            return
        code, ctype, body = routes.get(self.path, (404, "text/plain", b"Not found"))
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class LocalServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_fetch_results_respect_refusals(self) -> None:
        _Handler.agents.clear()
        b = self.base
        quote = "there were 181,234 automated teller machines"
        r = q.check_observations([
            observation("obs_page", quote, url=f"{b}/page.html"),
            observation("obs_page_again", "up from 180,012 a year earlier", url=f"{b}/page.html"),
            observation("obs_redirect", quote, url=f"{b}/redirect"),
            observation("obs_robots", quote, url=f"{b}/private/page.html"),
            observation("obs_403", quote, url=f"{b}/blocked"),
            observation("obs_429", quote, url=f"{b}/limited"),
            observation("obs_404", quote, url=f"{b}/gone"),
            observation("obs_zip", quote, url=f"{b}/archive.zip"),
        ], {}, allow_private=True, log=lambda m: None)
        status = {x["id"]: (x["status"], x["reason"]) for x in r["results"]}
        self.assertEqual(status["obs_page"][0], "verified")
        self.assertEqual(status["obs_page_again"][0], "verified")
        self.assertEqual(status["obs_redirect"][0], "verified")
        for oid in ("obs_robots", "obs_403", "obs_429", "obs_404", "obs_zip"):
            self.assertEqual(status[oid][0], "unverifiable", (oid, status[oid]))
        self.assertIn("robots.txt", status["obs_robots"][1])
        self.assertIn("refuses automated access (HTTP 403)", status["obs_403"][1])
        self.assertIn("HTTP 429", status["obs_429"][1])
        self.assertEqual(_Handler.hits.get("/private/page.html", 0), 0)  # never fetched
        self.assertEqual(_Handler.hits.get("/page.html"), 2)              # once directly, once after the redirect
        self.assertTrue(_Handler.agents)
        self.assertTrue(all(a == q.USER_AGENT for a in _Handler.agents))

    def test_truncated_documents_are_unverifiable_unless_found(self) -> None:
        doc = q.fetch_document(f"{self.base}/big.txt", allow_private=True, max_bytes=500)
        self.assertTrue(doc.truncated)
        r = q.check_observations([observation("obs_big", "the figure is 42 widgets", url=f"{self.base}/big.txt", value=42)],
                                 {}, fetcher=lambda u: doc, log=lambda m: None)
        self.assertEqual(r["results"][0]["status"], "unverifiable")

    def test_private_addresses_are_never_fetched(self) -> None:
        before = dict(_Handler.hits)
        doc = q.fetch_document(f"{self.base}/page.html")
        self.assertFalse(doc.ok)
        self.assertIn("public internet address", doc.reason)
        self.assertEqual(_Handler.hits, before)
        self.assertFalse(q.fetch_document("file:///etc/passwd").ok)


if __name__ == "__main__":
    unittest.main()
