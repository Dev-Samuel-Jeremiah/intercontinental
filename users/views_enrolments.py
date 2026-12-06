"""The section switch for a child in two sections, and linking / unlinking their records."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import enrolments
from .models import Student
from .views_profile import can_manage


def _back(request, default='dashboard:router'):
    nxt = request.POST.get('next') or request.META.get('HTTP_REFERER') or ''
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()},
                                               require_https=request.is_secure()):
        return redirect(nxt)
    return redirect(default)


@login_required
@require_POST
def switch(request):
    """A child switches to another of their sections."""
    if not getattr(request.user, 'is_student', False):
        return _back(request)
    own = request.user.student
    chosen = enrolments.pick(own, request.POST.get('student')) if own else None
    if chosen is None:
        messages.error(request, 'Choose one of your own sections.')
        return _back(request)
    request.session[enrolments.SESSION_KEY] = chosen.pk
    messages.success(request, f'Now showing {enrolments.label(chosen)}.')
    return _back(request)


@login_required
@require_POST
def unlink(request, pk):
    if not can_manage(request.user):
        messages.error(request, 'Only the school office can change this.')
        return _back(request)
    student = get_object_or_404(Student, pk=pk)
    enrolments.unlink(student)
    messages.success(request, f'{student.full_name} ({student.admission_number}) is no longer linked to another section.')
    return _back(request)


@login_required
def linked(request):
    """Every child linked across sections: each record's admission number, class and section, with search."""
    from django.db.models import Prefetch
    from django.http import JsonResponse
    from django.shortcuts import render
    from results.sections import section_of
    from saas_admin.models import Campus
    from .models import Class
    from .views_profile import can_view
    if not can_view(request.user):
        messages.error(request, 'Only staff can see linked records.')
        return redirect('dashboard:router')
    mains = (Student.objects.filter(linked_records__isnull=False).distinct().select_related('class_assigned')
             .prefetch_related(Prefetch('linked_records', queryset=Student.objects.select_related('class_assigned')
                                        .order_by('pk')))
             .order_by('full_name'))
    rows = []
    for m in mains:
        records = [m] + list(m.linked_records.all())
        items = []
        for r in records:
            sec = section_of(r.class_assigned) if r.class_assigned_id else None
            items.append({'student': r, 'section': sec, 'main': r.pk == m.pk})
        rows.append({'child': m, 'records': items,
                     'text': ' '.join(f"{i['student'].full_name} {i['student'].admission_number} "
                                      f"{i['student'].class_assigned.name if i['student'].class_assigned_id else ''}"
                                      for i in items).upper(),
                     'sections': {i['section'].pk for i in items if i['section']},
                     'classes': {i['student'].class_assigned_id for i in items}})
    if request.GET.get('suggest') is not None:
        typed = ' '.join((request.GET.get('suggest') or '').upper().split())
        out, seen = [], set()
        if len(typed) >= 2:
            for row in rows:
                for i in row['records']:
                    st = i['student']
                    cls = st.class_assigned.name if st.class_assigned_id else ''
                    for value, kind in ((st.full_name, 'name'), (st.admission_number, 'admission no.'), (cls, 'class')):
                        v = (value or '').strip()
                        if v and v.upper() not in seen and (v.upper().startswith(typed) or f' {typed}' in f' {v.upper()}'):
                            seen.add(v.upper())
                            out.append({'value': v, 'kind': kind,
                                        'hint': f'{st.admission_number} · {cls}' if kind == 'name' else ''})
                    if len(out) >= 8:
                        break
                if len(out) >= 8:
                    break
        return JsonResponse({'items': out})
    sections = list(Campus.objects.filter(tenant=request.tenant).order_by('name'))
    section_counts = {s.pk: sum(1 for r in rows if s.pk in r['sections']) for s in sections}
    total = len(rows)
    q = ' '.join((request.GET.get('q') or '').upper().split())[:80]
    sec = int(request.GET['section']) if str(request.GET.get('section') or '').isdigit() else None
    cls = int(request.GET['class']) if str(request.GET.get('class') or '').isdigit() else None
    if sec:
        rows = [r for r in rows if sec in r['sections']]
    if cls:
        rows = [r for r in rows if cls in r['classes']]
    if q:
        rows = [r for r in rows if all(w in r['text'] for w in q.split())]
    class_ids = {c for r in rows for c in r['classes'] if c} | ({cls} if cls else set())
    per = int(request.GET.get('per')) if request.GET.get('per') in ('25', '50', '100') else 25
    return render(request, 'students/linked.html', {
        'rows': rows, 'total': total, 'q': q, 'per': per, 'section_id': sec, 'class_id': cls,
        'sections': [(s, section_counts[s.pk]) for s in sections if section_counts[s.pk]],
        'classes': Class.objects.filter(pk__in=class_ids).order_by('name'), 'can_manage': can_manage(request.user),
    })
