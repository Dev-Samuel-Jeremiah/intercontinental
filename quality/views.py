"""Quality assurance pages: the control dashboard, planning tracker, teacher reports and profiles, book inspections,
HOD monitoring, staff development (support plans, training), settings, the HOD desk and a staff member's own page."""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from users.models import Class, Staff, Subject

from . import services as svc
from .models import AREAS, SCALE, BookCheck, BookEvidence, HodReview, QASettings, DevelopmentCheckIn, DevelopmentPlan, Training, TrainingSeat


def _qa_only(view):
    @login_required
    def wrapper(request, *args, **kwargs):
        if not svc.is_qa(request.user):
            messages.error(request, 'Quality assurance pages are for the QA team and school leaders.')
            return redirect('dashboard:router')
        return view(request, *args, **kwargs)
    wrapper.__name__ = view.__name__
    return wrapper


def _date(raw, default=None):
    from datetime import datetime
    try:
        return datetime.strptime(raw or '', '%Y-%m-%d').date()
    except ValueError:
        return default


def _teachers():
    return Staff.objects.filter(role__in=svc.TEACHING, user__is_active=True).order_by('full_name')


# ── Control dashboard ───────────────────────────────────────────────────────

@_qa_only
def dashboard(request):
    d = svc.dashboard(request.tenant, request.user)
    return render(request, 'quality/dashboard.html', {**d, 'labels': svc.RAG_LABELS})


# ── Planning tracker ────────────────────────────────────────────────────────

@_qa_only
def planning(request):
    from curriculum.models import Department
    cfg, term = svc.settings_for(request.tenant), svc.current_term()
    dept = Department.objects.filter(pk=request.GET.get('dept') or 0).prefetch_related('subjects').first()
    ids = None
    if dept:
        teachers, _subjects = svc.department_teachers([dept])
        ids = [t.pk for t in teachers]
    plan = svc.planning(request.tenant, term, cfg, ids)
    show = request.GET.get('show', 'all')
    staff = {s.pk: s for s in Staff.objects.filter(pk__in=list(plan['people'])).select_related('user')}
    rows = []
    for sid, p in plan['people'].items():
        if sid not in staff:
            continue
        rows.append({'staff': staff[sid], **p})
    if show == 'missing':
        rows = [r for r in rows if r['missing']]
    elif show == 'late':
        rows = [r for r in rows if r['late']]
    rows.sort(key=lambda r: (r['compliance'] if r['compliance'] is not None else 101, r['staff'].full_name))
    subjects = {s.pk: s.name for s in Subject.objects.all()}
    classes = {c.pk: c.name for c in Class.objects.all()}
    kinds = {'PLAN': 'Plan', 'NOTE': 'Note'}
    missing = [{'staff': staff.get(sid), 'subject': subjects.get(sub, ''), 'class': classes.get(cls, ''), 'week': w,
                'kind': kinds.get(k, k)} for sid, sub, cls, w, k in plan['missing'] if sid in staff]
    return render(request, 'quality/planning.html', {
        'rows': rows, 'plan': plan, 'term': term, 'cfg': cfg, 'departments': Department.objects.order_by('name'),
        'dept': dept, 'show': show, 'missing': missing})


# ── Teachers: reports and profiles ──────────────────────────────────────────

@_qa_only
def teachers(request):
    cfg, term = svc.settings_for(request.tenant), svc.current_term()
    rows = svc.teacher_profiles(request.tenant, term, cfg)
    band = request.GET.get('band', '')
    if band in ('green', 'amber', 'red'):
        rows = [r for r in rows if r['rag'] == band]
    elif band == 'none':
        rows = [r for r in rows if r['rag'] is None]
    q = (request.GET.get('q') or '').strip().lower()
    if q:
        rows = [r for r in rows if q in r['staff'].full_name.lower()]
    rows.sort(key=lambda r: (r['score'] is None, -(r['score'] or 0)))
    return render(request, 'quality/teachers.html', {'rows': rows, 'band': band, 'q': q, 'cfg': cfg,
                                                     'labels': svc.RAG_LABELS, 'term': term})


@_qa_only
def teacher(request, pk):
    from curriculum.models import LessonNote, LessonObservation
    from hr.models import Appraisal, TrainingRecord
    t = get_object_or_404(Staff.objects.select_related('user'), pk=pk)
    cfg, term = svc.settings_for(request.tenant), svc.current_term()
    plan = svc.planning(request.tenant, term, cfg, [t.pk])
    prof = (svc.teacher_profiles(request.tenant, term, cfg, plan, [t.pk]) or [{}])[0]
    weeks = []
    for w in plan['weeks']:
        cells = [(k, plan['notes'].get((t.pk, s, c, w, k))) for s, c in plan['pairs'].get(t.pk, ()) for k in plan['kinds']]
        weeks.append({'week': w, 'expected': len(cells), 'submitted': sum(1 for _k, n in cells if n),
                      'approved': sum(1 for _k, n in cells if n and n.status == LessonNote.APPROVED)})
    return render(request, 'quality/teacher.html', {
        't': t, 'p': prof, 'plan': plan['people'].get(t.pk, {}), 'weeks': weeks, 'term': term, 'cfg': cfg,
        'labels': svc.RAG_LABELS,
        'observations': LessonObservation.objects.filter(teacher=t).select_related('subject', 'school_class', 'observer')[:10],
        'books': BookCheck.objects.filter(teacher=t).select_related('subject', 'school_class')[:10],
        'plans': DevelopmentPlan.objects.filter(staff=t).select_related('coach'),
        'seats': TrainingSeat.objects.filter(staff=t).select_related('training')[:10],
        'appraisals': Appraisal.objects.filter(staff=t).select_related('cycle').order_by('-cycle__opens')[:4],
        'training_log': TrainingRecord.objects.filter(staff=t).order_by('-date')[:6],
        'notes': LessonNote.objects.filter(teacher=t).select_related('subject', 'school_class').order_by('-created_at')[:8],
    })


# ── Book inspections ────────────────────────────────────────────────────────

def _may_inspect(user, teacher):
    if svc.is_qa(user):
        return True
    me = svc.staff_of(user)
    if me is None or me.pk == teacher.pk:
        return False
    teachers, _s = svc.department_teachers(list(svc.hod_departments(me)))
    return teachers.filter(pk=teacher.pk).exists()


@login_required
def books(request):
    if not (svc.is_qa(request.user) or svc.is_hod(request.user)):
        return redirect('quality:mine')
    qs = BookCheck.objects.select_related('teacher', 'subject', 'school_class', 'inspector')
    if not svc.is_qa(request.user):
        teachers, _s = svc.department_teachers(list(svc.hod_departments(svc.staff_of(request.user))))
        qs = qs.filter(teacher__in=teachers)
        choose = teachers.exclude(pk=svc.staff_of(request.user).pk)
    else:
        choose = _teachers()
    if (request.GET.get('teacher') or '').isdigit():
        qs = qs.filter(teacher_id=request.GET['teacher'])
    return render(request, 'quality/books.html', {'items': qs, 'choose': choose})


@login_required
def book_new(request):
    t = get_object_or_404(Staff, pk=request.GET.get('teacher') or request.POST.get('teacher') or 0)
    if not _may_inspect(request.user, t):
        messages.error(request, "Quality assurance and the teacher's head of department inspect books.")
        return redirect('quality:books')
    cfg = svc.settings_for(request.tenant)
    criteria = QASettings.lines(cfg.book_criteria)
    if request.method == 'POST':
        try:
            scores, overall = svc.score_form(criteria, request.POST)
            b = BookCheck.objects.create(
                tenant=request.tenant, teacher=t, inspector=request.user, scores=scores, overall=overall,
                subject=Subject.objects.filter(pk=request.POST.get('subject') or 0).first(),
                school_class=Class.objects.filter(pk=request.POST.get('school_class') or 0).first(),
                date=_date(request.POST.get('date'), timezone.localdate()),
                books_seen=max(1, min(60, int(request.POST.get('books_seen') or 5))),
                strengths=(request.POST.get('strengths') or '').strip(),
                improvements=(request.POST.get('improvements') or '').strip(),
                follow_up_on=_date(request.POST.get('follow_up_on')), shared=bool(request.POST.get('shared')))
            from . import evidence
            try:
                evidence.add(b, request.FILES.getlist('evidence'), request.user, request.POST.get('evidence_caption'),
                             request.POST.get('evidence_verdict'))
            except evidence.EvidenceError as problem:
                messages.warning(request, f'The inspection is saved, but some evidence was not added: {problem}')
            if b.shared:
                svc.tell(t.user, 'Book inspection feedback', f'Your students\' books were inspected: {overall}%.',
                         reverse('quality:book', args=[b.pk]), request.user)
            messages.success(request, f'Book inspection saved ({overall}%).')
            return redirect('quality:book', pk=b.pk)
        except (svc.QAError, ValueError) as problem:
            messages.error(request, str(problem))
    from users.models import StaffSubjectClass
    pairs = StaffSubjectClass.objects.filter(staff=t).select_related('subject', 'school_class')
    return render(request, 'quality/book_form.html', {'t': t, 'criteria': criteria, 'scale': SCALE, 'pairs': pairs,
                                                      'today': timezone.localdate()})


@login_required
def book(request, pk):
    b = get_object_or_404(BookCheck.objects.select_related('teacher', 'subject', 'school_class', 'inspector'), pk=pk)
    me = svc.staff_of(request.user)
    own = me is not None and b.teacher_id == me.pk
    if not (_may_inspect(request.user, b.teacher) or b.inspector_id == request.user.pk or (own and b.shared)):
        raise Http404
    may_edit = not own and (_may_inspect(request.user, b.teacher) or b.inspector_id == request.user.pk)
    if request.method == 'POST' and may_edit and request.POST.get('action') in ('evidence', 'drop_evidence'):
        from . import evidence
        if request.POST['action'] == 'evidence':
            try:
                n = evidence.add(b, request.FILES.getlist('evidence'), request.user, request.POST.get('caption'),
                                 request.POST.get('verdict'))
                messages.success(request, f'{n} file{"s" if n != 1 else ""} added.' if n else 'Choose a photo or file.')
            except evidence.EvidenceError as problem:
                messages.error(request, str(problem))
        else:
            item = b.evidence.filter(pk=request.POST.get('item') or 0).first()
            if item:
                evidence.remove(item)
                messages.success(request, 'Removed.')
        return redirect(reverse('quality:book', args=[b.pk]) + '#evidence')
    if request.method == 'POST' and own and not b.acknowledged_at:
        b.acknowledged_at = timezone.now()
        b.save(update_fields=['acknowledged_at'])
        messages.success(request, 'Thank you — the feedback is marked as read.')
        return redirect('quality:book', pk=b.pk)
    return render(request, 'quality/book.html', {'b': b, 'own': own, 'scale': dict(SCALE), 'may_edit': may_edit,
                                                 'evidence': list(b.evidence.all()),
                                                 'verdicts': BookEvidence.VERDICTS})


@login_required
def book_evidence(request, pk):
    """One evidence file (?s=t: the small copy shown in the gallery)."""
    item = get_object_or_404(BookEvidence.objects.select_related('inspection__teacher'), pk=pk, tenant=request.tenant)
    b = item.inspection
    me = svc.staff_of(request.user)
    own = me is not None and b.teacher_id == me.pk
    if not (_may_inspect(request.user, b.teacher) or b.inspector_id == request.user.pk or (own and b.shared)):
        raise Http404
    handle = None
    if request.GET.get('s') == 't' and item.is_image:
        from safety.clock_selfie import thumbnail
        handle = thumbnail(item.file)
    try:
        handle = handle or item.file.open('rb')
    except (FileNotFoundError, OSError):
        raise Http404
    import mimetypes
    from django.http import FileResponse
    kind = 'image/jpeg' if request.GET.get('s') == 't' and item.is_image else \
        (mimetypes.guess_type(item.name or item.file.name)[0] or 'application/octet-stream')
    response = FileResponse(handle, content_type=kind, as_attachment=not item.is_image and not
                            (item.name or '').lower().endswith('.pdf'), filename=item.name or None)
    response['Cache-Control'] = 'private, max-age=86400'
    return response


# ── Heads of department ─────────────────────────────────────────────────────

@_qa_only
def hods(request):
    cfg, term = svc.settings_for(request.tenant), svc.current_term()
    rows = svc.hod_metrics(request.tenant, term, cfg)
    return render(request, 'quality/hods.html', {'rows': rows, 'cfg': cfg, 'labels': svc.RAG_LABELS,
                                                 'reviews': HodReview.objects.select_related('hod', 'department')[:20]})


@_qa_only
def hod_review_new(request):
    from curriculum.models import Department
    hod = get_object_or_404(Staff, pk=request.GET.get('hod') or request.POST.get('hod') or 0)
    cfg = svc.settings_for(request.tenant)
    criteria = QASettings.lines(cfg.hod_criteria)
    if request.method == 'POST':
        try:
            scores, overall = svc.score_form(criteria, request.POST)
            r = HodReview.objects.create(
                tenant=request.tenant, hod=hod, reviewer=request.user, scores=scores, overall=overall,
                department=Department.objects.filter(pk=request.POST.get('department') or 0, hod=hod).first(),
                date=_date(request.POST.get('date'), timezone.localdate()),
                strengths=(request.POST.get('strengths') or '').strip(), actions=(request.POST.get('actions') or '').strip(),
                follow_up_on=_date(request.POST.get('follow_up_on')), shared=bool(request.POST.get('shared')))
            if r.shared:
                svc.tell(hod.user, 'Department review from quality assurance', f'Your department review: {overall}%.',
                         reverse('quality:hod_review', args=[r.pk]), request.user)
            messages.success(request, f'Review of {hod.full_name} saved ({overall}%).')
            return redirect('quality:hod_review', pk=r.pk)
        except svc.QAError as problem:
            messages.error(request, str(problem))
    term = svc.current_term()
    metrics = next((m for m in svc.hod_metrics(request.tenant, term, cfg) if m['hod'].pk == hod.pk), None)
    return render(request, 'quality/hod_review_form.html', {'hod': hod, 'criteria': criteria, 'scale': SCALE,
                                                            'departments': svc.hod_departments(hod), 'm': metrics,
                                                            'today': timezone.localdate(), 'cfg': cfg})


@login_required
def hod_review(request, pk):
    r = get_object_or_404(HodReview.objects.select_related('hod', 'department', 'reviewer'), pk=pk)
    me = svc.staff_of(request.user)
    own = me is not None and r.hod_id == me.pk
    if not (svc.is_qa(request.user) or (own and r.shared)):
        raise Http404
    if request.method == 'POST' and own and not r.acknowledged_at:
        r.acknowledged_at = timezone.now()
        r.save(update_fields=['acknowledged_at'])
        return redirect('quality:hod_review', pk=r.pk)
    return render(request, 'quality/hod_review.html', {'r': r, 'own': own, 'scale': dict(SCALE)})


# ── Staff development ───────────────────────────────────────────────────────

@_qa_only
def development(request):
    show = request.GET.get('show', 'open')
    plans = DevelopmentPlan.objects.select_related('staff', 'coach')
    plans = plans.filter(status__in=(DevelopmentPlan.ACTIVE, DevelopmentPlan.EXTENDED)) if show == 'open' else \
        plans.exclude(status__in=(DevelopmentPlan.ACTIVE, DevelopmentPlan.EXTENDED))
    today = timezone.localdate()
    return render(request, 'quality/development.html', {
        'plans': plans, 'show': show, 'today': today, 'staff': _teachers(), 'areas': AREAS,
        'upcoming': Training.objects.filter(date__gte=today).order_by('date'),
        'past': Training.objects.filter(date__lt=today).order_by('-date')[:20]})


@_qa_only
def plan_new(request):
    staff = get_object_or_404(Staff, pk=request.GET.get('staff') or request.POST.get('staff') or 0)
    if request.method == 'POST':
        areas = [a for a in request.POST.getlist('areas') if a in dict(AREAS)]
        targets = (request.POST.get('targets') or '').strip()
        reason = (request.POST.get('reason') or '').strip()
        review_on = _date(request.POST.get('review_on'))
        ends_on = _date(request.POST.get('ends_on'))
        if not areas or not targets or not reason or not review_on or not ends_on:
            messages.error(request, 'Choose the areas, say why, write the targets, and set the review and end dates.')
        else:
            p = DevelopmentPlan.objects.create(
                tenant=request.tenant, staff=staff, areas=areas, reason=reason, targets=targets,
                support=(request.POST.get('support') or '').strip(), review_on=review_on, ends_on=ends_on,
                starts=_date(request.POST.get('starts'), timezone.localdate()), created_by=request.user,
                coach=Staff.objects.filter(pk=request.POST.get('coach') or 0).first())
            svc.tell(staff.user, 'A development plan has been agreed for you',
                     'Quality assurance has set targets and support to help you. Open it to see them.',
                     reverse('quality:plan', args=[p.pk]), request.user)
            if p.coach:
                svc.tell(p.coach.user, f'You are coaching {staff.full_name}',
                         'Quality assurance asked you to support a colleague on their development plan.',
                         reverse('quality:plan', args=[p.pk]), request.user)
            messages.success(request, f'Development plan started for {staff.full_name}.')
            return redirect('quality:plan', pk=p.pk)
    today = timezone.localdate()
    return render(request, 'quality/plan_form.html', {
        'staff': staff, 'areas': AREAS, 'coaches': _teachers().exclude(pk=staff.pk), 'today': today,
        'review': today + timedelta(days=14), 'ends': today + timedelta(days=42),
        'chosen': request.GET.getlist('area'), 'reason': request.GET.get('reason', '')})


@login_required
def plan(request, pk):
    p = get_object_or_404(DevelopmentPlan.objects.select_related('staff', 'coach'), pk=pk)
    me = svc.staff_of(request.user)
    qa = svc.is_qa(request.user)
    coach = me is not None and p.coach_id == me.pk
    own = me is not None and p.staff_id == me.pk
    if not (qa or coach or own):
        raise Http404
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'checkin' and (qa or coach):
            note = (request.POST.get('note') or '').strip()
            if note:
                DevelopmentCheckIn.objects.create(tenant=request.tenant, plan=p, by=request.user, note=note,
                                              progress=int(request.POST.get('progress') or 2),
                                              date=_date(request.POST.get('date'), timezone.localdate()))
                messages.success(request, 'Check-in recorded.')
            nxt = _date(request.POST.get('next_review'))
            if nxt:
                p.review_on = nxt
                p.save(update_fields=['review_on'])
        elif action == 'close' and qa:
            status = request.POST.get('status')
            if status in (DevelopmentPlan.COMPLETED, DevelopmentPlan.CLOSED, DevelopmentPlan.EXTENDED):
                p.status, p.outcome = status, (request.POST.get('outcome') or '').strip()
                if status == DevelopmentPlan.EXTENDED:
                    p.ends_on = _date(request.POST.get('ends_on'), p.ends_on)
                else:
                    p.closed_at = timezone.now()
                p.save()
                svc.tell(p.staff.user, f'Development plan: {p.get_status_display().lower()}', p.outcome or '',
                         reverse('quality:plan', args=[p.pk]), request.user)
                messages.success(request, f'Plan marked "{p.get_status_display()}".')
        elif action == 'reflect' and own:
            note = (request.POST.get('note') or '').strip()
            if note:
                DevelopmentCheckIn.objects.create(tenant=request.tenant, plan=p, by=request.user, note=note, progress=2)
                messages.success(request, 'Your reflection was added.')
        return redirect('quality:plan', pk=p.pk)
    return render(request, 'quality/plan.html', {'p': p, 'qa': qa, 'coach': coach, 'own': own,
                                                 'checkins': p.checkins.select_related('by'),
                                                 'progress': DevelopmentCheckIn.PROGRESS, 'today': timezone.localdate()})


@_qa_only
def training_new(request):
    if request.method == 'POST':
        title = (request.POST.get('title') or '').strip()[:160]
        day = _date(request.POST.get('date'))
        if not title or not day:
            messages.error(request, 'Give the training a title and a date.')
        else:
            t = Training.objects.create(
                tenant=request.tenant, title=title, date=day, area=request.POST.get('area') or 'DELIVERY',
                time=(request.POST.get('time') or '')[:40], venue=(request.POST.get('venue') or '')[:120],
                facilitator=(request.POST.get('facilitator') or '')[:120],
                description=(request.POST.get('description') or '').strip(),
                hours=request.POST.get('hours') or 1, created_by=request.user)
            _recommend(request, t, request.POST.getlist('staff'), request.POST.get('reason'))
            messages.success(request, f'Training "{t.title}" arranged.')
            return redirect('quality:training', pk=t.pk)
    return render(request, 'quality/training_form.html', {'areas': AREAS, 'staff': _teachers(),
                                                          'chosen': request.GET.getlist('staff'),
                                                          'today': timezone.localdate()})


def _recommend(request, training, ids, reason=''):
    n = 0
    for s in Staff.objects.filter(pk__in=[i for i in ids if str(i).isdigit()]):
        seat, created = TrainingSeat.objects.get_or_create(tenant=request.tenant, training=training, staff=s,
                                                           defaults={'reason': (reason or '')[:255]})
        if created:
            n += 1
            svc.tell(s.user, f'Training recommended: {training.title}',
                     f'{training.date:%a %d %b}{" · " + training.time if training.time else ""}'
                     f'{" · " + training.venue if training.venue else ""}. {reason or ""}',
                     reverse('quality:mine'), request.user)
    return n


@_qa_only
def training(request, pk):
    t = get_object_or_404(Training, pk=pk)
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'recommend':
            n = _recommend(request, t, request.POST.getlist('staff'), request.POST.get('reason'))
            messages.success(request, f'Recommended to {n} more.')
        elif action == 'mark':
            seat = get_object_or_404(TrainingSeat, pk=request.POST.get('seat'), training=t)
            status = request.POST.get('status')
            if status in dict(TrainingSeat.STATUSES):
                seat.status = status
                if request.POST.get('impact', '').isdigit():
                    seat.impact = max(1, min(5, int(request.POST['impact'])))
                seat.save()
                if status == TrainingSeat.ATTENDED:
                    svc.log_training(seat, request.user)
        elif action == 'all_attended':
            for seat in t.seats.filter(status=TrainingSeat.RECOMMENDED):
                seat.status = TrainingSeat.ATTENDED
                seat.save(update_fields=['status'])
                svc.log_training(seat, request.user)
            messages.success(request, 'Everyone marked as attended and added to their training record.')
        elif action == 'delete':
            t.delete()
            messages.success(request, 'Training removed.')
            return redirect('quality:development')
        return redirect('quality:training', pk=t.pk)
    seats = t.seats.select_related('staff')
    have = {s.staff_id for s in seats}
    return render(request, 'quality/training.html', {'t': t, 'seats': seats, 'others': [s for s in _teachers() if s.pk not in have],
                                                     'statuses': TrainingSeat.STATUSES})


# ── Settings ────────────────────────────────────────────────────────────────

@_qa_only
def qa_settings(request):
    cfg = svc.settings_for(request.tenant)
    if request.method == 'POST':
        cfg.expect_plans = bool(request.POST.get('expect_plans'))
        cfg.expect_notes = bool(request.POST.get('expect_notes'))
        try:
            cfg.due_offset = max(-6, min(6, int(request.POST.get('due_offset') or 0)))
            cfg.review_target_hours = max(1, min(336, int(request.POST.get('review_target_hours') or 48)))
            green, amber = int(request.POST.get('green_at') or 75), int(request.POST.get('amber_at') or 55)
        except ValueError:
            messages.error(request, 'Use whole numbers.')
            return redirect('quality:settings')
        if not 0 < amber < green <= 100:
            messages.error(request, '"Needs support below" must be lower than "Doing well from".')
            return redirect('quality:settings')
        cfg.green_at, cfg.amber_at = green, amber
        for f in ('book_criteria', 'hod_criteria'):
            lines = QASettings.lines(request.POST.get(f))
            if lines:
                setattr(cfg, f, '\n'.join(lines[:20]))
        cfg.save()
        messages.success(request, 'Quality assurance settings saved.')
        return redirect('quality:settings')
    return render(request, 'quality/settings.html', {'cfg': cfg, 'due_choices': DUE_CHOICES})


DUE_CHOICES = [(-3, 'The Friday before the week'), (-2, 'The Saturday before the week'), (-1, 'The Sunday before the week'),
               (0, 'The Monday of the week'), (1, 'The Tuesday of the week'), (4, 'The Friday of the week')]


# ── The HOD desk and a staff member's own page ──────────────────────────────

@login_required
def hod_desk(request):
    from curriculum.models import LessonNote, LessonObservation
    me = svc.staff_of(request.user)
    if not svc.is_hod(request.user):
        messages.error(request, 'The HOD desk is for heads of department.')
        return redirect('dashboard:router')
    depts = list(svc.hod_departments(me))
    cfg, term = svc.settings_for(request.tenant), svc.current_term()
    teachers, subjects = svc.department_teachers(depts)
    team = [t for t in teachers if t.pk != me.pk]
    plan = svc.planning(request.tenant, term, cfg, [t.pk for t in team])
    week = plan['weeks'][-1] if plan['weeks'] else None
    rows = []
    for t in team:
        p = plan['people'].get(t.pk, {})
        this_week = None
        if week:
            cells = [plan['notes'].get((t.pk, s, c, week, k)) for s, c in plan['pairs'].get(t.pk, ()) for k in plan['kinds']]
            this_week = {'expected': len(cells), 'submitted': sum(1 for n in cells if n)}
        rows.append({'staff': t, 'p': p, 'week': this_week})
    waiting = LessonNote.objects.filter(subject_id__in=subjects, status=LessonNote.SUBMITTED).exclude(teacher=me) \
        .select_related('teacher', 'subject', 'school_class').order_by('submitted_at')
    start, end = svc.term_bounds(term)
    return render(request, 'quality/hod_desk.html', {
        'depts': depts, 'rows': rows, 'waiting': waiting, 'week': week, 'cfg': cfg, 'term': term,
        'observations': LessonObservation.objects.filter(teacher__in=team, date__gte=start).select_related('teacher')[:8],
        'books': BookCheck.objects.filter(teacher__in=team).select_related('teacher', 'subject')[:8],
        'plans': DevelopmentPlan.objects.filter(staff__in=team, status__in=(DevelopmentPlan.ACTIVE, DevelopmentPlan.EXTENDED)),
        'reviews': HodReview.objects.filter(hod=me, shared=True)[:3], 'now': timezone.now()})


@login_required
def mine(request):
    me = svc.staff_of(request.user)
    if me is None:
        return redirect('dashboard:router')
    if request.method == 'POST' and request.POST.get('action') == 'reflect':
        seat = get_object_or_404(TrainingSeat, pk=request.POST.get('seat'), staff=me)
        seat.reflection = (request.POST.get('reflection') or '').strip()[:2000]
        if request.POST.get('impact', '').isdigit():
            seat.impact = max(1, min(5, int(request.POST['impact'])))
        seat.save(update_fields=['reflection', 'impact'])
        messages.success(request, 'Thank you for your reflection.')
        return redirect('quality:mine')
    return render(request, 'quality/mine.html', {
        'plans': DevelopmentPlan.objects.filter(staff=me).select_related('coach'),
        'coaching': DevelopmentPlan.objects.filter(coach=me, status__in=(DevelopmentPlan.ACTIVE, DevelopmentPlan.EXTENDED)).select_related('staff'),
        'books': BookCheck.objects.filter(teacher=me, shared=True).select_related('subject', 'school_class')[:10],
        'seats': TrainingSeat.objects.filter(staff=me).select_related('training').order_by('-training__date')[:12],
        'reviews': HodReview.objects.filter(hod=me, shared=True)[:5], 'today': timezone.localdate()})


# ── Key performance indicators ──────────────────────────────────────────────

@login_required
def kpis(request):
    """Quality assurance publishes the KPIs teachers are appraised on; every member of staff can read them."""
    from academics.models import Term
    from . import kpi
    if svc.staff_of(request.user) is None and not request.user.is_superuser:
        return redirect('dashboard:router')
    editable = kpi.may_edit(request.user)
    k = kpi.current(request.tenant)
    if request.method == 'POST' and editable:
        k = k or kpi.starter(request.tenant)
        try:
            kpi.save(k, request.POST, request.FILES, request.user)
            if k.published:
                from notifications import services as notes
                if request.POST.get('tell'):
                    notes.notify(request.tenant, 'report', 'Teacher KPIs published',
                                 notes.N.ALL_STAFF, body=f'{k.title}: what you are appraised on this term.',
                                 url=reverse('quality:kpis'), icon='bullseye', actor=request.user)
            messages.success(request, 'KPIs saved' + (' and published to staff.' if k.published else
                                                      ' (not published yet — tick "Publish" for staff to see them).'))
        except kpi.KPIError as problem:
            messages.error(request, str(problem))
        return redirect('quality:kpis')
    if not editable and not (k and k.published):
        return render(request, 'quality/kpis.html', {'k': None, 'editable': False})
    return render(request, 'quality/kpis.html', {
        'k': k or kpi.starter(request.tenant), 'saved': k is not None, 'editable': editable,
        'terms': Term.objects.select_related('session').order_by('-start_date')[:9]})


@login_required
def kpi_document(request):
    from . import kpi
    k = kpi.current(request.tenant)
    if not (k and k.document and (k.published or kpi.may_edit(request.user))) or svc.staff_of(request.user) is None \
            and not request.user.is_superuser:
        raise Http404
    from django.http import FileResponse
    try:
        return FileResponse(k.document.open('rb'), filename=k.document_name or None)
    except (FileNotFoundError, OSError):
        raise Http404
