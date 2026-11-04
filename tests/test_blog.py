"""
The school blog: administrators write, preview, schedule, publish, feature and delete posts; everyone
can read published posts at /blog/; the newest three show on the home page. Post text is formatted
safely: nothing typed can add its own HTML.
"""
import io
import shutil
import tempfile
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from PIL import Image

from blog import services as svc
from blog.models import BlogPost

from .factories import TenantTestCase, make_admin, make_school, make_student, make_teacher

MEDIA = tempfile.mkdtemp()
STORY = 'Our pupils did very well at the science fair this year.'


def photo(name='cover.jpg'):
    buf = io.BytesIO()
    Image.new('RGB', (2400, 1300), (40, 90, 160)).save(buf, 'JPEG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/jpeg')


class FormatTests(TenantTestCase):

    def test_marks_become_html_and_typed_html_does_not(self):
        html = str(svc.render('## Big day\n\nWe **won** the *cup*.\nSee [photos](https://example.com).\n\n'
                              '- one\n- two\n\n1. first\n2. second\n\n> Proud moment\n\n---\n\n<script>x</script>'))
        self.assertIn('<h2>Big day</h2>', html)
        self.assertIn('We <strong>won</strong> the <em>cup</em>.<br>See <a href="https://example.com" target="_blank"', html)
        self.assertIn('<ul><li>one</li><li>two</li></ul>', html)
        self.assertIn('<ol><li>first</li><li>second</li></ol>', html)
        self.assertIn('<blockquote>Proud moment</blockquote>', html)
        self.assertIn('<hr>', html)
        self.assertIn('&lt;script&gt;x&lt;/script&gt;', html)
        self.assertNotIn('<script>', html)
        self.assertNotIn('javascript', str(svc.render('[bad](javascript:alert(1))')).replace('[bad](javascript', ''))


@override_settings(MEDIA_ROOT=MEDIA)
class BlogTests(TenantTestCase):

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)

    def post(self, path, data, user=None):
        self.client.force_login(user or self.admin)
        return self.client.post(path, data, HTTP_HOST=self.host(self.school), follow=True)

    def visitor(self, path):
        self.client.logout()
        return self.client.get(path, HTTP_HOST=self.host(self.school))

    def write(self, title='Science fair winners', do='publish', **extra):
        return self.post('/blog/manage/new/', {'title': title, 'body': STORY, 'excerpt': 'We won.', 'category': 'News',
                                               'do': do, **extra})

    def test_a_draft_is_hidden_until_published(self):
        page = self.write(do='save')
        self.assertContains(page, 'is saved as a draft')
        post = BlogPost.objects.get()
        self.assertEqual(self.visitor(f'/blog/{post.slug}/').status_code, 404)
        self.assertNotContains(self.visitor('/blog/'), 'Science fair winners')
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(f'/blog/{post.slug}/', HTTP_HOST=self.host(self.school)),
                            'only administrators can see this page')
        self.post(f'/blog/manage/{post.pk}/', {'title': post.title, 'body': STORY, 'do': 'publish'})
        self.assertContains(self.visitor('/blog/'), 'Science fair winners')
        page = self.visitor(f'/blog/{post.slug}/')
        self.assertContains(page, STORY)
        self.assertContains(page, '<meta property="og:title" content="Science fair winners">')
        post.refresh_from_db()
        self.assertEqual(post.views, 1)

    def test_scheduled_posts_wait(self):
        later = (timezone.localtime() + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M')
        page = self.write(published_at=later)
        self.assertContains(page, 'will be published on')
        post = BlogPost.objects.get()
        self.assertTrue(post.is_scheduled)
        self.assertEqual(self.visitor(f'/blog/{post.slug}/').status_code, 404)

    def test_the_home_page_shows_the_newest_three(self):
        self.assertNotContains(self.visitor('/'), 'id="blog"')
        for n in range(4):
            self.write(title=f'Story {n}')
        home = self.visitor('/')
        self.assertContains(home, 'id="blog"')
        self.assertContains(home, 'Story 3')
        self.assertNotContains(home, 'Story 0')                        # only the newest three
        self.assertContains(home, 'href="/blog/"')

    def test_cover_photo_slug_featured_search_and_category(self):
        self.write(title='Sports day', cover=photo(), featured='1', category='Sports')
        self.write(title='Sports day', category='Events')              # same title, its own address
        a, b = BlogPost.objects.order_by('pk')
        self.assertEqual((a.slug, b.slug), ('sports-day', 'sports-day-2'))
        with Image.open(a.cover.path) as img:
            self.assertEqual(img.width, 1920)
        self.write(title='Prize giving', featured='1')
        self.assertEqual(list(BlogPost.objects.filter(featured=True).values_list('title', flat=True)), ['Prize giving'])
        self.assertContains(self.visitor('/blog/?category=Sports'), 'Sports day')
        self.assertNotContains(self.visitor('/blog/?category=Sports'), 'Prize giving')
        self.assertContains(self.visitor('/blog/?q=prize'), 'Prize giving')

    def test_preview_unpublish_and_delete(self):
        self.client.force_login(self.admin)
        r = self.client.post('/blog/manage/preview/', {'body': '## Hello'}, HTTP_HOST=self.host(self.school))
        self.assertEqual(r.json()['html'], '<h2>Hello</h2>')
        self.write()
        post = BlogPost.objects.get()
        self.post(f'/blog/manage/{post.pk}/', {'title': post.title, 'body': STORY, 'unpublish': '1'})
        self.assertEqual(self.visitor(f'/blog/{post.slug}/').status_code, 404)
        self.assertContains(self.post(f'/blog/manage/{post.pk}/delete/', {}), 'was deleted')
        self.assertFalse(BlogPost.objects.exists())

    def test_problems_are_explained(self):
        self.assertContains(self.write(title='  '), 'Give the post a title.')
        self.assertContains(self.post('/blog/manage/new/', {'title': 'Empty', 'body': 'Too short', 'do': 'publish'}),
                            'Write the post before publishing it.')

    def test_only_administrators_write(self):
        teacher = make_teacher(self.school)
        self.client.force_login(teacher)
        self.assertEqual(self.client.get('/blog/manage/', HTTP_HOST=self.host(self.school)).status_code, 302)
        self.post('/blog/manage/new/', {'title': 'Sneaky', 'body': STORY, 'do': 'publish'}, user=teacher)
        self.assertFalse(BlogPost.objects.exists())
        other = make_school('beta')
        mine = BlogPost.objects.create(tenant=other, title='Theirs', slug='theirs', body=STORY,
                                       status=BlogPost.PUBLISHED, published_at=timezone.now())
        self.assertEqual(self.visitor(f'/blog/{mine.slug}/').status_code, 404)  # another school's post


class LikeTests(TenantTestCase):
    """Anyone reading can like a story once (per browser, or per signed-in person); pressing again takes
    the like back. Likes and views show on the story, the cards and the administrators' list."""

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.story = BlogPost.objects.create(tenant=self.school, title='Sports day', slug='sports-day', body=STORY,
                                             status=BlogPost.PUBLISHED, published_at=timezone.now())

    def like(self, client=None, slug='sports-day'):
        return (client or self.client).post(f'/blog/{slug}/like/', HTTP_HOST=self.host(self.school))

    def test_a_visitor_likes_and_unlikes(self):
        page = self.client.get('/blog/sports-day/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'id="likeBtn"')
        self.assertContains(page, 'Like this story')
        self.assertIn('blog_visitor', page.cookies)
        self.assertEqual(self.like().json(), {'ok': True, 'liked': True, 'likes': 1})
        page = self.client.get('/blog/sports-day/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'aria-pressed="true"')                     # remembered for this browser
        self.assertEqual(self.like().json(), {'ok': True, 'liked': False, 'likes': 0})
        self.story.refresh_from_db()
        self.assertEqual(self.story.likes, 0)

    def test_each_browser_and_person_counts_once(self):
        from django.test import Client
        self.like()
        self.like(Client())                                                   # a second browser
        self.client.force_login(self.admin)
        self.assertEqual(self.like().json()['likes'], 3)                     # a signed-in person
        self.story.refresh_from_db()
        self.assertEqual(self.story.likes, 3)
        self.assertEqual(self.story.like_set.count(), 3)

    def test_the_counts_show_everywhere(self):
        BlogPost.objects.filter(pk=self.story.pk).update(likes=12, views=40)
        self.assertContains(self.client.get('/blog/', HTTP_HOST=self.host(self.school)), '<i class="bi bi-heart"></i> 12')
        home = self.client.get('/', HTTP_HOST=self.host(self.school))
        self.assertContains(home, '<i class="bi bi-eye"></i> 40 · <i class="bi bi-heart"></i> 12')
        self.client.force_login(self.admin)
        manage = self.client.get('/blog/manage/', HTTP_HOST=self.host(self.school))
        self.assertContains(manage, '<th>Likes</th>')
        self.assertContains(manage, '<td>12</td>')

    def test_drafts_cannot_be_liked_and_only_post_works(self):
        self.assertEqual(self.client.get('/blog/sports-day/like/', HTTP_HOST=self.host(self.school)).status_code, 405)
        BlogPost.objects.filter(pk=self.story.pk).update(status=BlogPost.DRAFT)
        self.assertEqual(self.like().status_code, 404)

    def test_too_many_likes_from_one_connection_are_refused(self):
        from django.core.cache import cache
        from django.test import Client
        cache.clear()
        svc.LIKES_PER_HOUR, before = 2, svc.LIKES_PER_HOUR
        try:
            self.like(Client())
            self.like(Client())
            refused = self.like(Client())
        finally:
            svc.LIKES_PER_HOUR = before
            cache.clear()
        self.assertEqual(refused.status_code, 429)
        self.assertIn('Too many likes', refused.json()['message'])


class PortalBlogTests(TenantTestCase):
    """The blog inside everyone's dashboard: staff, parents and students read and like; only
    administrators write."""

    def setUp(self):
        super().setUp()
        from users.models import User
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.story = BlogPost.objects.create(tenant=self.school, title='Sports day', slug='sports-day', body=STORY,
                                             status=BlogPost.PUBLISHED, published_at=timezone.now())
        self.people = {
            'teacher': make_teacher(self.school),
            'student': make_student(self.school, 'INT/0001', 'ADA OBI').user,
            'parent': User.objects.create_user(username='mum', password='x', tenant=self.school, is_parent=True,
                                               email='mum@example.com'),
        }

    def get(self, path, user):
        self.client.force_login(user)
        return self.client.get(path, HTTP_HOST=self.host(self.school), follow=True)

    def test_everyone_reads_and_likes_inside_their_dashboard(self):
        for n, (who, user) in enumerate(self.people.items(), start=1):
            with self.subTest(who):
                feed = self.get('/blog/feed/', user)
                self.assertContains(feed, 'Sports day')
                self.assertContains(feed, 'href="/blog/feed/"')                 # in their sidebar
                self.assertNotContains(feed, 'New post')                       # they cannot write
                self.assertNotContains(feed, 'Manage Blog')
                story = self.get('/blog/feed/sports-day/', user)
                self.assertContains(story, STORY)
                self.assertContains(story, 'data-like-url="/blog/sports-day/like/"')
                liked = self.client.post('/blog/sports-day/like/', HTTP_HOST=self.host(self.school)).json()
                self.assertEqual((liked['liked'], liked['likes']), (True, n))
                self.assertContains(self.get('/blog/feed/', user), 'aria-pressed="true"')
        self.story.refresh_from_db()
        self.assertEqual((self.story.likes, self.story.views), (3, 3))

    def test_others_cannot_write_or_see_drafts(self):
        draft = BlogPost.objects.create(tenant=self.school, title='Secret plan', slug='secret-plan', body=STORY)
        for who, user in self.people.items():
            with self.subTest(who):
                self.assertEqual(self.get('/blog/feed/secret-plan/', user).status_code, 404)
                self.assertNotContains(self.get('/blog/feed/', user), 'Secret plan')
                self.client.post('/blog/manage/new/', {'title': 'Sneaky', 'body': STORY, 'do': 'publish'},
                                 HTTP_HOST=self.host(self.school))
        self.assertFalse(BlogPost.objects.filter(title='Sneaky').exists())
        page = self.get(f'/blog/feed/{draft.slug}/', self.admin)
        self.assertContains(page, 'only administrators can see this story')
        feed = self.get('/blog/feed/', self.admin)
        self.assertContains(feed, 'New post')
        self.assertContains(feed, 'Manage Blog')

    def test_signed_out_people_are_sent_to_sign_in(self):
        self.client.logout()
        page = self.client.get('/blog/feed/', HTTP_HOST=self.host(self.school))
        self.assertEqual(page.status_code, 302)

    def test_a_post_cannot_take_the_feed_address(self):
        self.assertEqual(svc._unique_slug(self.school, 'Feed'), 'feed-post')
