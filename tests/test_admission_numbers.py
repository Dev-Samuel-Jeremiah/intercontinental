"""
Admission numbers: given automatically in the school's format when a student is registered without
one, still typed by hand when wanted, generated on the form with a button, and given to students
registered earlier from the Admission Numbers page, where the sign-in name follows the new number.
"""
from datetime import date

from admissions.models import AdmissionSettings
from security.models import AuditEvent
from tenants.middleware import set_current_tenant
from users.models import Student

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher

YEAR = date.today().year


class AdmissionNumberTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)
        AdmissionSettings.objects.update_or_create(tenant=self.school, defaults={
            'number_prefix': 'ISK', 'number_format': '{prefix}/{year}/{seq:04d}', 'next_number': 7})
        self.jss = make_class(self.school, 'JSS 1')

    def post(self, path, data, user=None, **kw):
        self.client.force_login(user or self.admin)
        return self.client.post(path, data, HTTP_HOST=self.host(self.school), **kw)

    def register(self, name, number=''):
        return self.post('/students/register/', {'full_name': name, 'gender': 'Female', 'class_assigned': self.jss.pk,
                                                 'status': 'Active', 'admission_number': number})

    def test_left_empty_the_next_number_in_the_format_is_given(self):
        self.register('Ada Obi')
        self.register('Bola Ade')
        numbers = sorted(Student.objects.filter(tenant=self.school).values_list('admission_number', flat=True))
        self.assertEqual(numbers, [f'ISK/{YEAR}/0007', f'ISK/{YEAR}/0008'])
        ada = Student.objects.get(full_name='Ada Obi')
        self.assertEqual(ada.user.username, f'ISK/{YEAR}/0007')            # she signs in with it

    def test_a_typed_number_is_kept_and_a_taken_one_refused(self):
        self.register('Ada Obi', 'OLD-123')
        self.assertTrue(Student.objects.filter(admission_number='OLD-123').exists())
        page = self.register('Copy Cat', 'old-123')
        self.assertContains(page, 'OLD-123 already belongs to Ada Obi')
        self.assertFalse(Student.objects.filter(full_name='Copy Cat').exists())

    def test_the_generate_button_does_not_use_the_number_up_until_saving(self):
        self.client.force_login(self.admin)
        get = lambda: self.client.get('/students/admission-numbers/next/', {'class': self.jss.pk},
                                      HTTP_HOST=self.host(self.school)).json()['number']
        self.assertEqual(get(), f'ISK/{YEAR}/0007')
        self.assertEqual(get(), f'ISK/{YEAR}/0007')
        self.register('Ada Obi', f'ISK/{YEAR}/0007')                       # saved with the generated number
        self.register('Bola Ade')                                           # so the next one moves on
        self.assertEqual(Student.objects.get(full_name='Bola Ade').admission_number, f'ISK/{YEAR}/0008')
        self.client.force_login(make_teacher(self.school))
        self.assertEqual(self.client.get('/students/admission-numbers/next/',
                                         HTTP_HOST=self.host(self.school)).status_code, 403)

    def test_changing_a_number_on_the_edit_page(self):
        ada = make_student(self.school, 'A1', 'Ada Obi', school_class=self.jss)
        other = make_student(self.school, 'B2', 'Bola Ade', school_class=self.jss)
        data = {'full_name': 'Ada Obi', 'gender': 'Female', 'class_assigned': self.jss.pk, 'status': 'Active'}
        page = self.post(f'/students/edit/{ada.pk}/', dict(data, admission_number='b2'), follow=True)
        self.assertContains(page, 'B2 already belongs to Bola Ade')
        self.post(f'/students/edit/{ada.pk}/', dict(data, admission_number='ISK-NEW-1'), follow=True)
        ada.refresh_from_db()
        ada.user.refresh_from_db()
        self.assertEqual((ada.admission_number, ada.user.username), ('ISK-NEW-1', 'ISK-NEW-1'))
        self.assertTrue(AuditEvent.objects.filter(summary__contains='A1 → ISK-NEW-1').exists())
        self.post(f'/students/edit/{ada.pk}/', dict(data, admission_number=''), follow=True)   # empty keeps it
        ada.refresh_from_db()
        self.assertEqual(ada.admission_number, 'ISK-NEW-1')
        self.assertEqual(other.admission_number, 'B2')

    def test_students_registered_earlier_get_numbers_in_the_format(self):
        ada = make_student(self.school, 'STU0001', 'Ada Obi', school_class=self.jss)
        bola = make_student(self.school, 'STU0002', 'Bola Ade', school_class=self.jss)
        make_student(self.school, f'ISK/{YEAR}/0003', 'Chi Eze', school_class=self.jss)
        self.client.force_login(self.admin)
        page = self.client.get('/students/admission-numbers/', HTTP_HOST=self.host(self.school))
        self.assertEqual({s.full_name for s in page.context['students']}, {'Ada Obi', 'Bola Ade'})   # Chi is in format
        done = self.post('/students/admission-numbers/', {'pick': [ada.pk, bola.pk]})
        self.assertContains(done, 'STU0001')
        ada.refresh_from_db()
        bola.refresh_from_db()
        self.assertEqual(ada.admission_number, f'ISK/{YEAR}/0007')          # class, then name order
        self.assertEqual(bola.admission_number, f'ISK/{YEAR}/0008')
        self.client.logout()
        signed_in = self.client.post('/student/login/', {'admission_number': f'ISK/{YEAR}/0007',
                                                           'password': 'stud-pass-1'},
                                     HTTP_HOST=self.host(self.school))
        self.assertEqual(signed_in.status_code, 302)                        # the new number signs in

    def test_only_administrators(self):
        ada = make_student(self.school, 'STU0001', 'Ada Obi', school_class=self.jss)
        self.post('/students/admission-numbers/', {'pick': [ada.pk]}, user=make_teacher(self.school))
        ada.refresh_from_db()
        self.assertEqual(ada.admission_number, 'STU0001')


class RenumberAllTests(TenantTestCase):
    """One button gives every student a number like INT/0001, in the order they were registered."""

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha', name='Intercontinental School Kano')
        self.admin = make_admin(self.school)
        set_current_tenant(self.school)
        self.jss = make_class(self.school, 'JSS 1')

    def test_the_default_is_INT_and_four_digits(self):
        from users import admission_numbers as numbers
        self.assertEqual(numbers.peek(self.school), 'INT/0001')

    def test_every_student_in_registration_order_even_when_numbers_swap(self):
        first = make_student(self.school, 'INT/0002', 'First Registered', school_class=self.jss)
        second = make_student(self.school, 'INT/0001', 'Second Registered', school_class=self.jss)
        third = make_student(self.school, 'OLD-9', 'Third Registered', school_class=self.jss)
        self.client.force_login(self.admin)
        page = self.client.post('/students/admission-numbers/', {'scope': 'all'}, HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'All 3 students now have new admission numbers, from INT/0001 to INT/0003.')
        for s in (first, second, third):
            s.refresh_from_db()
            s.user.refresh_from_db()
            self.assertEqual(s.user.username, s.admission_number)           # sign-in name follows
        self.assertEqual([first.admission_number, second.admission_number, third.admission_number],
                         ['INT/0001', 'INT/0002', 'INT/0003'])
        from users import admission_numbers as numbers
        self.assertEqual(numbers.peek(self.school), 'INT/0004')            # the next student carries on

    def test_the_button_is_on_all_students_for_administrators_only(self):
        make_student(self.school, 'A1', 'Ada Obi', school_class=self.jss)
        self.client.force_login(self.admin)
        page = self.client.get('/students/all/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Generate Admission Numbers')
        self.assertContains(page, 'name="scope" value="all"')
        teacher = make_teacher(self.school)
        self.client.force_login(teacher)
        page = self.client.get('/students/all/', HTTP_HOST=self.host(self.school), follow=True)
        self.assertNotContains(page, 'name="scope" value="all"')
        self.client.post('/students/admission-numbers/', {'scope': 'all'}, HTTP_HOST=self.host(self.school))
        self.assertTrue(Student.objects.filter(admission_number='A1').exists())
