"""
{% paginate %} / {% pager %}: any list on any page split into pages, with the search and filters kept in the links.
"""
from django.template import Context, Template
from django.test import Client, RequestFactory, SimpleTestCase

from tenants.middleware import set_current_tenant

from .factories import TenantTestCase, make_admin, make_school


class PagingTagTests(SimpleTestCase):

    def render(self, text, path='/x/', **ctx):
        request = RequestFactory().get(path)
        return Template(text).render(Context({'request': request, **ctx}))

    def test_splits_a_list_and_keeps_the_filters(self):
        out = self.render('{% paginate rows 10 %}{% for r in rows %}[{{ r }}]{% endfor %}{% pager %}',
                          '/x/?q=ada&class=3&page=2', rows=list(range(1, 36)))
        self.assertIn('[11]', out)
        self.assertIn('[20]', out)
        self.assertNotIn('[10]', out)
        self.assertNotIn('[21]', out)
        self.assertIn('Showing 11–20 of 35', out)
        self.assertIn('href="?q=ada&amp;class=3&amp;page=3"', out)        # next page keeps the search
        self.assertIn('aria-current="page">2<', out)

    def test_short_lists_show_no_pager_and_bad_numbers_are_safe(self):
        out = self.render('{% paginate rows %}{% for r in rows %}[{{ r }}]{% endfor %}{% pager %}', rows=[1, 2, 3])
        self.assertEqual(out, '[1][2][3]')
        out = self.render('{% paginate rows 10 %}{% for r in rows %}[{{ r }}]{% endfor %}', '/x/?page=abc',
                          rows=list(range(1, 36)))
        self.assertTrue(out.startswith('[1]'))
        out = self.render('{% paginate rows 10 %}{% for r in rows %}[{{ r }}]{% endfor %}', '/x/?page=99',
                          rows=list(range(1, 36)))
        self.assertTrue(out.startswith('[31]'))                            # past the end: the last page
        self.assertEqual(self.render('{% paginate missing %}{% pager %}ok'), 'ok')

    def test_dotted_lists_and_two_lists_on_one_page(self):
        out = self.render('{% paginate rep.logs 2 as logs %}{% paginate other 2 key="op" %}'
                          '{% for r in logs %}L{{ r }}{% endfor %}{% for r in other %}O{{ r }}{% endfor %}'
                          '{% pager %}|{% pager key="op" %}', '/x/?op=2',
                          rep={'logs': [1, 2, 3]}, other=[7, 8, 9])
        self.assertIn('L1L2O9', out)
        self.assertIn('href="?op=2&amp;page=2"', out)
        self.assertIn('href="?op=1"', out)

    def test_all_shows_the_whole_list_for_downloads(self):
        out = self.render('{% paginate rows 10 %}{% for r in rows %}[{{ r }}]{% endfor %}{% pager %}', '/x/?all=1',
                          rows=list(range(1, 36)))
        self.assertIn('[1]', out)
        self.assertIn('[35]', out)
        self.assertNotIn('Showing', out)


class PagedPageTests(TenantTestCase):
    """A real page: the library catalogue shows 50 books a page, with page links that keep the search."""

    def test_catalogue_pages(self):
        from library.models import Book
        school = make_school('alpha')
        admin = make_admin(school)
        set_current_tenant(school)
        Book.objects.bulk_create([Book(tenant=school, title=f'Book {i:03d}', subject='Maths') for i in range(60)])
        c = Client()
        c.force_login(admin)
        first = c.get('/library/catalogue/?subject=Maths', HTTP_HOST=self.host(school))
        self.assertEqual(first.status_code, 200)
        self.assertContains(first, 'Showing 1–50 of 60')
        self.assertContains(first, 'href="?subject=Maths&amp;page=2"')
        second = c.get('/library/catalogue/?subject=Maths&page=2', HTTP_HOST=self.host(school))
        self.assertContains(second, 'Showing 51–60 of 60')
        everything = c.get('/library/catalogue/?subject=Maths&all=1', HTTP_HOST=self.host(school))
        self.assertNotContains(everything, 'Showing')                   # the Excel / CSV / Print buttons use this

    def test_staff_logins_pages_with_numbering_that_carries_on(self):
        from .factories import make_teacher
        school = make_school('alpha')
        admin = make_admin(school)
        for i in range(55):
            make_teacher(school, username=f't{i:02d}', full_name=f'TEACHER {i:02d}')
        set_current_tenant(school)
        c = Client()
        c.force_login(admin)
        first = c.get('/staff/logins/', HTTP_HOST=self.host(school))
        self.assertContains(first, 'Showing 1–50 of')
        self.assertContains(first, 'id="sl-people"')                    # names for the suggestions as you type
        self.assertContains(first, '"n": "TEACHER 54"')                  # every staff member, not only this page
        self.assertContains(first, 'autocomplete="off"')
        self.assertContains(first, '<td>50</td>')
        self.assertNotContains(first, '<td>51</td>')
        second = c.get('/staff/logins/?page=2', HTTP_HOST=self.host(school))
        self.assertContains(second, '<td>51</td>')                       # numbering carries on
        self.assertNotContains(second, '<td>1</td>')
        self.assertNotContains(c.get('/staff/logins/?all=1', HTTP_HOST=self.host(school)), 'Showing')
