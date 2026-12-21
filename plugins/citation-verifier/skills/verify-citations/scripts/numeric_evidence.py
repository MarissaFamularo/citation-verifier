"""Conservative numeric compatibility, not endpoint/population attribution.

No implicit tolerance: exact values stay exact. Explicit approximate integers
use their written rounding precision, capped at two significant digits. 'Nearly'
and 'almost' additionally require the source value to be below the claim.
"""
import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP

NUMBER = re.compile(r'(?<![\w.])(?:[-+]\s*)?\d{1,3}(?:[, ]\d{3})+(?:\.\d+)?(?!\d)|(?<![\w.])(?:[-+]\s*)?\d+(?:\.\d+)?')
UNIT = re.compile(r'\s*(%|percent(?:age)?\b|per\s+cent\b|(?:mg|g|kg)\s*/\s*(?:day|d)\b|participants?\b|individuals?\b|people\b|persons?\b|veterans?\b)', re.I)
QUALIFIER = re.compile(r'(>=|<=|>|<|≥|≤|more than|greater than|over|at least|less than|under|at most|no more than|nearly|almost|approximately|about|around)\s*$', re.I)
OPS = {'>': 'gt', 'over': 'gt', 'more than': 'gt', 'greater than': 'gt',
       '>=': 'ge', '≥': 'ge', 'at least': 'ge', '<': 'lt', 'less than': 'lt',
       'under': 'lt', '<=': 'le', '≤': 'le', 'at most': 'le', 'no more than': 'le',
       'nearly': 'nearly', 'almost': 'nearly', 'approximately': 'approx',
       'about': 'approx', 'around': 'approx'}

def normalize(text):
    text = unicodedata.normalize('NFKC', str(text))
    # An ASCII hyphen between numeric endpoints is a range separator, not a
    # unary sign. Distinguish it before normalizing genuine Unicode minus signs.
    text = re.sub(r'(?<=[\d%])([ \t]*)-(?=[ \t]*\d)', r'\1–', text)
    text = text.replace('−', '-')
    return re.sub(r'(?<=\d)·(?=\d)', '.', text)

def unit_name(unit):
    unit = re.sub(r'\s+', '', unit.lower())
    if unit in ('%', 'percent', 'percentage'): return '%'
    if unit in ('participants','participant','individuals','individual','people','persons','person','veterans','veteran'): return 'persons'
    return unit.replace('/day', '/d')

def percent_table(text, start, end):
    # Only a point estimate immediately followed by an SE in a percent(SE)
    # table. Never infer a percent from an arbitrary nearby bare number.
    heads = list(re.finditer(r'\bTABLE\s+\d+', text[:start], re.I))
    if not heads: return False
    prefix = text[heads[-1].end():start]
    return (len(prefix) <= 3000 and re.search(r'%\s*\(SE\)', prefix, re.I) is not None
            and re.match(r'\s*\(\d+(?:\.\d+)?\)', text[end:]) is not None)

RANGE_PERCENT = re.compile(r'\s*(?:[–—]|to\b)\s*\d+(?:\.\d+)?\s*(?:%|percent\b)', re.I)
EXTRA_UNIT = re.compile(r'\s*(years?|decades?|months?|days?|mm\s*Hg)\b', re.I)

def tokens(text, *, source=False, legacy=False):
    text = normalize(text)
    for m in NUMBER.finditer(text):
        raw = m[0]
        value = Decimal(re.sub(r'[,\s]', '', raw))
        suffix = UNIT.match(text[m.end():]); unit = unit_name(suffix[1]) if suffix else None
        if unit == 'persons' and re.match(r'[-\s]+(?:years?|months?|days?)\b', text[m.end()+suffix.end():], re.I):
            unit = 'person_time'
        unit_origin = 'explicit' if suffix else None
        if not legacy and not unit and RANGE_PERCENT.match(text, m.end()):
            unit, unit_origin = '%', 'percentage_range'
        duration = None if legacy or unit else EXTRA_UNIT.match(text[m.end():])
        if duration:
            raw += duration[0]
            unit = unit_name(duration[1]).rstrip('s')
            unit_origin = 'explicit'
            if unit == 'decade':
                unit, value, unit_origin = 'year', value * 10, 'decade_to_year'
        if source and unit is None and percent_table(text, m.start(), m.end()):
            unit, unit_origin = '%', 'percent_SE_table'
        qualifier = QUALIFIER.search(text[max(0,m.start()-25):m.start()])
        op = OPS[qualifier[1].lower()] if qualifier else 'eq'
        if qualifier and re.search(r'\b(?:not|never)\s*$', text[max(0,m.start()-25):m.start()][:qualifier.start()], re.I):
            op = 'negated_bound'
        yield {'token': raw + ('%' if unit=='%' and unit_origin in ('explicit','percentage_range') else ''),
               'value':value, 'unit':unit, 'op':op, 'span':[m.start(),m.end() + (duration.end() if duration else 0)], 'unit_origin':unit_origin}

def compatible(claim, candidate):
    a,b=claim['value'],candidate['value'];op=claim['op']
    # Unitless exact numeric presence is retained, but explicit units must match.
    if claim['unit'] != candidate['unit']: return None
    if candidate['op'] != 'eq':
        # Avoid treating a source bound as an exact observation.
        return 'same_bound' if op==candidate['op'] and a==b else None
    if op=='eq':
        if a != b: return None
        if 'decade_to_year' in (claim['unit_origin'],candidate['unit_origin']): return 'decade_to_year'
        return 'exact_normalized'
    if op in ('gt','ge','lt','le'):
        if claim['unit'] is None: return None
        return 'explicit_inequality' if {'gt':b>a,'ge':b>=a,'lt':b<a,'le':b<=a}[op] else None
    if op in ('nearly','approx'):
        # Restrict rounding to positive, explicitly identified person counts.
        # No tolerance for risks, percentages, doses, decimals, or bare numbers.
        clean=claim['token'].replace(',','').replace(' ','')
        if claim['unit']!='persons' or not clean.isdigit() or a<=0 or b<0 or b!=b.to_integral_value(): return None
        trailing=len(clean)-len(clean.rstrip('0'))
        precision=min(trailing,max(0,len(clean)-2))
        quantum=Decimal(10)**precision
        rounded=(b/quantum).quantize(Decimal(1),rounding=ROUND_HALF_UP)*quantum
        if rounded==a and (op!='nearly' or b<a): return 'explicit_count_rounding'
    return None

def numeric_checks(sentence, corpus, *, legacy=False):
    sentence=re.sub(r'\[[\d\s,;–—-]+\]|\^\{[^}]+\}', '', sentence)
    candidates=list(tokens(corpus,source=True,legacy=legacy));checks=[]
    for claim in tokens(sentence,legacy=legacy):
        raw=claim['token'];a=claim['value']
        # Preserve the old filter for small bare integers and year-like values.
        if raw.isdigit() and claim['op']=='eq' and claim['unit'] is None and (a<=12 or 1900<=a<=2100): continue
        match=None
        for candidate in candidates:
            method=compatible(claim,candidate)
            if method:
                match={'source_token':candidate['token'],'source_value':str(candidate['value']),
                       'source_span':candidate['span'],'unit_origin':candidate['unit_origin'],'method':method};break
        checks.append({'claim_token':raw,'claim_value':str(a),'unit':claim['unit'],'operator':claim['op'],'match':match})
    return checks

def missing_numbers(sentence, corpus, *, legacy=False):
    return list(dict.fromkeys(x['claim_token'] for x in numeric_checks(sentence,corpus,legacy=legacy) if x['match'] is None))


def range_evidence(rows):
    """Show complementary quoted percentages without inferring common endpoints."""
    groups = {}
    for row in rows:
        if (row.get('verdict') != 'flagged' or not row.get('second_pass_blind')
                or not row.get('source_sha256') or row.get('relation') != 'supports'
                or row.get('second_pass', {}).get('relation') != 'supports'
                or not row.get('quote_verified') or not row.get('second_pass_validation', {}).get('quote_verified')):
            continue
        sentence = row['sentence']
        if not re.search(r'\d+(?:\.\d+)?\s*%?\s*(?:[–—-]|to\b)\s*\d+(?:\.\d+)?\s*%', sentence, re.I):
            continue
        checks = row['numeric_checks']
        if len(checks) != 2 or any(c['unit'] != '%' or c['operator'] != 'eq' for c in checks):
            continue
        quotes = [row['quote'], row['second_pass_validation']['quote']]
        found = [c['claim_token'] for c in checks if c['match']
                 and all(not missing_numbers(c['claim_token'], q) for q in quotes)]
        if len(found) == 1:
            groups.setdefault(sentence, []).append((row, found[0]))
    result = {}
    for entries in groups.values():
        if len(entries) != 2:
            continue
        (a, low), (b, high) = entries
        if low != high and a['source_sha256'] != b['source_sha256']:
            result[a['id']] = result[b['id']] = {a['id']: low, b['id']: high}
    return result
