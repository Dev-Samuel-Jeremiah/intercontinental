"""
Reports up the line.

- A head of department writes a report of their department's work; it goes to quality assurance.
- Quality assurance writes its own report — or compiles the HODs' reports, with the school's quality figures for the
  period — and sends it to the principal / head of school (and anyone else in leadership they choose).
Recipients are told on their notification bell, open the report, and can reply.
"""
from collections import OrderedDict
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from users.models import Staff

from .models import QualityReport, QualityReportRead
from . import services as svc


class ReportError(ValueError):
    pass


LEADER_ROLES = Staff.LEADERSHIP_ROLES + ('PROPRIETOR', 'ADMIN')
ATTACH_EXT = ('.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.jpg', '.jpeg', '.png')


def role_of(user):
    """'QA' (quality assurance writes to the leadership), 'HOD' (a head of department writes to QA) or ''."""
    staff = svc.staff_of(user)
    if staff is not None and staff.role == 'QA':
        return 'QA'
    if staff is not None and svc.is_hod(user):
        return 'HOD'
    if getattr(user, 'is_superuser', False) or (staff is not None and staff.role == 'ADMIN'):
        return 'QA'
    return ''


def qa_officers(tenant):
    return Staff.objects.filter(tenant=tenant, role='QA', user__is_active=True).order_by('full_name')


def leaders(tenant):
    """Who a QA report can go to: the school's heads first (principal, head of school…), then the proprietor and
    administrators."""
    order = {r: i for i, r in enumerate(LEADER_ROLES)}
    people = list(Staff.objects.filter(tenant=tenant, role__in=LEADER_ROLES, user__is_active=True))
    return sorted(people, key=lambda s: (order.get(s.role, 99), s.full_name))


def may_see(user, report):
    staff = svc.staff_of(user)
    if staff is not None and (report.author_id == staff.pk or report.recipients.filter(pk=staff.pk).exists()):
        return True
    from users.views_profile import can_manage
    if can_manage(user):
        return report.status == QualityReport.SENT
    # Quality assurance sees every HOD report sent to QA
    return report.kind == QualityReport.HOD and report.status == QualityReport.SENT and role_of(user) == 'QA'


def inbox(user):
    staff = svc.staff_of(user)
    qs = QualityReport.objects.filter(status=QualityReport.SENT).select_related('author')
    if staff is None:
        from users.views_profile import can_manage
        return qs if can_manage(user) else qs.none()
    return qs.filter(recipients=staff).distinct()


def save(report, data, files, user, *, author=None):
    """Fill a draft from the posted form (title, dates, summary, findings, actions, recipients, attachment)."""
    from datetime import date
    author = author or report.author
    if report.pk and report.status == QualityReport.SENT:
        raise ReportError('This report has been sent and can no longer be changed.')
    try:
        start = date.fromisoformat(data.get('period_start') or '')
        end = date.fromisoformat(data.get('period_end') or '')
    except ValueError:
        raise ReportError('Give the period the report covers (from and to).')
    if end < start:
        raise ReportError('The period ends before it starts.')
    summary = (data.get('summary') or '').strip()
    if len(summary) < 20:
        raise ReportError('Write what was done in the period (at least a few lines).')
    report.title = (data.get('title') or '').strip()[:160] or default_title(report.kind, start, end, author)
    report.period_start, report.period_end = start, end
    report.summary = summary
    report.findings = (data.get('findings') or '').strip()
    report.actions = (data.get('actions') or '').strip()
    report.author = author
    upload = files.get('attachment') if files else None
    if upload:
        import os
        if os.path.splitext(upload.name)[1].lower() not in ATTACH_EXT:
            raise ReportError('Attach a PDF, Word, Excel, PowerPoint or photo file.')
        if upload.size > 15 * 1024 * 1024:
            raise ReportError('The attachment is larger than 15 MB.')
        report.attachment, report.attachment_name = upload, upload.name[:160]
    report.save()
    if report.kind == QualityReport.QA:
        chosen = [int(x) for x in data.getlist('recipients') if str(x).isdigit()] if hasattr(data, 'getlist') else []
        report.recipients.set([s for s in leaders(report.tenant) if s.pk in chosen])
    else:
        report.recipients.set(qa_officers(report.tenant))
    return report


def default_title(kind, start, end, author):
    span = f'{start:%-d %b} – {end:%-d %b %Y}'
    if kind == QualityReport.HOD:
        from .services import hod_departments
        dept = ', '.join(d.name for d in hod_departments(author)) or author.full_name
        return f'{dept} — HOD report, {span}'
    return f'Quality assurance report, {span}'


def send(report, user):
    if report.status == QualityReport.SENT:
        raise ReportError('This report has already been sent.')
    people = list(report.recipients.select_related('user'))
    if not people:
        raise ReportError('Choose who the report goes to.' if report.kind == QualityReport.QA else
                          'There is no quality assurance officer to send it to yet. Ask the administrator to give '
                          'someone the Quality Assurance role.')
    report.status, report.sent_at = QualityReport.SENT, timezone.now()
    report.save(update_fields=['status', 'sent_at'])
    url = reverse('quality:report', args=[report.pk])
    for person in people:
        if person.user_id:
            svc.tell(person.user, f'New report from {report.author.full_name}', report.title, url, user)
    return len(people)


def mark_read(report, staff):
    if staff is None or not report.recipients.filter(pk=staff.pk).exists():
        return None
    read, _ = QualityReportRead.objects.get_or_create(tenant_id=report.tenant_id, report=report, staff=staff)
    return read


def respond(report, staff, text, user):
    read = mark_read(report, staff)
    if read is None:
        raise ReportError('Only the people the report was sent to can reply.')
    text = (text or '').strip()
    if not text:
        raise ReportError('Write your reply.')
    read.response, read.responded_at = text[:3000], timezone.now()
    read.save(update_fields=['response', 'responded_at'])
    if report.author.user_id:
        svc.tell(report.author.user, f'{staff.full_name} replied to your report', text[:120],
                 reverse('quality:report', args=[report.pk]), user)
    return read


# ── Compiling the HODs' reports ─────────────────────────────────────────────

def figures(tenant, start, end):
    """The school's quality figures for a period, for the QA report."""
    from django.db.models import Avg
    from curriculum.models import LessonNote, LessonObservation
    from .models import BookCheck
    obs = list(LessonObservation.objects.filter(tenant=tenant, date__gte=start, date__lte=end))
    obs_pct = [o.percent for o in obs if o.percent is not None]
    vids = svc.video_use(tenant, start, end)
    seen = sum(v['n'] for v in vids.values())
    books = BookCheck.objects.filter(tenant=tenant, date__gte=start, date__lte=end)
    plans = LessonNote.objects.filter(tenant=tenant, created_at__date__gte=start, created_at__date__lte=end)
    sent = plans.exclude(status=LessonNote.DRAFT)
    from .models import ProgressReport
    progress = ProgressReport.objects.filter(tenant=tenant, starts__lte=end, ends__gte=start)
    return OrderedDict([
        ('Lessons observed', len(obs)),
        ('Average observation score', f'{round(sum(obs_pct) / len(obs_pct))}%' if obs_pct else '—'),
        ('Lessons where a video was shown', f'{round(100 * sum(v["yes"] for v in vids.values()) / seen)}% of {seen}'
         if seen else '—'),
        ('Book inspections', books.count()),
        ('Average book inspection score', f'{round(books.aggregate(a=Avg("overall"))["a"])}%' if books.exists() else '—'),
        ('Lesson plans and notes sent for review', sent.count()),
        ('Approved', sent.filter(status=LessonNote.APPROVED).count()),
        ('2-weekly progress reports submitted', progress.filter(status=ProgressReport.SUBMITTED).count()),
    ])


def compile_draft(user, hod_reports, start=None, end=None):
    """A draft QA report made from the chosen HOD reports (and the quality figures for their period)."""
    hod_reports = list(hod_reports)
    if not hod_reports:
        raise ReportError("Tick the HODs' reports to compile.")
    author = svc.staff_of(user)
    if author is None:
        raise ReportError('Only staff can write reports.')
    start = start or min(r.period_start for r in hod_reports)
    end = end or max(r.period_end for r in hod_reports)
    def block(field):
        parts = []
        for r in hod_reports:
            text = (getattr(r, field) or '').strip()
            if text:
                parts.append(f'{r.author.full_name} ({_dept(r.author)}):\n{text}')
        return '\n\n'.join(parts)
    report = QualityReport.objects.create(
        tenant=author.tenant, kind=QualityReport.QA, author=author,
        title=default_title(QualityReport.QA, start, end, author), period_start=start, period_end=end,
        summary=('Compiled from the reports of the heads of department, with quality assurance\'s figures for the '
                 'period.\n\n' + block('summary')),
        findings=block('findings'), actions=block('actions'), figures=figures(author.tenant, start, end))
    report.sources.set(hod_reports)
    report.recipients.set([s for s in leaders(author.tenant) if s.role in Staff.LEADERSHIP_ROLES][:3])
    return report


def _dept(staff):
    from .services import hod_departments
    return ', '.join(d.name for d in hod_departments(staff)) or staff.get_role_display()


def recent_period():
    """The last two weeks, to start a report with."""
    today = timezone.localdate()
    return today - timedelta(days=13), today
