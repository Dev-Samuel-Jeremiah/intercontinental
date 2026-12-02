"""
The Android / iPhone app: the bridge added to pages, staying signed in, device
registration, and pushing the bell's notices to the right phones.
"""
import json
from unittest import mock

from django.conf import settings
from django.test import Client, override_settings

from family.services import parent_user
from mobileapp import push
from mobileapp.models import AppDevice
from notifications import services as svc
from notifications.models import Notification

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher

APP_UA = f'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/126 Mobile {settings.APP_USER_AGENT}/1.0'
BROWSER_UA = 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/126 Mobile Safari/537.36'


class Base(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.teacher = make_teacher(self.school)
        self.jss1 = make_class(self.school, 'JSS 1')
        self.amina = make_student(self.school, 'A/001', 'Amina Bello', school_class=self.jss1,
                                  parent_email='bello@example.com')
        self.parent = parent_user(self.amina)

    def client_for(self, user=None, ua=APP_UA):
        c = Client(HTTP_HOST=self.host(self.school), HTTP_USER_AGENT=ua)
        if user is not None:
            c.force_login(user)
        return c

    def device(self, user, token):
        return AppDevice.objects.create(user=user, tenant=self.school, token=token, platform='android')


class BridgeTests(Base):

    def test_app_pages_get_the_bridge_and_browsers_do_not(self):
        app_page = self.client_for(ua=APP_UA).get('/staff/login/')
        web_page = self.client_for(ua=BROWSER_UA).get('/staff/login/')
        self.assertContains(app_page, 'id="app-bridge"')
        self.assertNotContains(web_page, 'id="app-bridge"')

    def test_the_bridge_is_added_once_inside_head(self):
        html = self.client_for(self.teacher).get('/dashboard/', follow=True).content.decode()
        self.assertEqual(html.count('id="app-bridge"'), 1)
        self.assertLess(html.index('id="app-bridge"'), html.lower().index('</head>'))

    def test_json_responses_are_left_alone(self):
        resp = self.client_for().get('/app/config/')
        self.assertNotIn(b'app-bridge', resp.content)
        self.assertIn('min_version', resp.json())

    def test_app_sign_in_survives_closing_the_app(self):
        c = self.client_for(self.teacher)
        c.get('/dashboard/', follow=True)
        cookie = c.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(cookie['max-age'] or cookie['expires'])

    def test_browser_sign_in_still_ends_with_the_browser(self):
        c = self.client_for(self.teacher, ua=BROWSER_UA)
        c.get('/dashboard/', follow=True)
        cookie = c.cookies[settings.SESSION_COOKIE_NAME]
        self.assertFalse(cookie['max-age'])

    @override_settings(APP_SESSION_DAYS=0)
    def test_schools_can_turn_staying_signed_in_off(self):
        c = self.client_for(self.teacher)
        c.get('/dashboard/', follow=True)
        self.assertFalse(c.cookies[settings.SESSION_COOKIE_NAME]['max-age'])


class StartPageTests(Base):

    def test_shows_the_three_ways_to_sign_in(self):
        resp = self.client_for().get('/app/')
        for url in ('/staff/login/', '/student/login/', '/parent/login/'):
            self.assertContains(resp, f'href="{url}"')

    def test_welcome_pages_come_before_the_sign_in_choices(self):
        page = self.client_for().get('/app/').content.decode()
        self.assertIn('id="welcome"', page)
        for words in ('For parents', 'For students', 'Get started', 'Skip', 'Welcome tour'):
            self.assertIn(words, page)
        self.assertLess(page.index('id="welcome"'), page.index('Sign in as'))

    def test_after_the_welcome_pages_the_app_opens_on_the_school_home_page(self):
        c = self.client_for()
        c.cookies['app_welcomed'] = '1'
        resp = c.get('/app/')
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp['Location'], '/')
        self.assertContains(c.get('/app/?welcome=1'), 'id="welcome"')       # the tour can still be seen again

    def test_signed_in_people_go_straight_to_their_dashboard(self):
        resp = self.client_for(self.teacher).get('/app/')
        self.assertRedirects(resp, '/dashboard/', fetch_redirect_response=False)


class DeviceTests(Base):

    def register(self, c, token='tok-1', platform='android'):
        return c.post('/app/device/', json.dumps({'token': token, 'platform': platform, 'app_version': '1.0.0'}),
                      content_type='application/json')

    def test_a_signed_in_phone_is_registered(self):
        resp = self.register(self.client_for(self.parent))
        self.assertEqual(resp.status_code, 200)
        d = AppDevice.objects.get(token='tok-1')
        self.assertEqual((d.user, d.tenant, d.app_version, d.active), (self.parent, self.school, '1.0.0', True))

    def test_signed_out_phones_cannot_register(self):
        self.assertNotEqual(self.register(self.client_for()).status_code, 200)
        self.assertFalse(AppDevice.objects.exists())

    def test_bad_platform_is_refused(self):
        self.assertEqual(self.register(self.client_for(self.parent), platform='windows').status_code, 400)

    def test_a_shared_phone_follows_whoever_signed_in_last(self):
        self.register(self.client_for(self.parent))
        self.register(self.client_for(self.teacher))
        self.assertEqual(AppDevice.objects.get(token='tok-1').user, self.teacher)
        self.assertEqual(AppDevice.objects.count(), 1)

    def test_signing_out_stops_that_phones_notifications(self):
        c = self.client_for(self.parent)
        self.register(c)
        c.get('/logout/')
        self.assertFalse(AppDevice.objects.get(token='tok-1').active)


@override_settings(RUN_TASKS_EAGERLY=True)
class PushTests(Base):

    def setUp(self):
        super().setUp()
        self.sent = []
        patches = [mock.patch.object(push, 'enabled', return_value=True),
                   mock.patch.object(push, 'send_to_device',
                                     side_effect=lambda d, title, body='', url='': self.sent.append(
                                         (d.user_id, title, url)) or True)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def who(self):
        return {uid for uid, _t, _u in self.sent}

    def test_a_personal_notice_reaches_only_that_persons_phone(self):
        self.device(self.teacher, 't-teacher')
        self.device(self.parent, 't-parent')
        svc.to_user(self.teacher, 'message', 'You have a new message', url='/staff-chat/')
        self.assertEqual(self.who(), {self.teacher.pk})
        n = Notification.objects.get(title='You have a new message')
        self.assertEqual(self.sent[0][2], f'/notifications/{n.pk}/open/')

    def test_a_family_notice_reaches_the_parent_not_staff(self):
        self.device(self.teacher, 't-teacher')
        self.device(self.parent, 't-parent')
        svc.to_family(self.amina, 'gate', 'Amina Bello arrived at school', admin_feed=False)
        self.assertEqual(self.who(), {self.parent.pk})

    def test_a_staff_wide_notice_skips_parents_and_the_person_who_sent_it(self):
        other = make_teacher(self.school, username='alphateacher2', full_name='Teacher Two')
        for u, t in ((self.teacher, 't1'), (other, 't2'), (self.parent, 't3')):
            self.device(u, t)
        svc.notify(self.school, 'announcement', 'Staff meeting at 2pm', Notification.ALL_STAFF, actor=self.teacher)
        self.assertEqual(self.who(), {other.pk})

    def test_notices_saved_in_bulk_are_pushed_too(self):
        self.device(self.parent, 't-parent')
        svc.notify_many(self.school, [svc.build(self.school, 'result', 'Results are out', Notification.FAMILY,
                                                student=self.amina, url='/results/')])
        self.assertEqual(self.who(), {self.parent.pk})

    def test_many_notices_at_once_become_one_summary(self):
        self.device(self.parent, 't-parent')
        svc.notify_many(self.school, [svc.build(self.school, 'result', f'Result {i}', Notification.FAMILY,
                                                student=self.amina) for i in range(5)])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][1], '5 new notifications')

    def test_switched_off_phones_get_nothing(self):
        d = self.device(self.teacher, 't-teacher')
        d.active = False
        d.save()
        svc.to_user(self.teacher, 'message', 'Hello')
        self.assertEqual(self.sent, [])


class FirebaseTests(Base):
    """The Firebase call itself, with the network replaced."""

    def setUp(self):
        super().setUp()
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption()).decode()
        account = {'project_id': 'school-app', 'client_email': 'push@school-app.iam.gserviceaccount.com',
                   'private_key': pem, 'token_uri': 'https://oauth2.googleapis.com/token'}
        patches = [mock.patch.dict(push._account, {'data': account}),
                   mock.patch.dict(push._access, {'token': None, 'expires': 0})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def fake_post(self, status=200, text='{}'):
        def post(url, **kw):
            resp = mock.Mock(status_code=status, text=text)
            resp.json.return_value = {'access_token': 'ya29.test', 'expires_in': 3600}
            resp.raise_for_status = lambda: None
            self.calls.append((url, kw))
            return resp
        self.calls = []
        return mock.patch.object(push.requests, 'post', side_effect=post)

    def test_sends_a_signed_request_to_firebase(self):
        d = self.device(self.teacher, 'tok-x')
        with self.fake_post():
            self.assertTrue(push.send_to_device(d, 'Hello', 'Body', '/dashboard/'))
        token_call, send_call = self.calls
        self.assertEqual(token_call[1]['data']['assertion'].count('.'), 2)          # header.claims.signature
        self.assertIn('/projects/school-app/messages:send', send_call[0])
        self.assertEqual(send_call[1]['headers']['Authorization'], 'Bearer ya29.test')
        message = send_call[1]['json']['message']
        self.assertEqual((message['token'], message['data']['url']), ('tok-x', '/dashboard/'))

    def test_a_removed_app_is_switched_off(self):
        d = self.device(self.teacher, 'tok-gone')
        with self.fake_post(status=404, text='{"error": {"status": "NOT_FOUND", "details": ["UNREGISTERED"]}}'):
            self.assertFalse(push.send_to_device(d, 'Hello'))
        d.refresh_from_db()
        self.assertFalse(d.active)
