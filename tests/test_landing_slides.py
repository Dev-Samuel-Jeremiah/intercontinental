"""
Home page photo carousel: photos uploaded from General Settings (many at once, in batches, made
web-sized with a small card copy), captioned, reordered, hidden or deleted one by one or many at once,
and shown on the public home page as a row of picture cards that open full size.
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
        self.assertContains(page, '2 photos added to the carousel.')
        slides = list(LandingSlide.objects.filter(tenant=self.school))
        self.assertEqual([s.order for s in slides], [1, 2])
        with Image.open(slides[0].image.path) as img:
            self.assertEqual((img.width, img.format), (1920, 'JPEG'))
        with Image.open(slides[0].thumb.path) as img:
            self.assertEqual(img.width, 720)                                      # the card copy
        self.assertEqual(slides[0].card_url, slides[0].thumb.url)

    def test_the_uploader_sends_batches_and_gets_a_short_answer(self):
        self.client.force_login(self.admin)
        r = self.client.post('/settings/', {'action': 'add_slides', 'slides': [photo('a.jpg'), photo('b.jpg')]},
                             HTTP_HOST=self.host(self.school), HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r.json(), {'ok': True, 'added': 2, 'skipped': []})

    def test_the_home_page_plays_the_shown_slides(self):
        before = self.home()                                              # none uploaded: the built-in pictures
        self.assertContains(before, 'id="crTrack"')
        self.assertContains(before, 'Our campus')
        self.post({'action': 'add_slides', 'slides': [photo('a.jpg'), photo('b.jpg'), photo('c.jpg')]})
        a, b, c = LandingSlide.objects.filter(tenant=self.school)
        self.post({'action': 'save_slides', f'title_{a.pk}': 'Sports day', f'caption_{a.pk}': 'Blue house wins',
                   f'active_{a.pk}': '1', f'title_{b.pk}': '', f'caption_{b.pk}': '', f'active_{b.pk}': '1',
                   f'title_{c.pk}': 'Hidden', f'caption_{c.pk}': ''})
        page = self.home()
        self.assertContains(page, 'id="crTrack"')
        self.assertContains(page, 'Sports day')
        self.assertContains(page, 'Blue house wins')
        self.assertNotContains(page, 'Hidden')
        self.assertContains(page, '2 photos')
        self.assertContains(page, f'data-full="{a.image.url}"')                 # a card opens the full photo
        self.assertContains(page, f'src="{a.card_url}"')

    def test_reorder_and_delete(self):
        self.post({'action': 'add_slides', 'slides': [photo('a.jpg'), photo('b.jpg')]})
        a, b = LandingSlide.objects.filter(tenant=self.school)
        self.post({'action': 'save_slides', f'title_{a.pk}': '', f'order_{a.pk}': '2', f'active_{a.pk}': '1',
                   f'title_{b.pk}': '', f'order_{b.pk}': '1', f'active_{b.pk}': '1'})        # dragged into a new order
        self.assertEqual(list(LandingSlide.objects.filter(tenant=self.school)), [b, a])
        self.assertContains(self.post({'action': 'delete_slide', 'slide': a.pk}), 'Photo removed')
        self.assertEqual(list(LandingSlide.objects.filter(tenant=self.school)), [b])

    def test_a_bad_file_is_skipped_and_named(self):
        fake = SimpleUploadedFile('broken.jpg', b'not a picture', content_type='image/jpeg')
        page = self.post({'action': 'add_slides', 'slides': [photo('a.jpg'), fake]})
        self.assertContains(page, '1 photo added to the carousel.')
        self.assertContains(page, 'broken.jpg')
        self.assertEqual(LandingSlide.objects.count(), 1)
        self.assertContains(self.post({'action': 'add_slides'}), 'Choose one or more photos')

    def test_many_at_once_hide_show_delete(self):
        self.post({'action': 'add_slides', 'slides': [photo('a.jpg'), photo('b.jpg'), photo('c.jpg')]})
        a, b, c = LandingSlide.objects.filter(tenant=self.school)
        self.assertContains(self.post({'action': 'bulk_slides', 'op': 'hide', 'pick': [a.pk, b.pk]}), '2 photos hidden.')
        self.assertEqual(list(LandingSlide.objects.filter(active=True)), [c])
        self.post({'action': 'bulk_slides', 'op': 'show', 'pick': [a.pk]})
        self.assertContains(self.post({'action': 'bulk_slides', 'op': 'delete', 'pick': [b.pk, c.pk]}), '2 photos deleted.')
        self.assertEqual(list(LandingSlide.objects.all()), [a])
        self.assertContains(self.post({'action': 'bulk_slides', 'op': 'delete'}), 'Tick the photos first.')

    def test_the_limit(self):
        from saas_admin import services
        services.SLIDE_LIMIT, old = 2, services.SLIDE_LIMIT
        try:
            page = self.post({'action': 'add_slides', 'slides': [photo('a.jpg'), photo('b.jpg'), photo('c.jpg')]})
        finally:
            services.SLIDE_LIMIT = old
        self.assertContains(page, '2 photos added')
        self.assertContains(page, 'c.jpg: over the limit')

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
        self.assertContains(page, 'Home Page Photo Carousel')
        self.assertContains(page, 'name="slides"')


class FullerHomePageTests(TenantTestCase):
    """The restructured home page: real figures, the admissions badge only when admissions are open."""

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        set_current_tenant(self.school)

    def home(self):
        return self.client.get('/', HTTP_HOST=self.host(self.school))

    def test_sections_and_real_numbers(self):
        from .factories import make_class, make_student
        make_student(self.school, 'A1', 'Ada Obi', school_class=make_class(self.school, 'JSS 1'))
        make_teacher(self.school)
        page = self.home()
        for part in ('id="about"', 'The Intercontinental <em>difference</em>', 'id="wings"', 'id="photos"', 'id="visit"',
                     'Begin your child', 'id="contact"'):
            self.assertContains(page, part)
        stats = dict((label, n) for n, label, *_ in page.context['stats'])
        self.assertEqual((stats['Students'], stats['Teachers'], stats['Classes']), (1, 1, 1))
        self.assertNotIn('Sections', stats)                                   # nothing to count, so not shown

    def test_admissions_badge_follows_the_setting(self):
        from admissions.models import AdmissionSettings
        self.assertNotContains(self.home(), 'Admissions open')
        AdmissionSettings.objects.update_or_create(tenant=self.school, defaults={'applications_open': True})
        self.assertContains(self.home(), 'Admissions open')

    def test_whatsapp_button_uses_the_school_phone(self):
        self.school.phone = '0803 123 4567'
        self.school.save()
        self.assertContains(self.home(), 'https://wa.me/2348031234567')


class SchoolEmailTests(TenantTestCase):
    """The school's email is set in General Settings and shown on the home page."""

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)

    def save(self, email, **extra):
        self.client.force_login(self.admin)
        data = {'action': 'save_branding', 'school_name': self.school.name, 'email': email, **extra}
        return self.client.post('/settings/', data, HTTP_HOST=self.host(self.school), follow=True)

    def test_change_the_email_and_see_it_on_the_home_page(self):
        self.assertContains(self.save('Info@AlphaSchool.ng'), 'Branding updated.')
        self.school.refresh_from_db()
        self.assertEqual(self.school.email, 'info@alphaschool.ng')
        self.client.logout()
        self.assertContains(self.client.get('/', HTTP_HOST=self.host(self.school)), 'mailto:info@alphaschool.ng')

    def test_bad_or_taken_emails_are_refused(self):
        before = self.school.email
        self.assertContains(self.save('not-an-email'), 'Enter the school')
        other = make_school('beta')
        self.assertContains(self.save(other.email.upper()), 'already used by another school')
        self.school.refresh_from_db()
        self.assertEqual(self.school.email, before)


class LiveNumbersTests(TenantTestCase):
    """Numbers that speak are counted from the records each time the page opens."""

    def test_a_new_student_shows_at_once(self):
        from .factories import make_class, make_student
        school = make_school('alpha')
        set_current_tenant(school)
        jss = make_class(school, 'JSS 1')
        make_student(school, 'A1', 'Ada Obi', school_class=jss)
        count = lambda: dict((l, n) for n, l, *_ in self.client.get('/', HTTP_HOST=self.host(school)).context['stats'])['Students']
        self.assertEqual(count(), 1)
        make_student(school, 'A2', 'Bola Ade', school_class=jss)
        self.assertEqual(count(), 2)


@override_settings(MEDIA_ROOT=MEDIA)
class WhyCardPictureTests(TenantTestCase):
    """Each Why parents choose us card shows an uploaded picture, or its built-in icon when there is none."""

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
        return self.client.get('/', HTTP_HOST=self.host(self.school)).content.decode()

    def test_a_picture_replaces_the_icon_and_removing_it_brings_the_icon_back(self):
        self.assertEqual(self.home().count('class="jelly has-pic"'), 0)
        page = self.post({'action': 'why_icon', 'card': 3, 'icon': photo('mosque.jpg', size=(900, 700))})
        self.assertContains(page, 'Picture saved for &quot;Darunnoor Islamiyya&quot;.')
        from saas_admin.models import LandingPage
        lp = LandingPage.objects.get(tenant=self.school)
        with Image.open(lp.why_icon3.path) as img:
            self.assertLessEqual(max(img.size), 256)
            self.assertEqual(img.format, 'PNG')
        html = self.home()
        self.assertEqual(html.count('class="jelly has-pic"'), 1)
        self.assertIn(f'<img src="{lp.why_icon3.url}"', html)
        self.assertEqual(html.count('class="why-card"'), 6)
        self.assertContains(self.post({'action': 'why_icon_remove', 'card': 3}), 'shows its built-in icon again')
        self.assertEqual(self.home().count('class="jelly has-pic"'), 0)

    def test_the_settings_card_lists_all_six(self):
        self.client.force_login(self.admin)
        page = self.client.get('/settings/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Why Parents Choose Us')
        self.assertContains(page, 'Card Pictures')
        self.assertContains(page, 'Showing the built-in icon', count=6)

    def test_bad_requests_are_refused(self):
        fake = SimpleUploadedFile('x.png', b'not a picture', content_type='image/png')
        self.assertContains(self.post({'action': 'why_icon', 'card': 1, 'icon': fake}), 'not a picture we can read')
        self.assertContains(self.post({'action': 'why_icon', 'card': 9, 'icon': photo()}), 'Choose one of the six cards')
        self.assertContains(self.post({'action': 'why_icon', 'card': 1}), 'Choose a picture first')
        self.post({'action': 'why_icon', 'card': 1, 'icon': photo()}, user=make_teacher(self.school))
        from saas_admin.models import LandingPage
        self.assertFalse(LandingPage.objects.filter(tenant=self.school).exclude(why_icon1='').exclude(why_icon1=None).exists())


class HeroTextTests(TenantTestCase):
    """The welcome text at the top of the home page is edited in General Settings."""

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)

    def save(self, user=None, **data):
        self.client.force_login(user or self.admin)
        return self.client.post('/settings/', {'action': 'save_hero_text', **data}, HTTP_HOST=self.host(self.school),
                                follow=True)

    def home(self):
        self.client.logout()
        return self.client.get('/', HTTP_HOST=self.host(self.school))

    def test_built_in_wording_until_changed(self):
        page = self.home()
        self.assertContains(page, '<div class="eyebrow">Welcome to</div>')
        self.assertContains(page, '<h1>Intercontinental <em>Schools</em> Kano</h1>', html=False)

    def test_change_all_three(self):
        page = self.save(hero_eyebrow='Admissions open', hero_title='Learn, *grow* and lead',
                         hero_text='A caring school in Kano.\nFour wings, one family.')
        self.assertContains(page, 'Home page welcome text saved.')
        home = self.home()
        self.assertContains(home, '<div class="eyebrow">Admissions open</div>')
        self.assertContains(home, '<h1>Learn, <em>grow</em> and lead</h1>')
        self.assertContains(home, 'A caring school in Kano.<br>Four wings, one family.')

    def test_the_headline_cannot_carry_html(self):
        self.save(hero_title='<script>alert(1)</script> *Kano*', hero_text='x')
        home = self.home()
        self.assertNotContains(home, '<script>alert(1)</script>')
        self.assertContains(home, '&lt;script&gt;alert(1)&lt;/script&gt; <em>Kano</em>')

    def test_bad_headlines_and_teachers_are_refused(self):
        self.assertContains(self.save(hero_title='  '), 'Give the home page a headline')
        self.assertContains(self.save(hero_title='Odd *star'), 'odd number of * stars')
        self.save(user=make_teacher(self.school), hero_title='Hacked')
        self.assertNotContains(self.home(), 'Hacked')


class HomeNumbersTests(TenantTestCase):
    """Numbers that speak: each card can be hidden, and can show the school's own number instead of the count."""

    def setUp(self):
        super().setUp()
        from .factories import make_class, make_student
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)
        jss = make_class(self.school, 'JSS 1')
        make_student(self.school, 'A1', 'Ada Obi', school_class=jss)
        make_teacher(self.school)

    def save(self, user=None, **data):
        self.client.force_login(user or self.admin)
        return self.client.post('/settings/', {'action': 'save_numbers', **data}, HTTP_HOST=self.host(self.school),
                                follow=True)

    def stats(self):
        self.client.logout()
        return {label: n for n, label, *_ in self.client.get('/', HTTP_HOST=self.host(self.school)).context['stats']}

    def test_own_numbers_and_hidden_cards(self):
        self.assertEqual(self.stats(), {'Students': 1, 'Teachers': 1, 'Classes': 1})
        page = self.save(show_students='1', number_students='1,250', show_teachers='1', number_teachers='',
                         number_classes='40', show_sections='1', number_sections='4')
        self.assertContains(page, 'Home page numbers saved.')
        self.assertEqual(self.stats(), {'Students': 1250, 'Teachers': 1, 'Sections': 4})   # classes hidden
        self.save(show_students='1', show_teachers='1', show_classes='1', show_sections='1')  # all back to live
        self.assertEqual(self.stats(), {'Students': 1, 'Teachers': 1, 'Classes': 1})

    def test_a_plus_after_the_number(self):
        page = self.save(show_students='1', number_students='900+', show_teachers='1', number_teachers='1,250 +')
        self.assertContains(page, 'Home page numbers saved.')
        self.client.logout()
        home = self.client.get('/', HTTP_HOST=self.host(self.school))
        self.assertContains(home, 'data-count="900" data-suffix="+">900+</b>')
        self.assertContains(home, 'data-count="1250" data-suffix="+">1250+</b>')
        self.client.force_login(self.admin)
        self.assertContains(self.client.get('/settings/', HTTP_HOST=self.host(self.school)), 'value="900+"')

    def test_the_settings_card_shows_the_live_counts(self):
        self.client.force_login(self.admin)
        page = self.client.get('/settings/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Home Page Numbers')
        self.assertContains(page, 'placeholder="1 (from the records)"')

    def test_bad_numbers_and_teachers_are_refused(self):
        self.assertContains(self.save(show_students='1', number_students='lots'), 'type a whole number')
        self.save(user=make_teacher(self.school, username='t2'), number_students='999', show_students='1')
        self.assertEqual(self.stats()['Students'], 1)


class SocialLinksTests(TenantTestCase):
    """Facebook, Instagram and TikTok links are set in General Settings and shown on the home page."""

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)

    def save(self, user=None, **data):
        self.client.force_login(user or self.admin)
        return self.client.post('/settings/', {'action': 'save_social', **data}, HTTP_HOST=self.host(self.school),
                                follow=True)

    def home(self):
        self.client.logout()
        return self.client.get('/', HTTP_HOST=self.host(self.school))

    def test_links_and_names_become_icons(self):
        self.assertNotContains(self.home(), 'bi-tiktok')
        page = self.save(facebook='facebook.com/intercontinentalkano', instagram='@intercontinental_kano',
                         tiktok='intercontinentalkano')
        self.assertContains(page, 'Social media links saved.')
        home = self.home()
        self.assertContains(home, 'href="https://facebook.com/intercontinentalkano"')
        self.assertContains(home, 'href="https://www.instagram.com/intercontinental_kano"')
        self.assertContains(home, 'href="https://www.tiktok.com/@intercontinentalkano"')
        self.assertContains(home, 'bi-tiktok', count=2)                       # top strip and footer

    def test_wrong_links_are_refused_and_empty_hides(self):
        self.assertContains(self.save(facebook='https://evil.example.com/x'), 'the link should be on facebook.com')
        self.save(facebook='https://www.facebook.com/school')
        self.save(facebook='')
        self.assertNotContains(self.home(), 'bi-facebook')
        self.save(user=make_teacher(self.school), instagram='@hacker')
        self.assertNotContains(self.home(), 'hacker')


@override_settings(MEDIA_ROOT=MEDIA)
class AboutSectionTests(TenantTestCase):
    """The home page About section is edited in General Settings: words, points, badge and photos."""

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)

    def save(self, user=None, **data):
        self.client.force_login(user or self.admin)
        return self.client.post('/settings/', {'action': 'save_about', **data}, HTTP_HOST=self.host(self.school),
                                follow=True)

    def home(self):
        self.client.logout()
        return self.client.get('/', HTTP_HOST=self.host(self.school))

    def test_built_in_wording_until_changed(self):
        page = self.home()
        self.assertContains(page, '<h2>Room to learn, <em>grow and lead</em></h2>')
        self.assertContains(page, 'Dedicated teachers who know every child by name')
        self.assertContains(page, '<b>Four wings</b>')

    def test_every_part_can_be_changed(self):
        page = self.save(about_eyebrow='Our story', about_title='Since 1998, *excellence*',
                         about_text='A family school in Kano.', about_points='Small classes\n\n  Caring staff  \nSafe campus',
                         about_badge_title='25 years', about_badge_text='of teaching in Kano',
                         about_photo1=photo('big.jpg'))
        self.assertContains(page, 'Home page About section saved.')
        home = self.home()
        self.assertContains(home, '<div class="eyebrow">Our story</div>')
        self.assertContains(home, '<h2>Since 1998, <em>excellence</em></h2>')
        self.assertContains(home, 'A family school in Kano.')
        for point in ('Small classes', 'Caring staff', 'Safe campus'):
            self.assertContains(home, f'<i class="bi bi-check2-circle"></i><span>{point}</span></li>')
        self.assertNotContains(home, 'Dedicated teachers who know every child by name')
        self.assertContains(home, '<b>25 years</b><small>of teaching in Kano</small>')
        from saas_admin.models import LandingPage
        lp = LandingPage.objects.get(tenant=self.school)
        self.assertContains(home, f'class="c1" src="{lp.about_photo1.url}"')
        self.save(about_title='Since 1998, *excellence*', remove_about_photo1='1')     # back to the built-in photo
        lp.refresh_from_db()
        self.assertFalse(lp.about_photo1)

    def test_the_settings_card_and_its_limits(self):
        self.client.force_login(self.admin)
        page = self.client.get('/settings/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Home Page About Section')
        self.assertContains(page, 'Dedicated teachers who know every child by name\nEnglish, Arabic')
        self.assertContains(self.save(about_points='\n'.join(f'Point {i}' for i in range(7))), '6 points or fewer')
        self.assertContains(self.save(about_title='Odd *star'), 'odd number of * stars')
        self.save(about_title='<b>bold</b> *Kano*')
        self.assertContains(self.home(), '&lt;b&gt;bold&lt;/b&gt; <em>Kano</em>')
        self.save(user=make_teacher(self.school), about_eyebrow='Hacked')
        self.assertNotContains(self.home(), 'Hacked')


class AboutPointLengthTests(TenantTestCase):
    def test_a_point_can_be_long(self):
        school = make_school('alpha')
        self.client.force_login(make_admin(school))
        long_point = 'We teach ' + 'x' * 280
        page = self.client.post('/settings/', {'action': 'save_about', 'about_points': long_point},
                                HTTP_HOST=self.host(school), follow=True)
        self.assertContains(page, 'Home page About section saved.')
        page = self.client.post('/settings/', {'action': 'save_about', 'about_points': 'y' * 301},
                                HTTP_HOST=self.host(school), follow=True)
        self.assertContains(page, 'up to 300 characters')


class AboutBulletTests(TenantTestCase):
    def test_a_typed_tick_or_bullet_is_left_out(self):
        school = make_school('alpha')
        self.client.force_login(make_admin(school))
        self.client.post('/settings/', {'action': 'save_about',
                                        'about_points': '✓ Academic Excellence\n• Caring staff\n- Safe campus'},
                         HTTP_HOST=self.host(school))
        self.client.logout()
        home = self.client.get('/', HTTP_HOST=self.host(school))
        for point in ('Academic Excellence', 'Caring staff', 'Safe campus'):
            self.assertContains(home, f'<span>{point}</span>')
        self.assertNotContains(home, '<span>✓')


class AdmissionsPopupTests(TenantTestCase):
    """The glass Admissions open pop-up is on the home page only while admissions are open."""

    def test_only_while_admissions_are_open(self):
        from admissions.models import AdmissionSettings
        school = make_school('alpha')
        home = lambda: self.client.get('/', HTTP_HOST=self.host(school))
        self.assertNotContains(home(), 'id="admModal"')
        AdmissionSettings.objects.update_or_create(tenant=school, defaults={'applications_open': True})
        page = home()
        self.assertContains(page, 'id="admModal"')
        self.assertContains(page, 'role="dialog" aria-modal="true"')
        self.assertContains(page, 'id="admApply"')


class WhyHeadingTests(TenantTestCase):
    """The heading of "Why parents choose us" is edited in General Settings."""

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)

    def save(self, **data):
        self.client.force_login(self.admin)
        return self.client.post('/settings/', {'action': 'save_why_heading', **data},
                                HTTP_HOST=self.host(self.school), follow=True)

    def home(self):
        self.client.logout()
        return self.client.get('/', HTTP_HOST=self.host(self.school))

    def test_built_in_wording_until_changed_and_back_when_emptied(self):
        home = self.home()
        self.assertContains(home, '<div class="eyebrow">Why parents choose us</div><h2>The Intercontinental <em>difference</em></h2>')
        self.assertContains(home, 'grow in knowledge, faith and character, in one school.')
        page = self.save(why_eyebrow='Our promise', why_title='A school *like no other*',
                         why_text='Knowledge, faith  and character.')
        self.assertContains(page, 'heading is saved')
        self.assertContains(page, 'value="A school *like no other*"')
        home = self.home()
        self.assertContains(home, '<div class="eyebrow">Our promise</div><h2>A school <em>like no other</em></h2>')
        self.assertContains(home, '<p class="lead">Knowledge, faith and character.</p>')
        self.save(why_eyebrow='', why_title='', why_text='')
        self.assertContains(self.home(), 'The Intercontinental <em>difference</em>')

    def test_odd_stars_and_typed_html_are_handled(self):
        self.assertContains(self.save(why_title='Bad *star'), 'odd number of * stars')
        self.save(why_title='<script>x</script> *ok*')
        home = self.home()
        self.assertNotContains(home, '<script>x</script>')
        self.assertContains(home, '&lt;script&gt;x&lt;/script&gt; <em>ok</em>')


class WhatsAppCommunityTests(SocialLinksTests):
    """The WhatsApp community invite link (General Settings → Social Media) is for parents only: it is saved
    here and shown on the parents' dashboard, never on the public home page (which keeps "Chat with us")."""

    def test_the_link_is_saved_but_not_on_the_home_page(self):
        self.school.phone = '0801 234 5678'
        self.school.save()
        self.assertContains(self.home(), '<span>Chat with us</span>')
        page = self.save(whatsapp_community='chat.whatsapp.com/AbCdEf123')
        self.assertContains(page, 'value="https://chat.whatsapp.com/AbCdEf123"')
        home = self.home()
        self.assertNotContains(home, 'chat.whatsapp.com/AbCdEf123')
        self.assertNotContains(home, 'Join School Community')
        self.assertContains(home, '<span>Chat with us</span>')

    def test_only_whatsapp_links(self):
        self.assertContains(self.save(whatsapp_community='https://evil.example.com/join'), 'paste the invite link from WhatsApp')
        self.assertNotContains(self.home(), 'Join School Community')


class CommunityInDashboardTests(SocialLinksTests):
    """Once the community link is saved, the Join button is on the parents' dashboard, and nowhere else."""

    def test_only_the_parents_dashboard_shows_it(self):
        from users.models import User
        from .factories import make_student
        child = make_student(self.school, 'INT/0001', 'ADA OBI')
        parent = User.objects.create_user(username=f'parent_{child.id}', password='x', tenant=self.school,
                                          is_parent=True)
        button = '<a href="https://chat.whatsapp.com/AbCdEf123" class="wa-join"'
        self.client.force_login(parent)
        self.assertNotContains(self.client.get('/parent/dashboard/', HTTP_HOST=self.host(self.school)), 'class="wa-join"')
        self.save(whatsapp_community='https://chat.whatsapp.com/AbCdEf123')
        self.client.force_login(parent)
        page = self.client.get('/parent/dashboard/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, button)
        self.assertContains(page, 'Join School Community')
        self.assertNotContains(self.client.get('/blog/feed/', HTTP_HOST=self.host(self.school)), 'class="wa-join"')
        for user, path in ((self.admin, '/dashboard/super-admin/'), (make_teacher(self.school), '/dashboard/teacher/'),
                           (child.user, '/blog/feed/'), (self.admin, '/blog/feed/')):
            with self.subTest(user=user.username, path=path):
                self.client.force_login(user)
                self.assertNotContains(self.client.get(path, HTTP_HOST=self.host(self.school)), 'class="wa-join"')


class WhyHeadingLengthTests(WhyHeadingTests):
    """A long sentence under the headline (up to 1000 characters) is kept whole, never cut."""

    def test_a_long_sentence_is_kept_whole(self):
        words = ('At Intercontinental Group of Schools, we go beyond conventional education. We nurture confident, '
                 'knowledgeable and responsible future leaders through a unique blend of academic excellence, '
                 'Islamic values, technological innovation and character development. From early years to '
                 'secondary education, we prepare every child for success in this world and the next.')
        self.assertGreater(len(words), 300)
        self.save(why_text=words)
        self.assertContains(self.home(), f'<p class="lead">{words}</p>')
        page = self.save(why_text='x' * 1001)
        self.assertContains(page, 'up to 1000 characters')
        self.assertContains(self.home(), 'prepare every child for success')       # the saved one stays
