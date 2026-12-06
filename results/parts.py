"""
Detailed score sheets: a section (e.g. Conventional College) whose teachers type many small parts — ass_1 … ass_10,
note, midTm, midCBT, exam, exCBT — instead of the report columns themselves.

Each part feeds one report column of the section's marking (Cont Ass, MidTm, Exam…). A column is worked out as
    (marks got in its parts) ÷ (its parts' maximum) × (the column's own maximum)
so Cont Ass = (ass_1…ass_10) ÷ 100 × 10, MidTm = (note + midTm + midCBT) ÷ 60 × 20, Exam = exam + exCBT (70 of 70) —
as the Conventional College's report sheets work them out (checked subject by subject against them).
The report columns are stored as usual, so totals, grades, positions, broadsheets and every report keep working.
"""
from collections import OrderedDict


class PartsError(ValueError):
    pass


def _part(key, top, column, cbt=''):
    return {'key': key, 'label': key, 'max': top, 'column': column, 'cbt': cbt}


# The Conventional College score sheet, in the order of its columns (230 marks in all)
CONVENTIONAL = {
    'columns': {'ca1': ('Cont Ass', 10), 'ca2': ('MidTm', 20), 'ca3': ('', 0), 'essay': ('Essay', 0),
                'exam': ('Exam', 70)},
    'parts': ([_part(f'ass_{i}', 10, 'ca1') for i in range(1, 6)]
              + [_part('note', 20, 'ca2'), _part('midTm', 20, 'ca2'), _part('midCBT', 20, 'ca2', 'CA1')]
              + [_part(f'ass_{i}', 10, 'ca1') for i in range(6, 11)]
              + [_part('exam', 40, 'exam'), _part('exCBT', 30, 'exam', 'EXAM')]),
}

CBT_TYPES = (('', '—'), ('CA1', 'CBT first CA'), ('CA2', 'CBT second CA'), ('EXAM', 'CBT exam'))


def of(scheme):
    """The scheme's parts ([] when teachers type the report columns)."""
    return list(getattr(scheme, 'parts', None) or [])


def raw_max(scheme):
    return sum(p['max'] for p in of(scheme))


def groups(scheme):
    """{column: [parts]} in column order."""
    out = OrderedDict()
    for p in of(scheme):
        out.setdefault(p['column'], []).append(p)
    return out


def clean(rows, scheme):
    """Check parts posted from the settings page against the scheme's columns: [{key, label, max, column, cbt}]."""
    active = {k: getattr(scheme, f'{k}_label') for k in scheme.COLUMNS if getattr(scheme, f'{k}_max')}
    out, seen, cbt_seen = [], set(), set()
    for r in rows:
        label = (r.get('label') or '').strip()[:16]
        if not label:
            continue
        key = ''.join(ch if ch.isalnum() or ch == '_' else '_' for ch in label)
        try:
            top = int(r.get('max') or 0)
        except (TypeError, ValueError):
            raise PartsError(f'{label}: the marks must be a whole number.')
        if not 1 <= top <= 100:
            raise PartsError(f'{label}: give it 1 to 100 marks.')
        if key.lower() in seen:
            raise PartsError(f'Two parts are called {label}.')
        if r.get('column') not in active:
            raise PartsError(f'{label}: choose the report column it counts towards.')
        cbt = r.get('cbt') if r.get('cbt') in dict(CBT_TYPES) else ''
        if cbt and cbt in cbt_seen:
            raise PartsError('Each kind of CBT can fill only one part.')
        if cbt:
            cbt_seen.add(cbt)
        seen.add(key.lower())
        out.append({'key': key, 'label': label, 'max': top, 'column': r['column'], 'cbt': cbt})
    if out:
        missing = [label for k, label in active.items() if not any(p['column'] == k for p in out)]
        if missing:
            raise PartsError('Every report column needs at least one part: ' + ', '.join(missing) + ' has none.')
    return out


def number(raw, top, label):
    """A typed part mark: None when left empty."""
    if raw in (None, ''):
        return None
    try:
        v = float(str(raw).strip().replace(',', '.'))
    except ValueError:
        raise PartsError(f'{label}: "{raw}" is not a number.')
    if v < 0 or v > top:
        raise PartsError(f'{label} is out of {top} (got {raw}).')
    return int(v) if v == int(v) else v


def fold(tr, scheme):
    """Work out the report columns of a TermResult from its parts (nothing changes when it has none)."""
    if not of(scheme) or tr.parts is None:
        return tr
    got = tr.parts or {}
    for col in scheme.COLUMNS:
        top = getattr(scheme, f'{col}_max')
        mine = [p for p in of(scheme) if p['column'] == col]
        if not top or not mine:
            setattr(tr, f'{col}_score', 0)
            continue
        out_of = sum(p['max'] for p in mine)
        marks = sum(float(got.get(p['key']) or 0) for p in mine)
        setattr(tr, f'{col}_score', round(marks / out_of * top, 2) if out_of else 0)
    return tr


def raw_total(tr, scheme):
    """The sheet's own total (out of 230 for Conventional College)."""
    got = tr.parts or {}
    return sum(float(got.get(p['key']) or 0) for p in of(scheme))


def column_absent(tr, scheme, col):
    """True when a column has parts and none of them was ever typed (shown as ABS on the report)."""
    mine = [p for p in of(scheme) if p['column'] == col]
    if not mine or tr.parts is None:
        return False
    return all((tr.parts or {}).get(p['key']) in (None, '') for p in mine)


def cells(tr, scheme):
    """[mark or ''] for each part, for printing."""
    got = tr.parts or {}
    out = []
    for p in of(scheme):
        v = got.get(p['key'])
        out.append('' if v is None else (int(v) if float(v) == int(float(v)) else v))
    return out


def entry_columns(scheme):
    """The columns a teacher types: the parts on a detailed sheet, else the report columns ({key, field, label, max})."""
    if of(scheme):
        return [{'key': p['key'], 'field': 'part:' + p['key'], 'label': p['label'], 'max': p['max'], 'part': True}
                for p in of(scheme)]
    return scheme.columns


def apply_typed(tr, scheme, scores):
    """Put typed marks ({field: mark}) on a TermResult: parts on a detailed sheet (then worked out), else columns."""
    if of(scheme):
        typed = {p['key']: scores.get('part:' + p['key']) for p in of(scheme)}
        if tr.parts is not None or any(v is not None for v in typed.values()):
            tr.parts = typed
            fold(tr, scheme)
        return tr
    for col in scheme.COLUMNS:
        setattr(tr, f'{col}_score', scores.get(f'{col}_score', 0))
    return tr


def refold(campus, term):
    """Work the report columns out again for a section's results this term (after its parts or columns change)."""
    from .models import AssessmentScheme, TermResult
    if term is None:
        return 0
    n = 0
    rows = TermResult.objects.filter(term=term, class_assigned__in=campus.classes.all(), parts__isnull=False,
                                     is_not_offering=False).select_related('class_assigned')
    for tr in rows:
        scheme = AssessmentScheme.for_class(tr.class_assigned, campus.tenant)
        if of(scheme):
            fold(tr, scheme)
            tr.save()
            n += 1
    return n
