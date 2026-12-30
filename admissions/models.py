"""
admissions/models.py
────────────────────
The admissions funnel: a parent applies on the school's public page, staff move
the application through screening, exam, interview and an offer, and an accepted
applicant becomes a Student in one click.

Everything here is per school (TenantModelMixin + TenantManager).
"""
from django.db import models

from tenants.managers import TenantManager, TenantModelMixin
from security.media import signed_storage


DEFAULT_DECLARATION = (
    "I declare that the above information is accurate to the best of my knowledge, and I understand perfectly the "
    "condition for admission that any offer of a place which may be made by the school will be conditional upon this "
    "information being true. If my child is accepted, I undertake to pay the fees promptly (on or before the start of "
    "each term of study) and to pay promptly upon being invoiced any supplementary charges, which my child may require "
    "(such as the costs of educational trips, uniforms, books, damages, etc). I understand that the school will always "
    "contact me in case of emergency.")
DEFAULT_RULES = "\n".join([
    "All pupils must resume to school by 7:30am and latest by 7:45am. Once the school gates are closed, parents are "
    "expected to take their children back home.",
    "Parents are expected to pick their children/wards from the school immediately after closing, and the school shall "
    "not be held responsible if parent(s) fail to pick their children/wards an hour after school (2:00pm for non-extra "
    "lesson students and 3:00pm for lesson students).",
    "School fees are subject to change depending on the prevailing circumstances.",
    "Parents will not unduly interfere with the school's academic activities, which are determined by the school's "
    "general academic programme.",
    "The end of every term signifies the end of the contract for the term, and the payment of new school fees signifies "
    "the beginning of a new contract for the term.",
    "The school's terms and conditions apply.",
    "The school reserves the right to expel a child if he/she poses a threat to the school or other students.",
    "In case of non-provision of an active phone number and not picking the school's calls, the parent/guardian shall be "
    "held responsible.",
])


class AdmissionSettings(TenantModelMixin, models.Model):
    """One row per school: how its admissions behave."""

    applications_open = models.BooleanField(
        default=False, help_text="Show the public application form for this school.")
    session = models.ForeignKey(
        'academics.AcademicSession', on_delete=models.SET_NULL, null=True, blank=True,
        help_text="Session applicants are applying for.")
    application_fee = models.DecimalField(
        max_digits=10, decimal_places=2, default=0,
        help_text="Charged before an application is submitted. 0 means free.")

    # Admission numbers, e.g. INT/0042
    number_format = models.CharField(
        max_length=60, default='{prefix}/{seq:04d}',
        help_text="Tokens: {prefix} {year} {short_year} {class} {seq}. "
                  "Example: {prefix}/{seq:04d} → INT/0042, or {prefix}/{year}/{seq:04d} → INT/2026/0042")
    number_prefix = models.CharField(max_length=20, blank=True,
                                     help_text="Leave blank to use the first three letters of the school's name.")
    next_number = models.PositiveIntegerField(default=1)

    require_documents = models.BooleanField(
        default=False, help_text="Applicants must attach at least one document.")
    instructions = models.TextField(
        blank=True, help_text="Shown at the top of the public application form.")
    # The paper form's declaration and its Part II rules; the parent reads and accepts them on the online form
    declaration_text = models.TextField(blank=True, default=DEFAULT_DECLARATION,
                                        help_text="The declaration the parent accepts (part A of the form).")
    rules_text = models.TextField(blank=True, default=DEFAULT_RULES,
                                  help_text="Part II — the school's rules, one per line. The parent reads and accepts them.")
    fee_not_refundable = models.BooleanField(default=True, help_text='Say on the form that the registration fee is not refundable.')

    # The school's bank account for the application fee: shown to the parent, who says when they have paid
    bank_name = models.CharField(max_length=80, blank=True)
    account_name = models.CharField(max_length=120, blank=True)
    account_number = models.CharField(max_length=10, blank=True)
    transfer_note = models.CharField(max_length=255, blank=True,
                                     help_text='Shown with the account details, e.g. where to send the receipt.')

    objects = TenantManager()

    @property
    def takes_transfers(self):
        """The school's bank account is filled in: parents may pay the application fee by transfer."""
        return bool(self.bank_name and self.account_name and self.account_number)

    class Meta:
        verbose_name = 'Admission settings'
        verbose_name_plural = 'Admission settings'

    def __str__(self):
        return f"Admission settings — {self.tenant}"


class AdmissionQuota(TenantModelMixin, models.Model):
    """Seats available in a class, so a school can stop over-offering."""

    school_class = models.ForeignKey('users.Class', on_delete=models.CASCADE,
                                     related_name='admission_quotas')
    seats = models.PositiveIntegerField(default=0, help_text="0 means no limit.")

    objects = TenantManager()

    class Meta:
        unique_together = ('tenant', 'school_class')

    def __str__(self):
        return f"{self.school_class} — {self.seats} seats"


class Application(TenantModelMixin, models.Model):
    """One applicant, moving through the admissions pipeline."""

    NEW = 'NEW'
    SCREENING = 'SCREENING'
    EXAM = 'EXAM'
    INTERVIEW = 'INTERVIEW'
    OFFERED = 'OFFERED'
    ACCEPTED = 'ACCEPTED'
    ENROLLED = 'ENROLLED'
    WAITLIST = 'WAITLIST'
    REJECTED = 'REJECTED'
    WITHDRAWN = 'WITHDRAWN'

    STATUS_CHOICES = [
        (NEW, 'Applied'),
        (SCREENING, 'Screening'),
        (EXAM, 'Entrance exam'),
        (INTERVIEW, 'Interview'),
        (OFFERED, 'Offer sent'),
        (ACCEPTED, 'Offer accepted'),
        (ENROLLED, 'Enrolled'),
        (WAITLIST, 'Waitlisted'),
        (REJECTED, 'Not offered'),
        (WITHDRAWN, 'Withdrawn'),
    ]
    #: Stages shown as columns on the pipeline board, in order.
    PIPELINE = [NEW, SCREENING, EXAM, INTERVIEW, OFFERED, ACCEPTED, ENROLLED]
    #: Statuses that no longer need action.
    CLOSED = [ENROLLED, REJECTED, WITHDRAWN]

    GENDER_CHOICES = [('Male', 'Male'), ('Female', 'Female')]
    SOURCE_CHOICES = [
        ('WORD_OF_MOUTH', 'Friend or family'), ('SOCIAL', 'Social media'),
        ('WEBSITE', 'School website'), ('RADIO', 'Radio or TV'),
        ('BANNER', 'Banner or flyer'), ('EVENT', 'School event'),
        ('OTHER', 'Somewhere else'),
    ]

    reference = models.CharField(max_length=20, db_index=True,
                                 help_text="Quoted by the parent when checking status.")

    # The child
    full_name = models.CharField(max_length=255)
    gender = models.CharField(max_length=10, choices=GENDER_CHOICES, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    passport = models.ImageField(upload_to='admissions/passports/', storage=signed_storage, blank=True, null=True)
    applying_for = models.ForeignKey('users.Class', on_delete=models.SET_NULL, null=True,
                                     blank=True, related_name='applications')
    class_wanted = models.CharField(max_length=80, blank=True,
                                    help_text='The class the parent wrote on the form (matched to a class when it can be)')
    session = models.ForeignKey('academics.AcademicSession', on_delete=models.SET_NULL,
                                null=True, blank=True, related_name='applications')
    previous_school = models.CharField(max_length=255, blank=True)
    # A. Candidate's personal data (as on the school's paper form)
    religion = models.CharField(max_length=20, blank=True)
    nationality = models.CharField(max_length=60, blank=True, default='Nigerian')
    state_of_origin = models.CharField(max_length=40, blank=True)
    languages = models.CharField('Languages fluent in', max_length=160, blank=True)
    last_class = models.CharField('Last class attended', max_length=80, blank=True)
    previous_schools = models.TextField('Previous schools attended (with dates)', blank=True)
    has_ailment = models.BooleanField('Suffers any ailment or allergy', null=True, blank=True)
    ailment_details = models.CharField(max_length=255, blank=True)
    takes_medication = models.BooleanField('Takes any medication', null=True, blank=True)
    medication_details = models.CharField(max_length=255, blank=True)

    # B. Parents' / guardians' data
    father_name = models.CharField(max_length=160, blank=True)
    father_occupation = models.CharField('Father\'s occupation / place of work', max_length=160, blank=True)
    father_address = models.CharField(max_length=255, blank=True)
    father_email = models.EmailField(blank=True)
    father_phone = models.CharField(max_length=20, blank=True)
    mother_name = models.CharField(max_length=160, blank=True)
    mother_occupation = models.CharField('Mother\'s occupation / place of work', max_length=160, blank=True)
    mother_address = models.CharField(max_length=255, blank=True)
    mother_email = models.EmailField(blank=True)
    mother_phone = models.CharField(max_length=20, blank=True)
    emergency_phone = models.CharField('In case of emergency, contact', max_length=20, blank=True)
    # Part II: the declaration and the rules, accepted by the person making the application
    declared_at = models.DateTimeField(null=True, blank=True)
    declared_by = models.CharField(max_length=160, blank=True, help_text='The name typed by the person accepting.')

    # The parent or guardian (the person making the application, and the school's main contact)
    parent_name = models.CharField(max_length=255)
    parent_phone = models.CharField(max_length=20)
    parent_email = models.EmailField(blank=True)
    relationship = models.CharField(max_length=40, blank=True,
                                    help_text="Mother, father, guardian…")
    address = models.TextField(blank=True)

    # Where the family heard about the school
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, blank=True)
    source_detail = models.CharField(max_length=120, blank=True)

    # Entrance exam / interview scheduling
    exam_date = models.DateTimeField(null=True, blank=True,
                                     help_text="When the applicant should come in.")
    exam_venue = models.CharField(max_length=160, blank=True)
    exam_notified_at = models.DateTimeField(null=True, blank=True)

    # Progress
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=NEW, db_index=True)
    exam_score = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    interview_score = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    decision_note = models.TextField(blank=True)
    offer_expires_on = models.DateField(null=True, blank=True)

    # Application fee
    fee_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    fee_paid = models.BooleanField(default=False)
    fee_reference = models.CharField(max_length=80, blank=True)
    fee_paid_at = models.DateTimeField(null=True, blank=True)

    # The parent's word that they paid by bank transfer, until the school confirms it (or did not receive it)
    TRANSFER_PENDING, TRANSFER_CONFIRMED, TRANSFER_NOT_RECEIVED = 'PENDING', 'CONFIRMED', 'NOT_RECEIVED'
    TRANSFER_STATUSES = [(TRANSFER_PENDING, 'Awaiting confirmation'), (TRANSFER_CONFIRMED, 'Confirmed'),
                         (TRANSFER_NOT_RECEIVED, 'Not received')]
    transfer_status = models.CharField(max_length=12, choices=TRANSFER_STATUSES, blank=True, db_index=True)
    transfer_payer = models.CharField('Paid by (account name)', max_length=160, blank=True)
    transfer_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    transfer_date = models.DateField(null=True, blank=True)
    transfer_reference = models.CharField('Transfer reference / session ID', max_length=80, blank=True)
    transfer_proof = models.FileField(upload_to='admissions/transfers/', storage=signed_storage, blank=True, null=True)
    transfer_claimed_at = models.DateTimeField(null=True, blank=True)
    transfer_checked_by = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True,
                                            related_name='+')
    transfer_checked_at = models.DateTimeField(null=True, blank=True)
    transfer_check_note = models.CharField(max_length=255, blank=True,
                                           help_text='Why the school could not find the payment.')

    # Offer letter
    offer_sent_at = models.DateTimeField(null=True, blank=True)

    # Links discovered or created along the way
    sibling_of = models.ForeignKey('users.Student', on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='sibling_applications',
                                   help_text="Matched by guardian phone or email.")
    student = models.OneToOneField('users.Student', on_delete=models.SET_NULL, null=True,
                                   blank=True, related_name='application',
                                   help_text="Created when the applicant is enrolled.")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()

    class Meta:
        ordering = ['-created_at']
        unique_together = ('tenant', 'reference')
        indexes = [models.Index(fields=['tenant', 'status'])]

    def __str__(self):
        return f"{self.reference} — {self.full_name}"

    @property
    def is_closed(self):
        return self.status in self.CLOSED

    @property
    def total_score(self):
        scores = [s for s in (self.exam_score, self.interview_score) if s is not None]
        return sum(scores) if scores else None

    @property
    def age(self):
        if not self.date_of_birth:
            return None
        from datetime import date
        today = date.today()
        return today.year - self.date_of_birth.year - (
            (today.month, today.day) < (self.date_of_birth.month, self.date_of_birth.day))


class ApplicationDocument(TenantModelMixin, models.Model):
    """Birth certificate, last report card, passport photo…"""

    KIND_CHOICES = [
        ('BIRTH_CERT', 'Birth certificate'),
        ('LAST_RESULT', 'Last school result'),
        ('TRANSFER', 'Transfer certificate'),
        ('PASSPORT', 'Passport photograph'),
        ('ATTESTATION', 'Attestation from last school'),
        ('OTHER', 'Other document'),
    ]

    application = models.ForeignKey(Application, on_delete=models.CASCADE,
                                    related_name='documents')
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default='OTHER')
    file = models.FileField(upload_to='admissions/documents/', storage=signed_storage)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    objects = TenantManager()

    def __str__(self):
        return f"{self.get_kind_display()} — {self.application.reference}"


class ApplicationEvent(TenantModelMixin, models.Model):
    """An audit trail: every status change and note, with who did it."""

    application = models.ForeignKey(Application, on_delete=models.CASCADE,
                                    related_name='events')
    from_status = models.CharField(max_length=12, blank=True)
    to_status = models.CharField(max_length=12, blank=True)
    note = models.TextField(blank=True)
    actor = models.ForeignKey('users.User', on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantManager()

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.application.reference}: {self.from_status or '—'} → {self.to_status or 'note'}"
