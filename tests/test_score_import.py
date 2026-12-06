"""
Importing a class's scores from the old software's printed cumulative score sheets (a page per learner). The PDF is
read word by word with each word's position (pdftotext -bbox); here the pages are built the way the old software lays
them out (headings over two or three lines in narrow columns, blank cells, a total per subject), so no real
learner's sheet is needed.
"""
from datetime import timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from academics.models import AcademicSession, Term
from results import analysis, parts, score_import, sections
from results.models import AssessmentScheme, ScoreImport, TermResult
from saas_admin.models import Campus
from tenants.middleware import set_current_tenant
from users.models import ClassSubject, Subject

from .factories import TenantTestCase, make_admin, make_class, make_school, make_student

# Column left edges as the old software prints them (JSS2 JAVA sheets), and each heading's lines
COLS = [(177.2, ['ass_', '1', '(10)']), (202.2, ['ass_', '2', '(10)']), (227.1, ['ass_', '3', '(10)']),
        (252.1, ['ass_', '4', '(10)']), (277.1, ['ass_', '5', '(10)']), (302.0, ['not', 'e', '(20', ')']),
        (321.4, ['midT', 'm', '(20)']), (350.5, ['midC', 'BT', '(20)']), (384.3, ['ass_', '6', '(10)']),
        (409.3, ['ass_', '7', '(10)']), (434.2, ['ass_', '8', '(10)']), (459.2, ['ass_', '9', '(10)']),
        (484.1, ['ass_', '10', '(10)']), (513.8, ['exa', 'm', '(40)']), (536.8, ['exCB', 'T', '(30)']),
        (565.1, ['Tot', '(23', '0)'])]
KEYS = ['ass_1', 'ass_2', 'ass_3', 'ass_4', 'ass_5', 'note', 'midTm', 'midCBT', 'ass_6', 'ass_7', 'ass_8', 'ass_9',
        'ass_10', 'exam', 'exCBT']


def word(x, y, text, w=None):
    return (x, y, x + (w or 6 * len(text)), y + 9.25, text)


def page(name, subjects, total=None, average=None, typo=None):
    """The words of one learner's page. subjects: [(name, {key: mark}, printed total or None)]."""
    words = [word(153, 14.9, 'Intercontinental'), word(308, 14.9, 'Schools'), word(392, 14.9, 'Kano')]
    x = 174
    for part in name.split():
        words.append(word(x, 47.2, part))
        x += 7 * len(part) + 4
    words += [word(158, 73.9, 'JSS2COL'), word(226, 73.9, 'JAVA_2026_2027_FIRST_TERM')]
    rows_total = sum(t if t is not None else sum(v for v in m.values() if v is not None) for _, m, t in subjects)
    words += [word(30, 123.4, 'AVERAGE'), word(103, 123.4, 'SCORES:'), word(170, 123.4, str(average or 50.0)),
              word(415, 123.4, 'TOTAL'), word(466, 123.4, 'SCORES:'), word(534, 123.4, str(total or rows_total))]
    words += [word(11, 182, 'S'), word(24.3, 187.9, 'Subject', 36), word(11, 193.9, 'N')]
    for x, lines in COLS:
        for k, t in enumerate(lines):
            words.append(word(x + (2.8 if t.startswith('(') else 0), 176.1 + 11.85 * k - (6 if t == 'not' else 0), t,
                              5 * len(t)))
    y = 219.7
    for sn, (subject, marks, printed) in enumerate(subjects, start=1):
        words.append(word(11, y, str(sn), 5))
        x = 24.3
        for part in subject.split():
            words.append(word(x, y, part, 6 * len(part)))
            x += 6 * len(part) + 3
        for (cx, _), key in zip(COLS, KEYS):
            v = marks.get(key)
            if v is not None:
                text = typo if (typo and key == 'midTm') else str(v)
                words.append(word(cx + 6, y, text, 11))
        tot = printed if printed is not None else sum(v for v in marks.values() if v is not None)
        words.append(word(566.3, y, str(tot), 16))
        y += 13.9
    return words


FULL = {k: 10 for k in KEYS if k.startswith('ass')}
FULL.update({'note': 20, 'midTm': 10, 'midCBT': 17})


class ScoreImportTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        sections.forget()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.java = make_class(self.school, 'JSS 2 JAVA')
        self.amina = make_student(self.school, 'C/1', full_name='AMINA IBRAHIM', school_class=self.java)
        self.fatima = make_student(self.school, 'C/2', full_name='FATIMA AUWAL FAROUK', school_class=self.java)
        set_current_tenant(self.school)
        self.college = Campus.objects.create(tenant=self.school, name='Conventional College', kind='SECONDARY')
        self.college.classes.add(self.java)
        today = timezone.localdate()
        self.session = AcademicSession.objects.create(tenant=self.school, name='2026/2027', is_active=True)
        self.term = Term.objects.create(tenant=self.school, name='1st Term', session=self.session, is_active=True,
                                        start_date=today - timedelta(days=30))
        self.business = Subject.objects.create(tenant=self.school, name='Business Studies')
        self.diction = Subject.objects.create(tenant=self.school, name='Diction')
        for s in (self.business, self.diction):
            ClassSubject.objects.create(tenant=self.school, school_class=self.java, subject=s)
        self.h = self.host(self.school)
        self.client.force_login(self.admin)
        self.client.post(f'/account/sections/{self.college.pk}/', {'action': 'conventional_setup', 'tab': 'marking'},
                         HTTP_HOST=self.h)
        sections.forget()

    def pages(self, typo=None):
        return [
            page('AMINA IBRAHIM', [('BUSINESS STUDIES', {**FULL, 'ass_6': 7, 'ass_7': 7, 'ass_8': 7, 'ass_9': 7,
                                                         'ass_10': 7, 'exCBT': 16}, None),
                                   ('DICTION', {'ass_1': 10, 'ass_2': 10, 'ass_3': 10, 'ass_4': 10, 'ass_5': 10,
                                                'note': 16, 'midTm': 15, 'midCBT': 15, 'ass_6': 10, 'ass_7': 10,
                                                'ass_8': 10, 'ass_9': 10, 'ass_10': 10, 'exam': 29, 'exCBT': 13},
                                    None)]),
            page('FAROUK FATIMA AUWAL', [('BUSINES STUDIES', {**FULL, 'midTm': 6, 'exam': 30}, 144 if typo else None)],
                 typo=typo),
        ]

    def test_reading_a_page_puts_every_mark_in_its_column(self):
        sheet = score_import.read_page(self.pages()[0])
        self.assertEqual(sheet['name'], 'AMINA IBRAHIM')
        self.assertEqual([c['label'] for c in sheet['columns']], KEYS)
        self.assertEqual(sheet['columns'][5], {'label': 'note', 'max': 20})
        business, diction = sheet['rows']
        self.assertEqual(business['subject'], 'BUSINESS STUDIES')
        self.assertIsNone(business['marks']['exam'])                     # a blank cell stays blank
        self.assertEqual((business['marks']['ass_10'], business['marks']['exCBT'], business['total']), (7, 16, 148))
        self.assertEqual(diction['marks']['exam'], 29)
        self.assertEqual(sheet['problems'], [])

    def test_a_mark_that_does_not_add_up_is_flagged(self):
        sheet = score_import.read_page(self.pages(typo='6,')[1])
        self.assertEqual(sheet['rows'][0]['marks']['midTm'], 6)          # "6," is read as 6 …
        self.assertIn('add up to 173 but the sheet says 144', ' '.join(sheet['problems']))   # … and flagged

    def upload(self, typo=None):
        pdf = SimpleUploadedFile('jss2 java.pdf', b'%PDF-1.4 sheets', content_type='application/pdf')
        with mock.patch.object(score_import, 'read_words', return_value=self.pages(typo)):
            r = self.client.post('/results/import-scores/', {'class': self.java.pk, 'term': self.term.pk,
                                                             'pdf': pdf}, HTTP_HOST=self.h)
        set_current_tenant(self.school)
        job = ScoreImport.objects.get()
        self.assertRedirects(r, f'/results/import-scores/{job.pk}/', fetch_redirect_response=False)
        return job

    def test_preview_then_import(self):
        job = self.upload(typo='6,')
        page_ = self.client.get(f'/results/import-scores/{job.pk}/', HTTP_HOST=self.h)
        self.assertContains(page_, 'names in another order')                 # FAROUK FATIMA AUWAL
        self.assertContains(page_, 'close spelling')                          # BUSINES STUDIES
        self.assertContains(page_, 'Marks to look at')
        set_current_tenant(self.school)
        self.assertFalse(TermResult.objects.filter(total_score__gt=0).exists())   # nothing saved yet
        rows, subjects = page_.context['rows'], page_.context['subject_rows']
        self.assertEqual([r['student_id'] for r in rows], [self.amina.pk, self.fatima.pk])
        data = {'do': 'apply'}
        data.update({f'st_{r["i"]}': r['student_id'] for r in rows})
        data.update({f'sub_{s["n"]}': s['subject_id'] for s in subjects})
        r = self.client.post(f'/results/import-scores/{job.pk}/', data, HTTP_HOST=self.h, follow=True)
        self.assertContains(r, 'Imported 3 subject scores for 2 learners')
        set_current_tenant(self.school)
        tr = TermResult.objects.get(student=self.amina, subject=self.business)
        # as the old report sheet printed it: Cont Ass 9, MidTm 16, Exam 16, Total 40
        whole = analysis.whole
        self.assertEqual((whole(tr.ca1_score), whole(tr.ca2_score), whole(tr.exam_score), whole(tr.total_score)),
                         (9, 16, 16, 40))
        self.assertIsNone(tr.parts['exam'])
        self.assertEqual(whole(TermResult.objects.get(student=self.amina, subject=self.diction).total_score), 67)
        self.assertEqual(TermResult.objects.get(student=self.fatima, subject=self.business).parts['midTm'], 6)
        job.refresh_from_db()
        self.assertIsNotNone(job.applied_at)
        # the cumulative score sheets print the same marks
        sheets = self.client.get(f'/results/score-sheets/?class={self.java.pk}&term={self.term.pk}', HTTP_HOST=self.h)
        self.assertContains(sheets, 'TOTAL SCORES: 336')                     # Amina: 148 + 188

    def test_two_sheets_for_one_learner_are_refused(self):
        job = self.upload()
        data = {'do': 'apply', 'st_0': self.amina.pk, 'st_1': self.amina.pk}
        r = self.client.post(f'/results/import-scores/{job.pk}/', data, HTTP_HOST=self.h)
        self.assertContains(r, 'matched to the same learner')
        set_current_tenant(self.school)
        self.assertFalse(TermResult.objects.filter(parts__isnull=False).exists())

    def test_a_class_without_the_detailed_sheet_cannot_import(self):
        other = make_class(self.school, 'GRADE 1')
        page_ = self.client.get('/results/import-scores/', HTTP_HOST=self.h)
        self.assertContains(page_, 'JSS 2 JAVA')
        self.assertNotContains(page_, 'GRADE 1')
        set_current_tenant(self.school)
        self.assertEqual(parts.of(AssessmentScheme.for_class(other, self.school)), [])

    def test_a_real_pdf_is_read_when_pdftotext_is_there(self):
        import shutil
        if not shutil.which('pdftotext') or not shutil.which('wkhtmltopdf'):
            self.skipTest('pdftotext / wkhtmltopdf not installed')
        from lms_project.pdf import html_to_pdf
        html = ('<html><body style="font-family:Arial">' + ''.join(
            f'<div style="position:absolute;left:{x}pt;top:{y}pt;font-size:9pt">{t}</div>'
            for x, y, _, _, t in self.pages()[0]) + '</body></html>')
        try:
            pdf = html_to_pdf(html, **{'page-size': 'A4'})
        except OSError:
            self.skipTest('wkhtmltopdf could not run')
        words = score_import.read_words(pdf)
        self.assertTrue(any(w[4] == 'AMINA' for w in words[0]))
