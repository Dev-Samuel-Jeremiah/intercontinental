"""
Home page photo slides: uploaded from General Settings (many at once, made web-sized), captioned,
reordered, hidden or deleted, and played as a slideshow on the public home page.
"""
import io
import shutil
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image

from saas_admin.models import LandingSlide
from tenants.middleware import set_current_tenant

from .factories import TenantTestCase, make_admin, make_school, make_teacher

MEDIA = tempfile.mkdtemp()


def photo(name='p.jpg', size=(2600, 1400), fmt='JPEG'):
    buf = io.BytesIO()
    Image.new('RGB', size, (30, 90, 160)).save(buf, fmt)
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/jpeg')


@override_settings(MEDIA_ROOT=MEDIA)
class LandingSlideTests(TenantTestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)

    def post(self, data, user=None):
        self.client.force_login(user or self.admin)
        return self.client.post('/settings/', data, HTTP_HOST=self.host(self.school), follow=True)

    def home(self):
        self.client.logout()
        return self.client.get('/', HTTP_HOST=self.host(self.school))

    def test_many_photos_at_once_are_made_web_sized(self):
        page = self.post({'action': 'add_slides', 'slides': [photo('a.jpg'), photo('b.png', fmt='PNG')]})
        self.assertContains(page, '2 photos added to the slideshow.')
        slides = list(LandingSlide.objects.filter(tenant=self.school))
        self.assertEqual([s.order for s in slides], [1, 2])
        with Image.open(slides[0].image.path) as img:
            self.assertEqual(img.width, 1920)
            self.assertEqual(img.format, 'JPEG')

    def test_the_home_page_plays_the_shown_slides(self):
        self.assertNotContains(self.home(), 'id="show"')                  # no photos: no slideshow
        self.post({'action': 'add_slides', 'slides': [photo('a.jpg'), photo('b.jpg'), photo('c.jpg')]})
        a, b, c = LandingSlide.objects.filter(tenant=self.school)
        self.post({'action': 'save_slides', f'title_{a.pk}': 'Sports day', f'caption_{a.pk}': 'Blue house wins',
                   f'active_{a.pk}': '1', f'title_{b.pk}': '', f'caption_{b.pk}': '', f'active_{b.pk}': '1',
                   f'title_{c.pk}': 'Hidden', f'caption_{c.pk}': ''})
        page = self.home()
        self.assertContains(page, 'id="show"')
        self.assertContains(page, 'Sports day')
        self.assertContains(page, 'Blue house wins')
        self.assertNotContains(page, 'Hidden')
        self.assertContains(page, '1</span> / 2')

    def test_reorder_and_delete(self):
        self.post({'action': 'add_slides', 'slides': [photo('a.jpg'), photo('b.jpg')]})
        a, b = LandingSlide.objects.filter(tenant=self.school)
        self.post({'action': 'move_slide', 'slide': b.pk, 'dir': 'up'})
        self.assertEqual(list(LandingSlide.objects.filter(tenant=self.school)), [b, a])
        self.assertContains(self.post({'action': 'delete_slide', 'slide': a.pk}), 'Photo removed')
        self.assertEqual(list(LandingSlide.objects.filter(tenant=self.school)), [b])

    def test_bad_files_are_refused(self):
        fake = SimpleUploadedFile('x.jpg', b'not a picture', content_type='image/jpeg')
        page = self.post({'action': 'add_slides', 'slides': [photo('a.jpg'), fake]})
        self.assertContains(page, 'not a picture we can read')
        self.assertFalse(LandingSlide.objects.exists())                   # nothing saved when one is bad
        self.assertContains(self.post({'action': 'add_slides'}), 'Choose one or more photos')

    def test_only_administrators_and_their_own_school(self):
        self.post({'action': 'add_slides', 'slides': [photo()]}, user=make_teacher(self.school))
        self.assertFalse(LandingSlide.objects.exists())
        other = make_school('beta')
        mine = LandingSlide.objects.create(tenant=other, image=photo(), order=1)
        set_current_tenant(self.school)
        self.post({'action': 'delete_slide', 'slide': mine.pk})
        self.assertTrue(LandingSlide.objects.filter(pk=mine.pk).exists())

    def test_the_settings_card(self):
        self.client.force_login(self.admin)
        page = self.client.get('/settings/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Home Page Photo Slides')
        self.assertContains(page, 'name="slides"')
