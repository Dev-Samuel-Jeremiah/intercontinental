"""
The staff clock-in QR lives in General Settings: download it, print the poster, replace a leaked code,
and switch on "only on school grounds" so a photo or photocopy of the code cannot clock anyone in from home.
"""
from decimal import Decimal

from idcards.models import ReceptionStation, StaffClockLog
from safety.services import settings_for
from tenants.middleware import set_current_tenant

from .factories import TenantTestCase, make_admin, make_school, make_teacher

SCHOOL = ('12.000000', '8.500000')
ON_SITE = {'lat': '12.000300', 'lng': '8.500200', 'accuracy': '15'}       # about 40 m away
AT_HOME = {'lat': '12.050000', 'lng': '8.550000', 'accuracy': '15'}       # several km away


class ClockQrTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.teacher = make_teacher(self.school)
        set_current_tenant(self.school)
        self.station = ReceptionStation.get_or_create_default(self.school)
        cfg = settings_for(self.school)
        cfg.working_days = '0123456'                       # any day of the week counts as a working day here
        cfg.save()

    def as_user(self, user, method, path, data=None, **kw):
        self.client.force_login(user)
        return getattr(self.client, method)(path, data or {}, HTTP_HOST=self.host(self.school), **kw)

    def lock(self, on=True):
        return self.as_user(self.admin, 'post', '/settings/', {
            'action': 'save_clock_qr', 'qr_on_premises': '1' if on else '', 'school_latitude': SCHOOL[0],
            'school_longitude': SCHOOL[1], 'clock_radius_m': '150'}, follow=True)

    def scan(self, data=None, json=True):
        path = f'/idcards/reception/scan/{self.station.station_uid}/'
        if json:
            return self.as_user(self.teacher, 'get', path, {'format': 'json', **(data or {})}).json()
        return self.as_user(self.teacher, 'post' if data else 'get', path, data)

    def test_the_qr_is_in_general_settings_not_the_sidebar(self):
        page = self.as_user(self.admin, 'get', '/settings/')
        self.assertContains(page, 'id="clock-qr"')
        self.assertContains(page, f'/idcards/reception-qr/{self.station.station_uid}.png?download=1')
        self.assertContains(page, 'Only works on school grounds')
        self.assertNotContains(self.as_user(self.admin, 'get', '/dashboard/super-admin/'), 'href="/idcards/reception/"')
        png = self.as_user(self.admin, 'get', f'/idcards/reception-qr/{self.station.station_uid}.png?download=1')
        self.assertEqual(png['Content-Type'], 'image/png')
        self.assertIn('attachment', png['Content-Disposition'])

    def test_switching_on_needs_the_school_location(self):
        page = self.as_user(self.admin, 'post', '/settings/', {'action': 'save_clock_qr', 'qr_on_premises': '1',
                                                               'clock_radius_m': '150'}, follow=True)
        self.assertContains(page, 'Set the school&#x27;s location first')
        self.assertFalse(settings_for(self.school).qr_on_premises)
        self.assertContains(self.lock(), 'It now works only within 150 m of the school.')
        cfg = settings_for(self.school)
        self.assertTrue(cfg.qr_on_premises)
        self.assertEqual(cfg.school_latitude, Decimal(SCHOOL[0]))

    def test_when_off_the_code_works_without_a_location(self):
        self.assertTrue(self.scan()['ok'])

    def test_when_on_the_scanner_must_send_a_position_on_school_grounds(self):
        self.lock()
        asked = self.scan()
        self.assertFalse(asked['ok'])
        self.assertTrue(asked['need_location'])
        home = self.scan(AT_HOME)
        self.assertFalse(home['ok'])
        self.assertIn('m from school', home['message'])
        self.assertFalse(StaffClockLog.objects.exists())
        done = self.scan(ON_SITE)
        self.assertTrue(done['ok'])
        log = StaffClockLog.objects.get()
        self.assertLess(log.distance_m, 150)
        self.assertEqual(log.latitude, Decimal(ON_SITE['lat']))

    def test_when_on_a_phone_camera_scan_asks_for_location_first(self):
        self.lock()
        self.assertContains(self.scan(json=False), 'Checking you are')
        self.assertFalse(StaffClockLog.objects.exists())
        self.assertContains(self.scan(AT_HOME, json=False), 'Not on school grounds')
        self.assertFalse(StaffClockLog.objects.exists())
        self.scan(ON_SITE, json=False)
        self.assertEqual(StaffClockLog.objects.count(), 1)

    def test_replacing_the_code_stops_the_old_one(self):
        old = self.station.station_uid
        self.as_user(self.admin, 'post', '/settings/', {'action': 'new_clock_qr'})
        new = ReceptionStation.objects.get(is_active=True)
        self.assertNotEqual(new.station_uid, old)
        stale = self.as_user(self.teacher, 'get', f'/idcards/reception/scan/{old}/', {'format': 'json'}).json()
        self.assertIn('old or switched off', stale['message'])

    def test_only_administrators_change_it(self):
        self.as_user(self.teacher, 'post', '/settings/', {'action': 'save_clock_qr', 'qr_on_premises': '1',
                                                          'school_latitude': SCHOOL[0], 'school_longitude': SCHOOL[1]})
        self.as_user(self.teacher, 'post', '/settings/', {'action': 'new_clock_qr'})
        self.assertFalse(settings_for(self.school).qr_on_premises)
        self.assertEqual(ReceptionStation.objects.get(is_active=True).pk, self.station.pk)


class ReceptionPosterTests(ClockQrTests):
    """The printable reception poster: navy and lime, SCAN ME!, the school's motto, and a QR code strong enough
    to scan with the crest over its middle."""

    def test_the_poster_page(self):
        page = self.as_user(self.admin, 'get', '/idcards/reception/')
        self.assertContains(page, 'Reception clock-in poster')
        self.assertContains(page, '"heading": "SCAN ME!"')
        self.assertContains(page, 'Download poster')
        self.assertContains(page, f'/idcards/reception-qr/{self.station.station_uid}.png?style=poster')
        self.assertNotContains(self.as_user(self.teacher, 'get', '/idcards/reception/', follow=True),
                               'Reception clock-in poster')

    def test_the_poster_code_is_strong_and_navy(self):
        from io import BytesIO
        from PIL import Image
        png = self.as_user(self.admin, 'get', f'/idcards/reception-qr/{self.station.station_uid}.png?style=poster')
        img = Image.open(BytesIO(png.content)).convert('RGB')
        self.assertIn((12, 18, 54), set(img.getdata()))                 # navy modules, like the poster
        plain = self.as_user(self.admin, 'get', f'/idcards/reception-qr/{self.station.station_uid}.png')
        self.assertGreater(len(png.content), 0)
        self.assertNotEqual(png.content, plain.content)
