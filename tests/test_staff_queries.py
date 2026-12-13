"""
Staff queries: who may query whom, the staff member's reply (with a document), the issuer's review
(accept, reject with the action taken, ask for more, withdraw), who may open a query and its documents,
the notices, and the pages themselves.
"""
from datetime import timedelta

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from curriculum.models import Department
from hr import queries as qs
from hr.models import StaffQuery, StaffQueryEntry
from notifications.models import Notification
from tenants.middleware import set_current_tenant
from users.models import Staff, User

from .factories import TenantTestCase, make_admin, make_school, make_teacher

Q = StaffQuery
DETAILS = 'You were absent from your 8:00 lesson with JSS 2 on Monday without permission. Explain in writing.'


def docx(name='reply.docx'):
    return SimpleUploadedFile(name, b'PK\x03\x04 word document body', content_type='application/octet-stream')


def pdf(name='evidence.pdf'):
    return SimpleUploadedFile(name, b'%PDF-1.4 evidence', content_type='application/pdf')


@override_settings(RUN_TASKS_EAGERLY=True)
class Base(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.t_user = make_teacher(self.school, username='alphat', full_name='MRS ADE')
        self.t_user.email = 'ade@example.com'
        self.t_user.save()
        self.o_user = make_teacher(self.school, username='alphao', full_name='MR OTHER')
        self.h_user = make_teacher(self.school, username='alphah', full_name='MR HOD')
        self.head_user = self._staff('alphahead', 'MRS HEAD', 'HEAD_SCHOOL')
        self.prop_user = self._staff('alphaprop', 'CHIEF OWNER', 'PROPRIETOR')
        set_current_tenant(self.school)
        self.teacher = Staff.objects.get(user=self.t_user)
        self.other = Staff.objects.get(user=self.o_user)
        self.hod = Staff.objects.get(user=self.h_user)
        self.head = Staff.objects.get(user=self.head_user)
        Department.objects.create(tenant=self.school, name='Sciences', hod=self.hod)

    def _staff(self, username, name, role):
        set_current_tenant(self.school)
        user = User.objects.create_user(username=username, password='x-pass-123', tenant=self.school,
                                        is_staff_user=True)
        Staff.objects.create(user=user, tenant=self.school, full_name=name, role=role)
        return user

    def _issue(self, by=None, to=None, **kw):
        data = dict(subject='Absence from lesson', details=DETAILS, category='ABSENCE',
                    respond_by=timezone.localdate() + timedelta(days=3))
        data.update(kw)
        return qs.issue(by or self.h_user, self.school, to or self.teacher, **data)

    def _get(self, path, **kw):
        return self.client.get(path, HTTP_HOST=self.host(self.school), **kw)

    def _post(self, path, data=None, **kw):
        return self.client.post(path, data or {}, HTTP_HOST=self.host(self.school), **kw)


class WhoMayQueryWhomTests(Base):

    def test_line_of_authority(self):
        def names(user):
            return {s.full_name for s in qs.targets(user, self.school)}
        self.assertEqual(names(self.h_user), {'MRS ADE', 'MR OTHER'})            # a head of department: teachers
        self.assertEqual(names(self.head_user), {'MRS ADE', 'MR OTHER', 'MR HOD'})
        self.assertIn('MRS HEAD', names(self.admin))
        self.assertNotIn('CHIEF OWNER', names(self.head_user))                   # never upwards
        self.assertEqual(names(self.t_user), set())                              # a teacher cannot query
        self.assertFalse(qs.can_issue(self.t_user, self.school))
        self.assertNotIn('MRS HEAD', names(self.head_user))                      # never themselves

    def test_cannot_query_someone_above_or_yourself(self):
        with self.assertRaises(qs.QueryError):
            self._issue(by=self.h_user, to=self.head)
        with self.assertRaises(qs.QueryError):
            self._issue(by=self.t_user, to=self.other)
        with self.assertRaises(qs.QueryError):
            self._issue(by=self.head_user, to=self.head)

    def test_issue_checks_its_fields(self):
        with self.assertRaises(qs.QueryError):
            self._issue(details='Too short')
        with self.assertRaises(qs.QueryError):
            self._issue(respond_by=timezone.localdate() - timedelta(days=1))
        with self.assertRaises(qs.QueryError):
            self._issue(category='NOPE')
        with self.assertRaises(qs.QueryError):
            self._issue(attachment=SimpleUploadedFile('fake.pdf', b'not a pdf at all'))
        with self.assertRaises(qs.QueryError):
            self._issue(attachment=SimpleUploadedFile('run.exe', b'MZ....'))


class LifeOfAQueryTests(Base):

    def test_issue_numbers_notifies_and_emails(self):
        first = self._issue(attachment=pdf())
        second = self._issue(by=self.admin, to=self.other)
        year = timezone.localdate().year
        self.assertEqual(first.reference, f'QRY/{year}/001')
        self.assertEqual(second.reference, f'QRY/{year}/002')
        self.assertEqual((first.issuer_name, first.issuer_title), ('MR HOD', 'Head of Department'))
        self.assertEqual(first.status, Q.OPEN)
        self.assertTrue(Notification.objects.filter(recipient=self.t_user, kind='query').exists())
        self.assertEqual([m.to for m in mail.outbox], [['ade@example.com']])
        self.assertIn(first.reference, mail.outbox[0].body + str(mail.outbox[0].alternatives))

    def test_reply_with_document_then_accept(self):
        query = self._issue()
        with self.assertRaises(qs.QueryError):
            qs.reply(query, self.o_user, 'I was not there either way, this is a long reply.')   # not theirs
        with self.assertRaises(qs.QueryError):
            qs.reply(query, self.t_user, 'ok')                                                  # too short
        qs.reply(query, self.t_user, '', docx())                                                # a letter alone is enough
        query.refresh_from_db()
        self.assertEqual(query.status, Q.ANSWERED)
        self.assertIsNotNone(query.responded_at)
        entry = query.entries.get()
        self.assertEqual((entry.kind, entry.attachment_name), (StaffQueryEntry.REPLY, 'reply.docx'))
        self.assertTrue(Notification.objects.filter(recipient=self.h_user, kind='query').exists())
        with self.assertRaises(qs.QueryError):
            qs.reply(query, self.t_user, 'A second reply before any decision was made.')
        with self.assertRaises(qs.QueryError):
            qs.decide(query, self.t_user, True)                                                  # not their own
        with self.assertRaises(qs.QueryError):
            qs.decide(query, self.head_user, True)                                               # oversees, did not issue
        qs.decide(query, self.h_user, True, 'Accepted. Do not let it happen again.')
        query.refresh_from_db()
        self.assertEqual((query.status, query.action_taken, query.decided_by), (Q.ACCEPTED, 'NONE', self.h_user))
        self.assertTrue(query.is_closed)

    def test_ask_for_more_then_reject_with_action(self):
        query = self._issue()
        qs.reply(query, self.t_user, 'I was held up at the gate by a parent who needed help urgently.')
        new_date = timezone.localdate() + timedelta(days=2)
        qs.ask_more(query, self.h_user, 'Name the parent and say why you did not inform anyone.', new_date)
        query.refresh_from_db()
        self.assertEqual((query.status, query.respond_by), (Q.OPEN, new_date))
        qs.reply(query, self.t_user, 'It was the mother of a JSS 1 pupil; I forgot to call the office.')
        with self.assertRaises(qs.QueryError):
            qs.decide(query, self.h_user, False, 'Not good enough', '')                        # needs the action
        with self.assertRaises(qs.QueryError):
            qs.decide(query, self.h_user, False, '', 'WARNING')                                # needs a reason
        qs.decide(query, self.h_user, False, 'Repeated lateness without notice.', 'WARNING')
        query.refresh_from_db()
        self.assertEqual((query.status, query.action_taken), (Q.REJECTED, 'WARNING'))
        self.assertEqual([e.kind for e in query.entries.all()], ['REPLY', 'REQUEST', 'REPLY'])

    def test_reject_without_reply_only_once_overdue(self):
        query = self._issue()
        with self.assertRaises(qs.QueryError):
            qs.decide(query, self.h_user, False, 'No reply was ever received.', 'CAUTION')
        Q.objects.filter(pk=query.pk).update(respond_by=timezone.localdate() - timedelta(days=1))
        query.refresh_from_db()
        self.assertTrue(query.overdue)
        with self.assertRaises(qs.QueryError):
            qs.decide(query, self.h_user, True)                                                  # nothing to accept
        qs.decide(query, self.h_user, False, 'No reply was ever received.', 'PANEL')
        query.refresh_from_db()
        self.assertEqual(query.status, Q.REJECTED)

    def test_withdraw_and_admin_may_decide(self):
        query = self._issue()
        with self.assertRaises(qs.QueryError):
            qs.withdraw(query, self.h_user, '')
        qs.withdraw(query, self.admin, 'Issued in error: she was on approved leave.')
        query.refresh_from_db()
        self.assertEqual(query.status, Q.WITHDRAWN)
        with self.assertRaises(qs.QueryError):
            qs.reply(query, self.t_user, 'Thank you, I was indeed on leave that day.')


class PagesTests(Base):

    def test_issuer_issues_from_the_page(self):
        self.client.force_login(self.h_user)
        page = self._get('/hr/queries/new/')
        self.assertContains(page, 'MRS ADE')
        self.assertNotContains(page, 'MRS HEAD')
        r = self._post('/hr/queries/new/', {'staff': self.teacher.pk, 'category': 'DUTY', 'subject': 'Missed duty',
                                            'details': DETAILS, 'respond_by': (timezone.localdate() + timedelta(days=2)).isoformat(),
                                            'attachment': pdf()})
        query = Q.objects.get()
        self.assertRedirects(r, f'/hr/queries/{query.pk}/', fetch_redirect_response=False)
        page = self._get(f'/hr/queries/{query.pk}/')
        self.assertNotContains(page, 'id="pAccept"')                                             # nothing to accept yet
        self.assertContains(page, 'id="pWithdraw"')                                              # but it can be withdrawn
        self.assertContains(self._get('/hr/queries/?tab=issued'), query.reference)

    def test_teacher_cannot_issue(self):
        self.client.force_login(self.t_user)
        self.assertEqual(self._get('/hr/queries/new/').status_code, 302)
        self._post('/hr/queries/new/', {'staff': self.other.pk, 'category': 'DUTY', 'subject': 'Missed duty',
                                        'details': DETAILS, 'respond_by': timezone.localdate().isoformat()})
        self.assertFalse(Q.objects.exists())

    def test_staff_reads_replies_and_issuer_reviews(self):
        query = self._issue(attachment=pdf())
        self.client.force_login(self.t_user)
        page = self._get(f'/hr/queries/{query.pk}/')
        self.assertContains(page, 'Your reply')
        self.assertContains(page, DETAILS)
        query.refresh_from_db()
        self.assertIsNotNone(query.seen_at)
        self.assertContains(self._get('/hr/queries/'), 'Read &amp; reply')
        self._post(f'/hr/queries/{query.pk}/', {'action': 'reply', 'body': 'My full explanation of what happened.',
                                                'attachment': docx('My reply.docx')})
        query.refresh_from_db()
        self.assertEqual(query.status, Q.ANSWERED)
        entry = query.entries.get()
        doc = self._get(f'/hr/queries/{query.pk}/document/{entry.pk}/')
        self.assertEqual(doc.status_code, 200)
        self.assertIn('attachment', doc['Content-Disposition'])                                 # Word: downloaded
        self.assertIn('My reply.docx', doc['Content-Disposition'])
        self._post(f'/hr/queries/{query.pk}/', {'action': 'accept', 'note': 'self-approval'})
        self.assertEqual(Q.objects.get().status, Q.ANSWERED)                                     # cannot decide own

        self.client.force_login(self.h_user)
        self.assertContains(self._get(f'/hr/queries/{query.pk}/'), 'Review and decide')
        self._post(f'/hr/queries/{query.pk}/', {'action': 'reject', 'note': 'Not satisfactory at all.',
                                                'action_taken': 'FINAL_WARNING'})
        query.refresh_from_db()
        self.assertEqual((query.status, query.action_taken), (Q.REJECTED, 'FINAL_WARNING'))
        self.client.force_login(self.t_user)
        self.assertContains(self._get(f'/hr/queries/{query.pk}/'), 'Final warning')

    def test_only_those_concerned_may_open_a_query(self):
        query = self._issue(attachment=pdf())
        self.client.force_login(self.o_user)
        self.assertEqual(self._get(f'/hr/queries/{query.pk}/').status_code, 404)
        self.assertEqual(self._get(f'/hr/queries/{query.pk}/document/').status_code, 404)
        self.assertNotContains(self._get('/hr/queries/'), query.reference)
        for user in (self.head_user, self.prop_user, self.admin):                                # they oversee
            self.client.force_login(user)
            self.assertEqual(self._get(f'/hr/queries/{query.pk}/').status_code, 200)
            self.assertContains(self._get('/hr/queries/?tab=all'), query.reference)
        self.client.force_login(self.t_user)
        doc = self._get(f'/hr/queries/{query.pk}/document/')
        self.assertEqual(doc.status_code, 200)
        self.assertIn('inline', doc['Content-Disposition'])                                      # a PDF opens

    def test_menu_link_and_badge(self):
        query = self._issue()
        self.client.force_login(self.t_user)
        page = self._get('/hr/queries/', follow=True)
        self.assertContains(page, 'href="/hr/queries/"')
        self.assertEqual(page.context['query_pending'], 1)
        qs.reply(query, self.t_user, 'My full explanation of what happened that day.')
        self.client.force_login(self.h_user)
        self.assertEqual(self._get('/hr/queries/').context['query_pending'], 1)                  # to review

    def test_hr_file_and_my_hr_show_queries(self):
        query = self._issue()
        self.client.force_login(self.t_user)
        self.assertContains(self._get('/hr/me/'), query.reference)
        self.client.force_login(self.admin)
        page = self._get(f'/hr/staff/{self.teacher.pk}/')
        self.assertContains(page, query.reference)
        self.assertContains(page, f'/hr/queries/new/?staff={self.teacher.pk}')
        self.assertContains(self._get('/hr/'), query.reference)
