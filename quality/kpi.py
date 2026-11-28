"""
Key performance indicators: what quality assurance rates teachers on each term (punctuality, dressing, classroom
management…), each with what it looks for and its weight. Published so every teacher knows what they are
appraised for; a new appraisal cycle takes its criteria from them.
"""
import os

from .models import DEFAULT_KPIS, KPIFramework


class KPIError(ValueError):
    pass


def current(tenant):
    return KPIFramework.objects.filter(tenant=tenant).order_by('-updated_at').first()


def published(tenant):
    k = current(tenant)
    return k if k and k.published else None


def starter(tenant):
    return KPIFramework(tenant=tenant, items=[{'name': n, 'description': d, 'weight': w} for n, d, w in DEFAULT_KPIS])


def may_edit(user):
    from users.views_profile import can_manage
    staff = getattr(user, 'staff', None) if getattr(user, 'is_authenticated', False) else None
    return can_manage(user) or (staff is not None and staff.role == 'QA')


def save(k, data, files, user):
    names, descs, weights = data.getlist('name'), data.getlist('description'), data.getlist('weight')
    items = []
    for i, name in enumerate(names):
        name = (name or '').strip()[:100]
        if not name:
            continue
        try:
            weight = max(0, min(100, int(weights[i] if i < len(weights) else 0)))
        except ValueError:
            raise KPIError(f'Give "{name}" a weight as a whole number.')
        items.append({'name': name, 'description': (descs[i] if i < len(descs) else '').strip()[:300],
                      'weight': weight})
    if len(items) < 2:
        raise KPIError('List at least two KPIs.')
    if len({i['name'].lower() for i in items}) != len(items):
        raise KPIError('Each KPI needs its own name.')
    k.items = items
    k.title = (data.get('title') or '').strip()[:160] or 'Teacher key performance indicators'
    k.notes = (data.get('notes') or '').strip()
    from academics.models import Term
    k.term = Term.objects.filter(pk=data.get('term') or 0).first()
    k.published = bool(data.get('published'))
    doc = files.get('document') if files else None
    if doc:
        if os.path.splitext(doc.name)[1].lower() not in ('.pdf', '.doc', '.docx', '.xls', '.xlsx', '.jpg', '.png'):
            raise KPIError('Attach the KPI document as PDF, Word, Excel or a photo.')
        if doc.size > 10 * 1024 * 1024:
            raise KPIError('The document is larger than 10 MB.')
        k.document, k.document_name = doc, doc.name[:160]
    if data.get('drop_document') and k.document:
        k.document.delete(save=False)
        k.document, k.document_name = None, ''
    k.updated_by = user
    k.save()
    return k


def as_criteria_text(k):
    """For a new appraisal cycle: one 'Name: weight' per line."""
    return '\n'.join(f"{i['name']}: {i['weight']}" for i in (k.items if k else []))


def descriptions(tenant):
    k = published(tenant)
    return {i['name']: i.get('description', '') for i in (k.items if k else [])}
