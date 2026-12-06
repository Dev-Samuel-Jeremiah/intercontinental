"""
Bring a section's scores over from its old software: the cumulative score sheets it prints (one page per learner:
the learner's name, the class and term, then a row per subject with ass_1 … exCBT and the total) are read as PDFs.

Reading: `pdftotext -bbox` gives every word and where it sits on the page. The column headings (written over two
or three lines in narrow columns: "ass_" / "1" / "(10)") give each column's left edge, so every mark lands in its
own column even where cells are blank; each subject's marks must add up to its printed total, and the subject totals
to the page's TOTAL SCORES, so a misread never goes in unnoticed.

Matching: each page's name is matched to a learner of the chosen class (exact, then the same names in any order,
then a close spelling for the office to confirm), and each subject to the class's subjects the same way.
"""
import difflib
import html
import re
import subprocess
import tempfile
from collections import defaultdict
from decimal import Decimal

PDFTOTEXT = '/usr/bin/pdftotext'
_WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>', re.S)
_PAGE = re.compile(r'<page [^>]*>(.*?)</page>', re.S)
_HEAD = re.compile(r'^(.+?)\((\d+)\)?$')


class ImportError_(ValueError):
    pass


def norm(text):
    return ' '.join(re.sub(r'[^A-Z0-9 ]+', ' ', (text or '').upper()).split())


def _number(text):
    t = text.strip().replace(',', '').replace('O', '0')
    if not re.fullmatch(r'\d+(\.\d+)?', t):
        return None
    v = Decimal(t)
    return int(v) if v == int(v) else float(v)


def read_words(pdf_bytes):
    """[[(x0, y0, x1, y1, text)] per page]."""
    with tempfile.NamedTemporaryFile(suffix='.pdf') as f:
        f.write(pdf_bytes)
        f.flush()
        try:
            out = subprocess.run([PDFTOTEXT, '-bbox', '-q', f.name, '-'], capture_output=True, timeout=120,
                                 check=True).stdout.decode('utf-8', 'replace')
        except (OSError, subprocess.SubprocessError):
            raise ImportError_("That PDF could not be read. Upload the score sheets as the old software printed "
                               "them (a PDF with text, not a photo or scan).")
    pages = []
    for body in _PAGE.findall(out):
        pages.append([(float(a), float(b), float(c), float(d), html.unescape(t).strip())
                      for a, b, c, d, t in _WORD.findall(body)])
    return pages


def _lines(words):
    """Words grouped into lines (by their top), top to bottom."""
    rows = defaultdict(list)
    for w in words:
        rows[round(w[1])].append(w)
    merged = []
    for y in sorted(rows):
        if merged and y - merged[-1][0] <= 2:
            merged[-1][1].extend(rows[y])
        else:
            merged.append([y, list(rows[y])])
    return [(y, sorted(ws, key=lambda w: w[0])) for y, ws in merged]


def read_page(words):
    """One learner's sheet: {'name', 'class_line', 'average', 'total', 'columns', 'rows', 'problems'} — or None
    for a page that is not a score sheet."""
    subject = next((w for w in words if w[4].lower() == 'subject'), None)
    if subject is None:
        return None
    left_of_marks = subject[0]
    # learners' row numbers (SN): numbers left of the subject names, below the heading
    anchors = sorted([w for w in words if w[2] <= left_of_marks + 1 and w[1] > subject[1] + 8 and w[4].isdigit()],
                     key=lambda w: w[1])
    if not anchors:
        return None
    first_row_top = anchors[0][1]
    # the column headings: every word right of "Subject" between the top of the heading and the first row
    heading = [w for w in words if w[0] > subject[2] + 20 and subject[1] - 30 <= w[1] < first_row_top - 1]
    starts = []
    for w in sorted(heading, key=lambda w: w[0]):
        if starts and w[0] - starts[-1][-1][0] <= 6:
            starts[-1].append(w)
        else:
            starts.append([w])
    columns = []
    for group in starts:
        text = ''.join(w[4] for w in sorted(group, key=lambda w: (round(w[1]), w[0])))
        m = _HEAD.match(text.replace(' ', ''))
        columns.append({'x': min(w[0] for w in group), 'label': m.group(1) if m else text,
                        'max': int(m.group(2)) if m and m.group(2) else None})
    if len(columns) < 2:
        return None
    edges = [c['x'] for c in columns] + [10 ** 6]
    marks_left = columns[0]['x'] - 2
    total_col = len(columns) - 1 if norm(columns[-1]['label']).startswith('TOT') else None

    # the page's own lines above the table: school, learner, class & term, and the averages
    above = [ws for y, ws in _lines([w for w in words if w[1] < subject[1] - 30])]
    texts = [' '.join(w[4] for w in ws) for ws in above]
    avg_i = next((i for i, t in enumerate(texts) if 'AVERAGE' in t.upper()), None)
    head = texts[:avg_i] if avg_i is not None else texts
    name = head[1] if len(head) >= 3 else (head[-2] if len(head) >= 2 else '')
    class_line = head[2] if len(head) >= 3 else (head[-1] if head else '')
    average = total = None
    if avg_i is not None:
        nums = [_number(x) for x in re.findall(r'[\d.,]+', texts[avg_i])]
        nums = [n for n in nums if n is not None]
        if nums:
            average = nums[0]
            total = nums[-1] if len(nums) > 1 else None

    rows, problems = [], []
    body = [w for w in words if w[1] >= first_row_top - 2]
    centres = [(a[1] + a[3]) / 2 for a in anchors]
    names = defaultdict(list)
    for w in body:
        if left_of_marks - 1 <= w[0] and w[2] <= marks_left:
            yc = (w[1] + w[3]) / 2
            i = min(range(len(anchors)), key=lambda k: abs(centres[k] - yc))
            names[i].append(w)
    for i, a in enumerate(anchors):
        yc = centres[i]
        cells = [None] * len(columns)
        for w in body:
            if w[0] < marks_left or abs((w[1] + w[3]) / 2 - yc) > 3:
                continue
            x = (w[0] + w[2]) / 2
            col = next(k for k in range(len(columns)) if edges[k] - 3 <= x < edges[k + 1] - 3)
            v = _number(w[4])
            if v is None:
                problems.append(f'Row {a[4]}: "{w[4]}" is not a mark.')
            cells[col] = v
        subject_name = ' '.join(w[4] for w in sorted(names.get(i, []), key=lambda w: (round(w[1]), w[0])))
        marks = {columns[k]['label']: cells[k] for k in range(len(columns)) if k != total_col}
        row = {'sn': a[4], 'subject': subject_name, 'marks': marks,
               'total': cells[total_col] if total_col is not None else None}
        got = sum(v for v in marks.values() if v is not None)
        if row['total'] is not None and abs(got - row['total']) > 0.01:
            problems.append(f'{subject_name}: the marks add up to {got:g} but the sheet says {row["total"]:g}.')
        for k, c in enumerate(columns):
            if k != total_col and c['max'] and cells[k] is not None and cells[k] > c['max']:
                problems.append(f'{subject_name}: {c["label"]} is {cells[k]:g}, more than {c["max"]}.')
        rows.append(row)
    if total is not None and rows and all(r['total'] is not None for r in rows):
        added = sum(r['total'] for r in rows)
        if abs(added - total) > 0.01:
            problems.append(f'The subject totals add up to {added:g} but the sheet says TOTAL SCORES {total:g}.')
    return {'name': name, 'class_line': class_line, 'average': average, 'total': total,
            'columns': [{'label': c['label'], 'max': c['max']} for k, c in enumerate(columns) if k != total_col],
            'rows': rows, 'problems': problems}


def read_pdf(pdf_bytes):
    """Every learner's sheet in a PDF (a page without a name heading continues the learner before it)."""
    sheets = []
    for words in read_words(pdf_bytes):
        sheet = read_page(words)
        if sheet is None:
            continue
        if sheets and not sheet['name'] and sheet['average'] is None:
            sheets[-1]['rows'] += sheet['rows']
            sheets[-1]['problems'] += sheet['problems']
            continue
        sheets.append(sheet)
    if not sheets:
        raise ImportError_('No score sheets were found in that PDF — upload the cumulative score sheets '
                           '(a page per learner with the subjects and their marks).')
    return sheets


# ─────────────────────────────────────────────────────────────────────────────
# Matching names
# ─────────────────────────────────────────────────────────────────────────────

def best_match(text, choices):
    """(choice, how) — how is 'exact', 'order' (the same names in another order), 'close' (a near spelling, to
    confirm) or None."""
    n = norm(text)
    if not n:
        return None, None
    by_norm = {norm(label): key for key, label in choices}
    if n in by_norm:
        return by_norm[n], 'exact'
    tokens = frozenset(n.split())
    same = [key for key, label in choices if frozenset(norm(label).split()) == tokens]
    if len(same) == 1:
        return same[0], 'order'
    scored = sorted(((difflib.SequenceMatcher(None, n, norm(label)).ratio(), key) for key, label in choices),
                    reverse=True)
    if scored and scored[0][0] >= 0.85 and (len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.04):
        return scored[0][1], 'close'
    return None, None


def match_columns(columns, parts):
    """{sheet column label: part key} and the sheet's columns the section's score sheet does not have."""
    keys = {norm(p['key']).replace(' ', ''): p['key'] for p in parts}
    keys.update({norm(p['label']).replace(' ', ''): p['key'] for p in parts})
    out, unknown = {}, []
    for c in columns:
        k = keys.get(norm(c['label']).replace(' ', ''))
        if k:
            out[c['label']] = k
        else:
            unknown.append(c['label'])
    return out, unknown
