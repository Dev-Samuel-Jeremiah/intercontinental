"""
safety/clock_devices.py
───────────────────────
Stopping "buddy clock-ins": one member of staff clocking in for an absent colleague by signing in to the
colleague's account on their own phone.

An internet (IP) address cannot tell phones apart — every phone on the school Wi-Fi shares one — so each
phone is given its own private, long-lasting code (a cookie) the first time it clocks in. Every clock-in
records that code, the phone's IP address and a short description of the phone.

  • One person per phone (on by default): a phone that clocked in one member of staff today cannot clock
    in anyone else today.
  • Own phone only (optional): each member of staff clocks in only with their registered phone — the first
    phone they use. An administrator can reset it when someone changes phone. When the face check is on and
    the selfie matches, a new phone (or another browser on the same phone) is accepted and becomes their
    registered phone; administrators are told. A colleague's phone is always refused.

A refused attempt is recorded and administrators are told. Patterns the rules cannot block outright — someone
suddenly using a phone they have never used, right after a colleague on the same connection with the same
kind of phone (e.g. a phone whose memory was cleared) — are listed for administrators as suspicious.
"""
import re
import secrets
from datetime import timedelta

from django.utils import timezone
from lms_project import dates as _d

COOKIE = 'clock_device'
COOKIE_AGE = 10 * 365 * 24 * 3600
SUSPICIOUS_MINUTES = 10


class DeviceRefused(Exception):
    pass


def device_of(request):
    """(this phone's code, is it new?). A new code is made when the phone has none."""
    raw = request.COOKIES.get(COOKIE, '')
    if re.fullmatch(r'[0-9a-f]{32}', raw or ''):
        return raw, False
    return secrets.token_hex(16), True


def remember_phone(response, request, device_id, new):
    """Give the phone its code to keep (on every answer, so it is never lost)."""
    if new or request.COOKIES.get(COOKIE) != device_id:
        response.set_cookie(COOKIE, device_id, max_age=COOKIE_AGE, httponly=True, samesite='Lax',
                            secure=request.is_secure())
    return response


def describe(user_agent):
    """'Android phone · Chrome', 'iPhone · Safari', 'Windows computer · Edge'…"""
    ua = user_agent or ''
    if 'iPhone' in ua:
        kind = 'iPhone'
    elif 'iPad' in ua:
        kind = 'iPad'
    elif 'Android' in ua:
        model = re.search(r'Android [\d.]+; ([^;)]+?)(?: Build|\))', ua)
        kind = f'Android phone ({model.group(1).strip()})' if model and model.group(1).strip() not in ('K', 'wv') \
            else 'Android phone'
    elif 'Windows' in ua:
        kind = 'Windows computer'
    elif 'Macintosh' in ua:
        kind = 'Mac'
    elif 'Linux' in ua:
        kind = 'Linux computer'
    else:
        kind = 'Device'
    for name, mark in (('Edge', 'Edg/'), ('Opera', 'OPR/'), ('Samsung Internet', 'SamsungBrowser'),
                       ('Firefox', 'Firefox/'), ('Chrome', 'Chrome/'), ('Safari', 'Safari/')):
        if mark in ua:
            return f'{kind} · {name}'[:120]
    return kind[:120]


def not_registered(registered):
    return (f'You can only clock in with your registered phone ({registered.device or "your phone"}). '
            'If you have changed phone, ask an administrator to reset it.')


def check(staff, device_id, cfg, face_can_confirm=False):
    """Raise DeviceRefused when this phone may not clock this member of staff in or out now. With
    face_can_confirm, a phone that is simply not their registered one is left to the face check: the registered
    phone is returned, to be switched (switch_phone) once the face matches."""
    from idcards.models import StaffClockDevice, StaffClockLog
    if cfg.clock_one_person_per_phone:
        other = (StaffClockLog.objects.filter(tenant_id=staff.tenant_id, device_id=device_id,
                                              **_d.on_days('scanned_at', timezone.localdate()))
                 .exclude(staff=staff).select_related('staff').first())
        if other:
            raise DeviceRefused(f'This phone was already used today to clock in {other.staff.full_name}. '
                                'Each member of staff must clock in with their own phone.')
    if cfg.clock_own_phone_only:
        mine = StaffClockDevice.objects.filter(staff=staff).first()
        theirs = (StaffClockDevice.objects.filter(tenant_id=staff.tenant_id, device_id=device_id)
                  .exclude(staff=staff).select_related('staff').first())
        if theirs:
            raise DeviceRefused(f'This phone is registered to {theirs.staff.full_name} for clocking in. '
                                'Use your own phone.')
        if mine and mine.device_id != device_id:
            if face_can_confirm:
                return mine                                 # decided by the face check
            raise DeviceRefused(not_registered(mine))
    return None


def switch_phone(staff, registered, device_id, request):
    """The face matched on a phone (or browser) that was not registered: it becomes their phone. Told to admins."""
    from django.urls import reverse
    from notifications import services as notes
    from security import services as svc
    from security.services import user_agent
    label, old = describe(user_agent(request)), registered.device or 'their old phone'
    registered.device_id, registered.device, registered.last_used_at = device_id, label, timezone.now()
    registered.save(update_fields=['device_id', 'device', 'last_used_at'])
    svc.log_event('CLOCK_PHONE', f'{staff.full_name} clocked in on a new phone ({label}); the face matched, so it '
                                 f'is now their registered phone (was {old})', request=request, obj=staff,
                  category='ACCESS')
    notes.to_admins(staff.tenant, 'report', f'New clock-in phone for {staff.full_name}',
                    body=f'Face confirmed. Now {label} (was {old}). Reset it on the clock-in log if this is wrong.',
                    url=reverse('idcards:staff_attendance_log'), icon='phone',
                    dedupe=f'clock-phone-{staff.pk}-{timezone.localdate():%Y%m%d}')


def stamp(log, request, device_id, cfg):
    """Note the phone on a clock-in, and register it as the person's phone when they have none yet."""
    from idcards.models import StaffClockDevice
    from security.services import client_ip, user_agent
    if getattr(log, 'repeat', False):
        return log
    label = describe(user_agent(request))
    log.device_id, log.ip, log.device = device_id, client_ip(request), label
    log.save(update_fields=['device_id', 'ip', 'device'])
    reg = StaffClockDevice.objects.filter(staff=log.staff).first()
    if reg is None and cfg.clock_own_phone_only:
        StaffClockDevice.objects.create(tenant_id=log.staff.tenant_id, staff=log.staff, device_id=device_id,
                                        device=label, last_used_at=timezone.now())
    elif reg is not None and reg.device_id == device_id:
        reg.last_used_at = timezone.now()
        reg.save(update_fields=['last_used_at'])
    return log


def refused(staff, device_id, request, reason):
    """Record a refused attempt and tell administrators (once per person per day)."""
    from notifications import services as notes
    from security import services as svc
    from security.services import client_ip, user_agent
    label = describe(user_agent(request))
    svc.log_event('CLOCK_REFUSED', f'Clock-in refused for {staff.full_name}: {reason}', request=request,
                  obj=staff, changes={'device': label, 'device_code': device_id[:8], 'ip': client_ip(request)},
                  category='ACCESS')
    from django.urls import reverse
    notes.to_admins(staff.tenant, 'report', f'Clock-in refused for {staff.full_name}',
                    body=f'{reason} ({label}).', url=reverse('idcards:staff_attendance_log'),
                    icon='shield-exclamation', level='warning',
                    dedupe=f'clock-refused-{staff.pk}-{timezone.localdate():%Y%m%d}')


def suspicious(tenant, start, end):
    """Clock-ins worth a second look between two dates: one phone used for several people on a day, and
    the same IP address and kind of phone clocking in different people within minutes.

    Read as plain values (not whole records) and remembered until the next clock-in, so the scan log stays quick
    with months of clock-ins."""
    from types import SimpleNamespace

    from django.core.cache import cache
    from django.db.models import Count, Max

    from idcards.models import StaffClockLog
    from users.models import Staff
    latest = StaffClockLog.objects.filter(tenant=tenant).aggregate(m=Max('pk'), n=Count('pk'))
    key = f'clock-suspicious:{tenant.pk}:{start}:{end}:{latest["m"]}:{latest["n"]}'
    found = cache.get(key)
    if found is not None:
        return found
    cols = ('pk', 'staff_id', 'device_id', 'device', 'ip', 'scanned_at')
    logs = [SimpleNamespace(**dict(zip(cols, row))) for row in
            StaffClockLog.objects.filter(tenant=tenant, **_d.on_days('scanned_at', start, end))
            .exclude(device_id='').order_by('scanned_at').values_list(*cols)]
    names = dict(Staff.everyone.filter(tenant=tenant, pk__in={l.staff_id for l in logs})
                 .values_list('pk', 'full_name'))
    for log in logs:
        log.staff = SimpleNamespace(pk=log.staff_id, full_name=names.get(log.staff_id, ''))
        log.day = timezone.localtime(log.scanned_at).date()
    out, seen = [], set()
    by_phone_day = {}
    for log in logs:
        by_phone_day.setdefault((log.device_id, log.day), []).append(log)
    for (device_id, day), group in by_phone_day.items():
        people = {l.staff_id: l.staff for l in group}
        if len(people) > 1:
            out.append({'day': day, 'why': 'The same phone clocked in more than one person',
                        'people': sorted(p.full_name for p in people.values()), 'device': group[0].device,
                        'ip': group[0].ip, 'logs': group})
            seen.update(l.pk for l in group)
    # A phone the person has never used before (when they normally use another), within minutes of a colleague
    # on the same internet connection with the same kind of phone: the sign of a phone wiped to clock in a friend.
    window = timedelta(minutes=SUSPICIOUS_MINUTES)
    earlier = {}
    for staff_id, device_id in StaffClockLog.objects.filter(tenant=tenant, **_d.before('scanned_at', start)) \
            .exclude(device_id='').values_list('staff_id', 'device_id').distinct():
        earlier.setdefault(staff_id, set()).add(device_id)
    by_ip = {}
    for log in logs:
        if log.ip:
            by_ip.setdefault((log.ip, log.device), []).append(log)
    for log in logs:
        known = earlier.setdefault(log.staff_id, set())
        new_phone = bool(known) and log.device_id not in known
        known.add(log.device_id)
        if not new_phone or log.pk in seen or not log.ip:
            continue
        near = [l for l in by_ip.get((log.ip, log.device), ()) if l.staff_id != log.staff_id
                and abs(l.scanned_at - log.scanned_at) <= window]
        if near:
            group = sorted([log] + near, key=lambda l: l.scanned_at)
            out.append({'day': log.day,
                        'why': f'{log.staff.full_name} used a phone they have never used before, within '
                               f'{SUSPICIOUS_MINUTES} minutes of a colleague on the same connection with the same '
                               'kind of phone',
                        'people': sorted({l.staff.full_name for l in group}), 'device': log.device, 'ip': log.ip,
                        'logs': group})
            seen.update(l.pk for l in group)
    out = sorted(out, key=lambda f: f['day'], reverse=True)
    cache.set(key, out, 600)
    return out
