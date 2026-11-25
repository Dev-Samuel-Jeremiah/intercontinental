"""Staff directory: an administrator ticks several staff and moves them to an attendance section (or back to the
school's main working hours) in one go; each card shows the section and the list can be filtered by it."""
from datetime import time

from django.test import Client

from tenants.middleware import set_current_tenant
from users.models import AttendanceSession, Staff

from .factories import TenantTestCase, make_admin, make_school, make_teacher


class DirectorySectionTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.t1 = make_teacher(self.school, username='t1', full_name='AMINA BELLO')
        self.t2 = make_teacher(self.school, username='t2', full_name='BAYO OKE')
        self.t3 = make_teacher(self.school, username='t3', full_name='CHIDI EZE')
        set_current_tenant(self.school)
        self.islamiyya = AttendanceSession.objects.create(tenant=self.school, name='Islamiyya',
                                                          starts_at=time(7, 10), ends_at=time(13, 0))
        self.s = {u.username: Staff.objects.get(user=u) for u in (self.t1, self.t2, self.t3)}

    def as_user(self, user):
        c = Client()
        c.force_login(user)
        return c

    def test_move_several_staff_at_once(self):
        c = self.as_user(self.admin)
        page = c.get('/hr/directory/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Select all on this page')
        self.assertContains(page, 'Islamiyya')
        r = c.post('/hr/directory/', {'action': 'set_session', 'session': self.islamiyya.pk,
                                      'ids': [self.s['t1'].pk, self.s['t2'].pk], 'back': 'q=a'},
                   HTTP_HOST=self.host(self.school))
        self.assertRedirects(r, '/hr/directory/?q=a', fetch_redirect_response=False)
        set_current_tenant(self.school)
        moved = set(Staff.objects.filter(attendance_session=self.islamiyya).values_list('full_name', flat=True))
        self.assertEqual(moved, {'AMINA BELLO', 'BAYO OKE'})
        # Filter by section
        page = c.get(f'/hr/directory/?section={self.islamiyya.pk}', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'AMINA BELLO')
        self.assertNotContains(page, 'CHIDI EZE')
        # And back to the main hours
        c.post('/hr/directory/', {'action': 'set_session', 'session': 'none', 'ids': [self.s['t1'].pk]},
               HTTP_HOST=self.host(self.school))
        self.assertIsNone(Staff.objects.get(pk=self.s['t1'].pk).attendance_session_id)

    def test_only_administrators_can_move_staff(self):
        c = self.as_user(self.t3)
        self.assertNotContains(c.get('/hr/directory/', HTTP_HOST=self.host(self.school)), 'Select all on this page')
        c.post('/hr/directory/', {'action': 'set_session', 'session': self.islamiyya.pk, 'ids': [self.s['t1'].pk]},
               HTTP_HOST=self.host(self.school))
        set_current_tenant(self.school)
        self.assertIsNone(Staff.objects.get(pk=self.s['t1'].pk).attendance_session_id)
