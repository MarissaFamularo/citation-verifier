"""Regression cases derived from PDF trials, using synthetic content."""
from pathlib import Path
import sys
import json
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parents[1] / 'skills/verify-citations/scripts'))
import verifier as v
from numeric_evidence import missing_numbers, range_evidence, numeric_checks
from evidence_view import citing_text, headline


class PDFTests(unittest.TestCase):
    def test_pdf_reading_order_and_layout(self):
        with patch.object(v.subprocess,"run") as run, patch.object(Path,"stat") as stat:
            stat.return_value.st_size = 42
            run.return_value.stdout = b"Page one.\fPage two."
            self.assertIn("\f",v.extract("input.pdf"))
            self.assertNotIn("-layout",run.call_args[0][0])
            v.extract("input.pdf","layout")
            self.assertIn("-layout",run.call_args[0][0])

    def test_xml_blocks_keep_chemical_subscripts(self):
        item = v.ET.fromstring('<body><title>Test</title><p>H<sub>2</sub>O</p><p>Clear.</p></body>')
        self.assertEqual(v.xml_text(item),"Test H2O Clear.")

    def test_inequalities_survive_abstract_fallback(self):
        mock = {"resultList":{"result":[{"pmid":"1","abstractText":"<h4>Test</h4>Value <5 and >1."}]}}
        self.assertEqual(v.fetch_source('1',lambda _:json.dumps(mock))["text"],"Test Value <5 and >1.")

    def test_time_and_pressure_units(self):
        self.assertFalse(missing_numbers('20 years','2 decades'))
        self.assertEqual(numeric_checks('20 years','2 decades')[0]['match']['method'],'decade_to_year')
        self.assertEqual(missing_numbers('20 years','2 decades',legacy=True),['20'])
        self.assertTrue(missing_numbers('20 years','20 days'))
        self.assertTrue(missing_numbers('20 years','20 months'))
        self.assertTrue(missing_numbers('20 years','>2 decades'))
        self.assertFalse(missing_numbers('>30 mmHg','>30 mm Hg'))
        self.assertTrue(missing_numbers('>30 mmHg','30 mm Hg'))
        self.assertTrue(missing_numbers('>30 mmHg','40 months'))

    def test_shared_percentage_suffix(self):
        for dash in (" – ", "-", " to "):
            sentence = "From 4.1"+dash+"10%."
            self.assertEqual(missing_numbers(sentence,"4.1%"),["10%"])
            self.assertEqual(missing_numbers(sentence,"10%"),["4.1%"])
            self.assertEqual(missing_numbers(sentence,"4.1 seconds and 10%"),["4.1%"])
            self.assertFalse(missing_numbers(sentence,"4.1% and 10%"))

    def test_complementary_values_require_two_sources_and_exact_quotes(self):
        sentence = 'Rate 4.1–10% [2,3].'
        def fixture(i,quote):
            return dict(id=i, sentence=sentence, verdict="flagged",second_pass_blind=True,
                        quote_verified=True,source_sha256=i,quote=quote,relation='supports',
                        second_pass=dict(relation='supports'),
                        second_pass_validation=dict(quote_verified=True,quote=quote),
                        numeric_checks=numeric_checks(sentence,quote))
        a,b = fixture("A","4.1%"),fixture("B","10%")
        self.assertEqual(range_evidence([a,b])["A"],{"A":"4.1%","B":"10%"})
        self.assertFalse(range_evidence([a,dict(b,source_sha256="A")]))
        self.assertFalse(range_evidence([a,dict(b,quote="Unrelated")]))
        self.assertFalse(range_evidence([a,dict(b,second_pass_blind=False)]))
        self.assertFalse(range_evidence([a,dict(b,relation="contradicts")]))
        self.assertFalse(range_evidence([a,dict(b,sentence="Other 4.1–10% [2,3].")]))

    def test_safe_superscript_and_review_labels(self):
        self.assertEqual(citing_text("Claim.^{1,3}"),"Claim.<sup>1,3</sup>")
        self.assertNotIn("<script>",citing_text("^{<script>}"))
        self.assertEqual(headline(dict(verdict='needs_review',review_categories=['reviewer_disagreement'])),"Reviewers disagree")

    def backup(self, article_id="PMC123", record_id="123", open_access="Y", body="Full body."):
        calls = []
        def fetch(url):
            calls.append(url)
            if "/search?" in url:
                return json.dumps({"resultList":{"result":[dict(pmid="1",pmcid="PMC123",isOpenAccess=open_access,abstractText="Short.") ]}})
            if "fullTextXML" in url:
                raise OSError("provider offline")
            return f"""<OAI-PMH xmlns="urn:test"><GetRecord><record>
            <header><identifier>oai:pubmedcentral.nih.gov:{record_id}</identifier></header>
            <metadata><article xmlns="urn:jats"><front><article-meta>
            <article-id pub-id-type="pmcid">{article_id}</article-id></article-meta></front>
            <body><p>{body}</p></body></article></metadata></record></GetRecord></OAI-PMH>"""
        return v.fetch_source("1",fetch), calls

    def test_official_full_text_backup(self):
        result,calls=self.backup()
        self.assertEqual(result["tier"],"full_text")
        self.assertIn("Full body.",result["text"])
        self.assertIn("pmc.ncbi.nlm.nih.gov/api/oai/",result["url"])
        self.assertEqual(len(calls),3)

    def test_wrong_or_empty_backup_cannot_become_full_text(self):
        for kwargs in [dict(article_id="PMC456"),dict(record_id="456"),dict(body=""),dict(article_id="")]:
            result,_=self.backup(**kwargs)
            self.assertEqual(result["tier"],"abstract_only")
            self.assertEqual(result["text"],"Short.")
            self.assertIn("/search?",result["url"])

    def test_no_backup_for_restricted_text(self):
        result,calls=self.backup(open_access="N")
        self.assertEqual(len(calls),2)
        self.assertEqual(result["tier"],"abstract_only")
