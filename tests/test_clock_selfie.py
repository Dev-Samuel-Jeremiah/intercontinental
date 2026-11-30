"""
The selfie check at clock-in: the first selfie becomes the person's face; with matching on, later selfies must
match it. A different face is refused, kept for administrators, who can accept it; no face asks for a retake.
The face engine is replaced here by a stand-in (one colour = one person) so the tests run anywhere.
"""
import io
import shutil
import tempfile
from datetime import timedelta
from unittest import mock

import numpy as np
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.utils import timezone
from PIL import Image

from idcards.models import ClockAttempt, ReceptionStation, StaffClockLog, StaffFace
from safety import clock_selfie as selfies
from notifications.models import Notification
from safety import faces
from safety.services import settings_for
from tenants.middleware import set_current_tenant

from .factories import TenantTestCase, make_admin, make_school, make_teacher

MEDIA = tempfile.mkdtemp()
PEOPLE = {(200, 30, 30): [1.0, 0.0, 0.0], (30, 30, 200): [0.0, 1.0, 0.0]}


def photo(colour=(200, 30, 30)):
    buf = io.BytesIO()
    Image.new('RGB', (60, 80), colour).save(buf, 'JPEG')
    return SimpleUploadedFile('selfie.jpg', buf.getvalue(), content_type='image/jpeg')


def fake_embedding(data):
    colour = Image.open(io.BytesIO(data)).convert('RGB').getpixel((30, 40))
    for known, vector in PEOPLE.items():
        if all(abs(a - b) < 40 for a, b in zip(colour, known)):
            return np.array(vector + [0.0] * 125, dtype=np.float32)
    raise faces.FaceError('We could not see a face in the photo.')


def fake_embeddings(data):
    return [fake_embedding(data)]


@override_settings(MEDIA_ROOT=MEDIA, PRIVATE_MEDIA_ROOT=MEDIA)
@mock.patch('safety.faces.available', lambda: True)
@mock.patch('safety.faces.embedding', fake_embedding)
@mock.patch('safety.faces.embeddings', fake_embeddings)
class ClockSelfieTests(TenantTestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)
        self.musa = make_teacher(self.school, username='musa', full_name='Musa Bello')
        self.station = ReceptionStation.get_or_create_default(self.school)
        cfg = settings_for(self.school)
        cfg.working_days, cfg.clock_selfie = '0123456', 'MATCH'
        cfg.save()
        self.path = f'/idcards/reception/scan/{self.station.station_uid}/'
        self.phone = Client()
        self.phone.force_login(self.musa)

    def clock(self, colour=(200, 30, 30)):
        return self.phone.post(self.path + '?format=json', {'selfie': photo(colour)},
                               HTTP_HOST=self.host(self.school)).json()

    def later(self):
        StaffClockLog.objects.update(scanned_at=timezone.now() - timedelta(hours=2))

    def test_the_camera_page_and_first_face(self):
        page = self.phone.get(self.path, HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Take a <em>selfie</em>')
        self.assertContains(page, 'it becomes your face for future clock-ins')
        asked = self.phone.get(self.path, {'format': 'json'}, HTTP_HOST=self.host(self.school)).json()
        self.assertTrue(asked['need_selfie'])
        self.assertTrue(self.clock()['ok'])                                      # first selfie: becomes the face
        self.assertTrue(StaffFace.objects.filter(staff__user=self.musa).exists())
        self.assertTrue(StaffClockLog.objects.get().selfie)

    def test_same_face_passes_and_a_different_face_is_refused(self):
        self.clock()
        self.later()
        ok = self.clock()
        self.assertTrue(ok['ok'])
        self.assertGreater(StaffClockLog.objects.order_by('-pk').first().face_score, 0.9)
        self.later()
        refused = self.clock((30, 30, 200))                                      # someone else's face
        self.assertFalse(refused['ok'])
        self.assertIn('does not match MUSA BELLO', refused['message'])
        attempt = ClockAttempt.objects.get()
        self.assertTrue(attempt.selfie)
        self.assertTrue(Notification.objects.filter(audience=Notification.ADMINS, title__contains='Face did not match').exists())
        self.assertEqual(StaffClockLog.objects.count(), 2)

    def test_no_face_asks_for_a_retake_without_flagging(self):
        self.clock()
        self.later()
        r = self.clock((10, 200, 10))
        self.assertIn('could not see a face', r['message'])
        self.assertFalse(ClockAttempt.objects.exists())

    def test_administrators_review_and_accept(self):
        self.clock()
        self.later()
        self.clock((30, 30, 200))
        attempt = ClockAttempt.objects.get()
        admin = Client()
        admin.force_login(self.admin)
        page = admin.get('/idcards/staff-attendance/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Face did not match (1 waiting)')
        self.assertContains(page, f'/idcards/clock-photo/attempt/{attempt.pk}/')
        photo_r = admin.get(f'/idcards/clock-photo/attempt/{attempt.pk}/', HTTP_HOST=self.host(self.school))
        self.assertEqual(photo_r.status_code, 200)
        self.assertEqual(self.phone.get(f'/idcards/clock-photo/attempt/{attempt.pk}/',
                                        HTTP_HOST=self.host(self.school)).status_code, 404)   # staff cannot see photos
        admin.post('/idcards/staff-attendance/', {'action': 'accept_reference', 'attempt': attempt.pk},
                   HTTP_HOST=self.host(self.school))
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, ClockAttempt.ACCEPTED)
        self.assertEqual(StaffClockLog.objects.count(), 2)
        self.later()
        self.assertTrue(self.clock((30, 30, 200))['ok'])                         # the accepted photo is now their face

    def test_an_accepted_photo_is_learned(self):
        """An administrator accepting a refused photo teaches the check that face (no need to replace the first)."""
        self.clock()
        self.later()
        self.clock((30, 30, 200))
        attempt = ClockAttempt.objects.get()
        admin = Client()
        admin.force_login(self.admin)
        admin.post('/idcards/staff-attendance/', {'action': 'accept_attempt', 'attempt': attempt.pk}, HTTP_HOST=self.host(self.school))
        face = StaffFace.objects.get()
        self.assertEqual(len(selfies.references(face)), 2)                     # the first face and the learned one
        self.later()
        self.assertTrue(self.clock((30, 30, 200))['ok'])
        self.later()
        self.assertTrue(self.clock()['ok'])                                    # the first face still works

    def test_photo_only_mode_does_not_compare(self):
        cfg = settings_for(self.school)
        cfg.clock_selfie = 'PHOTO'
        cfg.save()
        self.clock()
        self.later()
        self.assertTrue(self.clock((30, 30, 200))['ok'])
        self.assertTrue(StaffClockLog.objects.order_by('-pk').first().selfie)

    def test_old_selfies_are_deleted(self):
        from django.core.cache import cache
        from safety.clock_selfie import purge_old
        self.clock()
        StaffClockLog.objects.update(scanned_at=timezone.now() - timedelta(days=90))
        cache.clear()
        self.assertEqual(purge_old(self.school, settings_for(self.school)), 1)
        self.assertFalse(StaffClockLog.objects.get().selfie)
        self.assertTrue(StaffFace.objects.get().photo)                           # the reference face is kept

    def test_the_best_of_three_photos_is_used(self):
        """A blink or a blurred frame no longer fails the person: any of the three photos may match."""
        self.clock()                                                   # the first selfie: Musa's face (red)
        self.later()
        d = self.phone.post(self.path + '?format=json', {'selfie': photo((30, 30, 200)), 'selfie2': photo((10, 10, 10)),
                                                         'selfie3': photo()}, HTTP_HOST=self.host(self.school)).json()
        self.assertTrue(d['ok'], d)
        self.assertFalse(ClockAttempt.objects.exists())
        self.later()
        d = self.phone.post(self.path + '?format=json', {'selfie': photo((30, 30, 200)), 'selfie2': photo((30, 30, 200))},
                            HTTP_HOST=self.host(self.school)).json()
        self.assertFalse(d['ok'])                                      # none of them is Musa
        self.assertEqual(ClockAttempt.objects.count(), 1)

    def test_every_description_of_the_first_face_is_kept(self):
        with mock.patch('safety.faces.embeddings', lambda data: [fake_embedding(data), fake_embedding(data) * 0.9]):
            self.clock()
        face = StaffFace.objects.get()
        self.assertEqual(len(bytes(face.gallery)), selfies.VECTOR_BYTES)   # the evened-out light version too

    def test_setting(self):
        admin = Client()
        admin.force_login(self.admin)
        self.assertContains(admin.get('/settings/', HTTP_HOST=self.host(self.school)), 'Selfie at clock-in')
        admin.post('/settings/', {'action': 'save_clock_qr', 'clock_selfie': 'PHOTO', 'clock_selfie_keep_days': '30',
                                  'clock_one_person_per_phone': '1', 'clock_radius_m': '150'},
                   HTTP_HOST=self.host(self.school))
        cfg = settings_for(self.school)
        self.assertEqual((cfg.clock_selfie, cfg.clock_selfie_keep_days), ('PHOTO', 30))


class RealFaceEngineTests(TenantTestCase):
    """The real face engine, when its models are on this computer."""

    def test_two_different_pictures_are_not_the_same_face(self):
        if not faces.available():
            self.skipTest('Face models not downloaded here')
        buf = io.BytesIO()
        Image.new('RGB', (200, 200), (120, 120, 120)).save(buf, 'JPEG')
        with self.assertRaises(faces.FaceError):
            faces.embedding(buf.getvalue())                                     # a blank picture has no face
