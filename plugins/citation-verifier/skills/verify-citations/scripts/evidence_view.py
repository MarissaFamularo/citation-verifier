"""A script-free reading copy of a checked export. No external resources."""
from html import escape
import re
import json

LABELS = {
    "not_supported": "Check for a mismatch", "flagged": "Check the evidence",
    "needs_review": "Review the claim", "needs_second_pass": "Review incomplete",
    "needs_full_text": "Full text needed", "unresolved": "Source unavailable",
    "supported": "Supported by available text"
}
TIERS = {"abstract_only": "Abstract only", "partial_text": "Excerpt",
         "full_text": "Full text", None: "No source text"}
HEAD = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Citation audit · Paper Trellis: Verify</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#fafaf6;color:#1e3029;font:16px/1.5 system-ui,sans-serif}
main{max-width:1060px;margin:auto;padding:36px 5%;overflow-wrap:anywhere}
header{border-top:4px solid #215840;padding:18px 0 24px}
h1{font:normal clamp(35px,6vw,54px)/1.12 Georgia,serif;margin:12px 0}
small,b{font-size:12px;font-weight:670;letter-spacing:.075em;text-transform:uppercase;color:#456055}
p{margin:5px 0 12px}header p{max-width:70ch;color:#4b5b55;font-size:15px}
article{padding:22px 0;border-top:1px solid #bdcbc0;break-inside:avoid}
h2{display:flex;align-items:baseline;flex-wrap:wrap;gap:8px 18px;margin:0 0 16px;font-size:17px}
h2 span{margin-left:auto;font-size:14px;font-weight:500;color:#4b5b55}
strong{color:#8a470a}.supported strong{color:#1f6449}.not_supported strong,.flagged strong{color:#963920}
nav{display:flex;flex-wrap:wrap;gap:6px;margin-top:16px}nav a{color:#17513a;background:#e3ece6;text-decoration:none;border-radius:4px;padding:7px 10px;font-size:14px}
nav a:hover,nav a:focus{text-decoration:underline}article:target{border-top:3px solid #217253}
.title{color:#53685d;font-size:14px;margin:5px 0 12px}sup{font:12px system-ui;color:#216147;padding-left:2px}
@media print{nav{display:none}}
section{display:grid;grid-template-columns:1fr 1fr;gap:6%}
section p,blockquote{font:20px/1.42 Georgia,serif;margin:5px 0 14px}
blockquote{border-left:3px solid #759581;padding-left:16px}
summary{cursor:pointer;font-weight:600;color:#205940;padding:6px 0}
details{font-size:14px}details p{max-width:95ch}details[open]{padding:8px 16px;background:#eef2eb}
@media(max-width:680px){section{display:block}h2 span{margin-left:0}main{padding-top:18px}}
@media print{main{padding:0}body{background:white}details{break-inside:avoid}}
</style><main><header><small>Paper Trellis: Verify &nbsp; / &nbsp; Evidence review</small><h1>Citation audit</h1>"""


def safe(value):
    return escape(str(value)) if value is not None else ""


def headline(row):
    categories = row.get("review_categories", [])
    if row.get("range_evidence"):
        return "Compare the two endpoints"
    if row["verdict"] == "needs_review":
        if "reviewer_disagreement" in categories:
            return "Reviewers disagree"
        if "likely_claim_source_contradiction" in categories:
            return "Check for overstatement"
        if row.get("relation") == "silent":
            return "No clear supporting passage"
        if row.get("relation") == "supports":
            return "Check the scope of support"
    return LABELS[row["verdict"]]


def citing_text(text):
    return re.sub(r"\^\{([0-9,; –—-]+)\}", r"<sup>\1</sup>", safe(text))


def card(row, index=1):
    verdict = row["verdict"]
    tier = TIERS[row.get("source_tier")]
    location = row.get("manuscript_location") or "Pair " + row["id"]
    parts = [f'<article id="pair-{index}" class="{safe(verdict)}"><h2><small>{safe(location)}</small>'
             f'<strong>{headline(row)}</strong><span>{tier}</span></h2>',
             '<section><div><b>Manuscript</b><p>' + citing_text(row["sentence"]) + '</p></div>',
             '<div><b>Cited source</b>']
    checked = (row, row.get("second_pass_validation") or {})
    if row.get("source_title"):
        parts.append('<div class="title">' + safe(row["source_title"]) + '</div>')
    receipts = (row.get("execution"), row.get("second_execution"))
    quotes = list(dict.fromkeys(x["quote"] for x, receipt in zip(checked, receipts)
                                if receipt and x.get("quote_verified") and x.get("quote")))
    for quote in quotes:
        parts.append('<blockquote>“' + safe(quote) + '”</blockquote>')
    if not quotes:
        parts.append('<p>' + ("No matched source was available." if verdict == "unresolved"
                              else "No verified passage for this claim.") + '</p>')
    parts.append('</div></section>')
    if row.get("range_evidence"):
        parts.append('<p><strong>Quoted endpoints</strong> &nbsp; ' + ' · '.join(
            safe(pair) + ' gives ' + safe(value) for pair, value in row["range_evidence"].items())
            + '</p><p>Each source supplies one value. Check that populations, outcomes and timing are comparable.</p>')
    elif row.get("missing_numbers"):
        parts.append('<p><strong>No matching value found for ' +
                     safe(", ".join(row["missing_numbers"])) + '</strong></p>')
    if row.get("validation_note") and verdict != "unresolved" and not row.get("range_evidence"):
        parts.append('<p>' + safe(row["validation_note"]) + '</p>')
    if verdict == "needs_full_text":
        parts.append('<p>Check the full paper before drawing a conclusion.</p>')
    if verdict == "not_supported":
        parts.append('<p>Review the cited passage and its context before revising the claim.</p>')
    parts.append('<details><summary>Reference and review details</summary><p>' +
                 safe(row.get("reference")) + '</p>')
    for n, (review, evidence, receipt) in enumerate(zip(
            (row, row.get("second_pass") or {}), checked,
            (row.get("execution"), row.get("second_execution"))), 1):
        if receipt:
            label = safe(review["relation"].replace("_", " "))
            if review.get("uncertain"):
                label += " · uncertain"
            parts.append(f'<b>AI review {n} · {label}</b><p>{safe(review["reason"])}</p>')
            if evidence.get("quote_verified"):
                parts.append('<p>“' + safe(evidence["quote"]) + '”</p>')
    for context in dict.fromkeys(x.get("source_excerpt") for x, receipt in zip(checked, receipts) if receipt):
        if context:
            parts.append('<b>Source context</b><p>' + safe(context) + '</p>')
    if row.get("human_notes") or row.get("human_verdict"):
        parts.append('<b>Human review</b><p>' + safe(row.get("human_verdict")) +
                     ' ' + safe(row.get("human_notes")) + '</p>')
    return "".join(parts) + '</details></article>'


def write_view(report, destination):
    if destination.suffix.lower() != ".html":
        raise ValueError("Choose a new .html file for the evidence view.")
    rows = json.loads(report.read_text(encoding="utf-8"))["rows"]
    supported = sum(r["verdict"] == "supported" for r in rows)
    priority = list(LABELS)
    urgent = ["Check for overstatement", "Reviewers disagree", "No clear supporting passage"]
    ordered = sorted(rows, key=lambda r: (priority.index(r["verdict"]),
                     urgent.index(headline(r)) if headline(r) in urgent else len(urgent), headline(r)))
    cards = [card(row, i) for i, row in enumerate(ordered, 1)]
    links = []
    groups = {}
    for index, row in enumerate(ordered, 1):
        groups.setdefault(headline(row), []).append(index)
    for label, indices in groups.items():
        links.append(f'<a href="#pair-{indices[0]}">{label} · {len(indices)}</a>')
    nav = '<nav aria-label="Jump to results">' + ''.join(links) + '</nav>'
    intro = (f'<p><strong>{len(rows) - supported} to check</strong> &nbsp;·&nbsp; '
             f'{supported} supported &nbsp;·&nbsp; {len(rows)} claim–reference pairs</p>'
             '<p>Read each sentence alongside its evidence. AI reviewers can miss context. '
             'Keep the original exports and record your decisions in a copy of the CSV.</p>' + nav + '</header>')
    with destination.open("x", encoding="utf-8") as file:
        file.write(HEAD + intro + "".join(cards) + "</main></html>")
