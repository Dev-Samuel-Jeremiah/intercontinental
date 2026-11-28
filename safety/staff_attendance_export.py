"""
Downloading staff attendance for any period: a summary per member of staff, the daily register (each person on each
working day) and the raw clock log — as an Excel workbook (three sheets), CSV, or a printable PDF register.

The whole period is read in a few queries (clock scans, approved leave) and worked out here with the same rules as the
daily register: on time / late against each person's own start time, leave, absent, left early, no clock-out.
"""
from collections import defaultdict, namedtuple
from datetime import date

from django.utils import timezone

from idcards.models import StaffClockLog
from users.models import Staff

from . import staff_attendance as sa
from lms_project import dates as _d

MAX_DAYS = 400
STATE_LABELS = {'present': 'Present', 'late': 'Late', 'absent': 'Absent', 'leave': 'On leave', 'visit': 'Visit'}
CODES = {'present': 'P', 'late': 'L', 'absent': 'A', 'leave': 'Lv', 'visit': 'V'}


class ExportError(ValueError):
    pass


class _Scan(namedtuple('_Scan', 'staff_id scanned_at direction method station_id distance_m device')):
    """One clock scan, read as plain values."""


def staff_for(tenant, start, who='', section=''):
    """Current staff, and staff who left during the period (their days before leaving still count)."""
    from django.db.models import Q
    qs = Staff.everyone.filter(tenant=tenant).filter(Q(left_on__isnull=True) | Q(left_on__gte=start)) \
        .select_related('attendance_session', 'user').order_by('full_name')
    if str(who).isdigit():
        qs = qs.filter(pk=int(who))
    if section == 'none':
        qs = qs.filter(attendance_session__isnull=True)
    elif str(section).isdigit():
        qs = qs.filter(attendance_session_id=int(section))
    return list(qs)


def build(tenant, start, end, staff, with_log=True):
    """{'days': [working days], 'rows': [{staff, summary, days: {date: cell}}], 'log': [scan rows]}.
    with_log=False leaves out the clock log (the page only shows the summary)."""
    if end < start:
        raise ExportError('The end date is before the start date.')
    if (end - start).days + 1 > MAX_DAYS:
        raise ExportError(f'Choose a period of at most {MAX_DAYS} days.')
    today = timezone.localdate()
    end = min(end, today)
    if end < start:
        raise ExportError('That period has not started yet.')
    cfg = sa.hours(tenant)
    workdays = sa.working_days(start, end, tenant)
    workset = set(workdays)
    ids = [s.pk for s in staff]
    leave = sa._leave_by_day(tenant, start, end)
    scans = defaultdict(list)
    log_rows = []
    directions = dict(StaffClockLog._meta.get_field('direction').choices)
    methods = dict(StaffClockLog._meta.get_field('method').choices)
    stations = {}
    if with_log:
        from idcards.models import ReceptionStation
        stations = dict(ReceptionStation.objects.filter(tenant=tenant).values_list('pk', 'name'))
    by_id = {s.pk: s for s in staff}
    cols = ('staff_id', 'scanned_at', 'direction', 'method', 'station_id', 'distance_m', 'device')
    for row in (StaffClockLog.objects.filter(tenant=tenant, staff_id__in=ids, **_d.on_days('scanned_at', start, end))
                .order_by('scanned_at').values_list(*cols)):      # plain values: months of scans stay quick
        log = _Scan(*row)
        local = timezone.localtime(log.scanned_at)
        scans[(log.staff_id, local.date())].append(log)
        if with_log:
            log_rows.append({'when': local, 'staff': by_id[log.staff_id], 'direction': directions.get(log.direction, ''),
                             'method': methods.get(log.method, ''), 'where': stations.get(log.station_id, '')
                             or (f'{log.distance_m} m from school' if log.distance_m is not None else ''),
                             'device': log.device})
    from hr.models import StaffRecord
    hr_start = dict(StaffRecord.objects.filter(staff_id__in=ids, date_joined__isnull=False)
                    .values_list('staff_id', 'date_joined'))
    scan_days = defaultdict(set)
    for (sid, d) in scans:
        scan_days[sid].add(d)
    rows = []
    for s in staff:
        # Counted from when they joined: the HR start date, or the day their account was made
        joined = hr_start.get(s.pk) or (timezone.localtime(s.user.date_joined).date() if s.user_id else start)
        days, tot = {}, defaultdict(int)
        minutes_on_site = 0
        all_days = sorted(set(workdays) | scan_days.get(s.pk, set()))
        for d in all_days:
            if (s.left_on and d > s.left_on) or d < joined:
                continue
            mine = scans.get((s.pk, d), [])
            first_in = next((x for x in mine if x.direction == 'IN'), None)
            arrived = timezone.localtime(first_in.scanned_at) if first_in else None
            last = mine[-1] if mine else None
            left = timezone.localtime(last.scanned_at) if last and last.direction == 'OUT' else None
            lv = leave.get((s.pk, d))
            due = sa.late_after(cfg, d, s)
            if d not in workset:
                if not arrived:
                    continue
                state = 'visit'
            elif arrived:
                state = 'late' if arrived.time() > due else 'present'
            elif lv:
                state = 'leave'
            else:
                state = 'absent'
            late_min = 0
            if state == 'late':
                late_min = int((arrived - arrived.replace(hour=due.hour, minute=due.minute, second=0,
                                                          microsecond=0)).total_seconds() // 60)
            spent = sa._time_on_site(mine)
            minutes = int(spent.total_seconds() // 60)
            minutes_on_site += minutes
            left_early = bool(left and d in workset and left.time() < sa.closing_time(cfg, s))
            no_out = bool(last and last.direction == 'IN')
            days[d] = {'state': state, 'arrived': arrived, 'left': left, 'late_min': late_min, 'minutes': minutes,
                       'left_early': left_early, 'no_out': no_out,
                       'leave': lv.get_leave_type_display() if lv and state == 'leave' else '',
                       'method': methods.get(first_in.method, '') if first_in else ''}
            tot[state] += 1
            tot['late_min'] += late_min
            tot['left_early'] += left_early
            tot['no_out'] += no_out
        counted = sum(1 for d in workdays if not (s.left_on and d > s.left_on) and d >= joined)
        came = tot['present'] + tot['late']
        expected = counted - tot['leave']
        rows.append({'staff': s, 'days': days, 'joined': joined if joined > start else None, 'summary': {
            'working_days': counted, 'present': tot['present'], 'late': tot['late'], 'absent': tot['absent'],
            'leave': tot['leave'], 'visits': tot['visit'], 'left_early': tot['left_early'], 'no_out': tot['no_out'],
            'late_minutes': tot['late_min'], 'hours': round(minutes_on_site / 60, 1),
            'attendance': round(100 * came / expected) if expected else None,
            'punctuality': round(100 * tot['present'] / came) if came else None}})
    return {'start': start, 'end': end, 'days': workdays, 'rows': rows, 'log': log_rows,
            'scan_count': sum(len(v) for v in scans.values()),
            'cfg': cfg, 'generated': timezone.localtime()}


# ─────────────────────────────────────────────────────────────────────────────
# Files
# ─────────────────────────────────────────────────────────────────────────────

SUMMARY_HEAD = ['Staff member', 'Role', 'Section', 'Working days', 'Present (on time)', 'Late', 'Absent', 'On leave',
                'Attendance %', 'Punctuality %', 'Minutes late', 'Left early', 'No clock-out', 'Hours on site',
                'Weekend / holiday visits']
DAILY_HEAD = ['Date', 'Day', 'Staff member', 'Role', 'Status', 'Clock in', 'Clock out', 'Minutes late', 'Hours',
              'Left early', 'No clock-out', 'Leave type', 'Clock-in method']
LOG_HEAD = ['Date', 'Time', 'Staff member', 'Role', 'In / Out', 'Method', 'Where', 'Device']


def summary_rows(data):
    for r in data['rows']:
        s, t = r['staff'], r['summary']
        yield [s.full_name, s.get_role_display(), s.attendance_session.name if s.attendance_session_id else 'Main hours',
               t['working_days'], t['present'], t['late'], t['absent'], t['leave'],
               t['attendance'] if t['attendance'] is not None else '', t['punctuality'] if t['punctuality'] is not None
               else '', t['late_minutes'], t['left_early'], t['no_out'], t['hours'], t['visits']]


def daily_rows(data):
    for d in sorted({d for r in data['rows'] for d in r['days']}):
        for r in data['rows']:
            c = r['days'].get(d)
            if not c:
                continue
            s = r['staff']
            yield [d, d.strftime('%A'), s.full_name, s.get_role_display(), STATE_LABELS[c['state']],
                   c['arrived'].strftime('%H:%M') if c['arrived'] else '', c['left'].strftime('%H:%M') if c['left'] else '',
                   c['late_min'] or '', round(c['minutes'] / 60, 2) if c['minutes'] else '',
                   'Yes' if c['left_early'] else '', 'Yes' if c['no_out'] else '', c['leave'], c['method']]


def log_rows(data):
    for x in data['log']:
        yield [x['when'].date(), x['when'].strftime('%H:%M:%S'), x['staff'].full_name, x['staff'].get_role_display(),
               x['direction'], x['method'], x['where'], x['device']]


def to_csv(data, which):
    import csv
    import io
    head, rows = {'summary': (SUMMARY_HEAD, summary_rows), 'daily': (DAILY_HEAD, daily_rows),
                  'log': (LOG_HEAD, log_rows)}[which]
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(head)
    for row in rows(data):
        w.writerow([v.isoformat() if isinstance(v, date) else v for v in row])
    return ('﻿' + out.getvalue()).encode('utf-8')          # the BOM makes Excel read Hausa/Yoruba names right


def to_xlsx(data, school_name, scope_label):
    import io
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    navy, gold = '0A1F44', 'F4D21F'
    fills = {'Present': 'DCFCE7', 'Late': 'FEF3C7', 'Absent': 'FEE2E2', 'On leave': 'DBEAFE', 'Visit': 'EDE9FE'}
    wb = Workbook()

    def sheet(ws, title, head, rows, widths, date_cols=(), status_col=None):
        ws.title = title
        ws.append([school_name])
        ws.append([f'Staff attendance — {title.lower()} · {data["start"]:%-d %b %Y} to {data["end"]:%-d %b %Y} · '
                   f'{scope_label}'])
        ws.append([f'Downloaded {data["generated"]:%-d %b %Y, %-I:%M %p}. Staff are due by '
                   f'{data["cfg"].staff_starts_at:%-I:%M %p} (plus {data["cfg"].staff_late_grace_minutes} min grace) '
                   f'unless their attendance section says otherwise.'])
        ws['A1'].font = Font(bold=True, size=14, color=navy)
        ws['A2'].font = Font(bold=True, size=11)
        ws['A3'].font = Font(italic=True, size=9, color='555555')
        ws.append([])
        ws.append(head)
        for cell in ws[5]:
            cell.font = Font(bold=True, color='FFFFFF')
            cell.fill = PatternFill('solid', fgColor=navy)
            cell.alignment = Alignment(vertical='center', wrap_text=True)
        ws.row_dimensions[5].height = 30
        n = 0
        r = 5                                  # counted here: asking the sheet for its last row each time is slow
        for row in rows:
            ws.append(row)
            n += 1
            r += 1
            for c in date_cols:
                ws.cell(r, c).number_format = 'DD MMM YYYY'
            if status_col and ws.cell(r, status_col).value in fills:
                ws.cell(r, status_col).fill = PatternFill('solid', fgColor=fills[ws.cell(r, status_col).value])
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = 'A6'
        if n:
            ws.auto_filter.ref = f'A5:{get_column_letter(len(head))}{r}'
        ws.sheet_properties.tabColor = gold
        return n

    sheet(wb.active, 'Summary', SUMMARY_HEAD, summary_rows(data), [30, 18, 16, 10, 11, 8, 9, 9, 11, 11, 10, 9, 10, 10, 11])
    sheet(wb.create_sheet(), 'Daily register', DAILY_HEAD, daily_rows(data),
          [13, 11, 30, 18, 11, 9, 9, 9, 8, 9, 10, 16, 14], date_cols=(1,), status_col=5)
    sheet(wb.create_sheet(), 'Clock log', LOG_HEAD, log_rows(data), [13, 10, 30, 18, 8, 12, 22, 30], date_cols=(1,))
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
