"""
Downloading staff attendance for a period: the summary (on time, late, absent, leave, attendance and punctuality),
the daily register and the clock log — as Excel (three sheets), CSV or a PDF register. Staff are only counted from
when they joined. Only administrators can download it.
"""
import io
from datetime import datetime, time, timedelta
from unittest import mock

from django.utils import timezone

from idcards.models import StaffClockLog
from safety import staff_attendance as sa
from safety import staff_attendance_export as ex
from safety.models import StaffLeave
from tenants.middleware import set_current_tenant
from users.models import Staff, User

from .factories import TenantTestCase, make_admin, make_school, make_teacher


class StaffAttendanceDownloadTests(TenantTestCase):

    def setUp(self):
        super().setUp()
        self.school = make_school('alpha')
        self.admin = make_admin(self.school)
        self.u_tolu = make_teacher(self.school, username='tolu', full_name='TOLU ADE')
        self.u_new = make_teacher(self.school, username='newbie', full_name='NEW TEACHER')
        set_current_tenant(self.school)
        cfg = sa.hours(self.school)
        cfg.staff_starts_at, cfg.staff_ends_at, cfg.staff_late_grace_minutes, cfg.working_days = \
            time(8, 0), time(15, 0), 0, '01234'
        cfg.save()
        today = timezone.localdate()
        self.monday = today - timedelta(days=today.weekday() + 7)          # last week, Monday to Friday
        self.friday = self.monday + timedelta(days=4)
        User.objects.filter(pk=self.u_tolu.pk).update(date_joined=timezone.now() - timedelta(days=60))
        joined = timezone.make_aware(datetime.combine(self.monday + timedelta(days=3), time(9)))
        User.objects.filter(pk=self.u_new.pk).update(date_joined=joined)    # joined on Thursday
        self.tolu = Staff.objects.get(user=self.u_tolu)
        self.scan(self.monday, 7, 50, 'IN')
        self.scan(self.monday, 15, 10, 'OUT')
        self.scan(self.monday + timedelta(days=1), 8, 20, 'IN')               # late, never clocked out
        StaffLeave.objects.create(tenant=self.school, staff=self.tolu, leave_type='SICK', status=StaffLeave.APPROVED,
                                  start_date=self.monday + timedelta(days=2), end_date=self.monday + timedelta(days=2))
        self.client.force_login(self.admin)

    def scan(self, day, hh, mm, direction):
        log = StaffClockLog.objects.create(tenant=self.school, staff=self.tolu, direction=direction)
        StaffClockLog.objects.filter(pk=log.pk).update(
            scanned_at=timezone.make_aware(datetime.combine(day, time(hh, mm))))

    def data(self):
        set_current_tenant(self.school)
        return ex.build(self.school, self.monday, self.friday, ex.staff_for(self.school, self.monday))

    def test_the_summary_counts_each_kind_of_day(self):
        rows = {r['staff'].full_name: r for r in self.data()['rows']}
        t = rows['TOLU ADE']['summary']
        self.assertEqual((t['working_days'], t['present'], t['late'], t['leave'], t['absent']), (5, 1, 1, 1, 2))
        self.assertEqual((t['attendance'], t['punctuality'], t['late_minutes'], t['no_out']), (50, 50, 20, 1))
        self.assertEqual(t['hours'], 7.3)                                      # 7:50 → 15:10
        new = rows['NEW TEACHER']['summary']
        self.assertEqual(new['working_days'], 2)                               # only Thursday and Friday count

    def test_downloads(self):
        q = f'?period=custom&start={self.monday}&end={self.friday}'
        page = self.client.get('/safety/staff/attendance/download/' + q, HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'Excel workbook')
        self.assertContains(page, 'TOLU ADE')
        x = self.client.get('/safety/staff/attendance/download/' + q + '&format=xlsx', HTTP_HOST=self.host(self.school))
        self.assertIn('spreadsheetml', x['Content-Type'])
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(x.content))
        self.assertEqual(wb.sheetnames, ['Summary', 'Daily register', 'Clock log'])
        statuses = [r[4] for r in wb['Daily register'].iter_rows(min_row=6, values_only=True) if r[2] == 'TOLU ADE']
        self.assertEqual(statuses, ['Present', 'Late', 'On leave', 'Absent', 'Absent'])
        c = self.client.get('/safety/staff/attendance/download/' + q + '&format=log', HTTP_HOST=self.host(self.school))
        self.assertEqual(c['Content-Type'], 'text/csv; charset=utf-8')
        self.assertEqual(c.content.decode('utf-8-sig').count('TOLU ADE'), 3)
        with mock.patch('lms_project.pdf.html_to_pdf', return_value=b'%PDF-1.4') as make:
            p = self.client.get('/safety/staff/attendance/download/' + q + '&format=pdf', HTTP_HOST=self.host(self.school))
        self.assertEqual(p['Content-Type'], 'application/pdf')
        self.assertIn('TOLU ADE', make.call_args[0][0])

    def test_only_administrators(self):
        self.client.force_login(self.u_tolu)
        r = self.client.get('/safety/staff/attendance/download/?format=xlsx', HTTP_HOST=self.host(self.school))
        self.assertEqual(r.status_code, 302)


class MonthFilterTests(StaffAttendanceDownloadTests):
    """Payroll: pick a whole month; it opens on last month, and the file is named after the month."""

    def test_month_filter(self):
        today = timezone.localdate()
        last = today.replace(day=1) - timedelta(days=1)
        page = self.client.get('/safety/staff/attendance/download/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, f'{last:%B %Y} — for salaries')
        self.assertContains(page, f'1 {last:%b} – {last:%-d %b %Y}')            # the whole of last month
        m = self.monday.strftime('%Y-%m')
        r = self.client.get(f'/safety/staff/attendance/download/?period=month&month={m}&format=xlsx',
                            HTTP_HOST=self.host(self.school))
        self.assertIn(f'staff_attendance_{self.monday:%B_%Y}.xlsx', r['Content-Disposition'])


class MonthViewTests(StaffAttendanceDownloadTests):
    """The register's Month view: totals, each person's month and the day-by-day grid, with sorting."""

    def month(self, query=''):
        # the month of the late day (Tuesday): last week can straddle two months
        self.in_month = self.monday + timedelta(days=1)
        return self.client.get(f'/safety/staff/attendance/?view=month&month={self.in_month:%Y-%m}{query}',
                               HTTP_HOST=self.host(self.school))

    def test_the_month_view(self):
        page = self.month()
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, self.in_month.strftime('%B'))
        rows = {r['staff'].full_name: r for r in page.context['rows']}
        tolu = rows['TOLU ADE']
        self.assertEqual(tolu['summary']['late'], 1)
        codes = {c['day']: c['code'] for c in tolu['cells']}
        for day, want in ((self.monday, 'P'), (self.monday + timedelta(days=1), 'L'),
                          (self.monday + timedelta(days=2), 'Lv')):
            if day.month == self.in_month.month:                     # days of that week in the month shown
                self.assertEqual(codes[day], want)
        self.assertGreaterEqual(page.context['totals']['late'], 1)
        self.assertContains(page, f'format=xlsx')
        self.assertContains(page, 'Daily register')

    def test_sorting_and_a_future_month(self):
        page = self.month('&sort=late')
        self.assertEqual(page.context['rows'][0]['staff'].full_name, 'TOLU ADE')
        future = (timezone.localdate().replace(day=1) + timedelta(days=40)).strftime('%Y-%m')
        page = self.client.get(f'/safety/staff/attendance/?view=month&month={future}', HTTP_HOST=self.host(self.school))
        self.assertEqual(page.context['first'], timezone.localdate().replace(day=1))     # this month instead

    def test_the_day_view_links_to_the_month(self):
        page = self.client.get('/safety/staff/attendance/', HTTP_HOST=self.host(self.school))
        self.assertContains(page, 'view=month')
        self.assertContains(page, 'in the Month view')



class DayPagesTests(StaffAttendanceDownloadTests):
    """The day register sends one page of staff at a time; the filter and the search cover everyone."""

    def test_pages_search_and_filters(self):
        day = self.monday.strftime('%Y-%m-%d')
        get = lambda q='': self.client.get(f'/safety/staff/attendance/?date={day}{q}', HTTP_HOST=self.host(self.school))
        before = get().context['total']
        for i in range(30):
            make_teacher(self.school, username=f't{i:02d}', full_name=f'TEACHER {i:02d}')
        total = before + 30
        page = get()
        self.assertEqual((len(page.context['rows']), page.context['total']), (25, total))
        self.assertContains(page, f'1–25 of {total}')
        self.assertEqual(len(get('&page=2').context['rows']), total - 25)
        found = get('&q=tolu').context['rows']
        self.assertEqual([r['staff'].full_name for r in found], ['TOLU ADE'])
        self.assertEqual([r['staff'].full_name for r in get('&f=in').context['rows']], ['TOLU ADE'])
        live = self.client.get(f'/safety/staff/attendance/?date={day}&page=2&live=1', HTTP_HOST=self.host(self.school))
        self.assertEqual(live.status_code, 200)
