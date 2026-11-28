"""
Quality assurance: who is who, the planning check (expected vs submitted, on time, approved), HOD effectiveness,
each teacher's QA score (planning, observations, book checks, appraisal) and the dashboard's figures and charts.

A teacher is expected to submit, for every subject and class they teach (their allocation), a lesson plan and/or
a lesson note each week (school settings), due on the week's Monday (or a set number of days before/after).
"""
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.utils import timezone

from users.models import Staff

from .models import AREAS, BookCheck, HodReview, QASettings, DevelopmentPlan, Training

TEACHING = ('TEACHER', 'HOD', 'QA')


class QAError(Exception):
    pass


def settings_for(tenant):
    return QASettings.objects.filter(tenant=tenant).first() or QASettings.objects.create(tenant=tenant)


# ── Who ─────────────────────────────────────────────────────────────────────

def staff_of(user):
    return getattr(user, 'staff', None) if getattr(user, 'is_authenticated', False) else None


def is_qa(user):
    """Quality assurance officers, and the school's leaders (administrators, the proprietor, the heads of the school
    and its sections, the super admin)."""
    staff = staff_of(user)
    return bool(getattr(user, 'is_superuser', False)
                or (staff is not None and (staff.role in ('QA', 'ADMIN', 'PROPRIETOR') or staff.is_leader)))


def hod_departments(staff):
    from curriculum.models import Department
    if staff is None:
        return Department.objects.none()
    return Department.objects.filter(tenant_id=staff.tenant_id, hod=staff).prefetch_related('subjects')


def is_hod(user):
    staff = staff_of(user)
    return bool(staff is not None and (staff.role == 'HOD' or hod_departments(staff).exists()))


def department_teachers(departments):
    from users.models import StaffSubjectClass
    subjects = {s.pk for d in departments for s in d.subjects.all()}
    ids = set(StaffSubjectClass.objects.filter(subject_id__in=subjects).values_list('staff_id', flat=True))
    return (Staff.objects.filter(pk__in=ids, role__in=TEACHING, user__is_active=True).select_related('user')
            .order_by('full_name'), subjects)


# ── The term and its weeks ──────────────────────────────────────────────────

def current_term():
    from academics.utils import get_active_term
    return get_active_term()


def term_bounds(term):
    today = timezone.localdate()
    if not term or not term.start_date:
        return today - timedelta(days=90), today
    return term.start_date, term.end_date or term.start_date + timedelta(weeks=14)


def week_start(term, week):
    return term.start_date + timedelta(days=7 * (week - 1))


def due_at(term, week, cfg):
    day = week_start(term, week) + timedelta(days=cfg.due_offset)
    return timezone.make_aware(datetime.combine(day, time(23, 59)))


def weeks_due(term, cfg, now=None):
    """The weeks whose plans/notes were due by now (week 1 up to this week)."""
    if not term or not term.start_date:
        return []
    now = now or timezone.now()
    out = []
    for week in range(1, 17):
        if term.end_date and week_start(term, week) > term.end_date:
            break
        if due_at(term, week, cfg) <= now:
            out.append(week)
    return out


def _kinds(cfg):
    from curriculum.models import LessonNote
    return [k for k, on in ((LessonNote.PLAN, cfg.expect_plans), (LessonNote.NOTE, cfg.expect_notes)) if on] or [LessonNote.NOTE]


# ── Planning: lesson plans and notes ────────────────────────────────────────

def planning(tenant, term, cfg, teacher_ids=None, now=None):
    """Per teacher and per week: expected, submitted, on time, approved (first time), returned, waiting, missing."""
    from curriculum.models import LessonNote
    from users.models import StaffSubjectClass
    weeks = weeks_due(term, cfg, now)
    kinds = _kinds(cfg)
    pairs = defaultdict(set)
    qs = StaffSubjectClass.objects.filter(tenant=tenant, staff__role__in=TEACHING, staff__user__is_active=True)
    if teacher_ids is not None:
        qs = qs.filter(staff_id__in=teacher_ids)
    for sid, sub, cls in qs.values_list('staff_id', 'subject_id', 'school_class_id'):
        pairs[sid].add((sub, cls))
    notes = {}
    if term and weeks:
        for n in (LessonNote.objects.filter(tenant=tenant, term=term, week__in=weeks, teacher_id__in=list(pairs))
                  .only('teacher_id', 'subject_id', 'school_class_id', 'week', 'kind', 'status', 'first_submitted_at',
                        'submitted_at', 'returns')):
            notes[(n.teacher_id, n.subject_id, n.school_class_id, n.week, n.kind)] = n
    people, by_week, missing = {}, {w: defaultdict(int) for w in weeks}, []
    for sid, prs in pairs.items():
        r = defaultdict(int)
        for week in weeks:
            due = due_at(term, week, cfg)
            for sub, cls in prs:
                for kind in kinds:
                    r['expected'] += 1
                    by_week[week]['expected'] += 1
                    n = notes.get((sid, sub, cls, week, kind))
                    first = n and (n.first_submitted_at or n.submitted_at)
                    if not first:
                        r['missing'] += 1
                        if len(missing) < 400:
                            missing.append((sid, sub, cls, week, kind))
                        continue
                    r['submitted'] += 1
                    by_week[week]['submitted'] += 1
                    if first <= due:
                        r['on_time'] += 1
                        by_week[week]['on_time'] += 1
                    else:
                        r['late'] += 1
                    if n.status == LessonNote.APPROVED:
                        r['approved'] += 1
                        by_week[week]['approved'] += 1
                        if not n.returns:
                            r['first_time'] += 1
                    elif n.status == LessonNote.RETURNED:
                        r['returned'] += 1
                    elif n.status == LessonNote.SUBMITTED:
                        r['waiting'] += 1
        r['compliance'] = _pct(r['submitted'], r['expected'])
        r['on_time_rate'] = _pct(r['on_time'], r['expected'])
        r['approval'] = _pct(r['approved'], r['submitted'])
        r['first_time_rate'] = _pct(r['first_time'], r['approved'])
        r['pairs'] = len(prs)
        people[sid] = dict(r)
    trend = [{'week': w, 'submitted': _pct(by_week[w]['submitted'], by_week[w]['expected']),
              'on_time': _pct(by_week[w]['on_time'], by_week[w]['expected']),
              'approved': _pct(by_week[w]['approved'], by_week[w]['expected'])} for w in weeks]
    return {'people': people, 'trend': trend, 'weeks': weeks, 'kinds': kinds, 'missing': missing,
            'notes': notes, 'pairs': pairs}


def _pct(a, b):
    return round(a * 100 / b) if b else None


# ── Heads of department ─────────────────────────────────────────────────────

def hod_metrics(tenant, term, cfg, plan=None):
    """Per head of department: their review queue and speed, their monitoring work, their department's planning."""
    from curriculum.models import Department, LessonNote, LessonObservation
    start, end = term_bounds(term)
    now = timezone.now()
    plan = plan or planning(tenant, term, cfg)
    heads = defaultdict(list)
    for d in Department.objects.filter(tenant=tenant, hod__isnull=False).select_related('hod__user').prefetch_related('subjects'):
        heads[d.hod].append(d)
    rows = []
    for hod, depts in heads.items():
        teachers, subjects = department_teachers(depts)
        notes = LessonNote.objects.filter(tenant=tenant, subject_id__in=subjects)
        if term:
            notes = notes.filter(term=term)
        pending = list(notes.filter(status=LessonNote.SUBMITTED).exclude(teacher=hod).values_list('submitted_at', flat=True))
        ages = [(now - s).total_seconds() / 3600 for s in pending if s]
        reviewed = notes.filter(reviewed_by=hod, reviewed_at__isnull=False, submitted_at__isnull=False)
        turns = [(r - s).total_seconds() / 3600 for s, r in reviewed.values_list('submitted_at', 'reviewed_at') if r >= s]
        in_time = sum(1 for t in turns if t <= cfg.review_target_hours)
        overdue = sum(1 for a in ages if a > cfg.review_target_hours)
        observations = LessonObservation.objects.filter(tenant=tenant, observer=hod, date__gte=start, date__lte=end).count()
        books = BookCheck.objects.filter(tenant=tenant, inspector=hod.user, date__gte=start, date__lte=end).count() \
            if hod.user_id else 0
        team = [t for t in teachers if t.pk != hod.pk]
        comp = [plan['people'][t.pk]['compliance'] for t in team if t.pk in plan['people']
                and plan['people'][t.pk]['compliance'] is not None]
        last = HodReview.objects.filter(hod=hod).first()
        on_time_reviews = _pct(in_time, len(turns))
        dept_compliance = round(sum(comp) / len(comp)) if comp else None
        monitoring = min(100, round((observations + books) * 100 / max(1, len(team)))) if team else None
        parts = [(on_time_reviews, 35), (dept_compliance, 30), (monitoring, 20),
                 (100 - min(100, overdue * 20) if pending or turns else None, 15)]
        score = _weighted(parts)
        rows.append({'hod': hod, 'departments': depts, 'teachers': len(team), 'pending': len(pending),
                     'oldest': round(max(ages)) if ages else None, 'overdue': overdue, 'reviewed': len(turns),
                     'turnaround': round(sum(turns) / len(turns), 1) if turns else None,
                     'on_time_reviews': on_time_reviews, 'observations': observations, 'books': books,
                     'dept_compliance': dept_compliance, 'monitoring': monitoring, 'last_review': last,
                     'score': score, 'rag': rag(score, cfg)})
    return sorted(rows, key=lambda r: (r['score'] is None, r['score'] if r['score'] is not None else 0))


def _weighted(parts):
    have = [(v, w) for v, w in parts if v is not None]
    if not have:
        return None
    return round(sum(v * w for v, w in have) / sum(w for _, w in have))


def rag(score, cfg):
    if score is None:
        return None
    return 'green' if score >= cfg.green_at else 'amber' if score >= cfg.amber_at else 'red'


RAG_LABELS = {'green': 'Doing well', 'amber': 'Watch', 'red': 'Needs support', None: 'Not enough evidence'}


# ── Teachers: the QA score ──────────────────────────────────────────────────

def teacher_profiles(tenant, term, cfg, plan=None, teacher_ids=None):
    """Every teacher with their planning, observation, book-check and appraisal evidence, a QA score (0–100) and a
    rating: Doing well / Watch / Needs support."""
    from curriculum.models import LessonObservation
    from hr.models import Appraisal
    start, end = term_bounds(term)
    plan = plan or planning(tenant, term, cfg, teacher_ids)
    staff = Staff.objects.filter(tenant=tenant, role__in=TEACHING, user__is_active=True).select_related('user')
    if teacher_ids is not None:
        staff = staff.filter(pk__in=teacher_ids)
    obs, books, appraisal = defaultdict(list), defaultdict(list), {}
    for o in LessonObservation.objects.filter(tenant=tenant, date__gte=start, date__lte=end).only('teacher_id', 'scores'):
        vals = [s.get('score') for s in (o.scores or []) if isinstance(s.get('score'), (int, float))]
        if vals:
            obs[o.teacher_id].append(sum(vals) / len(vals) / 4 * 100)
    for b in BookCheck.objects.filter(tenant=tenant, date__gte=start, date__lte=end).only('teacher_id', 'overall'):
        books[b.teacher_id].append(b.overall)
    for a in Appraisal.objects.filter(tenant=tenant, overall__isnull=False).order_by('cycle__opens').only('staff_id', 'overall'):
        appraisal[a.staff_id] = float(a.overall) / 5 * 100
    open_plans = set(DevelopmentPlan.objects.filter(tenant=tenant, status__in=(DevelopmentPlan.ACTIVE, DevelopmentPlan.EXTENDED))
                     .values_list('staff_id', flat=True))
    videos = video_use(tenant, start, end)
    rows = []
    for s in staff:
        p = plan['people'].get(s.pk, {})
        planning_score = None
        if p.get('expected'):
            planning_score = round(p['compliance'] * .6 + (p['on_time_rate'] or 0) * .25
                                   + (p['first_time_rate'] if p['first_time_rate'] is not None else p['compliance']) * .15)
        ob = round(sum(obs[s.pk]) / len(obs[s.pk])) if obs[s.pk] else None
        bk = round(sum(books[s.pk]) / len(books[s.pk])) if books[s.pk] else None
        ap = round(appraisal[s.pk]) if s.pk in appraisal else None
        vid = videos.get(s.pk, {}).get('rate')
        # Teachers who show their learners a video are rated higher
        score = _weighted([(planning_score, 35), (ob, 30), (bk, 20), (ap, 15), (vid, 10)])
        rows.append({'staff': s, 'planning': planning_score, 'compliance': p.get('compliance'),
                     'missing': p.get('missing', 0), 'late': p.get('late', 0), 'returned': p.get('returned', 0),
                     'observation': ob, 'observations': len(obs[s.pk]), 'books': bk, 'book_checks': len(books[s.pk]),
                     'appraisal': ap, 'video': vid, 'video_lessons': videos.get(s.pk, {}).get('n', 0),
                     'score': score, 'rag': rag(score, cfg), 'support': s.pk in open_plans})
    return rows


def video_use(tenant, start, end):
    """{teacher id: {'n': lessons with an answer, 'yes': with a video, 'rate': %}} — from the lessons teachers
    ended with the class QR code and from lesson observations."""
    from curriculum.models import LessonObservation
    from timetable.models import LessonCheckIn
    from lms_project import dates as _d
    seen = defaultdict(lambda: [0, 0])
    for teacher_id, shown in (LessonCheckIn.objects.filter(tenant=tenant, video_shown__isnull=False,
                                                           **_d.on_days('started_at', start, end))
                              .values_list('teacher_id', 'video_shown')):
        seen[teacher_id][0] += 1
        seen[teacher_id][1] += bool(shown)
    for teacher_id, shown in (LessonObservation.objects.filter(tenant=tenant, video_shown__isnull=False,
                                                               date__gte=start, date__lte=end)
                              .values_list('teacher_id', 'video_shown')):
        seen[teacher_id][0] += 1
        seen[teacher_id][1] += bool(shown)
    return {t: {'n': n, 'yes': y, 'rate': round(100 * y / n)} for t, (n, y) in seen.items() if n}


# ── School-wide pictures ────────────────────────────────────────────────────

def criteria_averages(tenant, term, model='observation'):
    """Average score (0–100) per criterion, weakest first: where the school's teaching needs development."""
    from curriculum.models import LessonObservation
    start, end = term_bounds(term)
    qs = LessonObservation.objects.filter(tenant=tenant, date__gte=start, date__lte=end) if model == 'observation' \
        else BookCheck.objects.filter(tenant=tenant, date__gte=start, date__lte=end)
    totals = defaultdict(list)
    for item in qs.only('scores'):
        for s in item.scores or []:
            if isinstance(s.get('score'), (int, float)) and s.get('criterion'):
                totals[s['criterion']].append(s['score'])
    out = [{'criterion': c, 'avg': round(sum(v) / len(v) / 4 * 100), 'n': len(v)} for c, v in totals.items()]
    return sorted(out, key=lambda r: r['avg'])


def department_compliance(tenant, plan):
    from curriculum.models import Department
    from users.models import StaffSubjectClass
    rows = []
    for d in Department.objects.filter(tenant=tenant).prefetch_related('subjects').order_by('name'):
        subjects = [s.pk for s in d.subjects.all()]
        ids = set(StaffSubjectClass.objects.filter(subject_id__in=subjects).values_list('staff_id', flat=True))
        vals = [plan['people'][i]['compliance'] for i in ids if i in plan['people'] and plan['people'][i]['compliance'] is not None]
        if vals:
            rows.append({'name': d.name, 'compliance': round(sum(vals) / len(vals)), 'teachers': len(vals)})
    return rows


def dashboard(tenant, user):
    """Everything on the QA control dashboard."""
    from curriculum.models import LessonObservation
    cfg, term = settings_for(tenant), current_term()
    start, end = term_bounds(term)
    plan = planning(tenant, term, cfg)
    teachers = teacher_profiles(tenant, term, cfg, plan)
    hods = hod_metrics(tenant, term, cfg, plan)
    total = defaultdict(int)
    for p in plan['people'].values():
        for k in ('expected', 'submitted', 'on_time', 'approved', 'missing', 'late', 'waiting'):
            total[k] += p.get(k, 0)
    counts = {k: sum(1 for t in teachers if t['rag'] == k) for k in ('green', 'amber', 'red')}
    counts['none'] = sum(1 for t in teachers if t['rag'] is None)
    today = timezone.localdate()
    plans = DevelopmentPlan.objects.filter(tenant=tenant).select_related('staff', 'coach')
    open_plans = plans.filter(status__in=(DevelopmentPlan.ACTIVE, DevelopmentPlan.EXTENDED))
    vids = video_use(tenant, start, end)
    return {
        'cfg': cfg, 'term': term, 'plan': plan, 'teachers': teachers, 'hods': hods, 'today': today,
        'kpi': {
            'compliance': _pct(total['submitted'], total['expected']),
            'on_time': _pct(total['on_time'], total['expected']),
            'approved': _pct(total['approved'], total['submitted']),
            'missing': total['missing'], 'waiting': total['waiting'],
            'needs_support': counts['red'], 'watch': counts['amber'], 'doing_well': counts['green'],
            'open_plans': open_plans.count(),
            'reviews_due': open_plans.filter(review_on__lte=today).count(),
            'observations': LessonObservation.objects.filter(tenant=tenant, date__gte=start, date__lte=end).count(),
            'video_rate': _pct(sum(v['yes'] for v in vids.values()), sum(v['n'] for v in vids.values())),
            'book_checks': BookCheck.objects.filter(tenant=tenant, date__gte=start, date__lte=end).count(),
            'hod_overdue': sum(h['overdue'] for h in hods),
            'trainings': Training.objects.filter(tenant=tenant, date__gte=today).count(),
        },
        'rag_counts': counts,
        'needs_support': sorted([t for t in teachers if t['rag'] == 'red'], key=lambda t: t['score'])[:8],
        'top': sorted([t for t in teachers if t['score'] is not None], key=lambda t: -t['score'])[:8],
        'weak_areas': criteria_averages(tenant, term)[:6],
        'book_areas': criteria_averages(tenant, term, 'book')[:6],
        'departments': department_compliance(tenant, plan),
        'plans_due': open_plans.filter(review_on__lte=today + timedelta(days=7)).order_by('review_on')[:6],
        'upcoming_training': Training.objects.filter(tenant=tenant, date__gte=today).order_by('date')[:4],
        'recent_books': BookCheck.objects.filter(tenant=tenant).select_related('teacher', 'subject', 'school_class')[:5],
    }


# ── Recording QA work ───────────────────────────────────────────────────────

def score_form(criteria, data, prefix='c'):
    """[{criterion, score, comment}] from a form, and the overall (0–100). Every criterion needs a score 1–4."""
    out = []
    for i, c in enumerate(criteria):
        raw = str(data.get(f'{prefix}{i}') or '')
        if raw not in ('1', '2', '3', '4'):
            raise QAError(f'Score "{c}" from 1 to 4.')
        out.append({'criterion': c, 'score': int(raw), 'comment': (data.get(f'{prefix}{i}_note') or '').strip()[:300]})
    overall = round(sum(s['score'] for s in out) / len(out) / 4 * 100) if out else 0
    return out, overall


def tell(user, title, body, url, actor=None):
    try:
        from notifications import services as notes
        notes.to_user(user, 'report', title, body=body[:300], url=url, icon='clipboard2-data', actor=actor)
    except Exception:                                       # noqa: BLE001
        pass


def log_training(seat, by):
    """An attended training goes on the member of staff's HR training record (once)."""
    from hr.models import TrainingRecord
    t = seat.training
    if TrainingRecord.objects.filter(staff=seat.staff, title=t.title, date=t.date).exists():
        return
    TrainingRecord.objects.create(tenant_id=seat.tenant_id, staff=seat.staff, title=t.title,
                                  provider=t.facilitator or 'School (quality assurance)', date=t.date, hours=t.hours,
                                  added_by=by)


AREA_LABELS = dict(AREAS)
