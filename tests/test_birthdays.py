"""
Birthdays: staff see colleagues' and students' birthdays and send wishes (on the day or up to a week late); the
birthday person (and a student's family) is told and sees every wish; everyone hears of a colleague's birthday,
form teachers of their students'.
"""
from datetime import date, timedelta

from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from birthdays import services as svc
from birthdays.models import Wish
from hr.services import record_for
from notifications.models import Notification
from tenants.middleware import set_current_tenant
from users.models import Staff, User

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher


class BirthdayTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        cache.clear()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.today = timezone.localdate()
        self.musa = make_teacher(self.school, username='musa', full_name='MUSA BELLO')
        self.tolu = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        set_current_tenant(self.school)
        self.s_musa, self.s_tolu = Staff.objects.get(user=self.musa), Staff.objects.get(user=self.tolu)
        rec = record_for(self.s_musa)
        rec.date_of_birth = date(1985, self.today.month, min(self.today.day, 28)) if self.today.day <= 28 else \
            date(1984, self.today.month, self.today.day)
        rec.save()
        self.jss1 = make_class(self.school, 'JSS 1')
        self.jss1.form_teachers.add(self.s_tolu)
        self.ada = make_student(self.school, 'A/001', full_name='ADA OBI', school_class=self.jss1, parent_email='obi@example.com')
        set_current_tenant(self.school)
        self.ada.date_of_birth = self.today.replace(year=self.today.year - 10)
        self.ada.save(update_fields=['date_of_birth'])
        self.parent = User.objects.create_user(username=f'parent_{self.ada.id}', password='x', tenant=self.school,
                                               is_parent=True, email='obi@example.com')

    def as_user(self, user, method, path, data=None, **kw):
        c = Client()
        c.force_login(user)
        return getattr(c, method)(path, data or {}, HTTP_HOST=self.host(self.school), **kw)

    def again(self):
        set_current_tenant(self.school)

    def test_the_board_and_the_morning_notices(self):
        page = self.as_user(self.tolu, 'get', '/birthdays/')
        self.assertContains(page, 'MUSA BELLO')
        self.assertContains(page, 'ADA OBI')
        self.assertContains(page, 'turns 10')
        self.assertContains(page, 'Add my birthday')                    # Tolu has no date of birth yet
        self.again()
        self.assertTrue(Notification.objects.filter(audience=Notification.ALL_STAFF, title__contains="MUSA BELLO's birthday").exists())
        self.assertTrue(Notification.objects.filter(recipient=self.tolu, title__contains='ADA OBI').exists())   # her form teacher
        self.assertTrue(Notification.objects.filter(recipient=self.musa, title__startswith='🎉 Happy birthday').exists())
        # Students and parents do not get the staff board
        self.assertRedirects(self.as_user(self.parent, 'get', '/birthdays/'), '/dashboard/', fetch_redirect_response=False)

    def test_wishing_a_colleague(self):
        self.as_user(self.tolu, 'post', f'/birthdays/staff/{self.s_musa.pk}/', {'message': 'Happy birthday, Musa!', 'sticker': '🎉'})
        self.again()
        w = Wish.objects.get()
        self.assertEqual((w.staff, w.author, w.sticker, w.year), (self.s_musa, self.tolu, '🎉', self.today.year))
        self.assertTrue(Notification.objects.filter(recipient=self.musa, title__contains='TOLU ADE wished you').exists())
        # Sending again updates the same wish (one per colleague per birthday)
        self.as_user(self.tolu, 'post', f'/birthdays/staff/{self.s_musa.pk}/', {'message': 'Many happy returns!', 'sticker': '🎂'})
        self.again()
        self.assertEqual(Wish.objects.get().message, 'Many happy returns!')
        # Musa sees his wishes and a celebration on his dashboard; he cannot wish himself
        wall = self.as_user(self.musa, 'get', f'/birthdays/staff/{self.s_musa.pk}/')
        self.assertContains(wall, 'Many happy returns!')
        self.assertContains(wall, 'Happy birthday, Musa Bello!')
        self.assertContains(self.as_user(self.musa, 'get', '/dashboard/teacher/'), 'See my wishes')
        page = self.as_user(self.musa, 'post', f'/birthdays/staff/{self.s_musa.pk}/', {'message': 'Me!'}, follow=True)
        self.assertContains(page, 'cannot wish yourself')
        # Tolu has no birthday now: wishes are closed
        rec = record_for(self.s_tolu)
        rec.date_of_birth = (self.today + timedelta(days=20)).replace(year=1990)
        rec.save()
        page = self.as_user(self.musa, 'post', f'/birthdays/staff/{self.s_tolu.pk}/', {'message': 'Early!'}, follow=True)
        self.assertContains(page, 'Wishes open on their birthday')

    def test_wishing_a_student_and_the_family_sees_it(self):
        self.as_user(self.musa, 'post', f'/birthdays/student/{self.ada.pk}/', {'message': 'Keep shining, Ada!', 'sticker': '🌟'})
        self.again()
        self.assertTrue(Notification.objects.filter(audience=Notification.FAMILY, student=self.ada, title__contains='wished Ada').exists())
        self.assertContains(self.as_user(self.parent, 'get', '/parent/dashboard/'), 'Keep shining, Ada!')
        self.assertContains(self.as_user(self.parent, 'get', f'/birthdays/student/{self.ada.pk}/'), 'Keep shining, Ada!')
        self.assertContains(self.as_user(self.ada.user, 'get', '/dashboard/student/'), 'Happy birthday, Ada Obi!')
        # Another family cannot open Ada's wall; students and parents cannot post
        other = make_student(self.school, 'A/002', full_name='BEN EZE', school_class=self.jss1, parent_email='eze@example.com')
        set_current_tenant(self.school)
        stranger = User.objects.create_user(username=f'parent_{other.id}', password='x', tenant=self.school, is_parent=True,
                                            email='eze@example.com')
        self.assertEqual(self.as_user(stranger, 'get', f'/birthdays/student/{self.ada.pk}/').status_code, 404)
        self.as_user(self.parent, 'post', f'/birthdays/student/{self.ada.pk}/', {'message': 'From a parent'})
        self.again()
        self.assertEqual(Wish.objects.count(), 1)

    def test_belated_wishes_and_29_february(self):
        self.ada.date_of_birth = (self.today - timedelta(days=3)).replace(year=self.today.year - 9)
        self.ada.save(update_fields=['date_of_birth'])
        self.as_user(self.musa, 'post', f'/birthdays/student/{self.ada.pk}/', {'message': 'Belated happy birthday!'})
        self.again()
        self.assertTrue(Wish.objects.filter(student=self.ada).exists())
        self.assertContains(self.as_user(self.tolu, 'get', '/birthdays/'), 'Belated')
        self.assertEqual(svc.birthday_in(date(2012, 2, 29), 2025), date(2025, 2, 28))
        self.assertEqual(svc.birthday_in(date(2012, 2, 29), 2028), date(2028, 2, 29))
