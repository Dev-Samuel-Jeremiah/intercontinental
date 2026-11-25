"""
My Profile › Personal details: staff, students and parents fill in their own details (date of birth, state of origin,
next of kin, qualifications…). Staff details keep their HR record in step; a student cannot change what the school
has recorded; the school sees the details on the HR file and the student's profile.
"""
from datetime import date

from django.test import Client

from hr.models import StaffRecord
from tenants.middleware import set_current_tenant
from users.models import PersonalDetails, Staff, Student, User

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student, make_teacher


class PersonalDetailsTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.teacher = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.ada = make_student(self.school, 'A/001', full_name='ADA OBI', school_class=make_class(self.school, 'JSS 1'))
        set_current_tenant(self.school)
        Student.objects.filter(pk=self.ada.pk).update(date_of_birth=date(2014, 3, 9))
        self.parent = User.objects.create_user(username=f'parent_{self.ada.pk}', password='x', tenant=self.school,
                                               is_parent=True)

    def as_user(self, user):
        c = Client()
        c.force_login(user)
        return c

    def post(self, user, data):
        return self.as_user(user).post('/my-profile/', {'action': 'personal', **data}, HTTP_HOST=self.host(self.school),
                                       follow=True)

    def test_a_teacher_fills_in_their_details_and_the_hr_record_follows(self):
        page = self.as_user(self.teacher).get('/my-profile/', HTTP_HOST=self.host(self.school))
        for text in ('Personal details', 'State of origin', 'Highest qualification', 'TRCN registration no.', 'Next of kin'):
            self.assertContains(page, text)
        page = self.post(self.teacher, {'title': 'Mallam', 'date_of_birth': '1988-05-20', 'state_of_origin': 'Kano',
                                        'religion': 'Islam', 'address': '12 Zaria Road, Kano', 'whatsapp': '0803 123 4567',
                                        'qualification': 'NCE', 'experience_years': '9', 'graduation_year': '2010',
                                        'emergency_name': 'AMINA ADE', 'emergency_phone': '08031112222'})
        self.assertContains(page, 'Your personal details are saved.')
        set_current_tenant(self.school)
        d = PersonalDetails.objects.get(user=self.teacher)
        self.assertEqual((d.title, d.state_of_origin, d.experience_years), ('Mallam', 'Kano', 9))
        rec = StaffRecord.objects.get(staff=Staff.objects.get(user=self.teacher))
        self.assertEqual((rec.date_of_birth, rec.address, rec.emergency_phone),
                         (date(1988, 5, 20), '12 Zaria Road, Kano', '08031112222'))
        # The HR file shows them
        hr = self.as_user(self.admin).get(f'/hr/staff/{rec.staff_id}/', HTTP_HOST=self.host(self.school))
        self.assertContains(hr, 'NCE')
        self.assertContains(hr, '20 May 1988')

    def test_mistakes_are_refused(self):
        page = self.post(self.teacher, {'date_of_birth': '2099-01-01'})
        self.assertContains(page, 'That date of birth does not look right.')
        page = self.post(self.teacher, {'state_of_origin': 'Atlantis'})
        self.assertContains(page, 'from the list')
        page = self.post(self.teacher, {'whatsapp': 'call me'})
        self.assertContains(page, 'digits only')

    def test_a_student_cannot_change_the_schools_record(self):
        page = self.as_user(self.ada.user).get('/my-profile/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, "On the school's record")
        self.assertNotContains(page, 'TRCN')                           # staff-only fields
        self.post(self.ada.user, {'date_of_birth': '2010-01-01', 'blood_group': 'O+', 'genotype': 'AA',
                                  'hobbies': 'Football, reading'})
        set_current_tenant(self.school)
        self.assertEqual(Student.objects.get(pk=self.ada.pk).date_of_birth, date(2014, 3, 9))
        d = PersonalDetails.objects.get(user=self.ada.user)
        self.assertEqual((d.date_of_birth, d.blood_group, d.hobbies), (date(2014, 3, 9), 'O+', 'Football, reading'))
        # The school sees it on the student's profile
        prof = self.as_user(self.admin).get(f'/students/{self.ada.pk}/', HTTP_HOST=self.host(self.school))
        self.assertContains(prof, 'Football, reading')

    def test_a_parent_has_work_and_family_details(self):
        page = self.as_user(self.parent).get('/my-profile/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Occupation')
        self.assertContains(page, 'Relationship to the child')
        self.post(self.parent, {'occupation': 'Pharmacist', 'relationship_to_child': 'Mother'})
        set_current_tenant(self.school)
        self.assertEqual(PersonalDetails.objects.get(user=self.parent).occupation, 'Pharmacist')
