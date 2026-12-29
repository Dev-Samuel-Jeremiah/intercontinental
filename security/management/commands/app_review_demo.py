"""
manage.py app_review_demo [--school intercontinental] [--student PLAY/REVIEW] [--remove]

The app store reviewers' demonstration (Apple's guideline 2.1 asks for a student, a parent and a staff login with
something to look at in every feature): a class of its own, APP REVIEW CLASS, holding only the demo learner; a few
of the school's subjects with published sample scores for this term; two weeks of attendance; a lesson note in the
Learning Vault; a class test (CBT) and practice questions; homework; a class timetable; a notice and a message to
the class; a scheme of work and an approved lesson note; one sample fee for the class (it shows in the fee
reports, as owed, until --remove); and a demo teacher who teaches the class and is its form teacher, with a menu
of only its own class's pages. security/review.py keeps the accounts inside the demo class (their usernames go in
APP_REVIEW_ACCOUNTS).

Run it again to refresh the data (it never duplicates anything) or with --remove to take it all away and put the
demo learner back where it was (in no class). The demo teacher's password is shown when the account is made, and
again with --new-password.
"""
import secrets
from datetime import timedelta

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

CLASS_NAME = 'APP REVIEW CLASS'
TEACHER_USERNAME = 'appreview.teacher'
TEACHER_NAME = 'APP REVIEW TEACHER'
WANTED_SUBJECTS = ['MATHEMATICS', 'ENGLISH LANGUAGE', 'ENGLISH', 'BASIC SCIENCE', 'SCIENCE', 'SOCIAL STUDIES',
                   'COMPUTER STUDIES', 'BASIC TECHNOLOGY', 'CIVIC EDUCATION']
SCORES = [(14, 8, 9, 0, 55), (12, 9, 8, 0, 48), (15, 7, 9, 0, 61), (11, 8, 7, 0, 44)]   # ca1, ca2, ca3, essay, exam
FEE_NAME = 'Sample term fee (App Review demonstration)'
FEE_AMOUNT = 5000
TEST_TITLE = 'Place value: class test (sample)'
TOPIC = 'Place value'
# (question, [options], index of the right one, explanation): the class test and the practice questions
QUESTIONS = [
    ('What is the place value of 7 in 4,732?', ['7', '70', '700', '7,000'], 2,
     '7 is in the hundreds place, so it stands for 700.'),
    ('Round 2,468 to the nearest hundred.', ['2,400', '2,500', '2,470', '3,000'], 1,
     'The tens digit is 6 (5 or more), so round up to 2,500.'),
    ('Which number is three hundred and five thousand and twenty?', ['305,020', '350,020', '305,200', '30,520'], 0,
     '305 thousands and 20 ones: 305,020.'),
    ('What is 999 + 1?', ['1,000', '9,991', '1,001', '10,000'], 0, 'One more than 999 is 1,000.'),
    ('Which number is the largest?', ['98,999', '100,000', '99,990', '100,001'], 3,
     '100,001 has the most hundred-thousands and then the most ones.'),
    ('How many tens are there in 350?', ['3', '5', '35', '350'], 2, '350 = 35 tens.'),
]
TIMETABLE = [('Monday', 0, 1, 2), ('Tuesday', 1, 0, 3), ('Wednesday', 2, 3, 0), ('Thursday', 0, 2, 1), ('Friday', 3, 1, 0)]


def _pdf(title, lines):
    """A one-page PDF of plain text, without any library."""
    def esc(t):
        return t.replace('\\', '\\\\').replace('(', '\\(').replace(')', '\\)')
    text = ['BT', '/F1 20 Tf', '60 770 Td', f'({esc(title)}) Tj', '/F1 12 Tf', '0 -34 Td']
    for line in lines:
        text += [f'({esc(line)}) Tj', '0 -20 Td']
    text.append('ET')
    stream = '\n'.join(text).encode('latin-1', 'replace')
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R '
            b'/Resources << /Font << /F1 5 0 R >> >> >>',
            b'<< /Length ' + str(len(stream)).encode() + b' >>\nstream\n' + stream + b'\nendstream',
            b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    out, offsets = bytearray(b'%PDF-1.4\n'), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f'{i} 0 obj\n'.encode() + body + b'\nendobj\n'
    xref = len(out)
    out += f'xref\n0 {len(objs) + 1}\n0000000000 65535 f \n'.encode()
    out += b''.join(f'{o:010d} 00000 n \n'.encode() for o in offsets)
    out += f'trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
    return bytes(out)


class Command(BaseCommand):
    help = "Make (or refresh, or --remove) the app store reviewers' demonstration class, teacher and data."

    def add_arguments(self, parser):
        parser.add_argument('--school', default='intercontinental', help="The school's subdomain")
        parser.add_argument('--student', default='PLAY/REVIEW', help="The demo learner's admission number")
        parser.add_argument('--remove', action='store_true')
        parser.add_argument('--new-password', action='store_true', help="Give the demo teacher a new password")

    def handle(self, *args, **opts):
        from tenants.middleware import set_current_tenant
        from tenants.models import Tenant
        from users.models import Student
        tenant = Tenant.objects.filter(subdomain=opts['school']).first()
        if tenant is None:
            raise CommandError(f'No school with the subdomain {opts["school"]}.')
        set_current_tenant(tenant)
        student = Student.objects.filter(tenant=tenant, admission_number__iexact=opts['student']).first()
        if student is None:
            raise CommandError(f'No learner with the admission number {opts["student"]}.')
        with transaction.atomic():
            if opts['remove']:
                self.remove(tenant, student)
            else:
                self.make(tenant, student, opts['new_password'])

    # ─────────────────────────────────────────────────────────────────────────
    def make(self, tenant, student, new_password):
        from academics.models import AcademicSession, Term
        from results.models import TermResult
        from users.models import Attendance, Class, ClassSubject, Staff, StaffSubjectClass, StudentSubject, Subject, User
        from vault.models import Material

        session = AcademicSession.objects.filter(tenant=tenant, is_active=True).first()
        term = Term.objects.filter(tenant=tenant, is_active=True).first()
        if session is None or term is None:
            raise CommandError('The school has no current session and term.')

        cls, _ = Class.objects.get_or_create(tenant=tenant, name=CLASS_NAME, defaults={
            'description': 'Demonstration class for the app store reviewers (Apple, Google). Remove it with '
                           'manage.py app_review_demo --remove.'})
        subjects = []
        for name in WANTED_SUBJECTS:
            s = Subject.objects.filter(tenant=tenant, name__iexact=name).first()
            if s and s not in subjects:
                subjects.append(s)
            if len(subjects) == 4:
                break
        if not subjects:
            subjects = list(Subject.objects.filter(tenant=tenant).order_by('name')[:4])
        if not subjects:
            raise CommandError('The school has no subjects yet.')
        for s in subjects:
            ClassSubject.objects.get_or_create(tenant=tenant, school_class=cls, subject=s)
            StudentSubject.objects.get_or_create(tenant=tenant, student=student, subject=s)
        if student.class_assigned_id != cls.pk:
            student.class_assigned = cls
            student.save(update_fields=['class_assigned'])

        # the demo teacher
        user = User.objects.filter(tenant=tenant, username=TEACHER_USERNAME).first()
        password = None
        if user is None:
            password = secrets.token_urlsafe(9)
            user = User.objects.create_user(username=TEACHER_USERNAME, password=password, tenant=tenant,
                                            is_staff_user=True, first_name='App Review', last_name='Teacher')
        elif new_password:
            password = secrets.token_urlsafe(9)
            user.set_password(password)
        user.must_change_password = False
        user.restricted = False
        user.is_active = True
        user.save()
        staff = Staff.objects.filter(tenant=tenant, user=user).first() or Staff(tenant=tenant, user=user)
        staff.full_name, staff.role = TEACHER_NAME, 'TEACHER'
        for field in Staff._meta.fields:                  # nothing beyond its own class
            if field.name.startswith('can_'):
                setattr(staff, field.name, field.name in ('can_enter_scores', 'can_mark_attendance'))
        staff.save()
        for s in subjects:
            StaffSubjectClass.objects.get_or_create(tenant=tenant, staff=staff, subject=s, school_class=cls)
        cls.form_teachers.add(staff)
        self.menu(tenant, staff)

        # published sample scores for this term
        for s, (ca1, ca2, ca3, essay, exam) in zip(subjects, SCORES):
            row, _ = TermResult.objects.get_or_create(tenant=tenant, student=student, subject=s, term=term,
                                                      session=session, defaults={'class_assigned': cls})
            row.class_assigned = cls
            row.ca1_score, row.ca2_score, row.ca3_score, row.essay_score, row.exam_score = ca1, ca2, ca3, essay, exam
            row.published = True
            row.save()

        # the last two school weeks: present, one day absent
        day, done, absent = timezone.localdate(), 0, None
        while done < 10:
            day -= timedelta(days=1)
            if day.weekday() >= 5:
                continue
            status = 'A' if done == 3 else 'P'
            absent = day if status == 'A' else absent
            Attendance.objects.update_or_create(tenant=tenant, student=student, school_class=cls, subject=None,
                                                date=day, defaults={'status': status})
            done += 1

        # something to open in the Learning Vault
        maths = subjects[0]
        note = Material.objects.filter(tenant=tenant, subject=maths, classes=cls).first()
        if note is None:
            note = Material(tenant=tenant, subject=maths, title=f'{maths.name.title()}: lesson notes (sample)',
                            description='A sample lesson note for the App Review demonstration class.',
                            topic='Week 1', term=term.name, kind='DOCUMENT', uploaded_by=user)
            data = _pdf(f'{maths.name.title()} - Week 1 lesson notes',
                        ['Sample lesson note for the App Review demonstration class.', '',
                         'Topic: Whole numbers and place value', '1. Read and write numbers up to one million.',
                         '2. Find the place value of each digit.', '3. Round numbers to the nearest ten and hundred.',
                         '', 'Class work: write five six-digit numbers in words.'])
            note.file.save('lesson-notes.pdf', ContentFile(data), save=False)
            note.original_name, note.size = 'lesson-notes.pdf', len(data)
            note.save()
            note.classes.set([cls])

        extras = self.extras(tenant, cls, student, staff, user, subjects, term, session)

        self.stdout.write(self.style.SUCCESS(
            f'Demo ready: class {cls.name} (id {cls.pk}); learner {student.full_name} ({student.admission_number}); '
            f'{len(subjects)} subjects ({", ".join(s.name for s in subjects)}); scores for {term.name} {session.name}; '
            f'attendance {done} days (absent {absent}); vault note "{note.title}"; {extras}.'))
        self.stdout.write(f'Demo teacher: username {TEACHER_USERNAME} (staff sign-in)')
        if password:
            self.stdout.write(f'Demo teacher password: {password}')
        else:
            self.stdout.write('Password unchanged (run with --new-password for a new one).')

    def extras(self, tenant, cls, student, staff, user, subjects, term, session):
        """Something in every feature the store description names: exams and practice, homework, the timetable,
        notices and messages, lesson notes, and fees."""
        from announcement.models import Announcement
        from cbt.models import BankOption, BankQuestion, Exam, ExamPart, Option, Question
        from curriculum.models import Homework, LessonNote, SchemeOfWork, SchemeTopic
        from finance.models import FeeStructure
        from finance.services.payment_service import ensure_child_billing
        from notifications import services as notes
        from notifications.models import Notification
        from timetable.models import ClassTimetablePDF
        from django.urls import reverse
        maths, now, today = subjects[0], timezone.now(), timezone.localdate()

        # a class test (CBT), open for two months, that can be taken again
        exam = Exam.objects.filter(tenant=tenant, title=TEST_TITLE, classes=cls).first()
        if exam is None:
            exam = Exam.objects.create(tenant=tenant, title=TEST_TITLE, subject=maths, session=session, term=term,
                                       exam_type='CA1', start_time=now - timedelta(hours=1),
                                       end_time=now + timedelta(days=60), created_by=staff, published=True,
                                       duration_minutes=15, allow_retake=True, answer_review='AFTER_SUBMIT',
                                       lockdown=False)
            exam.classes.add(cls)
            part = ExamPart.objects.create(exam=exam, part_type='CBT', total_marks=len(QUESTIONS), duration_minutes=15)
            for text, options, right, why in QUESTIONS:
                q = Question.objects.create(exam_part=part, subject=maths, question_text=text, question_type='MCQ',
                                            marks=1, explanation=why)
                for i, o in enumerate(options):
                    Option.objects.create(question=q, text=o, is_correct=(i == right))
        else:
            Exam.objects.filter(pk=exam.pk).update(session=session, term=term, end_time=now + timedelta(days=60))

        # practice questions for this class only (the bank level is the class's name)
        if not BankQuestion.objects.filter(tenant=tenant, level=CLASS_NAME).exists():
            for text, options, right, why in QUESTIONS:
                q = BankQuestion.objects.create(tenant=tenant, subject=maths, level=CLASS_NAME, topic=TOPIC,
                                                difficulty='EASY', question_type='MCQ', text=text, explanation=why,
                                                marks=1, for_practice=True, created_by=staff)
                for i, o in enumerate(options):
                    BankOption.objects.create(question=q, text=o, is_correct=(i == right))

        # homework (its students and parents are told, as for any homework)
        Homework.objects.get_or_create(tenant=tenant, school_class=cls, subject=maths, title='Place value practice', defaults={
            'set_by': staff, 'due_on': today + timedelta(days=7),
            'details': 'Write five six-digit numbers in words, then give the place value of every 5 in them.'})

        # the class timetable (a PDF, as Quality Assurance uploads for every class)
        if not ClassTimetablePDF.objects.filter(school_class=cls).exists():
            names = [s.name.title() for s in subjects] + ['Break']
            lines = ['8:00 - 8:40  |  8:40 - 9:20  |  9:20 - 10:00', '']
            for day, *slots in TIMETABLE:
                lines.append(f'{day}:  ' + '  |  '.join(names[i % len(subjects)] for i in slots))
            lines += ['', 'Break 10:00 - 10:30. Sample timetable for the App Review demonstration class.']
            data = _pdf(f'{CLASS_NAME} - class timetable', lines)
            pdf = ClassTimetablePDF(tenant=tenant, school_class=cls, title='Class timetable', original_name='timetable.pdf',
                                    size=len(data), uploaded_by=user)
            pdf.file.save('timetable.pdf', ContentFile(data), save=False)
            pdf.save()

        # a notice to the class (school_class is set, so only this class's families are told)
        ann = Announcement.objects.filter(tenant=tenant, school_class=cls).first()
        if ann is None:
            ann = Announcement(tenant=tenant, school_class=cls, audience='both', published=True, published_at=now,
                               created_by=user, notify_parents=False, title='Welcome back to school',
                               message='Lessons start at 8:00 am every day. Please make sure your child comes with '
                                       'their exercise books and a calculator. (Sample notice for the App Review '
                                       'demonstration class.)')
            ann._via_service = True                 # not through the old handlers: told below, to this class only
            ann.save()
            ann.classes.add(cls)
            url = reverse('announcements:detail', args=[ann.pk])
            for audience in (Notification.CLASS_PARENTS, Notification.CLASS_STUDENTS):
                notes.notify(tenant, 'announcement', ann.title, audience, school_class=cls, body=ann.message[:200],
                             url=url, actor=user, admin_feed=False, dedupe=f'ann:{ann.pk}:{audience}')
        # a message from the form teacher to the class's parents (My Class > Message parents)
        notes.notify(tenant, 'message', 'Parent-teacher meeting next Friday', Notification.CLASS_PARENTS, school_class=cls,
                     body='You are welcome to meet me about your child\'s progress next Friday after school.',
                     url=reverse('users:parent_dashboard'), actor=user, admin_feed=False, dedupe=f'appreview:msg:{cls.pk}')

        # a scheme of work and an approved lesson note
        scheme, made = SchemeOfWork.objects.get_or_create(tenant=tenant, subject=maths, school_class=cls, term=term,
                                                          defaults={'weeks': 12, 'created_by': staff})
        if made or not scheme.topics.exists():
            for week, topic in enumerate(['Place value', 'Rounding numbers', 'Addition and subtraction',
                                          'Multiplication', 'Division', 'Fractions'], 1):
                SchemeTopic.objects.create(tenant=tenant, scheme=scheme, week=week, order=1, topic=topic)
        if not LessonNote.objects.filter(tenant=tenant, school_class=cls).exists():
            LessonNote.objects.create(
                tenant=tenant, kind=LessonNote.NOTE, teacher=staff, subject=maths, school_class=cls, term=term, week=1,
                topic=scheme.topics.filter(week=1).first(), title='Place value of whole numbers',
                objectives='By the end of the lesson pupils should be able to give the place value of each digit in a '
                           'number up to one million.',
                content='Introduction: count in thousands.\nPresentation: the place value chart.\nEvaluation: five '
                        'questions on the board.\nAssignment: Place value practice (homework).',
                status=LessonNote.APPROVED, submitted_at=now, first_submitted_at=now, reviewed_at=now,
                review_comment='Sample lesson note for the App Review demonstration class.')

        # one fee for this class only, so the parent sees fees, the balance and the way to pay
        FeeStructure.objects.get_or_create(tenant=tenant, school_class=cls, name=FEE_NAME, defaults={
            'amount': FEE_AMOUNT, 'term': term, 'session': session, 'category': 'FEE', 'is_active': True,
            'is_compulsory': True, 'due_date': today + timedelta(days=30),
            'description': 'Sample fee for the App Review demonstration class. Removed with app_review_demo --remove.'})
        ensure_child_billing(student, term, session)
        return f'class test "{exam.title}", {len(QUESTIONS)} practice questions, homework, timetable, notice, ' \
               f'scheme of work, lesson note, fee of {FEE_AMOUNT:,}'

    def menu(self, tenant, staff):
        """Hide every sidebar link but the demo teacher's own-class pages."""
        from dashboard import menu
        from security.review import TEACHER_MENU
        items = {i['name'] for g in menu.sections_for('TEACHER') for i in g['items']}
        cards = {f'teacher:{k}' for k, _ in menu.CARDS.get('teacher', [])}
        menu.save(tenant, 'TEACHER', (items - TEACHER_MENU) | (cards - {'teacher:kpis', 'teacher:classes',
                                                                        'teacher:form', 'teacher:today'}),
                  staff=staff)

    # ─────────────────────────────────────────────────────────────────────────
    def remove(self, tenant, student):
        from results.models import TermResult
        from security.models import MenuRule
        from users.models import Attendance, Class, Staff, StudentSubject, User
        from vault.models import Material
        cls = Class.objects.filter(tenant=tenant, name=CLASS_NAME).first()
        if cls is not None:
            self.remove_extras(tenant, cls, student)
            TermResult.objects.filter(student=student, class_assigned=cls).delete()
            Attendance.objects.filter(student=student, school_class=cls).delete()
            for m in Material.objects.filter(classes=cls):
                if set(m.classes.values_list('pk', flat=True)) == {cls.pk}:
                    m.delete()
            subject_ids = list(cls.class_subjects.values_list('subject_id', flat=True))
            StudentSubject.objects.filter(student=student, subject_id__in=subject_ids).delete()
            if student.class_assigned_id == cls.pk:
                student.class_assigned = None
                student.save(update_fields=['class_assigned'])
        user = User.objects.filter(tenant=tenant, username=TEACHER_USERNAME).first()
        if user is not None:
            from idcards.models import StaffClockDevice, StaffClockLog
            for staff in Staff.objects.filter(user=user):
                MenuRule._default_manager.filter(tenant=tenant, staff=staff).delete()
                for log in StaffClockLog.objects.filter(staff=staff):        # its clock-ins and their selfies
                    if log.selfie:
                        log.selfie.delete(save=False)
                    log.delete()
                StaffClockDevice.objects.filter(staff=staff).delete()
            user.delete()
        if cls is not None:
            from users.models import Student
            if Student.objects.filter(class_assigned=cls).exists():
                raise CommandError(f'{cls.name} still has learners; move them first.')
            cls.delete()
        self.stdout.write(self.style.SUCCESS('Demo class, teacher and data removed; the demo learner is in no class.'))

    def remove_extras(self, tenant, cls, student):
        """Take away what extras() made. The notice and the fee first: they would become the whole school's if the
        class were deleted under them (their class is only cleared)."""
        from academics.models import AcademicSession, Term
        from announcement.models import Announcement
        from cbt.models import BankQuestion, Exam, PracticeSession
        from finance.models import FeeStructure
        from finance.services.payment_service import ensure_child_billing
        from timetable.models import ClassTimetablePDF
        Announcement.objects.filter(tenant=tenant, school_class=cls).delete()
        for ann in Announcement.objects.filter(tenant=tenant, classes=cls):
            if set(ann.classes.values_list('pk', flat=True)) == {cls.pk}:
                ann.delete()
        FeeStructure.objects.filter(tenant=tenant, school_class=cls).delete()
        term = Term.objects.filter(tenant=tenant, is_active=True).first()
        session = AcademicSession.objects.filter(tenant=tenant, is_active=True).first()
        if term and session:
            ensure_child_billing(student, term, session)        # the learner's bill back to what it was
        for exam in Exam.objects.filter(tenant=tenant, classes=cls):
            if set(exam.classes.values_list('pk', flat=True)) == {cls.pk}:
                exam.delete()
        PracticeSession.objects.filter(student=student).delete()
        BankQuestion.objects.filter(tenant=tenant, level=CLASS_NAME).delete()
        for pdf in ClassTimetablePDF.objects.filter(school_class=cls):
            pdf.file.delete(save=False)
            pdf.delete()
        # homework, the scheme of work, lesson notes and the class's notifications go with the class
