from django.http import JsonResponse
from django.conf import settings
from users.models import ENROLLED_STATUSES
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse, Http404
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone

from tenants.middleware import get_current_tenant
from users.models import Student, Staff, Class

from .models import IDCard, GateScanLog, StaffClockLog, ReceptionStation
from .services import record_gate_scan, record_staff_clock, get_or_create_student_card, get_or_create_staff_card
from .utils import qr_png_bytes, placeholder_png_bytes
from lms_project import dates as _d

logger = logging.getLogger(__name__)


# ────────────────────────────────────────────────────────────────────────────
# permission helpers
# ────────────────────────────────────────────────────────────────────────────

def _is_admin(user):
    staff = user.staff
    return user.is_superuser or (staff is not None and staff.role == 'ADMIN')


def _can_manage_students(user):
    staff = user.staff
    return user.is_superuser or (staff is not None and (staff.role == 'ADMIN' or staff.can_manage_students))


def _can_operate_gate(user):
    staff = user.staff
    return user.is_superuser or (staff is not None and (staff.role == 'ADMIN' or staff.can_mark_attendance))


# ────────────────────────────────────────────────────────────────────────────
# card lookups / auto-provisioning
# ────────────────────────────────────────────────────────────────────────────

def _card_for_student(student):
    return get_or_create_student_card(student)


def _card_for_staff(staff):
    return get_or_create_staff_card(staff)


# ────────────────────────────────────────────────────────────────────────────
# QR image endpoint — embedded via <img> in the card / poster templates
# ────────────────────────────────────────────────────────────────────────────

@login_required
def qr_image(request, uid):
    card = get_object_or_404(IDCard, card_uid=uid)
    scan_url = request.build_absolute_uri(reverse('idcards:gate_scan', kwargs={'uid': card.card_uid}))
    try:
        png = qr_png_bytes(scan_url)
    except Exception:
        logger.exception("QR generation failed for card %s", uid)
        png = placeholder_png_bytes()
    return HttpResponse(png, content_type='image/png')


@login_required
def reception_qr_image(request, uid):
    station = get_object_or_404(ReceptionStation, station_uid=uid)
    scan_url = request.build_absolute_uri(reverse('idcards:reception_clock', kwargs={'uid': station.station_uid}))
    try:
        if request.GET.get('style') == 'poster':          # navy, with room for the school crest in the middle
            png = qr_png_bytes(scan_url, box_size=20, border=0, fill='#0c1236', strong=True)
        else:
            png = qr_png_bytes(scan_url, box_size=14)
    except Exception:
        logger.exception("QR generation failed for reception station %s", uid)
        png = placeholder_png_bytes()
    response = HttpResponse(png, content_type='image/png')
    if request.GET.get('download'):
        response['Content-Disposition'] = 'attachment; filename="staff-clock-in-qr.png"'
    return response


# ────────────────────────────────────────────────────────────────────────────
# ID card display / print
# ────────────────────────────────────────────────────────────────────────────

@login_required
def my_id_card(request):
    user = request.user
    student = user.student
    staff = user.staff
    if student is not None:
        card = _card_for_student(student)
        return render(request, 'idcards/student_card.html',
                      {'card': card, 'student': student, 'tenant': get_current_tenant()})
    if staff is not None:
        card = _card_for_staff(staff)
        return render(request, 'idcards/staff_card.html',
                      {'card': card, 'staff': staff, 'tenant': get_current_tenant()})
    messages.error(request, "No ID card profile found for your account.")
    return redirect('dashboard:router')


@login_required
def print_student_card(request, student_id):
    if not _can_manage_students(request.user):
        messages.error(request, "You don't have permission to view student ID cards.")
        return redirect('dashboard:router')
    student = get_object_or_404(Student, id=student_id)
    card = _card_for_student(student)
    return render(request, 'idcards/student_card.html',
                  {'card': card, 'student': student, 'tenant': get_current_tenant(), 'is_admin_view': True})


@login_required
def print_staff_card(request, staff_id):
    if not _is_admin(request.user):
        messages.error(request, "You don't have permission to view staff ID cards.")
        return redirect('dashboard:router')
    staff = get_object_or_404(Staff, id=staff_id)
    card = _card_for_staff(staff)
    return render(request, 'idcards/staff_card.html',
                  {'card': card, 'staff': staff, 'tenant': get_current_tenant(), 'is_admin_view': True})


@login_required
def bulk_print_cards(request):
    if not _can_manage_students(request.user):
        messages.error(request, "You don't have permission to bulk-print ID cards.")
        return redirect('dashboard:router')

    classes = Class.objects.all().order_by('name')
    selected_class_id = request.GET.get('class_id')
    students = []
    if selected_class_id:
        students = Student.objects.filter(class_assigned_id=selected_class_id, status__in=ENROLLED_STATUSES).order_by('full_name')

    cards = [_card_for_student(s) for s in students]
    return render(request, 'idcards/bulk_print.html', {
        'classes': classes,
        'selected_class_id': selected_class_id,
        'cards': cards,
        'tenant': get_current_tenant(),
    })


@login_required
def id_card_directory(request):
    """Admin directory: search/filter every student or staff member and jump
    straight to their printable ID card."""
    if not _can_manage_students(request.user):
        messages.error(request, "You don't have permission to view the ID card directory.")
        return redirect('dashboard:router')

    tab = request.GET.get('tab', 'students')
    q = request.GET.get('q', '').strip()

    students_page = None
    staff_page = None
    classes = Class.objects.all().order_by('name')
    selected_class_id = request.GET.get('class_id', '')
    selected_role = request.GET.get('role', '')

    if tab == 'staff':
        if not _is_admin(request.user):
            messages.error(request, "You don't have permission to view the staff directory.")
            return redirect('idcards:id_card_directory')
        staff_qs = Staff.objects.select_related('user').all().order_by('full_name')
        if q:
            staff_qs = staff_qs.filter(full_name__icontains=q)
        if selected_role:
            staff_qs = staff_qs.filter(role=selected_role)
        staff_page = Paginator(staff_qs, 25).get_page(request.GET.get('page'))
    else:
        tab = 'students'
        student_qs = Student.objects.select_related('class_assigned').filter(status__in=ENROLLED_STATUSES).order_by('full_name')
        if q:
            student_qs = student_qs.filter(
                Q(full_name__icontains=q) | Q(admission_number__icontains=q)
            )
        if selected_class_id:
            student_qs = student_qs.filter(class_assigned_id=selected_class_id)
        students_page = Paginator(student_qs, 25).get_page(request.GET.get('page'))

    return render(request, 'idcards/directory.html', {
        'tab': tab,
        'q': q,
        'classes': classes,
        'selected_class_id': selected_class_id,
        'selected_role': selected_role,
        'role_choices': Staff.ROLE_CHOICES,
        'students_page': students_page,
        'staff_page': staff_page,
        'is_full_admin': _is_admin(request.user),
    })


@login_required
def reissue_card(request, uid):
    if not _can_manage_students(request.user):
        messages.error(request, "You don't have permission to reissue ID cards.")
        return redirect('dashboard:router')
    card = get_object_or_404(IDCard, card_uid=uid)
    card.reissue()
    messages.success(request, f"A new QR code has been issued for {card.holder_name}. The old card is now invalid.")
    if card.card_type == 'STUDENT':
        return redirect('idcards:print_student_card', student_id=card.student_id)
    return redirect('idcards:print_staff_card', staff_id=card.staff_id)


# ────────────────────────────────────────────────────────────────────────────
# gate scan — a staff member (with a scanner / phone) scans a student's card
# ────────────────────────────────────────────────────────────────────────────

@login_required
def gate_scan(request, uid):
    if request.GET.get('format') == 'json':
        problem = _gate_problem(request, uid)
        if problem:
            return JsonResponse({'ok': False, 'message': problem})
    if not _can_operate_gate(request.user):
        return render(request, 'idcards/scan_error.html',
                       {'message': "Your account isn't authorised to operate the gate scanner. "
                                   "Ask an administrator to enable 'Can Mark Attendance' for your staff profile."})

    try:
        card = IDCard.objects.get(card_uid=uid, card_type='STUDENT')
    except IDCard.DoesNotExist:
        return render(request, 'idcards/scan_error.html',
                       {'message': "This QR code doesn't match any student ID card on file."})

    if not card.is_active:
        return render(request, 'idcards/scan_error.html',
                       {'message': f"This ID card has been deactivated. Please issue a new card for {card.holder_name}."})

    log = record_gate_scan(card, operator_user=request.user)
    if request.GET.get('format') == 'json':       # the in-portal scanner keeps scanning and shows this
        return JsonResponse(_scan_json(log, card.holder_name, 'Gate'))
    return render(request, 'idcards/gate_scan_result.html', {'log': log, 'card': card})


def _gate_problem(request, uid):
    if not _can_operate_gate(request.user):
        return "Your account can't record gate scans. An administrator can switch on 'Can Mark Attendance' for you."
    card = IDCard.objects.filter(card_uid=uid, card_type='STUDENT').first()
    if card is None:
        return "This code doesn't match any student ID card."
    if not card.is_active:
        return f'This card has been deactivated. Issue a new card for {card.holder_name}.'
    return ''


@login_required
def gate_scan_log(request):
    if not _can_operate_gate(request.user):
        messages.error(request, "You don't have permission to view the gate scan log.")
        return redirect('dashboard:router')

    logs = GateScanLog.objects.select_related('student', 'student__class_assigned').all()

    class_id = request.GET.get('class_id')
    date_str = request.GET.get('date')
    direction = request.GET.get('direction')

    if class_id:
        logs = logs.filter(student__class_assigned_id=class_id)
    if date_str:
        logs = logs.filter(**_d.on_days('scanned_at', date_str))
    else:
        logs = logs.filter(**_d.on_days('scanned_at', timezone.localdate()))
    if direction in ('IN', 'OUT'):
        logs = logs.filter(direction=direction)

    paginator = Paginator(logs, 50)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'idcards/gate_scan_log.html', {
        'page_obj': page_obj,
        'classes': Class.objects.all().order_by('name'),
        'selected_class_id': class_id,
        'selected_date': date_str or timezone.localdate().isoformat(),
        'selected_direction': direction or '',
    })


# ────────────────────────────────────────────────────────────────────────────
# staff reception clock in/out — one shared QR, scanned by each staff member
# ────────────────────────────────────────────────────────────────────────────

@login_required
def reception_clock(request, uid):
    as_json = request.GET.get('format') == 'json'           # the in-portal scanner: always answer with a reason
    station = ReceptionStation.objects.filter(station_uid=uid, is_active=True).first()
    if station is None:
        if as_json:
            return JsonResponse({'ok': False, 'message': 'This clock-in code is old or switched off. '
                                                         'Print the current Clock-in QR poster.'})
        raise Http404
    staff = request.user.staff
    if staff is None:
        if request.user.is_superuser:
            message = ("The main administrator account has no staff record, so it can't clock in or out. "
                       "Sign in with your own staff account to clock in.")
        else:
            message = "Only staff can clock in or out. Students and parents should not scan this code."
        if as_json:
            return JsonResponse({'ok': False, 'message': message})
        return render(request, 'idcards/scan_error.html', {'message': message})
    from safety import clock_devices as phones
    from safety.clock import ClockError, on_school_grounds
    from safety.services import settings_for
    from safety.staff_attendance import ClockClosed
    device_id, new_phone = phones.device_of(request)

    def done(response):                                     # the phone keeps its own code on every answer
        return phones.remember_phone(response, request, device_id, new_phone)

    from safety import clock_selfie as selfies
    cfg = settings_for(station.tenant)
    data = request.POST if request.method == 'POST' else request.GET
    need_location = cfg.qr_on_premises and not data.get('lat')
    need_selfie = selfies.required(cfg) and 'selfie' not in request.FILES
    if need_location or need_selfie:
        if as_json:
            return done(JsonResponse({'ok': False, 'need_location': need_location, 'need_selfie': need_selfie,
                                      'message': 'Take a selfie to clock in.' if need_selfie else
                                      'This code works only on school grounds. Allow location and scan again.'}))
        from .models import StaffFace
        return done(render(request, 'idcards/reception_check.html', {
            'station': station, 'staff': staff, 'need_location': cfg.qr_on_premises,
            'need_selfie': selfies.required(cfg), 'first_face': not StaffFace.objects.filter(staff=staff).exists(),
            'keep_days': cfg.clock_selfie_keep_days,
            'accuracy_limit': __import__('safety.clock', fromlist=['accuracy_limit']).accuracy_limit(cfg)}))
    position = None
    if cfg.qr_on_premises:                                   # a photo of the code is no use away from school
        try:
            position = on_school_grounds(settings_for(station.tenant), data.get('lat'), data.get('lng'),
                                         data.get('accuracy'))
        except ClockError as problem:
            if as_json:
                return done(JsonResponse({'ok': False, 'message': str(problem)}))
            return done(render(request, 'idcards/scan_error.html', {
                'message': str(problem), 'eyebrow': 'Not on school grounds', 'icon': 'bi-geo-alt',
                'help': 'This code works only at school. If you are at school, turn on GPS / location and scan again.'}))
    face_can_confirm = selfies.matching(cfg) and bool(request.FILES.get('selfie'))
    try:
        new_phone_for = phones.check(staff, device_id, cfg, face_can_confirm)   # one person per phone; own phone only
    except phones.DeviceRefused as problem:
        phones.refused(staff, device_id, request, str(problem))
        if as_json:
            return done(JsonResponse({'ok': False, 'message': str(problem)}))
        return done(render(request, 'idcards/scan_error.html', {
            'message': str(problem), 'eyebrow': 'Use your own phone', 'icon': 'bi-phone',
            'help': 'The school has been told about this attempt.'}))
    selfie, score = None, None
    if selfies.required(cfg):                               # a live selfie; compared with their face when matching
        try:
            shots = selfies.read_all(request.FILES)
            selfie = shots[0]
            score, _first, selfie = selfies.verify_best(staff, shots, cfg)
        except selfies.SelfieRejected as problem:
            selfie = getattr(problem, 'photo', selfie)
            if problem.suspicious:
                selfies.record_attempt(staff, selfie, problem, request, device_id=device_id, method='QR',
                                       station=station, position=position)
            if as_json:
                return done(JsonResponse({'ok': False, 'face': True, 'message': str(problem)}))
            return done(render(request, 'idcards/scan_error.html', {
                'message': str(problem), 'eyebrow': 'Face check', 'icon': 'bi-person-bounding-box',
                'help': 'Scan the code again to take a new photo.'}))
    if new_phone_for is not None:                           # not their registered phone: the face decides
        if score is None:
            reason = phones.not_registered(new_phone_for)
            phones.refused(staff, device_id, request, reason)
            if as_json:
                return done(JsonResponse({'ok': False, 'message': reason}))
            return done(render(request, 'idcards/scan_error.html', {'message': reason, 'eyebrow': 'Use your own phone',
                                                                   'icon': 'bi-phone'}))
        phones.switch_phone(staff, new_phone_for, device_id, request)
    try:
        log = record_staff_clock(staff, station=station, position=position)
    except ClockClosed as closed:
        if request.GET.get('format') == 'json':
            return done(JsonResponse({'ok': False, 'message': str(closed)}))
        return done(render(request, 'idcards/scan_error.html', {'message': str(closed)}))
    phones.stamp(log, request, device_id, cfg)
    if selfie and not getattr(log, 'repeat', False):
        selfies.attach(log, selfie, score)
    selfies.purge_old(station.tenant, cfg)
    if request.GET.get('format') == 'json':
        return done(JsonResponse(_scan_json(log, staff.full_name, 'Staff clock')))
    return done(render(request, 'idcards/reception_clock_result.html', {'log': log, 'staff': staff}))


def _scan_json(log, name, kind):
    when = timezone.localtime(log.scanned_at)
    word = {'IN': 'in', 'OUT': 'out'}.get(log.direction, log.direction.lower())
    repeat = bool(getattr(log, 'repeat', False))
    return {'ok': True, 'kind': kind, 'name': name, 'direction': log.direction, 'time': when.strftime('%-I:%M %p'),
            'repeat': repeat,
            'message': (f'{name} was already scanned {word} at {when:%-I:%M %p}' if repeat
                        else f'{name} — {word} at {when:%-I:%M %p}')}


@login_required
def scanner(request):
    """The camera scanner opened from the top bar: student ID cards at the gate, the reception code to clock
    in or out, and any other code from this portal (e.g. a report card's verification code)."""
    if request.user.staff is None and not request.user.is_superuser:
        messages.error(request, 'The scanner is for staff.')
        return redirect('dashboard:router')
    from safety.clock import accuracy_limit
    from safety.services import settings_for
    return render(request, 'idcards/scanner.html', {'can_gate': _can_operate_gate(request.user),
                                                    'site_url': settings.SITE_URL,
                                                    'accuracy_limit': accuracy_limit(settings_for(request.tenant))})


@login_required
def reception_qr_page(request):
    if not _is_admin(request.user):
        messages.error(request, "You don't have permission to view the reception QR code.")
        return redirect('dashboard:router')
    tenant = get_current_tenant()
    station = ReceptionStation.get_or_create_default(tenant)
    from safety.services import settings_for
    name = (getattr(tenant, 'name', '') or 'Our school').upper()
    poster_defaults = {
        'heading': 'SCAN ME!', 'sub': 'Kindly scan me for your attendance',
        'pillIn': 'CLOCK IN  |  ARRIVAL', 'pillOut': 'CLOCK OUT  |  DEPARTURE',
        'line1': 'Scan at the start AND end of every school day.',
        'line2': 'Punctual teachers build brilliant minds.',
        'foot1': (getattr(tenant, 'motto', '') or 'First among equals').upper(),
        'foot2': 'INTERCONTINENTAL SCHOOLS  |  ESTD 1997' if 'INTERCONTINENTAL' in name else name,
    }
    return render(request, 'idcards/reception_qr_page.html', {'station': station, 'tenant': tenant,
                                                              'on_premises': settings_for(tenant).qr_on_premises,
                                                              'poster_defaults': poster_defaults})


@login_required
def staff_attendance_log(request):
    if not _is_admin(request.user):
        messages.error(request, "You don't have permission to view staff attendance.")
        return redirect('dashboard:router')

    from datetime import date as _date, timedelta
    from safety import clock_devices as phones
    from safety.services import settings_for
    from security.models import AuditEvent
    from .models import StaffClockDevice
    tenant = get_current_tenant()
    from safety import clock_selfie as selfies
    from .models import ClockAttempt, StaffFace
    action = request.POST.get('action') if request.method == 'POST' else ''
    if action in ('accept_attempt', 'accept_reference', 'dismiss_attempt'):
        attempt = ClockAttempt.objects.filter(pk=request.POST.get('attempt'), status=ClockAttempt.PENDING) \
            .select_related('staff').first()
        if attempt:
            from security import services as svc
            if action == 'dismiss_attempt':
                attempt.status, attempt.decided_by, attempt.decided_at = ClockAttempt.DISMISSED, request.user, timezone.now()
                attempt.save(update_fields=['status', 'decided_by', 'decided_at'])
                messages.success(request, f'Dismissed: {attempt.staff.full_name} was not clocked in.')
            else:
                log = selfies.accept(attempt, request.user)
                note = ''
                if action == 'accept_reference':
                    try:
                        selfies.make_reference(attempt)
                        note = ' This photo is now their face for future clock-ins.'
                    except Exception:                       # noqa: BLE001 — e.g. no clear face in the photo
                        note = ' The photo could not be used as their face.'
                messages.success(request, f'{attempt.staff.full_name} was clocked {log.get_direction_display().lower()} '
                                          f'at {timezone.localtime(attempt.created_at):%-I:%M %p}.{note}')
            svc.log_event('CLOCK_FACE_REVIEW', f'Face check for {attempt.staff.full_name} '
                                               f'{"dismissed" if action == "dismiss_attempt" else "accepted"}',
                          request=request, category='ACCESS')
        return redirect(reverse('idcards:staff_attendance_log') + '#faces')
    if action == 'reset_face':
        face = StaffFace.objects.filter(pk=request.POST.get('face')).select_related('staff').first()
        if face:
            name = face.staff.full_name
            selfies.delete_photo(face.photo)
            face.delete()
            messages.success(request, f"{name}'s face was reset. Their next clock-in selfie becomes their face.")
        return redirect(reverse('idcards:staff_attendance_log') + '#faces')
    if request.method == 'POST' and request.POST.get('action') == 'reset_phone':
        reg = StaffClockDevice.objects.filter(pk=request.POST.get('device')).select_related('staff').first()
        if reg:
            name = reg.staff.full_name
            reg.delete()
            from security import services as svc
            svc.log_event('CLOCK_PHONE_RESET', f'Registered clock-in phone reset for {name}', request=request,
                          category='ACCESS')
            messages.success(request, f"{name}'s phone was reset. The next phone they clock in with becomes their "
                                      'registered phone.')
        return redirect(reverse('idcards:staff_attendance_log') + '#phones')

    logs = StaffClockLog.objects.select_related('staff').all()
    date_str = request.GET.get('date')
    try:
        day = _date.fromisoformat(date_str) if date_str else timezone.localdate()
    except ValueError:
        day = timezone.localdate()
    logs = logs.filter(**_d.on_days('scanned_at', day))

    paginator = Paginator(logs, 50)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'idcards/staff_attendance_log.html', {
        'page_obj': page_obj,
        'selected_date': day.isoformat(),
        'cfg': settings_for(tenant),
        'flags': phones.suspicious(tenant, day - timedelta(days=30), day),
        'refused': AuditEvent.objects.filter(tenant=tenant, action='CLOCK_REFUSED', **_d.on_days('at', day)).order_by('-at')[:50],
        'phones': StaffClockDevice.objects.filter(tenant=tenant).select_related('staff').order_by('staff__full_name'),
        'attempts': ClockAttempt.objects.filter(tenant=tenant, status=ClockAttempt.PENDING).select_related('staff')[:50],
        'faces_list': StaffFace.objects.filter(tenant=tenant).select_related('staff').order_by('staff__full_name'),
        'reference': {f.staff_id: f for f in StaffFace.objects.filter(tenant=tenant)},
        'faces_ready': __import__('safety.faces', fromlist=['available']).available(),
    })


@login_required
def clock_photo(request, kind, pk):
    """A clock-in selfie, a refused attempt's photo, or a reference face. Administrators only."""
    if not _is_admin(request.user):
        raise Http404
    from .models import ClockAttempt, StaffFace
    model, field = {'log': (StaffClockLog, 'selfie'), 'attempt': (ClockAttempt, 'selfie'),
                    'face': (StaffFace, 'photo')}.get(kind, (None, None))
    if model is None:
        raise Http404
    obj = get_object_or_404(model, pk=pk, tenant=get_current_tenant())
    f = getattr(obj, field)
    if not f:
        raise Http404
    handle = None
    if request.GET.get('s') == 't':                  # the small copy shown in lists
        from safety.clock_selfie import thumbnail
        handle = thumbnail(f)
    try:
        handle = handle or f.open('rb')
    except (FileNotFoundError, OSError):
        raise Http404
    from django.http import FileResponse
    response = FileResponse(handle, content_type='image/jpeg')
    # A photo never changes under its link (?v= is its file), so the browser keeps it instead of asking again
    response['Cache-Control'] = 'private, max-age=2592000, immutable' if request.GET.get('v') else 'private, max-age=600'
    return response
