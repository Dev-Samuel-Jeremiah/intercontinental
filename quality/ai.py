"""
AI help for quality-assurance writing.

- Progress comments: for a teacher's class (and subject) this fortnight, a suggested rating, progress line, attitude
  and next step for each learner — from their scores this term, their attendance, the last fortnight's report and
  any rating the teacher already chose. The teacher reads, changes and submits; nothing is saved by the AI.
- Reports: a draft of an HOD's or quality assurance's report (what was done, strengths and concerns, next steps)
  from the school's quality figures for the period and, for QA, the HODs' reports. The author edits and sends.
"""
import json

from assistant.providers import AIError, complete

from .models import RATINGS, ProgressEntry, ProgressReport

LABELS = dict(RATINGS)
BATCH = 30


def _clip(v, n):
    return str(v or '').strip()[:n]


# ── Progress comments ───────────────────────────────────────────────────────

def learner_facts(students, school_class, subject, term, fortnight):
    """{student id: facts} the AI writes from: scores, attendance, last fortnight."""
    from results.models import TermResult
    from users.attendance import daily_marks_for, tally
    facts = {s.pk: {'name': s.full_name.title(), 'gender': (s.gender or '').lower()[:1]} for s in students}
    if subject is not None:
        for r in TermResult.objects.filter(student__in=students, subject=subject, term=term, is_not_offering=False):
            ca = round(r.ca1_score + r.ca2_score + r.ca3_score + r.essay_score, 1)
            facts[r.student_id]['scores'] = {'ca': ca, 'exam': round(r.exam_score, 1), 'total': round(r.total_score, 1),
                                             'grade': r.grade or ''}
    if term and term.start_date:
        from django.utils import timezone
        marks = daily_marks_for(students, term.start_date, timezone.localdate())
        for sid, m in marks.items():
            if m:
                present, _absent = tally(m.values())
                facts[sid]['attendance'] = f'{round(100 * present / len(m))}% of {len(m)} days'
    prev = (ProgressEntry.objects.filter(student__in=students, report__school_class=school_class,
                                         report__subject=subject, report__term=term,
                                         report__fortnight__lt=fortnight)
            .select_related('report').order_by('report__fortnight'))
    for e in prev:
        facts[e.student_id]['last_time'] = {'rating': LABELS.get(e.rating, ''), 'progress': e.progress,
                                            'target': e.target}
    return facts


SYSTEM_PROGRESS = """You help a Nigerian school teacher write short 2-weekly progress notes for each learner.
Write in clear, warm, professional English a parent can understand. Be specific and honest, never insulting.
Base every note ONLY on the facts given; if there are few facts, keep the note general and positive about effort.
Reply with JSON only."""


def suggest_progress(tenant, user, school_class, subject, term, fortnight, students, chosen=None, focus=''):
    """{student id: {'rating', 'progress', 'conduct', 'target'}} — suggestions for the teacher to edit."""
    chosen = chosen or {}
    facts = learner_facts(students, school_class, subject, term, fortnight)
    out = {}
    ids = [s.pk for s in students]
    for i in range(0, len(ids), BATCH):
        chunk = ids[i:i + BATCH]
        rows = []
        for sid in chunk:
            f = dict(facts[sid])
            if chosen.get(sid):
                f['rating_chosen_by_teacher'] = LABELS.get(chosen[sid], '')
            rows.append({'id': sid, **f})
        prompt = (f"Class: {school_class.name}. Subject: {subject.name if subject else 'whole class (form teacher)'}. "
                  f"Term: {term}. Fortnight {fortnight}.\n"
                  + (f"Teacher's focus this fortnight: {_clip(focus, 300)}\n" if focus else '')
                  + 'Learners (with what we know):\n' + json.dumps(rows, ensure_ascii=False) + '\n\n'
                  'For EVERY learner return: rating (one of EXCELLENT, GOOD, FAIR, SUPPORT — keep the teacher\'s '
                  'rating if one is given), progress (max 25 words: what they can do and where they struggle), '
                  'conduct (max 12 words: attitude and behaviour; general if unknown), target (max 15 words: one '
                  'practical next step). Vary the wording between learners.\n'
                  'JSON: {"learners": [{"id": 1, "rating": "...", "progress": "...", "conduct": "...", "target": "..."}]}')
        result = complete(tenant, 'progress_comments', SYSTEM_PROGRESS, prompt, user=user, json_mode=True,
                          max_tokens=min(4000, 140 * len(chunk) + 200), temperature=0.6)
        data = result.data if isinstance(result.data, dict) else {}
        for item in data.get('learners') or []:
            try:
                sid = int(item.get('id'))
            except (TypeError, ValueError):
                continue
            if sid not in chunk:
                continue
            rating = str(item.get('rating') or '').upper()
            out[sid] = {'rating': chosen.get(sid) or (rating if rating in LABELS else ''),
                        'progress': _clip(item.get('progress'), 300), 'conduct': _clip(item.get('conduct'), 200),
                        'target': _clip(item.get('target'), 200)}
    if not out:
        raise AIError('The AI did not return any suggestions. Try again in a moment.')
    return out


# ── Reports ─────────────────────────────────────────────────────────────────

SYSTEM_REPORT = """You write formal school quality-assurance reports for a Nigerian school's leadership.
Use only the facts given. Be specific, balanced and constructive; use short paragraphs and dash bullet points.
Reply with JSON only."""


def department_facts(hod_staff, start, end):
    """What a head of department's department did in the period (for an HOD report)."""
    from curriculum.models import LessonNote, LessonObservation
    from .models import BookCheck
    from .services import department_teachers, hod_departments
    depts = list(hod_departments(hod_staff))
    teachers, subjects = department_teachers(depts)
    ids = list(teachers.values_list('pk', flat=True))
    notes = LessonNote.objects.filter(teacher_id__in=ids, created_at__date__gte=start, created_at__date__lte=end)
    obs = LessonObservation.objects.filter(teacher_id__in=ids, date__gte=start, date__lte=end)
    pct = [o.percent for o in obs if o.percent is not None]
    progress = ProgressReport.objects.filter(teacher_id__in=ids, starts__lte=end, ends__gte=start)
    return {
        'Departments': ', '.join(d.name for d in depts) or '—',
        'Teachers in the department': len(ids),
        'Lesson plans and notes written': notes.count(),
        'Sent for review': notes.exclude(status=LessonNote.DRAFT).count(),
        'Approved': notes.filter(status=LessonNote.APPROVED).count(),
        'Sent back for correction': notes.filter(status=LessonNote.RETURNED).count(),
        'Lessons observed': obs.count(),
        'Average observation score': f'{round(sum(pct) / len(pct))}%' if pct else '—',
        'Lessons observed with a video shown': f'{obs.filter(video_shown=True).count()} of {obs.exclude(video_shown=None).count()}',
        'Book inspections': BookCheck.objects.filter(teacher_id__in=ids, date__gte=start, date__lte=end).count(),
        '2-weekly progress reports received': progress.exclude(status=ProgressReport.DRAFT).count(),
    }


def draft_report(tenant, user, kind, start, end, facts, hod_reports=(), notes=''):
    """{'summary', 'findings', 'actions'} for an HOD ('HOD') or quality assurance ('QA') report."""
    who = ("a head of department reporting to quality assurance" if kind == 'HOD'
           else "the quality assurance officer reporting to the principal and head of school")
    parts = [f'You are {who}. Period: {start:%-d %B %Y} to {end:%-d %B %Y}.',
             'FIGURES FOR THE PERIOD:\n' + '\n'.join(f'- {k}: {v}' for k, v in facts.items())]
    if hod_reports:
        parts.append("HEADS OF DEPARTMENT'S REPORTS:\n" + '\n\n'.join(
            f'{r.author.full_name}: {r.title}\nDone: {_clip(r.summary, 900)}\nStrengths/concerns: {_clip(r.findings, 600)}'
            f'\nNext steps: {_clip(r.actions, 400)}' for r in hod_reports))
    if notes:
        parts.append("AUTHOR'S OWN NOTES (use them):\n" + _clip(notes, 2000))
    parts.append('Write: summary (what was done, 80-180 words, with the key numbers), findings (strengths, then '
                 'concerns, as "- " bullet points), actions (recommendations and next steps with who should act, as '
                 '"- " bullet points). Do not invent numbers or names that are not given.\n'
                 'JSON: {"summary": "...", "findings": "...", "actions": "..."}')
    result = complete(tenant, 'qa_report', SYSTEM_REPORT, '\n\n'.join(parts), user=user, json_mode=True,
                      max_tokens=1600, temperature=0.4)
    data = result.data if isinstance(result.data, dict) else {}
    out = {k: _clip(data.get(k), 5000) for k in ('summary', 'findings', 'actions')}
    if not out['summary']:
        raise AIError('The AI did not return a draft. Try again in a moment.')
    return out
