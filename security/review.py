"""
security/review.py
──────────────────
The app store reviewers' demonstration accounts (Apple and Google ask for a
student, a parent and a staff login with something to look at). They live in
the real school, so they are fenced in:

  * the demo teacher (a staff account) can open only the pages of its own
    class: its dashboard, My Class, score entry, attendance, gradebook,
    messages to the class's parents, its own lesson notes, the schemes of
    work, notices sent to its class, clock-in by phone, the Learning Vault
    and its own account. Any class or learner in the address or the form
    must be its own. Everything else sends it back to its dashboard;
  * the demo learner and its parent keep their own pages (which only ever
    show their own child), without the school-wide photo feed, staff chat
    and birthday board.

The accounts are the usernames in settings.APP_REVIEW_ACCOUNTS. Their demo
class, teacher and data are made (and removed) by `manage.py app_review_demo`.
"""
from django.conf import settings
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import Resolver404, resolve

TEACHER_PAGES = {
    'dashboard:router', 'dashboard:teacher',
    'teaching:home', 'teaching:my_classes', 'teaching:my_class', 'teaching:class_dashboard',
    'teaching:class_dashboard_for', 'teaching:mc_register', 'teaching:mc_attendance', 'teaching:mc_students',
    'teaching:mc_results', 'teaching:mc_remarks', 'teaching:mc_behaviour', 'teaching:mc_homework',
    'teaching:mc_timetable', 'teaching:mc_print', 'teaching:mc_choose', 'teaching:gradebooks', 'teaching:gradebook',
    'teaching:grade_item', 'teaching:comments', 'teaching:remarks', 'teaching:picker',
    'results:manual_score_entry', 'results:cbt_scores_reference', 'results:score_sheet', 'results:score_upload',
    'results:sheet_action',
    'users:attendance_home', 'users:mark_attendance', 'users:view_attendance', 'users:edit_attendance',
    'users:my_profile', 'users:profile_update', 'users:user_logout', 'users:logout', 'users:change_password',
    'timetable:teacher_timetable', 'curriculum:homework',
    'security:me', 'security:verify', 'security:setup', 'security:backup_codes', 'security:serve',
    'staffchat:api_unread', 'platform_school:help', 'signed_media', 'privacy_notice', 'healthz', 'users:home',
    # clock in by phone (camera and location; the demo teacher's own clock-ins only, see safety.views.phone_clock)
    'safety:phone_clock',
    # its own lesson notes and plans, and the schemes of work (it may change only its own class's)
    'curriculum:notes', 'curriculum:note_new', 'curriculum:note', 'curriculum:note_edit', 'curriculum:note_file',
    'curriculum:schemes', 'curriculum:scheme', 'curriculum:scheme_document',
    # notices sent to its own class (announcement.services.visible), and messages to its class's parents
    'announcements:announcement_list', 'announcements:detail', 'announcements:react', 'announcements:like',
    'announcements:mark_read', 'announcements:mark_announcement_read', 'teaching:mc_message',
}
TEACHER_NAMESPACES = {'vault', 'notifications', 'helpbot', 'mobileapp'}
# Where My Class's shortcuts lead: open only with the teacher's own class in the address
NEEDS_CLASS = {'results:batch_results', 'teaching:behaviour', 'timetable:index',
               'users:class_register'}
# What the demo teacher's sidebar shows (the rest is hidden for it on Security › Menu access)
TEACHER_MENU = {'teaching:home', 'timetable:teacher_timetable', 'teaching:my_classes', 'teaching:class_dashboard',
                'teaching:mc_register', 'teaching:mc_attendance', 'teaching:mc_students', 'teaching:mc_results',
                'teaching:mc_remarks', 'teaching:mc_behaviour', 'teaching:mc_homework', 'teaching:mc_timetable',
                'teaching:mc_print', 'vault:home', 'teaching:gradebooks', 'teaching:comments', 'teaching:picker',
                'results:manual_score_entry', 'users:attendance_home', 'security:me', 'platform_school:help',
                'safety:phone_clock', 'curriculum:notes', 'curriculum:schemes', 'announcements:announcement_list',
                'teaching:mc_message'}
FAMILY_CLOSED = {'moments', 'birthdays', 'staffchat'}
CLASS_FIELDS = ('class_id', 'class', 'school_class', 'cls', 'class_assigned', 'class_pk')
STUDENT_FIELDS = ('student_id', 'student')
REFUSED = 'This page is not part of the App Review demonstration account.'


def accounts():
    raw = getattr(settings, 'APP_REVIEW_ACCOUNTS', '') or ''
    names = raw if isinstance(raw, (list, tuple, set)) else raw.split(',')
    return {n.strip().lower() for n in names if n and n.strip()}


def kind(user):
    """'staff', 'family' or None for an ordinary account."""
    if not getattr(user, 'is_authenticated', False) or (user.username or '').lower() not in accounts():
        return None
    return 'staff' if getattr(user, 'staff', None) is not None else 'family'


def own_classes(user):
    from users.models import Class, StaffSubjectClass
    staff = getattr(user, 'staff', None)
    if staff is None:
        return set()
    ids = set(StaffSubjectClass.objects.filter(staff=staff).values_list('school_class_id', flat=True))
    return ids | set(Class.objects.filter(form_teachers=staff).values_list('pk', flat=True))


def _numbers(values):
    return {int(v) for v in values if str(v).strip().isdigit()}


def teacher_may(request, match):
    """May the demo teacher open this page with these classes and learners?"""
    name = match.view_name
    if name not in TEACHER_PAGES and name not in NEEDS_CLASS and name.split(':')[0] not in TEACHER_NAMESPACES:
        return False
    asked_classes, asked_students = set(), set()
    for key, value in match.kwargs.items():
        if key in CLASS_FIELDS or (key == 'pk' and name.startswith('teaching:class_dashboard')):
            asked_classes |= _numbers([value])
        elif key in STUDENT_FIELDS:
            asked_students |= _numbers([value])
    for data in (request.GET, request.POST):
        for key in CLASS_FIELDS:
            asked_classes |= _numbers(data.getlist(key))
        for key in STUDENT_FIELDS:
            asked_students |= _numbers(data.getlist(key))
    if not asked_classes and not asked_students:
        return name not in NEEDS_CLASS
    classes = own_classes(request.user)
    if not asked_classes <= classes:
        return False
    if asked_students:
        from users.models import Student
        mine = set(Student.objects.filter(class_assigned_id__in=classes).values_list('pk', flat=True))
        return asked_students <= mine
    return True


class ReviewSandboxMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        who = kind(getattr(request, 'user', None)) if accounts() else None
        if who:
            try:
                match = resolve(request.path_info)
            except Resolver404:
                match = None
            if match is not None:
                ns = match.view_name.split(':')[0]
                refused = (not teacher_may(request, match)) if who == 'staff' else (
                    ns in FAMILY_CLOSED and match.view_name != 'staffchat:api_unread')
                if refused:
                    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or \
                            'application/json' in request.headers.get('Accept', ''):
                        return JsonResponse({'ok': False, 'message': REFUSED}, status=403)
                    messages.info(request, REFUSED)
                    return redirect('dashboard:router')
        return self.get_response(request)
