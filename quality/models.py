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
