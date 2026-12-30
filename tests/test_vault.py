"""
Learning Vault: the office uploads videos and materials per class and subject; teachers open the classes they teach
(every subject of those classes) and add for them; only the super administrator downloads; others are kept out.
"""
from django.core.files.uploadedfile import SimpleUploadedFile

from tenants.middleware import set_current_tenant
from users.models import ClassSubject, Staff, StaffSubjectClass, Subject, User
from vault import media
from vault.models import Material

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher

MP4 = b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 2000
PDF = b'%PDF-1.4\n% notes\n'


class LearningVaultTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.a = make_class(self.school, 'JSS 1A')
        self.b = make_class(self.school, 'JSS 1B')
        self.ss = make_class(self.school, 'SS 1A')
        self.teacher = make_teacher(self.school, username='t.ade', full_name='MR ADE')
        self.idle = make_teacher(self.school, username='t.bello', full_name='MRS BELLO')
        self.qa = make_teacher(self.school, username='qa.one', full_name='QA ONE')
        set_current_tenant(self.school)
        from users.models import Class
        Class.objects.filter(pk__in=[self.a.pk, self.b.pk]).update(level='JSS 1')
        Staff.objects.filter(user=self.qa).update(role='QA')
        self.maths = Subject.objects.create(tenant=self.school, name='MATHEMATICS')
        self.english = Subject.objects.create(tenant=self.school, name='ENGLISH LANGUAGE')
        ClassSubject.objects.create(tenant=self.school, school_class=self.a, subject=self.english)
        StaffSubjectClass.objects.create(tenant=self.school, staff=self.teacher.staff, subject=self.maths,
                                         school_class=self.a)
        self.h = self.host(self.school)

    def login(self, user):
        self.client.cookies.pop('messages', None)        # the last person's notice is not theirs to see
        self.client.force_login(User.objects.get(pk=user.pk))

    def get(self, user, url, **kw):
        self.login(user)
        return self.client.get(url, HTTP_HOST=self.h, **kw)

    def add(self, user, classes, subject=None, upload=None, link='', title='Fractions', **extra):
        self.login(user)
        data = {'title': title, 'subject': (subject or self.maths).pk, 'classes': [c.pk for c in classes],
                'term': '1st Term', 'topic': 'Week 1', 'source': 'link' if link else 'file', 'link': link}
        if upload is not None:
            data['file'] = upload
        return self.client.post('/vault/new/', data, HTTP_HOST=self.h, **extra)

    def video(self, name='fractions.mp4', data=MP4):
        return SimpleUploadedFile(name, data, content_type='video/mp4')

    # ── the office adds ──
    def test_office_uploads_a_video_for_several_classes(self):
        r = self.add(self.admin, [self.a, self.b], upload=self.video(), follow=True)
        self.assertContains(r, 'added to the Learning Vault')
        set_current_tenant(self.school)
        m = Material.objects.get()
        self.assertEqual(m.kind, media.VIDEO)
        self.assertEqual(set(m.classes.values_list('pk', flat=True)), {self.a.pk, self.b.pk})
        self.assertEqual(m.size, len(MP4))
        self.assertContains(r, '<video')

    def test_quality_assurance_uploads_with_the_progress_bar(self):
        r = self.add(self.qa, [self.a], upload=SimpleUploadedFile('notes.pdf', PDF, content_type='application/pdf'),
                     HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()['ok'])
        set_current_tenant(self.school)
        self.assertEqual(Material.objects.get().kind, media.DOCUMENT)

    def test_a_renamed_file_is_refused(self):
        r = self.add(self.admin, [self.a], upload=self.video(data=b'MZ' + b'\x00' * 100),
                     HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(r.status_code, 400)
        self.assertIn("isn't a real MP4", r.json()['errors'][0])
        r = self.add(self.admin, [self.a], upload=SimpleUploadedFile('tool.exe', b'MZ'),
                     HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertIn('not accepted', r.json()['errors'][0])
        set_current_tenant(self.school)
        self.assertFalse(Material.objects.exists())

    def test_a_youtube_link_plays_in_the_page(self):
        self.add(self.admin, [self.a], link='https://youtu.be/dQw4w9WgXcQ')
        set_current_tenant(self.school)
        m = Material.objects.get()
        self.assertEqual(m.kind, media.VIDEO)
        page = self.get(self.teacher, f'/vault/item/{m.pk}/')
        self.assertContains(page, 'youtube-nocookie.com/embed/dQw4w9WgXcQ')

    def test_teachers_add_for_their_own_classes_and_subjects(self):
        r = self.add(self.teacher, [self.a], link='https://youtu.be/dQw4w9WgXcQ', title='Times tables')
        self.assertEqual(r.status_code, 302)
        set_current_tenant(self.school)
        mine = Material.objects.get(title='Times tables')
        self.assertEqual(mine.uploaded_by_id, self.teacher.pk)
        # not their class, not their subject there
        for classes, subject in (([self.b], None), ([self.a], self.english)):
            r = self.add(self.teacher, classes, subject=subject, link='https://youtu.be/dQw4w9WgXcQ', title='Nope')
            self.assertContains(r, 'teach ' + (subject or self.maths).name + ' in')
        self.assertFalse(Material.objects.filter(title='Nope').exists())
        # the form offers only their own classes
        page = self.get(self.teacher, '/vault/new/').content.decode()
        self.assertIn('JSS 1A', page)
        self.assertNotIn('JSS 1B', page)
        # a form teacher adds any subject for the form class
        self.b.form_teachers.add(self.teacher.staff)
        self.add(self.teacher, [self.b], subject=self.english, link='https://youtu.be/dQw4w9WgXcQ', title='Form')
        self.assertTrue(Material.objects.filter(title='Form').exists())
        # they change their own material, not the office's
        self.add(self.admin, [self.a], link='https://vimeo.com/123456', title='Office video')
        set_current_tenant(self.school)
        office = Material.objects.get(title='Office video')
        self.assertContains(self.get(self.teacher, f'/vault/item/{mine.pk}/'), f'/vault/item/{mine.pk}/edit/')
        self.assertNotContains(self.get(self.teacher, f'/vault/item/{office.pk}/'), f'/vault/item/{office.pk}/edit/')
        r = self.get(self.teacher, f'/vault/item/{office.pk}/edit/', follow=True)
        self.assertContains(r, 'only the materials you added')
        self.login(self.teacher)
        self.assertEqual(self.client.post(f'/vault/item/{office.pk}/delete/', HTTP_HOST=self.h).status_code, 404)
        self.assertEqual(self.client.post(f'/vault/item/{mine.pk}/delete/', HTTP_HOST=self.h).status_code, 302)
        # a member of staff without classes cannot add
        r = self.get(self.idle, '/vault/new/', follow=True)
        self.assertContains(r, 'the classes you teach')

    def test_only_the_super_administrator_downloads(self):
        self.add(self.admin, [self.a], upload=SimpleUploadedFile('notes.pdf', PDF, content_type='application/pdf'),
                 title='Notes')
        self.add(self.admin, [self.a], upload=SimpleUploadedFile('plan.docx', b'PK\x03\x04' + b'\x00' * 200),
                 title='Plan')
        set_current_tenant(self.school)
        pdf, docx = Material.objects.get(title='Notes'), Material.objects.get(title='Plan')
        for user in (self.teacher, self.qa):
            page = self.get(user, f'/vault/item/{pdf.pk}/').content.decode()
            self.assertNotIn('download=1', page)
            self.assertIn('pdfViewer', page)
            self.assertIn('View only', page)
            self.assertEqual(self.get(user, f'/vault/item/{pdf.pk}/file/?download=1').status_code, 403)
            self.assertEqual(self.get(user, f'/vault/item/{pdf.pk}/file/', HTTP_SEC_FETCH_DEST='document')
                             .status_code, 403)                                # opened on its own: the browser's Save
            r = self.get(user, f'/vault/item/{pdf.pk}/file/', HTTP_SEC_FETCH_DEST='empty')    # the page's reader
            self.assertEqual(r.status_code, 200)
            self.assertTrue(r['Content-Disposition'].startswith('inline'))
            self.assertEqual(self.get(user, f'/vault/item/{docx.pk}/file/').status_code, 403)
            self.assertNotContains(self.get(user, f'/vault/item/{docx.pk}/'), 'download=1')
        page = self.get(self.admin, f'/vault/item/{docx.pk}/')
        self.assertContains(page, 'download=1')
        r = self.get(self.admin, f'/vault/item/{docx.pk}/file/?download=1')
        self.assertEqual(r.status_code, 200)
        self.assertIn('attachment', r['Content-Disposition'])

    # ── teachers open their classes ──
    def test_teacher_sees_their_classes_and_every_subject_in_them(self):
        self.add(self.admin, [self.a], upload=self.video())
        self.add(self.admin, [self.a], subject=self.english, link='https://www.youtube.com/watch?v=dQw4w9WgXcQ',
                 title='Parts of speech')
        self.add(self.admin, [self.ss], link='https://vimeo.com/123456', title='Senior secret')
        home = self.get(self.teacher, '/vault/').content.decode()
        self.assertIn('JSS 1A', home)
        self.assertNotIn('JSS 1B', home)
        self.assertNotIn('Senior secret', home)
        page = self.get(self.teacher, f'/vault/class/{self.a.pk}/')
        self.assertContains(page, 'MATHEMATICS')
        self.assertContains(page, 'ENGLISH LANGUAGE')
        self.assertContains(page, 'You teach')
        page = self.get(self.teacher, f'/vault/class/{self.a.pk}/subject/{self.english.pk}/')
        self.assertContains(page, 'Parts of speech')
        # another class's material stays closed
        set_current_tenant(self.school)
        secret = Material.objects.get(title='Senior secret')
        r = self.get(self.teacher, f'/vault/item/{secret.pk}/', follow=True)
        self.assertContains(r, 'classes you do not teach')
        self.assertEqual(self.get(self.teacher, f'/vault/item/{secret.pk}/file/').status_code, 404)
        r = self.get(self.teacher, f'/vault/class/{self.ss.pk}/', follow=True)
        self.assertContains(r, 'not one of yours')

    def test_video_streams_in_parts_and_downloads(self):
        self.add(self.admin, [self.a], upload=self.video())
        set_current_tenant(self.school)
        m = Material.objects.get()
        r = self.get(self.teacher, f'/vault/item/{m.pk}/file/', HTTP_RANGE='bytes=0-99')
        self.assertEqual(r.status_code, 206)
        self.assertEqual(r.content, MP4[:100])
        self.assertEqual(r['Content-Range'], f'bytes 0-99/{len(MP4)}')
        self.assertEqual(self.get(self.teacher, f'/vault/item/{m.pk}/file/?download=1').status_code, 403)
        r = self.get(self.admin, f'/vault/item/{m.pk}/file/?download=1')
        self.assertEqual(r.status_code, 200)
        self.assertIn('attachment', r['Content-Disposition'])
        self.assertEqual(b''.join(r.streaming_content), MP4)

    def test_teacher_without_classes_and_learners(self):
        page = self.get(self.idle, '/vault/')
        self.assertContains(page, 'No class is linked to you yet')
        kid = make_student(self.school, 'A/1', full_name='ADA OBI', school_class=self.a)
        r = self.get(kid.user, '/vault/', follow=True)
        self.assertContains(r, 'for staff')

    def test_removing_deletes_the_file(self):
        self.add(self.admin, [self.a], upload=self.video())
        set_current_tenant(self.school)
        m = Material.objects.get()
        storage, name = m.file.storage, m.file.name
        self.assertTrue(storage.exists(name))
        self.client.force_login(User.objects.get(pk=self.teacher.pk))
        self.assertEqual(self.client.post(f'/vault/item/{m.pk}/delete/', HTTP_HOST=self.h).status_code, 404)
        self.client.force_login(User.objects.get(pk=self.admin.pk))
        r = self.client.post(f'/vault/item/{m.pk}/delete/', {'c': self.a.pk}, HTTP_HOST=self.h)
        self.assertRedirects(r, f'/vault/class/{self.a.pk}/subject/{self.maths.pk}/', fetch_redirect_response=False)
        self.assertFalse(Material.objects.exists())
        self.assertFalse(storage.exists(name))

    def test_edit_switches_a_file_to_a_link(self):
        self.add(self.admin, [self.a], upload=self.video())
        set_current_tenant(self.school)
        m = Material.objects.get()
        self.client.force_login(User.objects.get(pk=self.admin.pk))
        self.client.post(f'/vault/item/{m.pk}/edit/', {
            'title': 'Fractions (YouTube)', 'subject': self.maths.pk, 'classes': [self.a.pk, self.b.pk],
            'source': 'link', 'link': 'https://www.youtube.com/shorts/dQw4w9WgXcQ'}, HTTP_HOST=self.h)
        m.refresh_from_db()
        self.assertEqual(m.title, 'Fractions (YouTube)')
        self.assertFalse(m.file)
        self.assertEqual(m.youtube_id, 'dQw4w9WgXcQ')
        self.assertEqual(m.classes.count(), 2)


class VaultMediaTests(TenantTestCase):

    def test_video_links(self):
        for url in ('https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10', 'https://youtu.be/dQw4w9WgXcQ',
                    'https://m.youtube.com/shorts/dQw4w9WgXcQ', 'https://www.youtube.com/embed/dQw4w9WgXcQ'):
            self.assertEqual(media.youtube_id(url), 'dQw4w9WgXcQ', url)
        self.assertEqual(media.vimeo_id('https://vimeo.com/76979871'), '76979871')
        self.assertEqual(media.embed_url('https://drive.google.com/file/d/1AbCdEfGhIjK/view?usp=sharing'),
                         'https://drive.google.com/file/d/1AbCdEfGhIjK/preview')
        self.assertEqual(media.link_kind('https://www.bbc.co.uk/bitesize'), media.LINK)
        self.assertEqual(media.youtube_id('https://example.com/watch?v=dQw4w9WgXcQ'), '')
