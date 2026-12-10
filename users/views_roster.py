"""
users/views_roster.py
─────────────────────
Class arms, sports houses, bulk edits, duplicate records, printable
registers and passport photos.
"""
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from academics.utils import get_active_term

from . import roster
from .models import (ENROLLED_STATUSES, STATUS_OPTIONS, TERM_OPTIONS, Class, House, HousePoint,
                     Staff, Student)
from .views_profile import can_manage, can_view


def _deny(request, what):
    messages.error(request, f'Only a school administrator can {what}.')
    return redirect('dashboard:router')


# ─────────────────────────────────────────────────────────────────────────────
# Class arms
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def class_arms(request):
    if not can_manage(request.user):
        return _deny(request, 'set up class arms')
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'add':
                cls = roster.add_class(request.tenant, request.POST.get('name'))
                messages.success(request, f'{cls.name} created.')
            elif action == 'edit':
                cls = get_object_or_404(Class, pk=request.POST.get('class_id'))
                old = roster.edit_class(cls, request.POST.get('name'), request.POST.get('level'),
                                        request.POST.get('arm'))
                messages.success(request, f'{old} is now {cls.name}.' if old != cls.name else f'{cls.name} saved.')
            elif action == 'delete':
                name = roster.delete_class(get_object_or_404(Class, pk=request.POST.get('class_id')))
                messages.success(request, f'{name} deleted.')
            elif action == 'arms':
                created, existing = roster.create_arms(request.tenant, request.POST.get('level'),
                                                       request.POST.get('arms'))
                bits = []
                if created:
                    bits.append('created ' + ', '.join(c.name for c in created))
                if existing:
                    bits.append('already there: ' + ', '.join(c.name for c in existing))
                messages.success(request, ('; '.join(bits) or 'Nothing to do') + '.')
            elif action == 'fill':
                n = roster.fill_levels(request.tenant)
                messages.success(request, f'Level worked out for {n} class(es) from their names.'
                                 if n else 'Every class already has a level.')
            elif action == 'update':
                cls = get_object_or_404(Class, pk=request.POST.get('class_id'))
                if 'level' in request.POST or 'arm' in request.POST:
                    level = ' '.join((request.POST.get('level') or '').split())
                    arm = ' '.join((request.POST.get('arm') or '').split())
                    roster.check_level_and_arm(level, arm)
                    cls.level, cls.arm = level, arm
                    cls.save(update_fields=['level', 'arm'])
                ids = [i for i in request.POST.getlist('form_teachers') if i.isdigit()]
                cls.form_teachers.set(Staff.objects.filter(tenant=request.tenant, pk__in=ids))
                messages.success(request, f'{cls.name} saved.')
        except roster.RosterError as problem:
            messages.error(request, str(problem))
        return redirect('users:class_arms')
    from .forms import GRADE_CHOICES
    taken = {n.lower() for n in Class.objects.values_list('name', flat=True)}
    return render(request, 'students/class_arms.html', {
        'levels': roster.classes_by_level(request.tenant),
        'suggestions': [n for n, _ in GRADE_CHOICES if n.lower() not in taken],
        'staff': (staff := list(Staff.objects.order_by('full_name').only('id', 'full_name'))),
        'staff_count': len(staff),
        'unlevelled': Class.objects.filter(level='').count(),
    })


# ─────────────────────────────────────────────────────────────────────────────
# Houses
# ─────────────────────────────────────────────────────────────────────────────

def _period(request):
    choice = request.GET.get('period') or 'term'
    term = get_active_term()
    if choice == 'term' and term and term.start_date:
        return choice, term.start_date, term.end_date
    if choice == 'month':
        today = timezone.localdate()
        return choice, today.replace(day=1), today
    return 'all', None, None


@login_required
def houses(request):
    if not can_view(request.user):
        return _deny(request, 'see houses')
    manage = can_manage(request.user)
    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'award':
                house = get_object_or_404(House, pk=request.POST.get('house_id'))
                student = Student.objects.filter(pk=request.POST.get('student_id') or 0).first()
                hp = roster.award(house, request.POST.get('points'), request.POST.get('reason'),
                                  request.user, student)
                messages.success(request, f'{hp.points:+d} to {house.name}.')
            elif not manage:
                return _deny(request, 'change houses')
            elif action == 'add':
                name = (request.POST.get('name') or '').strip()[:60]
                if not name:
                    raise roster.RosterError('Give the house a name.')
                if House.objects.filter(name__iexact=name).exists():
                    raise roster.RosterError(f'There is already a house called {name}.')
                House.objects.create(tenant=request.tenant, name=name,
                                     colour=_colour(request.POST.get('colour')),
                                     motto=(request.POST.get('motto') or '').strip()[:160])
                messages.success(request, f'{name} house created.')
            elif action == 'update':
                house = get_object_or_404(House, pk=request.POST.get('house_id'))
                house.colour = _colour(request.POST.get('colour'), house.colour)
                house.motto = (request.POST.get('motto') or '').strip()[:160]
                house.house_master = Staff.objects.filter(pk=request.POST.get('house_master') or 0).first()
                captain = Student.objects.filter(pk=request.POST.get('captain') or 0).first()
                if captain and captain.house_id != house.id:
                    raise roster.RosterError(f'{captain.full_name} is not in {house.name}.')
                house.captain = captain
                house.save()
                messages.success(request, f'{house.name} saved.')
            elif action == 'share':
                n = roster.share_into_houses(request.tenant, request.user)
                messages.success(request, f'{n} student(s) put into houses, keeping them even.'
                                 if n else 'Every student already has a house.')
            elif action == 'undo_point':
                hp = get_object_or_404(HousePoint, pk=request.POST.get('point_id'))
                hp.delete()
                messages.success(request, 'Points entry removed.')
        except roster.RosterError as problem:
            messages.error(request, str(problem))
        return redirect(request.get_full_path())

    period, start, end = _period(request)
    all_houses = House.objects.filter(is_active=True).select_related('house_master', 'captain')
    return render(request, 'students/houses.html', {
        'standings': roster.standings(request.tenant, start, end),
        'houses': all_houses,
        'recent': HousePoint.objects.select_related('house', 'student', 'awarded_by'),
        'period': period, 'can_manage': manage,
        'staff': Staff.objects.order_by('full_name') if manage else [],
        'members': {h.id: list(h.members.filter(status__in=ENROLLED_STATUSES)
                               .order_by('full_name').only('id', 'full_name'))
                    for h in all_houses} if manage else {},
        'unhoused': Student.objects.filter(status__in=ENROLLED_STATUSES, house__isnull=True).count(),
    })


def _colour(raw, fallback='#0a1f44'):
    raw = (raw or '').strip()
    import re
    return raw if re.fullmatch(r'#[0-9a-fA-F]{6}', raw) else fallback


# ─────────────────────────────────────────────────────────────────────────────
# Bulk edit
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def bulk_edit(request):
    if request.method != 'POST':
        return redirect('users:all_students')
    if not can_manage(request.user):
        return _deny(request, 'change many students at once')
    ids = [i for i in request.POST.getlist('student_ids') if i.isdigit()]
    if request.POST.get('bulk_action') == 'merge':
        return redirect(reverse('users:merge_selected') + '?ids=' + ','.join(ids[:20]))
    try:
        changed, skipped = roster.bulk_apply(request.tenant, ids, request.POST.get('bulk_action'),
                                             request.POST.get('bulk_value'), request.user,
                                             request.POST.get('reason') or '')
        messages.success(request, f'{changed} student(s) updated.')
        for line in skipped[:5]:
            messages.warning(request, line)
        if len(skipped) > 5:
            messages.warning(request, f'…and {len(skipped) - 5} more not changed.')
    except roster.RosterError as problem:
        messages.error(request, str(problem))
    back = request.POST.get('next') or reverse('users:all_students')
    return redirect(back if back.startswith('/') and not back.startswith('//') else
                    reverse('users:all_students'))


# ─────────────────────────────────────────────────────────────────────────────
# Duplicates
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def duplicates(request):
    if not can_manage(request.user):
        return _deny(request, 'review duplicate records')
    if request.method == 'POST':
        from django.core.cache import cache
        from . import enrolments
        cache.delete(f'dup-pairs:{request.tenant.pk}')          # the Command Centre's count is worked out again
        if request.POST.get('do') == 'link_many':
            # Ticked pairs: the same child in two sections (e.g. Conventional and Islamiyya)
            done = 0
            for pair in request.POST.getlist('pair')[:500]:
                try:
                    first, second = (int(x) for x in pair.split('-', 1))
                except ValueError:
                    continue
                a, b = Student.objects.filter(pk=first).first(), Student.objects.filter(pk=second).first()
                if a and b:
                    try:
                        enrolments.link(a, b, request.user)
                        done += 1
                    except enrolments.LinkError:
                        pass
            if done:
                messages.success(request, f'{done} child{"ren" if done != 1 else ""} linked: each now signs in once '
                                          'and switches between their sections; parents see each child once.')
            else:
                messages.error(request, 'Tick the pairs that are the same child first.')
            return redirect(request.get_full_path())
        a = get_object_or_404(Student, pk=request.POST.get('first'))
        b = get_object_or_404(Student, pk=request.POST.get('second'))
        if request.POST.get('do') == 'link':
            try:
                main = enrolments.link(a, b, request.user)
                messages.success(request, f'{main.full_name}: one child in two sections — '
                                          + ' and '.join(enrolments.label(r) for r in enrolments.group(main)) + '.')
            except enrolments.LinkError as problem:
                messages.error(request, str(problem))
            return redirect(request.get_full_path())
        roster.dismiss_duplicate(request.tenant, a, b, request.user)
        messages.success(request, f'Marked {a.full_name} and {b.full_name} as different students.')
        return redirect(request.get_full_path())
    include_left = request.GET.get('all') == '1'
    from results.sections import section_of
    pairs = roster.find_duplicates(request.tenant, include_left)
    for p in pairs:                       # each record's section, to spot the same child in two sections
        for side in ('a', 'b'):
            sec = section_of(p[side].class_assigned) if p[side].class_assigned_id else None
            p[f'{side}_section'] = sec
        p['two_sections'] = bool(p['a_section'] and p['b_section'] and p['a_section'].pk != p['b_section'].pk)
        p['same_section'] = bool(p['a_section'] and p['b_section'] and p['a_section'].pk == p['b_section'].pk)
        p['islamiyya'] = p['two_sections'] and any(
            s.kind == 'ISLAMIYYA' or 'ISLAMIYYA' in s.name.upper() for s in (p['a_section'], p['b_section']))
        p['text'] = ' '.join(
            f"{p[x].full_name} {p[x].admission_number} {p[x].class_assigned.name if p[x].class_assigned_id else ''}"
            for x in ('a', 'b')).upper()
    counts = {'all': len(pairs), 'two': sum(p['two_sections'] for p in pairs),
              'isl': sum(p['islamiyya'] for p in pairs)}
    q = ' '.join((request.GET.get('q') or '').upper().split())[:80]
    if request.GET.get('suggest') is not None:
        return _duplicate_suggestions(pairs, request.GET.get('suggest'))
    show = request.GET.get('show') if request.GET.get('show') in ('two', 'isl') else 'all'
    if show == 'two':
        pairs = [p for p in pairs if p['two_sections']]
    elif show == 'isl':
        pairs = [p for p in pairs if p['islamiyya']]
    if q:
        pairs = [p for p in pairs if all(w in p['text'] for w in q.split())]
    per = int(request.GET.get('per')) if request.GET.get('per') in ('25', '50', '100') else 25
    return render(request, 'students/duplicates.html', {
        'pairs': pairs, 'include_left': include_left, 'counts': counts, 'show': show, 'q': q, 'per': per,
        'linked_count': Student.objects.filter(linked_records__isnull=False).distinct().count(),
    })


def _duplicate_suggestions(pairs, typed):
    """Names, admission numbers and classes on the list that match what is being typed (for the search box)."""
    from django.http import JsonResponse
    typed = ' '.join((typed or '').upper().split())
    if len(typed) < 2:
        return JsonResponse({'items': []})
    seen, items = set(), []
    for p in pairs:
        for x in ('a', 'b'):
            st = p[x]
            cls = st.class_assigned.name if st.class_assigned_id else ''
            for value, kind in ((st.full_name, 'name'), (st.admission_number, 'admission no.'), (cls, 'class')):
                v = (value or '').strip()
                hay = v.upper()
                if not v or v.upper() in seen:
                    continue
                if hay.startswith(typed) or f' {typed}' in f' {hay}':
                    seen.add(v.upper())
                    items.append({'value': v, 'kind': kind,
                                  'hint': f"{st.admission_number} · {cls}" if kind == 'name' else ''})
                if len(items) >= 8:
                    return JsonResponse({'items': items})
    return JsonResponse({'items': items})


# ─────────────────────────────────────────────────────────────────────────────
# Printable registers
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def class_register(request):
    if not can_view(request.user):
        return _deny(request, 'print registers')
    classes = Class.objects.order_by('level', 'arm', 'name')
    cls = Class.objects.filter(pk=request.GET.get('class') or 0).prefetch_related('form_teachers').first()
    try:
        columns = max(0, min(15, int(request.GET.get('columns', 5))))
    except ValueError:
        columns = 5
    options = {'photos': request.GET.get('photos', '1') == '1',
               'phones': request.GET.get('phones', '1') == '1',
               'columns': columns, 'title': (request.GET.get('title') or 'Class register')[:60]}
    students = []
    if cls:
        students = (Student.objects.filter(class_assigned=cls, status__in=ENROLLED_STATUSES)
                    .select_related('house').order_by('full_name'))
    return render(request, 'students/class_register.html', {
        'classes': classes, 'cls': cls, 'students': students, 'opts': options,
        'column_range': range(columns), 'today': timezone.localdate(), 'school': request.tenant,
        'boys': sum(1 for s in students if s.gender == 'Male'),
        'girls': sum(1 for s in students if s.gender == 'Female'),
    })


# ─────────────────────────────────────────────────────────────────────────────
# Photos
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def student_photo(request, student_id):
    """Save a photo cropped in the browser (or a plain upload, centre-cropped)."""
    student = get_object_or_404(Student, pk=student_id)
    if request.method != 'POST' or not can_manage(request.user):
        return JsonResponse({'ok': False, 'error': 'Only a school administrator can change photos.'},
                            status=403)
    upload = request.FILES.get('photo')
    if not upload:
        return JsonResponse({'ok': False, 'error': 'Choose a photo.'}, status=400)
    crop = None
    if all(request.POST.get(k) for k in ('x', 'y', 'w', 'h')):
        crop = [request.POST.get(k) for k in ('x', 'y', 'w', 'h')]
    try:
        warnings = roster.save_passport(student, upload, crop, request.user)
    except (roster.RosterError, ValueError) as problem:
        return JsonResponse({'ok': False, 'error': str(problem)}, status=400)
    return JsonResponse({'ok': True, 'url': student.passport.url, 'warnings': warnings})


MAX_BULK_PHOTOS = 200


@login_required
def bulk_photos(request):
    if not can_manage(request.user):
        return _deny(request, 'upload photos')
    report = None
    if request.method == 'POST':
        files = request.FILES.getlist('photos')
        if not files:
            messages.error(request, 'Choose the photos to upload.')
        elif len(files) > MAX_BULK_PHOTOS:
            messages.error(request, f'Upload at most {MAX_BULK_PHOTOS} photos at a time.')
        else:
            replace = request.POST.get('replace') == '1'
            pairs, unmatched = roster.match_photos(request.tenant, files)
            report = {'saved': [], 'kept': [], 'failed': [], 'unmatched': unmatched}
            for student, f in pairs:
                if student.passport and not replace:
                    report['kept'].append(student)
                    continue
                try:
                    warnings = roster.save_passport(student, f, user=request.user)
                    report['saved'].append((student, warnings))
                except roster.RosterError as problem:
                    report['failed'].append((f.name, str(problem)))
    stats = Student.objects.filter(status__in=ENROLLED_STATUSES).aggregate(
        total=Count('id'), missing=Count('id', filter=Q(passport='') | Q(passport__isnull=True)))
    return render(request, 'students/bulk_photos.html', {'report': report, 'stats': stats,
                                                         'limit': MAX_BULK_PHOTOS})


@login_required
def merge_records(request):
    """Merge a child entered twice: choose the record to keep, check what moves, then merge."""
    from . import merge as M
    if not can_manage(request.user):
        return _deny(request, 'merge student records')
    data = request.POST if request.method == 'POST' else request.GET
    a = get_object_or_404(Student.objects.select_related('class_assigned', 'user'), pk=data.get('a') or 0)
    b = get_object_or_404(Student.objects.select_related('class_assigned', 'user'), pk=data.get('b') or 0)
    keep = data.get('keep')
    if str(keep) not in (str(a.pk), str(b.pk)):
        # suggest the record the family uses: signed in more recently, else the one holding more
        def score(s):
            return (bool(s.user_id and s.user.last_login), sum(M.holdings(s).values()), -s.pk)
        keep = max((a, b), key=score).pk
    kept, other = (a, b) if str(keep) == str(a.pk) else (b, a)
    conflicts = M.result_conflicts(kept, other)
    if request.method == 'POST' and request.POST.get('do') == 'merge':
        chosen = {c['key'] for c in conflicts if request.POST.get(f"r_{c['key']}") == 'other'}
        try:
            from django.core.cache import cache
            cache.delete(f'dup-pairs:{request.tenant.pk}')
            log = M.merge(kept, other, request.user, chosen)
        except M.MergeError as problem:
            messages.error(request, str(problem))
            return redirect(f"{request.path}?a={a.pk}&b={b.pk}&keep={kept.pk}")
        moved = sum(log.summary['moved'].values())
        stayed = sum(log.summary['stayed'].values())
        messages.success(request, f'Merged: {other.admission_number} into {kept.full_name} ({kept.admission_number}). '
                                  f'{moved} item{"s" if moved != 1 else ""} moved'
                                  + (f'; {stayed} left on {other.admission_number} because {kept.admission_number} '
                                     f'already had them' if stayed else '') + '.'
                                  + (' ' + ' '.join(log.summary['notes']) if log.summary['notes'] else ''))
        return redirect('users:student_profile', kept.pk)
    from results.sections import section_of
    side = lambda s: {'student': s, 'holds': M.holdings(s),                                   # noqa: E731
                      'section': section_of(s.class_assigned) if s.class_assigned_id else None,
                      'signed_in': s.user.last_login if s.user_id else None}
    return render(request, 'students/merge.html', {
        'a': a, 'b': b, 'kept': side(kept), 'other': side(other), 'conflicts': conflicts,
    })


@login_required
def merge_selected(request):
    """Several ticked records of one child become one child: merged within a section, linked across sections."""
    from . import merge_many as MM
    if not can_manage(request.user):
        return _deny(request, 'merge student records')
    data = request.POST if request.method == 'POST' else request.GET
    ids = [i for i in (data.get('ids') or '').split(',') if i.strip().isdigit()][:20]
    try:
        rows = MM.records(request.tenant, ids)
    except MM.PlanError as problem:
        messages.error(request, str(problem))
        return redirect('users:all_students')
    first = MM.plan(rows)
    keep = {}
    for g in first:
        chosen = data.get(f'keep_{g["key_str"]}')
        if chosen and chosen.isdigit():
            keep[g['key']] = int(chosen)
    groups = MM.plan(rows, keep)
    if request.method == 'POST' and request.POST.get('do') == 'apply':
        try:
            from django.core.cache import cache
            merged, linked = MM.apply(rows, groups, request.user)
            cache.delete(f'dup-pairs:{request.tenant.pk}')
        except (MM.M.MergeError, MM.enrolments.LinkError) as problem:      # nothing was changed
            messages.error(request, f'Nothing was changed: {problem}')
            return redirect(request.get_full_path())
        main = groups[0]['keep']
        from . import enrolments
        main = enrolments.group(main, on_roll=False)[0]
        parts = []
        if merged:
            parts.append(f'{merged} duplicate record{"s" if merged != 1 else ""} merged')
        if linked:
            parts.append(f'{linked + 1} sections linked on one account')
        messages.success(request, f'{main.full_name} is now one child: ' + ' and '.join(parts or ['already one child'])
                         + f'. They sign in as {main.user.username if main.user_id else main.admission_number}, '
                           'and the family keeps one parent login. No score was removed.')
        return redirect('users:student_profile', main.pk)
    return render(request, 'students/merge_selected.html', {
        'groups': groups, 'ids': ','.join(str(s.pk) for s in rows), 'rows': rows,
        'names_differ': MM.names_differ(rows), 'any_conflict': any(sum(g['conflicts'].values()) for g in groups),
    })
