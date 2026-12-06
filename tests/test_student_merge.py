"""
Merging a child entered twice: everything moves onto the record kept (results, remarks, fees and wallet money…);
clashing scores follow the office's choice; the extra record becomes a Duplicate pointing at the kept one, its login
is switched off, and it disappears from duplicates lists, class lists and families' children.
"""
from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from academics.models import AcademicSession, Term
from finance.models import Wallet
from results import sections
from results.models import HosRemark, TermResult
from tenants.middleware import set_current_tenant
from users import merge as M
from users.models import ClassSubject, Student, StudentMerge, Subject, User

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student


class StudentMergeTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        sections.forget()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.a_cls = make_class(self.school, "ALFASALUL AUWAL I'DADI D")
        self.b_cls = make_class(self.school, "ALFASALUL AUWAL I'DADI D (DN)")
        self.kept = make_student(self.school, 'INT/1899', full_name='AISHA ZUBAIRU DALHATU', school_class=self.a_cls,
                                 parent_email='dalhatu@example.com')
        self.extra = make_student(self.school, 'INT/2157', full_name='AISHA ZUBAIRU DALHATU', school_class=self.b_cls,
                                  parent_email='dalhatu@example.com')
        set_current_tenant(self.school)
        today = timezone.localdate()
        self.session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        self.term = Term.objects.create(tenant=self.school, name='1st Term', session=self.session, is_active=True,
                                        start_date=today - timedelta(days=30))
        self.quran = Subject.objects.create(tenant=self.school, name="AL-QUR'AN")
        self.fiqh = Subject.objects.create(tenant=self.school, name='FIQH')
        for c in (self.a_cls, self.b_cls):
            for s in (self.quran, self.fiqh):
                ClassSubject.objects.create(tenant=self.school, school_class=c, subject=s)
        mk = lambda st, sub, exam: TermResult.objects.create(                                  # noqa: E731
            tenant=self.school, student=st, class_assigned=st.class_assigned, subject=sub, term=self.term,
            session=self.session, exam_score=exam)
        mk(self.kept, self.quran, 0)                 # clash: the kept record has 0, the extra one 64
        mk(self.extra, self.quran, 64)
        mk(self.extra, self.fiqh, 55)                # only on the extra record: moves
        HosRemark.objects.create(tenant=self.school, student=self.kept, term=self.term, session=self.session,
                                 remark='Kept remark')
        HosRemark.objects.create(tenant=self.school, student=self.extra, term=self.term, session=self.session,
                                 remark='Extra remark')
        Wallet.objects.create(tenant=self.school, student=self.kept, balance=Decimal('1000'))
        Wallet.objects.create(tenant=self.school, student=self.extra, balance=Decimal('2500'))
        self.h = self.host(self.school)
        self.client.force_login(self.admin)

    def test_merge_page_and_merging(self):
        page = self.client.get(f'/students/merge/?a={self.kept.pk}&b={self.extra.pk}&keep={self.kept.pk}',
                               HTTP_HOST=self.h)
        self.assertContains(page, 'Both records have a score for these subjects')
        conflict = page.context['conflicts'][0]
        self.assertTrue(conflict['prefer_other'])                           # 0 vs 64: the 64 is suggested
        r = self.client.post('/students/merge/', {'a': self.kept.pk, 'b': self.extra.pk, 'keep': self.kept.pk,
                                                  'do': 'merge', f"r_{conflict['key']}": 'other'},
                             HTTP_HOST=self.h, follow=True)
        self.assertContains(r, 'Merged: INT/2157 into AISHA ZUBAIRU DALHATU (INT/1899)')
        set_current_tenant(self.school)
        self.extra.refresh_from_db()
        self.assertEqual((self.extra.status, self.extra.merged_into_id), ('Duplicate', self.kept.pk))
        self.assertFalse(User.objects.get(pk=self.extra.user_id).is_active)
        self.assertTrue(User.objects.get(pk=self.kept.user_id).is_active)
        results = {tr.subject.name: tr for tr in TermResult.objects.filter(student=self.kept)}
        self.assertEqual(results["AL-QUR'AN"].exam_score, 64)               # the office's choice
        self.assertEqual(results['FIQH'].exam_score, 55)                    # moved across
        self.assertEqual(results['FIQH'].class_assigned_id, self.a_cls.pk)  # now in the kept record's class
        self.assertEqual(HosRemark.objects.get(student=self.kept).remark, 'Kept remark')
        self.assertTrue(HosRemark.objects.filter(student=self.extra).exists())   # the clashing one stays behind
        self.assertEqual(Wallet.objects.get(student=self.kept).balance, Decimal('3500'))
        self.assertEqual(Wallet.objects.get(student=self.extra).balance, Decimal('0'))
        log = StudentMerge.objects.get()
        self.assertEqual(log.summary['moved'].get('Term results'), 1)
        # gone from the duplicates list and the class; its profile points at the kept record
        self.assertNotContains(self.client.get('/students/duplicates/?all=1', HTTP_HOST=self.h), 'INT/2157')
        self.assertContains(self.client.get(f'/students/{self.extra.pk}/', HTTP_HOST=self.h),
                            'has been merged into')
        # a parent login made for the extra record now opens the kept child
        parent = User.objects.create_user(username=f'parent_{self.extra.pk}', password='x', tenant=self.school,
                                          is_parent=True)
        self.client.force_login(parent)
        dash = self.client.get('/parent/dashboard/', HTTP_HOST=self.h)
        self.assertEqual(dash.context['student'].pk, self.kept.pk)
        self.assertNotIn(self.extra.pk, [c['student'].pk for c in dash.context['ins']['cards']])

    def test_merging_twice_is_refused(self):
        set_current_tenant(self.school)
        M.merge(self.kept, self.extra)
        with self.assertRaises(M.MergeError):
            M.merge(self.kept, Student.objects.get(pk=self.extra.pk))
