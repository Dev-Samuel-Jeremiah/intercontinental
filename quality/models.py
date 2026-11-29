"""
Quality assurance: the monitoring cycle (planning checks by HODs, lesson observations, book inspections, HOD
reviews) and the development that follows it (support plans with targets and check-ins, training sessions).

Lesson plans and notes live in curriculum (LessonNote, reviewed by the HOD); lesson observations in curriculum
(LessonObservation); appraisals in hr. This app adds what was missing and brings it all together.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

from tenants.managers import TenantManager, TenantModelMixin

USER = settings.AUTH_USER_MODEL
SCALE = [(1, 'Needs improvement'), (2, 'Fair'), (3, 'Good'), (4, 'Excellent')]

BOOK_CRITERIA = [
    'Marking is up to date',
    'Quality of written feedback',
    'Students respond to feedback (corrections done)',
    'Presentation and neatness',
    'Work covers the scheme of work',
    'Homework / classwork set regularly',
    'Work is pitched at the right level',
    'Evidence of progress over time',
]
HOD_CRITERIA = [
    'Reviews lesson plans and notes on time',
    'Quality of feedback given to teachers',
    'Observes lessons in the department',
    'Checks students\' books in the department',
    'Supports and develops the department\'s teachers',
    'Scheme of work coverage and department results',
    'Department meetings and records',
]
AREAS = [
    ('PLANNING', 'Lesson planning'), ('SUBJECT', 'Subject knowledge'), ('DELIVERY', 'Teaching methods'),
    ('MANAGEMENT', 'Classroom management'), ('ASSESSMENT', 'Assessment, marking & feedback'),
    ('INCLUSION', "Meeting every learner's needs"), ('ICT', 'Use of ICT'),
    ('CONDUCT', 'Punctuality & professional conduct'), ('RESULTS', "Students' results"),
    ('LEADERSHIP', 'Leading a department'), ('OTHER', 'Other'),
]


class QASettings(TenantModelMixin, models.Model):
    expect_plans = models.BooleanField(default=True, help_text='Teachers submit a lesson plan each week')
    expect_notes = models.BooleanField(default=True, help_text='Teachers submit a lesson note each week')
    due_offset = models.SmallIntegerField(default=0, help_text='Days from the Monday of the week: 0 = Monday, '
                                                               '-3 = the Friday before')
    review_target_hours = models.PositiveSmallIntegerField(default=48, help_text='HODs review within this time')
    green_at = models.PositiveSmallIntegerField(default=75, help_text='QA score for "Doing well"')
    amber_at = models.PositiveSmallIntegerField(default=55, help_text='QA score below which a teacher needs support')
    book_criteria = models.TextField(default='\n'.join(BOOK_CRITERIA))
    hod_criteria = models.TextField(default='\n'.join(HOD_CRITERIA))

    objects = TenantManager()

    @property
    def due_label(self):
        return {-3: 'the Friday before the week', -2: 'the Saturday before the week', -1: 'the Sunday before the week',
                0: 'the Monday of the week', 1: 'the Tuesday of the week', 4: 'the Friday of the week'}.get(
            self.due_offset, f'{self.due_offset} day(s) from the Monday')

    @staticmethod
    def lines(text):
        return [c.strip() for c in (text or '').splitlines() if c.strip()]


class BookCheck(TenantModelMixin, models.Model):
    """A book inspection (work scrutiny): a sample of students' exercise books for one teacher's class."""
    teacher = models.ForeignKey('users.Staff', on_delete=models.CASCADE, related_name='book_checks')
    subject = models.ForeignKey('users.Subject', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    school_class = models.ForeignKey('users.Class', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    date = models.DateField(default=timezone.localdate)
    inspector = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name='+')
    books_seen = models.PositiveSmallIntegerField(default=5)
    scores = models.JSONField(default=list, help_text='[{"criterion", "score" 1–4, "comment"}]')
    overall = models.PositiveSmallIntegerField(default=0, help_text='0–100')
    strengths = models.TextField(blank=True)
    improvements = models.TextField(blank=True)
    follow_up_on = models.DateField(null=True, blank=True)
    shared = models.BooleanField(default=True, help_text='The teacher can see it')
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantManager()

    class Meta:
        ordering = ['-date', '-created_at']


def _private():
    from users.models import PrivateStorage
    return PrivateStorage()


def _upload(instance, filename):
    import os
    import uuid
    ext = os.path.splitext(filename)[1].lower()[:8]
    return f"quality/{instance.tenant_id}/{instance.__class__.__name__.lower()}/{uuid.uuid4().hex}{ext}"


class BookEvidence(TenantModelMixin, models.Model):
    """A photo (or file) from a book inspection: the page that shows the teacher doing the right thing — or not."""
    GOOD, CONCERN = 'GOOD', 'CONCERN'
    VERDICTS = [(GOOD, 'Good practice'), (CONCERN, 'Needs attention')]
    inspection = models.ForeignKey(BookCheck, on_delete=models.CASCADE, related_name='evidence')
    file = models.FileField(upload_to=_upload, storage=_private)
    name = models.CharField(max_length=160, blank=True, help_text='The file name as uploaded')
    caption = models.CharField(max_length=255, blank=True)
    verdict = models.CharField(max_length=7, choices=VERDICTS, blank=True)
    uploaded_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantManager()

    class Meta:
        ordering = ['created_at']

    @property
    def is_image(self):
        return (self.name or self.file.name or '').lower().rsplit('.', 1)[-1] in ('jpg', 'jpeg', 'png', 'webp', 'gif')


class HodReview(TenantModelMixin, models.Model):
    """Quality assurance's review of a head of department's work."""
    hod = models.ForeignKey('users.Staff', on_delete=models.CASCADE, related_name='hod_reviews')
    department = models.ForeignKey('curriculum.Department', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    date = models.DateField(default=timezone.localdate)
    reviewer = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name='+')
    scores = models.JSONField(default=list)
    overall = models.PositiveSmallIntegerField(default=0)
    strengths = models.TextField(blank=True)
    actions = models.TextField(blank=True, help_text='What the HOD must do next')
    follow_up_on = models.DateField(null=True, blank=True)
    shared = models.BooleanField(default=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantManager()

    class Meta:
        ordering = ['-date', '-created_at']


class DevelopmentPlan(TenantModelMixin, models.Model):
    """A member of staff's improvement / development plan: areas, targets, support, a coach, review dates."""
    ACTIVE, COMPLETED, EXTENDED, CLOSED = 'ACTIVE', 'COMPLETED', 'EXTENDED', 'CLOSED'
    STATUSES = [(ACTIVE, 'In progress'), (EXTENDED, 'Extended'), (COMPLETED, 'Targets met'), (CLOSED, 'Closed')]
    staff = models.ForeignKey('users.Staff', on_delete=models.CASCADE, related_name='support_plans')
    areas = models.JSONField(default=list)
    reason = models.TextField(help_text='What was seen, and where (observation, book check, planning…)')
    targets = models.TextField(help_text='One target per line: specific and checkable')
    support = models.TextField(blank=True, help_text='Coaching, training, peer observation, resources…')
    coach = models.ForeignKey('users.Staff', on_delete=models.SET_NULL, null=True, blank=True, related_name='coaching')
    starts = models.DateField(default=timezone.localdate)
    review_on = models.DateField()
    ends_on = models.DateField()
    status = models.CharField(max_length=9, choices=STATUSES, default=ACTIVE)
    outcome = models.TextField(blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)

    objects = TenantManager()

    class Meta:
        ordering = ['status', 'review_on']

    @property
    def open(self):
        return self.status in (self.ACTIVE, self.EXTENDED)

    @property
    def target_list(self):
        return [t.strip() for t in self.targets.splitlines() if t.strip()]

    @property
    def area_labels(self):
        names = dict(AREAS)
        return [names.get(a, a) for a in self.areas]


class DevelopmentCheckIn(TenantModelMixin, models.Model):
    PROGRESS = [(1, 'Not yet'), (2, 'Some progress'), (3, 'Good progress'), (4, 'Target met')]
    plan = models.ForeignKey(DevelopmentPlan, on_delete=models.CASCADE, related_name='checkins')
    date = models.DateField(default=timezone.localdate)
    by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name='+')
    progress = models.PositiveSmallIntegerField(choices=PROGRESS, default=2)
    note = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantManager()

    class Meta:
        ordering = ['-date', '-created_at']


class Training(TenantModelMixin, models.Model):
    """A staff development (CPD) session run or arranged by quality assurance."""
    title = models.CharField(max_length=160)
    area = models.CharField(max_length=12, choices=AREAS, default='DELIVERY')
    date = models.DateField()
    time = models.CharField(max_length=40, blank=True)
    venue = models.CharField(max_length=120, blank=True)
    facilitator = models.CharField(max_length=120, blank=True)
    description = models.TextField(blank=True)
    hours = models.DecimalField(max_digits=5, decimal_places=1, default=1)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantManager()

    class Meta:
        ordering = ['-date']


class TrainingSeat(TenantModelMixin, models.Model):
    """A member of staff on a training: recommended (and why), attended or missed, and its impact."""
    RECOMMENDED, ATTENDED, MISSED = 'RECOMMENDED', 'ATTENDED', 'MISSED'
    STATUSES = [(RECOMMENDED, 'Recommended'), (ATTENDED, 'Attended'), (MISSED, 'Missed')]
    training = models.ForeignKey(Training, on_delete=models.CASCADE, related_name='seats')
    staff = models.ForeignKey('users.Staff', on_delete=models.CASCADE, related_name='training_seats')
    status = models.CharField(max_length=11, choices=STATUSES, default=RECOMMENDED)
    reason = models.CharField(max_length=255, blank=True, help_text='Why this person should attend')
    impact = models.PositiveSmallIntegerField(null=True, blank=True, help_text='1–5: did it make a difference?')
    reflection = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantManager()

    class Meta:
        ordering = ['staff__full_name']
        constraints = [models.UniqueConstraint(fields=['training', 'staff'], name='one_seat_per_staff_per_training')]


# ─────────────────────────────────────────────────────────────────────────────
# Reports up the line: HODs report to quality assurance; quality assurance compiles them, with its own findings,
# into a report for the principal / head of school.
# ─────────────────────────────────────────────────────────────────────────────

class QualityReport(TenantModelMixin, models.Model):
    HOD, QA = 'HOD', 'QA'
    KINDS = [(HOD, "Head of department's report to quality assurance"),
             (QA, "Quality assurance report to the school's leadership")]
    DRAFT, SENT = 'DRAFT', 'SENT'
    STATUSES = [(DRAFT, 'Draft'), (SENT, 'Sent')]

    kind = models.CharField(max_length=3, choices=KINDS)
    author = models.ForeignKey('users.Staff', on_delete=models.CASCADE, related_name='quality_reports')
    title = models.CharField(max_length=160)
    period_start = models.DateField()
    period_end = models.DateField()
    summary = models.TextField('What was done')
    findings = models.TextField('Strengths and concerns', blank=True)
    actions = models.TextField('Recommendations and next steps', blank=True)
    figures = models.JSONField(default=dict, blank=True, help_text='Quality figures for the period (QA reports)')
    attachment = models.FileField(upload_to=_upload, storage=_private, blank=True, null=True)
    attachment_name = models.CharField(max_length=160, blank=True)
    recipients = models.ManyToManyField('users.Staff', blank=True, related_name='quality_reports_received')
    sources = models.ManyToManyField('self', symmetrical=False, blank=True, related_name='compiled_into',
                                     help_text="The HOD reports a QA report was compiled from")
    status = models.CharField(max_length=5, choices=STATUSES, default=DRAFT)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()

    class Meta:
        ordering = ['-period_end', '-created_at']

    def __str__(self):
        return self.title


class QualityReportRead(TenantModelMixin, models.Model):
    """A recipient opened the report (and may reply)."""
    report = models.ForeignKey(QualityReport, on_delete=models.CASCADE, related_name='reads')
    staff = models.ForeignKey('users.Staff', on_delete=models.CASCADE, related_name='+')
    read_at = models.DateTimeField(auto_now_add=True)
    response = models.TextField(blank=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    objects = TenantManager()

    class Meta:
        unique_together = ('report', 'staff')


# ─────────────────────────────────────────────────────────────────────────────
# Key performance indicators: what teachers are appraised on, published by quality assurance
# ─────────────────────────────────────────────────────────────────────────────

DEFAULT_KPIS = [
    ('Punctuality and attendance', 'In school and in class on time; clocks in daily; no unexplained absence.', 15),
    ('Dressing and appearance', "Neat, professional dress in line with the school's dress code.", 10),
    ('Classroom management', 'An orderly, safe class; clear routines; learners engaged and on task.', 15),
    ('Lesson planning', 'Lesson plans and notes in the school template, on time and approved.', 15),
    ('Use of video and visuals', 'A video shown to the learners in every lesson, used well.', 10),
    ('Differentiation', 'Every learner carried along: support, core and extension tasks.', 10),
    ('Marking and feedback', 'Books marked on time with helpful comments; corrections done.', 10),
    ("Learners' progress", "Learners' results and 2-weekly progress reports kept up to date.", 10),
    ('Professional conduct and teamwork', 'Respectful, cooperative, meets deadlines, works with parents.', 5),
]


class KPIFramework(TenantModelMixin, models.Model):
    """The KPIs quality assurance rates teachers on, so every teacher knows what they are appraised for."""
    title = models.CharField(max_length=160, default='Teacher key performance indicators')
    term = models.ForeignKey('academics.Term', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    items = models.JSONField(default=list, help_text='[{"name", "description", "weight"}]')
    notes = models.TextField(blank=True, help_text='How the KPIs are used (shown to teachers)')
    document = models.FileField(upload_to=_upload, storage=_private, blank=True, null=True)
    document_name = models.CharField(max_length=160, blank=True)
    published = models.BooleanField(default=False)
    updated_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()

    @property
    def total_weight(self):
        return sum(int(i.get('weight') or 0) for i in self.items or [])


# ─────────────────────────────────────────────────────────────────────────────
# 2-weekly learner progress: each teacher records every learner's progress every two weeks; quality assurance
# uses them to prepare each learner's report for parents on open day.
# ─────────────────────────────────────────────────────────────────────────────

RATINGS = [('EXCELLENT', 'Excellent'), ('GOOD', 'Good'), ('FAIR', 'Fair'), ('SUPPORT', 'Needs support')]


class ProgressReport(TenantModelMixin, models.Model):
    """Teacher → head of department (approves or sends back) → sectional heads and quality assurance (print)."""
    DRAFT, SUBMITTED, RETURNED, APPROVED = 'DRAFT', 'SUBMITTED', 'RETURNED', 'APPROVED'
    STATUSES = [(DRAFT, 'Draft'), (SUBMITTED, 'With the HOD'), (RETURNED, 'Sent back'), (APPROVED, 'Approved')]
    teacher = models.ForeignKey('users.Staff', on_delete=models.CASCADE, related_name='progress_reports')
    school_class = models.ForeignKey('users.Class', on_delete=models.CASCADE, related_name='+')
    subject = models.ForeignKey('users.Subject', on_delete=models.CASCADE, null=True, blank=True, related_name='+',
                                help_text="Blank: the form teacher's report on the whole class")
    term = models.ForeignKey('academics.Term', on_delete=models.CASCADE, related_name='+')
    fortnight = models.PositiveSmallIntegerField()
    starts = models.DateField()
    ends = models.DateField()
    note = models.TextField(blank=True, help_text='About the class as a whole')
    status = models.CharField(max_length=9, choices=STATUSES, default=DRAFT)
    submitted_at = models.DateTimeField(null=True, blank=True)
    hod = models.ForeignKey('users.Staff', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                            help_text='The head of department who reviews it')
    hod_comment = models.TextField(blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    forwarded_at = models.DateTimeField(null=True, blank=True)
    forwarded_to = models.ManyToManyField('users.Staff', blank=True, related_name='progress_reports_received',
                                          help_text='Sectional heads it was sent to (quality assurance always sees it)')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()

    class Meta:
        ordering = ['-term__start_date', '-fortnight', 'school_class__name']
        constraints = [models.UniqueConstraint(fields=['teacher', 'school_class', 'subject', 'term', 'fortnight'],
                                               name='one_progress_report_per_fortnight')]

    @property
    def label(self):
        return f'{self.subject.name if self.subject_id else "Form class"} · {self.school_class.name}'


class ProgressEntry(TenantModelMixin, models.Model):
    report = models.ForeignKey(ProgressReport, on_delete=models.CASCADE, related_name='entries')
    student = models.ForeignKey('users.Student', on_delete=models.CASCADE, related_name='progress_entries')
    rating = models.CharField(max_length=9, choices=RATINGS, blank=True)
    progress = models.CharField(max_length=300, blank=True, help_text='How the learner is doing')
    conduct = models.CharField(max_length=200, blank=True, help_text='Attitude and behaviour')
    target = models.CharField(max_length=200, blank=True, help_text='Next step for the learner')

    objects = TenantManager()

    class Meta:
        unique_together = ('report', 'student')


class OpenDayReport(TenantModelMixin, models.Model):
    """Quality assurance's report to a learner's parents for open day, from the 2-weekly progress reports."""
    student = models.ForeignKey('users.Student', on_delete=models.CASCADE, related_name='open_day_reports')
    term = models.ForeignKey('academics.Term', on_delete=models.CASCADE, related_name='+')
    summary = models.TextField(blank=True, help_text='Overall comment for the parents')
    strengths = models.TextField(blank=True)
    to_improve = models.TextField(blank=True)
    prepared_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name='+')
    updated_at = models.DateTimeField(auto_now=True)
    shared_at = models.DateTimeField(null=True, blank=True, help_text='Shared with the parents on the portal')

    objects = TenantManager()

    class Meta:
        unique_together = ('student', 'term')
