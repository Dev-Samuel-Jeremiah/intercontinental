"""
Stopping buddy clock-ins: each phone gets its own code. A phone that clocked in one member of staff today
cannot clock in anyone else; with "Own phone only", staff clock in only with their registered phone (an
administrator can reset it). Every clock-in records the phone and internet address; refused attempts are
reported, and suspicious patterns are listed on the Clock In/Out Log.
"""
from datetime import timedelta

from django.test import Client
from django.utils import timezone

from idcards.models import ReceptionStation, StaffClockDevice, StaffClockLog
from notifications.models import Notification
from safety.services import settings_for
from security.models import AuditEvent
from tenants.middleware import set_current_tenant
from users.models import Staff

from .factories import TenantTestCase, make_admin, make_school, make_teacher


class ClockPhoneTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)
        self.musa = make_teacher(self.school, username='musa', full_name='Musa Bello')
        self.ada = make_teacher(self.school, username='ada', full_name='Ada Obi')
        self.station = ReceptionStation.get_or_create_default(self.school)
        cfg = settings_for(self.school)
        cfg.working_days = '0123456'
        cfg.save()
        self.path = f'/idcards/reception/scan/{self.station.station_uid}/'

    def scan(self, client, user, ua='Mozilla/5.0 (Linux; Android 13; SM-A145F) Chrome/120.0 Mobile Safari/537.36'):
        client.force_login(user)
        return client.get(self.path, {'format': 'json'}, HTTP_HOST=self.host(self.school), HTTP_USER_AGENT=ua,
                          REMOTE_ADDR='102.89.1.5').json()

    def setting(self, **kw):
        cfg = settings_for(self.school)
        for k, v in kw.items():
            setattr(cfg, k, v)
        cfg.save()

    def test_one_phone_cannot_clock_in_two_people_in_a_day(self):
        phone = Client()
        self.assertTrue(self.scan(phone, self.musa)['ok'])
        log = StaffClockLog.objects.get()
        self.assertEqual((log.ip, len(log.device_id)), ('102.89.1.5', 32))
        self.assertIn('Android phone', log.device)
        refused = self.scan(phone, self.ada)                                     # Musa signs in as Ada on his phone
        self.assertFalse(refused['ok'])
        self.assertIn('already used today to clock in MUSA BELLO', refused['message'])
        self.assertEqual(StaffClockLog.objects.count(), 1)
        self.assertTrue(AuditEvent.objects.filter(action='CLOCK_REFUSED', summary__contains='ADA OBI').exists())
        self.assertTrue(Notification.objects.filter(audience=Notification.ADMINS, title__contains='ADA OBI').exists())
        self.assertTrue(self.scan(Client(), self.ada)['ok'])                     # on her own phone it works
        self.assertTrue(self.scan(phone, self.musa)['ok'])                       # Musa can still use his own

    def test_the_rule_can_be_switched_off(self):
        self.setting(clock_one_person_per_phone=False)
        phone = Client()
        self.scan(phone, self.musa)
        self.assertTrue(self.scan(phone, self.ada)['ok'])

    def test_own_phone_only(self):
        self.setting(clock_own_phone_only=True)
        musa_phone, other = Client(), Client()
        self.assertTrue(self.scan(musa_phone, self.musa)['ok'])                  # registers his phone
        self.assertTrue(StaffClockDevice.objects.filter(staff__user=self.musa).exists())
        refused = self.scan(other, self.musa)
        self.assertIn('only clock in with your registered phone', refused['message'])
        ada_try = self.scan(musa_phone, self.ada)                               # Musa's phone for Ada
        self.assertFalse(ada_try['ok'])
        # An administrator resets Musa's phone; his new phone then registers
        reg = StaffClockDevice.objects.get(staff__user=self.musa)
        self.client.force_login(self.admin)
        page = self.client.get('/idcards/staff-attendance/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Registered phones')
        self.assertContains(page, 'MUSA BELLO')
        self.client.post('/idcards/staff-attendance/', {'action': 'reset_phone', 'device': reg.pk},
                         HTTP_HOST=self.host(self.school))
        self.assertFalse(StaffClockDevice.objects.filter(pk=reg.pk).exists())
        StaffClockLog.objects.filter(staff__user=self.musa).update(scanned_at=timezone.now() - timedelta(hours=1))
        self.assertTrue(self.scan(other, self.musa)['ok'])                      # his new phone registers
        self.assertEqual(StaffClockDevice.objects.get(staff__user=self.musa).device_id,
                         other.cookies['clock_device'].value)

    def test_suspicious_new_phone_next_to_a_colleague(self):
        from safety.clock_devices import suspicious
        musa, ada = Staff.objects.get(user=self.musa), Staff.objects.get(user=self.ada)
        now = timezone.now()
        old = StaffClockLog.objects.create(tenant=self.school, staff=ada, direction='IN', device_id='a' * 32,
                                           ip='10.0.0.1', device='Android phone · Chrome')
        StaffClockLog.objects.filter(pk=old.pk).update(scanned_at=now - timedelta(days=40))
        StaffClockLog.objects.create(tenant=self.school, staff=musa, direction='IN', device_id='b' * 32,
                                     ip='102.89.1.5', device='Android phone · Chrome')
        StaffClockLog.objects.create(tenant=self.school, staff=ada, direction='IN', device_id='c' * 32,
                                     ip='102.89.1.5', device='Android phone · Chrome')   # a wiped phone, minutes later
        flags = suspicious(self.school, timezone.localdate() - timedelta(days=30), timezone.localdate())
        self.assertEqual(len(flags), 1)
        self.assertIn('never used before', flags[0]['why'])
        self.client.force_login(self.admin)
        page = self.client.get('/idcards/staff-attendance/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Clock-ins to check')

    def test_settings_switches(self):
        self.client.force_login(self.admin)
        page = self.client.get('/settings/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'One person per phone each day')
        self.assertContains(page, 'Own phone only')
        self.client.post('/settings/', {'action': 'save_clock_qr', 'clock_own_phone_only': '1',
                                        'clock_radius_m': '150'}, HTTP_HOST=self.host(self.school))
        cfg = settings_for(self.school)
        self.assertEqual((cfg.clock_one_person_per_phone, cfg.clock_own_phone_only), (False, True))


from unittest import mock                                                          # noqa: E402

from django.test import override_settings                                          # noqa: E402

from .test_clock_selfie import MEDIA, fake_embedding, fake_embeddings, photo       # noqa: E402


@override_settings(MEDIA_ROOT=MEDIA, PRIVATE_MEDIA_ROOT=MEDIA)
@mock.patch('safety.faces.available', lambda: True)
@mock.patch('safety.faces.embedding', fake_embedding)
@mock.patch('safety.faces.embeddings', fake_embeddings)
class NewPhoneConfirmedByFaceTests(TenantTestCase):
    """With 'Own phone only' and the face check on, a new phone (or another browser on the same phone) is
    accepted when the face matches, and becomes the registered phone; a colleague's phone is still refused."""

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)
        self.musa = make_teacher(self.school, username='musa', full_name='Musa Bello')
        self.ada = make_teacher(self.school, username='ada', full_name='Ada Obi')
        station = ReceptionStation.get_or_create_default(self.school)
        cfg = settings_for(self.school)
        cfg.working_days, cfg.clock_own_phone_only, cfg.clock_selfie = '0123456', True, 'MATCH'
        cfg.save()
        self.path = f'/idcards/reception/scan/{station.station_uid}/?format=json'

    def clock(self, client, user, colour=(200, 30, 30), ua='Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) Safari/604.1'):
        client.force_login(user)
        r = client.post(self.path, {'selfie': photo(colour)}, HTTP_HOST=self.host(self.school), HTTP_USER_AGENT=ua).json()
        StaffClockLog.objects.update(scanned_at=timezone.now() - timedelta(hours=2))   # the next one is not a repeat
        return r

    def test_the_face_confirms_a_new_phone(self):
        safari, chrome = Client(), Client()
        self.assertTrue(self.clock(safari, self.musa)['ok'])                     # first time: his phone and face
        registered = StaffClockDevice.objects.get(staff__user=self.musa)
        self.assertIn('Safari', registered.device)
        # Same iPhone, another browser: the face matches, so it is accepted and becomes his phone
        r = self.clock(chrome, self.musa, ua='Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) CriOS/120 Chrome/120 Safari/604.1')
        self.assertTrue(r['ok'], r)
        registered.refresh_from_db()
        self.assertIn('Chrome', registered.device)
        self.assertTrue(AuditEvent.objects.filter(action='CLOCK_PHONE').exists())
        self.assertTrue(Notification.objects.filter(audience=Notification.ADMINS, title__contains='New clock-in phone').exists())
        self.assertTrue(self.clock(chrome, self.musa)['ok'])                     # and keeps working
        # Someone else's face on a new phone: refused, nothing changes
        before = registered.device_id
        r = self.clock(Client(), self.musa, colour=(30, 30, 200))
        self.assertFalse(r['ok'])
        self.assertIn('does not match', r['message'])
        registered.refresh_from_db()
        self.assertEqual(registered.device_id, before)
        # A colleague's registered phone is always refused, whatever the face
        self.assertTrue(self.clock(Client(), self.ada, colour=(30, 30, 200))['ok'])   # Ada registers her phone
        r = self.clock(chrome, self.ada, colour=(30, 30, 200))
        self.assertFalse(r['ok'])
        self.assertIn('MUSA BELLO', r['message'])                               # his phone (today, and registered)

    def test_photo_only_keeps_the_strict_rule(self):
        cfg = settings_for(self.school)
        cfg.clock_selfie = 'PHOTO'                                              # photos kept, faces not compared
        cfg.save()
        self.assertTrue(self.clock(Client(), self.musa)['ok'])
        r = self.clock(Client(), self.musa)
        self.assertFalse(r['ok'])
        self.assertIn('only clock in with your registered phone', r['message'])
