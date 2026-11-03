"""
Cloudflare R2: once the keys and buckets are set, public pictures go to the public bucket, private
and personal files to the private bucket, and private files are only ever handed over as short-lived
links after the site's own checks. Without the keys nothing changes. (No network is used: links are
signed locally and bucket look-ups are mocked.)
"""
import io
from unittest import mock

from django.core.management import call_command
from django.test import override_settings

from lms_project import cloud_storage
from security import media as signed
from users.models import PrivateStorage

from .factories import TenantTestCase, make_school

R2 = dict(TESTING=False, R2_ACCOUNT_ID='abc123', R2_ACCESS_KEY_ID='key', R2_SECRET_ACCESS_KEY='secret',
          R2_PUBLIC_BUCKET='school-media', R2_PRIVATE_BUCKET='school-private', R2_PUBLIC_DOMAIN='media.school.ng')


class CloudStorageTests(TenantTestCase):

    def test_nothing_changes_without_keys(self):
        self.assertFalse(cloud_storage.public_on())
        self.assertIsInstance(PrivateStorage(), PrivateStorage)
        self.assertIsInstance(signed.SignedMediaStorage(), signed.SignedMediaStorage)

    @override_settings(**R2)
    def test_storages_switch_to_r2(self):
        priv, sign = PrivateStorage(), signed.SignedMediaStorage()
        self.assertIsInstance(priv, cloud_storage.R2PrivateStorage)
        self.assertIsInstance(sign, cloud_storage.R2SignedStorage)
        self.assertEqual((priv.bucket_name, priv.location), ('school-private', 'private'))
        self.assertEqual(priv.endpoint_url, 'https://abc123.r2.cloudflarestorage.com')
        with self.assertRaises(ValueError):
            priv.url('hr/1/x.pdf')                                     # private files have no address
        link = priv.link('hr/1/x.pdf', download_as='x.pdf')
        self.assertIn('X-Amz-Signature', link)
        self.assertIn('Expires=900', link)
        self.assertIn('attachment', link)

    @override_settings(**R2)
    def test_public_pictures_load_from_the_schools_media_address(self):
        public = cloud_storage.R2PublicStorage()
        self.assertEqual(public.url('landing/slides/a.jpg'), 'https://media.school.ng/media/landing/slides/a.jpg')

    @override_settings(**dict(R2, R2_PUBLIC_DOMAIN=''))
    def test_without_a_web_address_public_pictures_use_signed_links(self):
        self.assertIn('X-Amz-Signature', cloud_storage.R2PublicStorage().url('a.jpg'))

    @override_settings(**dict(R2, R2_PRIVATE_BUCKET=''))
    def test_private_files_stay_on_the_server_without_a_private_bucket(self):
        self.assertTrue(cloud_storage.public_on())
        self.assertIsInstance(PrivateStorage(), PrivateStorage)

    @override_settings(**R2)
    def test_a_signed_link_hands_over_a_short_r2_link(self):
        school = make_school('alpha')
        sign = signed.SignedMediaStorage()
        url = sign.url('admissions/documents/birth.docx')
        self.assertTrue(url.startswith('/m/'))                          # still the site's own checked link
        with mock.patch.object(cloud_storage.R2SignedStorage, 'exists', return_value=True):
            from tenants.middleware import set_current_tenant
            set_current_tenant(school)
            r = self.client.get(signed.signed_url('admissions/documents/birth.docx'), HTTP_HOST=self.host(school))
        self.assertEqual(r.status_code, 302)
        self.assertIn('school-private/signed/admissions/documents/birth.docx', r['Location'])
        self.assertIn('response-content-disposition=attachment', r['Location'])
        with mock.patch.object(cloud_storage.R2SignedStorage, 'exists', return_value=False):
            self.assertEqual(self.client.get(signed.signed_url('x.pdf'), HTTP_HOST=self.host(school)).status_code, 404)

    def test_the_copy_command_needs_r2(self):
        from django.core.management.base import CommandError
        with self.assertRaises(CommandError):
            call_command('media_to_r2', '--dry-run')

    @override_settings(**R2)
    def test_the_copy_command_counts_files(self):
        out = io.StringIO()
        with mock.patch('storages.backends.s3.S3Storage.exists', return_value=False):
            call_command('media_to_r2', '--dry-run', stdout=out)
        self.assertIn('would copy', out.getvalue())


class WithoutThePackageTests(TenantTestCase):
    """A server that has not installed django-storages yet must still start; R2 just stays off."""

    @override_settings(**R2)
    def test_r2_stays_off_without_django_storages(self):
        with mock.patch.object(cloud_storage, 'S3Storage', None):
            self.assertFalse(cloud_storage.public_on())
            self.assertFalse(cloud_storage.private_on())
            self.assertIsInstance(PrivateStorage(), PrivateStorage)
            self.assertIsInstance(signed.SignedMediaStorage(), signed.SignedMediaStorage)
