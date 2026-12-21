"""Release regressions using small, local fixtures."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "skills/verify-citations/scripts"))
import evidence_view
import verifier


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.path = self.folder / "report.json"
        self.view = self.folder / "report.html"
        self.row = dict(id="1:1", sentence="A <script> tag & text [1].",
                        reference="Example", source_file=None, relation="silent",
                        quote=None, verdict="unresolved", human_notes="A <b>note</b>")

    def emit(self, rows):
        self.path.write_text(json.dumps({"version":2,"rows":rows}))

    def test_empty_and_duplicate_rows(self):
        for rows in ([], [self.row, self.row]):
            self.emit(rows)
            with self.assertRaisesRegex(ValueError, "unique pair IDs"):
                verifier.check_export(self.path)

    def test_missing_source_never_supported(self):
        self.emit([dict(self.row, verdict="supported", quote="text")])
        with self.assertRaisesRegex(ValueError, "without a source"):
            verifier.check_export(self.path)

    def test_view_escapes_text_and_never_overwrites(self):
        self.emit([self.row])
        verifier.check_export(self.path)
        evidence_view.write_view(self.path, self.view)
        text = self.view.read_text()
        for raw in ("<script>", "<b>note</b>", "src="):
            self.assertNotIn(raw, text)
        self.assertIn("&lt;script&gt;", text)
        self.assertIn("Source unavailable", text)
        with self.assertRaises(FileExistsError):
            evidence_view.write_view(self.path, self.view)
        with self.assertRaises(ValueError):
            evidence_view.write_view(self.path, self.path)

    def test_preserve_csv_notes_on_rerun(self):
        draft = self.folder / "draft.json"
        manuscript = self.folder / "manuscript.txt"
        draft.write_text(json.dumps([self.row]))
        manuscript.write_text(self.row["sentence"])
        csv = self.path.with_suffix(".csv")
        csv.write_text("Prior adjudication")
        with self.assertRaisesRegex(ValueError, "already exists"):
            verifier.finalize(draft, manuscript, self.folder / "report")
        self.assertFalse(self.path.exists())
        self.assertEqual(csv.read_text(), "Prior adjudication")

    def test_conflicting_identifier(self):
        def fetch(url):
            record = dict(pmid="234",doi="10.1234/A",abstractText="Example",pmcid=None)
            return json.dumps({"resultList":{"result":[record]}}).encode()
        for value in ("123", "doi:10.1234/X"):
            with self.assertRaisesRegex(ValueError,"different identifier"):
                verifier.fetch_source(value,fetch)
        for value in ("PMID:234","10.1234/a"):
            self.assertEqual(verifier.fetch_source(value,fetch)["tier"],"abstract_only")
