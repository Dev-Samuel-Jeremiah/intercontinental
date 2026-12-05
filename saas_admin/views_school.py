"""
saas_admin/views_school.py
──────────────────────────
School administration pages: branding, sections (Nursery & Primary,
Secondary, Darun — stored as campuses), data export and backups, and for
any staff member the in-app help centre, product tours and notices.
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from users.models import Class, Staff

from . import services as svc
from .models import Article, Backup, Campus, DataExport, Notice, NoticeDismissal, Tour, TourSeen


def _admin(user):
    from users.views_profile import can_manage
    return can_manage(user)


def admin_only(view):
    def wrap(request, *a, **kw):
        if not _admin(request.user):
            messages.error(request, 'Only a school administrator can open this page.')
            return redirect('dashboard:router')
        return view(request, *a, **kw)
    wrap.__name__ = view.__name__
    return login_required(wrap)


def staff_only(view):
    def wrap(request, *a, **kw):
        if not (request.user.is_superuser or getattr(request.user, 'is_staff_user', False)):
            messages.error(request, 'This page is for staff.')
            return redirect('dashboard:router')
        return view(request, *a, **kw)
    wrap.__name__ = view.__name__
    return login_required(wrap)


# ─────────────────────────────────────────────────────────────────────────────
# Branding
# ─────────────────────────────────────────────────────────────────────────────

@admin_only
def branding(request):
    t = request.tenant
    if request.method == 'POST':
        try:
            if request.POST.get('action') == 'landing':
                svc.save_landing(t, request.POST, request.FILES)
                messages.success(request, 'Home page saved. Open the home page to see it.')
            else:
                fav = request.FILES.get('favicon')
                if fav and fav.size > 512 * 1024:
                    raise svc.PlatformError('The icon must be smaller than 500 KB.')
                svc.save_branding(t, request.POST, fav)
                messages.success(request, 'Branding saved.')
        except svc.PlatformError as problem:
            messages.error(request, str(problem))
        return redirect('platform_school:branding')
    from .models import Branding
    return render(request, 'saas_admin/school/branding.html', {'b': Branding.objects.filter(tenant=t).first(),
                                                               'home': svc.landing_content(t)})


# ─────────────────────────────────────────────────────────────────────────────
# Data export & backups, sections
# ─────────────────────────────────────────────────────────────────────────────

@admin_only
def data(request):
    t = request.tenant
    if request.method == 'POST':
        a = request.POST.get('action')
        try:
            if a == 'export':
                svc.request_export(t, request.user)
                messages.success(request, 'Your export is being prepared — refresh in a minute.')
            elif a == 'backup':
                svc.make_backup(t, kind='MANUAL')
                messages.success(request, 'Backup taken.')
        except svc.PlatformError as problem:
            messages.error(request, str(problem))
        return redirect('platform_school:data')
    return render(request, 'saas_admin/school/data.html', {
        'exports': DataExport.objects.filter(tenant=t)[:10],
        'backups': Backup.objects.filter(tenant=t)[:20]})


@admin_only
def backup_file(request, pk):
    b = get_object_or_404(Backup, pk=pk, tenant=request.tenant)
    if not b.file:
        raise Http404
    return FileResponse(b.file.open('rb'), as_attachment=True,
                        filename=f'{request.tenant.subdomain}-backup-{b.created_at:%Y%m%d-%H%M}.zip')


@admin_only
def export_file(request, pk):
    ex = get_object_or_404(DataExport, pk=pk, tenant=request.tenant, status='READY')
    if not ex.file:
        raise Http404
    return FileResponse(ex.file.open('rb'), as_attachment=True, filename=f'{request.tenant.subdomain}-data.zip')


@admin_only
def campuses(request):
    t = request.tenant
    if request.method == 'POST':
        a = request.POST.get('action')
        if a == 'add' and (request.POST.get('name') or '').strip():
            Campus.objects.get_or_create(tenant=t, name=request.POST['name'].strip()[:120], defaults={
                'code': (request.POST.get('code') or '')[:10], 'address': (request.POST.get('address') or '')[:255],
                'phone': (request.POST.get('phone') or '')[:20]})
        elif a == 'assign':
            c = get_object_or_404(Campus, pk=request.POST.get('campus'), tenant=t)
            picked = list(Class.objects.filter(tenant=t, pk__in=request.POST.getlist('classes')))
            for cls in picked:
                svc.assign_class(c, cls)
            people = list(Staff.objects.filter(tenant=t, pk__in=request.POST.getlist('staff')))
            c.staff.add(*people)
            head = Staff.objects.filter(tenant=t, pk=request.POST.get('head') or 0).first()
            if head:
                c.head = head
                c.save(update_fields=['head'])
            from results.sections import forget
            forget()
            messages.success(request, f'{c.name}: {len(picked)} class{"es" if len(picked) != 1 else ""} and '
                                      f'{len(people)} staff added' + (f', head: {head.full_name}' if head else '') + '.')
            return redirect('platform_school:campuses')
        messages.success(request, 'Saved.')
        return redirect('platform_school:campuses')
    classes = Class.objects.filter(tenant=t).order_by('name').prefetch_related('campuses')
    staff = Staff.objects.filter(tenant=t).order_by('full_name').prefetch_related('campuses')
    return render(request, 'saas_admin/school/campuses.html', {
        'rows': svc.campus_summary(t), 'classes': classes, 'staff': staff,
        'pick_lists': [('Classes', [(x.pk, x.name, ', '.join(cp.name for cp in x.campuses.all())) for x in classes]),
                       ('Staff', [(x.pk, x.full_name, ', '.join(cp.name for cp in x.campuses.all())) for x in staff])]})


@login_required
def pick_campus(request):
    cid = request.POST.get('campus') or ''
    if cid and Campus.objects.filter(tenant=request.tenant, pk=cid).exists():
        request.session['campus_id'] = int(cid)
    else:
        request.session.pop('campus_id', None)
    from lms_project.redirects import safe_redirect
    return safe_redirect(request, request.POST.get('next'), 'dashboard:router')


# ─────────────────────────────────────────────────────────────────────────────
# Help centre, tours, notices
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def help_home(request):
    q = request.GET.get('q', '')
    arts = svc.search_articles(q)
    cats = {}
    for a in arts:
        cats.setdefault(a.category, []).append(a)
    return render(request, 'saas_admin/help_home.html', {'q': q, 'cats': cats, 'inside': True, 'base': 'dashboard/base.html'})


@login_required
def help_article(request, slug):
    a = get_object_or_404(Article, slug=slug, published=True)
    if request.method == 'POST':
        field = 'helpful_yes' if request.POST.get('helpful') == 'yes' else 'helpful_no'
        Article.objects.filter(pk=a.pk).update(**{field: getattr(a, field) + 1})
        messages.success(request, 'Thanks for the feedback.')
        return redirect('platform_school:help_article', slug=slug)
    Article.objects.filter(pk=a.pk).update(views=a.views + 1)
    return render(request, 'saas_admin/help_article.html', {
        'a': a, 'body': svc.render_body(a.body), 'inside': True, 'base': 'dashboard/base.html',
        'related': Article.objects.filter(published=True, category=a.category).exclude(pk=a.pk)[:5]})


@login_required
@require_POST
def tour_seen(request, pk):
    tour = get_object_or_404(Tour, pk=pk)
    TourSeen.objects.get_or_create(tour=tour, user=request.user)
    return JsonResponse({'ok': True})


@login_required
@require_POST
def dismiss_notice(request, pk):
    n = get_object_or_404(Notice, pk=pk, dismissible=True)
    NoticeDismissal.objects.get_or_create(notice=n, user=request.user)
    return JsonResponse({'ok': True}) if request.headers.get('x-requested-with') else \
        redirect(request.META.get('HTTP_REFERER') or 'dashboard:router')


# ─────────────────────────────────────────────────────────────────────────────
# One section: its profile and how its results run (results/sections.py)
# ─────────────────────────────────────────────────────────────────────────────

SECTION_TABS = [('profile', 'Profile'), ('marking', 'Marking (CA & exam)'), ('grading', 'Grading'),
                ('sheet', 'Report sheet'), ('skills', 'Skills & behaviour'), ('dates', 'Term dates'),
                ('hours', 'School hours')]
RECOMMENDED = {      # (marking preset, grading preset) offered first for each kind of section
    'ISLAMIYYA': ('two_tests', 'islamiyya'), 'NURSERY': ('two_tests', 'school_primary'),
    'PRIMARY': ('two_tests', 'school_primary'), 'SECONDARY': ('waec_style', 'waec'),
    'ISLAMIC_COLLEGE': ('waec_style', 'waec'), 'OTHER': ('two_tests', 'letters')}


@admin_only
def campus_detail(request, pk):
    from django.db import transaction
    from academics.utils import get_active_term
    from results import analysis, assessment
    from results import parts as score_parts
    from results.models import AssessmentScheme, Grading, ResultSheetSettings, Skill
    from results.sections import forget
    t = request.tenant
    c = get_object_or_404(Campus, pk=pk, tenant=t)
    tab = request.POST.get('tab') or request.GET.get('tab') or 'profile'
    term = get_active_term()
    here = f"{request.path}?tab={tab}"

    if request.method == 'POST':
        a = request.POST.get('action')
        try:
            if a == 'profile':
                for f in ('name', 'code', 'address', 'phone', 'report_name', 'name_ar', 'motto', 'head_title',
                          'head_title_ar'):
                    val = (request.POST.get(f) or '').strip()
                    if f == 'name' and not val:
                        continue
                    setattr(c, f, val[:Campus._meta.get_field(f).max_length])
                c.report_header = '\n'.join(ln.strip()[:160] for ln in (request.POST.get('report_header') or '')
                                            .splitlines() if ln.strip())[:1200]
                if request.POST.get('kind') in dict(Campus.KINDS):
                    c.kind = request.POST['kind']
                c.bilingual = bool(request.POST.get('bilingual'))
                if request.FILES.get('logo'):
                    from users.records import RecordError, check_upload
                    try:
                        if check_upload(request.FILES['logo']) == '.pdf':
                            raise RecordError('The logo must be a picture (JPG, PNG or WEBP).')
                    except RecordError as problem:
                        raise ValueError(str(problem))
                    c.logo = request.FILES['logo']
                if request.POST.get('remove_logo'):
                    c.logo = None
                c.save()
                messages.success(request, 'Section saved.')
            elif a == 'members':
                # Take ticked classes and staff out of this section, or move them to another section
                cls = list(Class.objects.filter(pk__in=request.POST.getlist('class_ids'), campuses=c))
                stf = list(Staff.objects.filter(pk__in=request.POST.getlist('staff_ids'), campuses=c))
                drop_head = bool(request.POST.get('head')) and c.head_id
                if not (cls or stf or drop_head):
                    raise ValueError('Tick the classes or staff first.')
                to = None
                if request.POST.get('do') == 'move':
                    to = Campus.objects.filter(tenant=t, pk=request.POST.get('to') or 0).exclude(pk=c.pk).first()
                    if to is None:
                        raise ValueError('Choose the section to move them to.')
                with transaction.atomic():
                    c.classes.remove(*cls)
                    c.staff.remove(*stf)
                    if to is not None:
                        to.classes.add(*cls)
                        to.staff.add(*stf)
                    if drop_head:
                        if to is not None and not to.head_id:
                            to.head_id = c.head_id
                            to.save(update_fields=['head'])
                        c.head = None
                        c.save(update_fields=['head'])
                n = len(cls) + len(stf) + (1 if drop_head else 0)
                names = ', '.join([x.name for x in cls[:4]] + [x.full_name for x in stf[:4]])
                messages.success(request, f'{n} {"was" if n == 1 else "were"} '
                                          + (f'moved to {to.name}' if to else f'taken out of {c.name}')
                                          + f': {names}{"…" if n > 8 else ""}.'
                                          + ('' if to else ' Classes in no section follow the school’s own settings.'))
            elif a == 'marking_own':
                base = AssessmentScheme.for_tenant(t)
                structure = (assessment.PRESETS[request.POST['preset']][1]
                             if request.POST.get('preset') in assessment.PRESETS
                             else {k: (getattr(base, f'{k}_label'), getattr(base, f'{k}_max')) for k in AssessmentScheme.COLUMNS})
                assessment.save(t, structure, term, campus=c)
                messages.success(request, f'{c.name} now has its own marking. Score sheets and report cards in '
                                          'its classes use it.')
            elif a == 'marking_save':
                kept = {}
                with transaction.atomic():
                    saved = assessment.save(t, assessment.parse_form(request.POST, kept), term, kept, campus=c)
                    if score_parts.of(saved):          # every part must still count towards a column in use
                        score_parts.clean(saved.parts, saved)
                    forget()
                    score_parts.refold(c, term)
                messages.success(request, 'Marking saved.')
            elif a == 'conventional_setup':
                with transaction.atomic():
                    scheme_c = assessment.save(t, score_parts.CONVENTIONAL['columns'], term, campus=c)
                    scheme_c.parts = score_parts.CONVENTIONAL['parts']
                    scheme_c.save()
                    analysis.save_bands(t, analysis.PRESETS['conventional'][1], campus=c)
                    rs = ResultSheetSettings.objects.filter(tenant=t, campus=c).first()
                    if rs is None:
                        base = ResultSheetSettings.objects.filter(tenant=t, campus__isnull=True).first()
                        rs = ResultSheetSettings(tenant=t, campus=c)
                        if base:
                            for f in ResultSheetSettings._meta.concrete_fields:
                                if f.name not in ('id', 'campus', 'tenant'):
                                    setattr(rs, f.attname, getattr(base, f.attname))
                    rs.layout = 'cumulative'
                    rs.save()
                    forget()
                    score_parts.refold(c, term)
                    analysis.regrade(t, term)
                messages.success(request, f'{c.name} now uses the Conventional College score sheet (ass_1 … exCBT, 230 '
                                          'marks → Cont Ass 10, MidTm 20, Exam 70), the A1–F9 grading and the '
                                          'cumulative report sheet.')
            elif a == 'parts_save':
                own = AssessmentScheme.objects.filter(tenant=t, campus=c).first()
                if own is None:
                    raise ValueError('Give the section its own marking first.')
                rows = [{'label': request.POST.get(f'plabel_{i}'), 'max': request.POST.get(f'pmax_{i}'),
                         'column': request.POST.get(f'pcol_{i}'), 'cbt': request.POST.get(f'pcbt_{i}')}
                        for i in range(int(request.POST.get('prows') or 0))]
                with transaction.atomic():
                    own.parts = score_parts.clean(rows, own)
                    own.save()
                    forget()
                    n = score_parts.refold(c, term)
                messages.success(request, ('Score-sheet parts saved.' if own.parts else
                                           'Teachers now type the report columns themselves.')
                                 + (f' {n} result{"s" if n != 1 else ""} worked out again.' if n else ''))

            elif a == 'marking_school':
                base = AssessmentScheme.for_tenant(t)
                structure = {k: (getattr(base, f'{k}_label'), getattr(base, f'{k}_max')) for k in AssessmentScheme.COLUMNS}
                if assessment.conflicts(t, term, structure, c):
                    raise ValueError('Some scores entered this term in this section do not fit the school’s marking. '
                                     'Correct them first, or switch at the start of next term.')
                AssessmentScheme.objects.filter(tenant=t, campus=c).delete()
                messages.success(request, f'{c.name} uses the school’s marking again.')
            elif a in ('grading_save', 'grading_preset'):
                rows = (analysis.PRESETS[request.POST['preset']][1] if a == 'grading_preset'
                        else analysis.parse_bands(request.POST))
                with transaction.atomic():
                    analysis.save_bands(t, rows, campus=c)
                    n = analysis.regrade(t, term)
                messages.success(request, f'Grading saved for {c.name}. {n} grade{"s" if n != 1 else ""} worked out again.')
            elif a == 'grading_school':
                with transaction.atomic():
                    Grading.objects.filter(tenant=t, campus=c).delete()
                    forget()
                    analysis.regrade(t, term)
                messages.success(request, f'{c.name} uses the school’s grading again.')
            elif a == 'sheet_own':
                base = ResultSheetSettings.objects.filter(tenant=t, campus__isnull=True).first()
                own = ResultSheetSettings(tenant=t, campus=c)
                if base:
                    for f in ResultSheetSettings._meta.concrete_fields:
                        if f.name not in ('id', 'campus', 'tenant'):
                            setattr(own, f.attname, getattr(base, f.attname))
                ResultSheetSettings.objects.filter(tenant=t, campus=c).delete()
                own.save()
                messages.success(request, f'{c.name} now has its own report sheet settings.')
            elif a == 'sheet_save':
                rs = get_object_or_404(ResultSheetSettings, tenant=t, campus=c)
                if request.POST.get('theme') in dict(ResultSheetSettings.THEME_CHOICES):
                    rs.theme = request.POST['theme']
                if request.POST.get('layout') in dict(ResultSheetSettings.LAYOUTS):
                    rs.layout = request.POST['layout']
                for f in ('show_ca_breakdown', 'show_class_average', 'show_position', 'show_subject_position',
                          'show_skills_section', 'show_behaviour_section'):
                    setattr(rs, f, f in request.POST)
                rs.footer_note = (request.POST.get('footer_note') or '').strip()[:255]
                rs.save()
                messages.success(request, 'Report sheet settings saved.')
            elif a == 'sheet_school':
                ResultSheetSettings.objects.filter(tenant=t, campus=c).delete()
                messages.success(request, f'{c.name} uses the school’s report sheet settings again.')
            elif a == 'skills_own':
                if not Skill.objects.filter(tenant=t, campus=c).exists():
                    for sk in Skill.objects.filter(tenant=t, campus__isnull=True):
                        Skill.objects.create(tenant=t, campus=c, name=sk.name, name_ar=sk.name_ar, category=sk.category)
                messages.success(request, f'{c.name} now has its own skills & behaviour list (copied from the school’s).')
            elif a == 'skill_add':
                name = (request.POST.get('name') or '').strip()[:100]
                cat = request.POST.get('category')
                if not name or cat not in ('skill', 'behaviour'):
                    raise ValueError('Give the name and choose Skill or Behaviour.')
                Skill.objects.create(tenant=t, campus=c, name=name, category=cat,
                                     name_ar=(request.POST.get('name_ar') or '').strip()[:100])
                messages.success(request, f'“{name}” added.')
            elif a == 'skill_remove':
                Skill.objects.filter(tenant=t, campus=c, pk=request.POST.get('skill') or 0).delete()
                messages.success(request, 'Removed.')
            elif a == 'skills_school':
                Skill.objects.filter(tenant=t, campus=c).delete()
                messages.success(request, f'{c.name} uses the school’s skills & behaviour list again.')
            elif a == 'dates_save':
                from datetime import date as _date
                from academics.models import Term
                from .models import SectionTerm

                def day(v):
                    return _date.fromisoformat(v) if v else None
                for tm in Term.objects.filter(pk__in=request.POST.getlist('term_id')):
                    k = str(tm.pk)
                    vals = {'starts_on': day(request.POST.get(f'starts_{k}')), 'ends_on': day(request.POST.get(f'ends_{k}')),
                            'next_term_begins': day(request.POST.get(f'next_{k}')),
                            'school_days': int(request.POST[f'days_{k}']) if (request.POST.get(f'days_{k}') or '').isdigit() else None}
                    if vals['starts_on'] and vals['ends_on'] and vals['ends_on'] < vals['starts_on']:
                        raise ValueError(f'{tm}: the end is before the start.')
                    if any(v is not None for v in vals.values()):
                        SectionTerm.objects.update_or_create(campus=c, term=tm, defaults=vals)
                    else:
                        SectionTerm.objects.filter(campus=c, term=tm).delete()
                messages.success(request, f'Term dates saved for {c.name}.')
            elif a == 'hours_save':
                from datetime import time as _time
                from users.models import AttendanceSession
                sess = None
                if request.POST.get('new_name'):
                    try:
                        hh = [int(x) for x in (request.POST.get('new_starts') or '').split(':')[:2]]
                        cc = [int(x) for x in (request.POST.get('new_ends') or '').split(':')[:2]]
                        starts, ends = _time(*hh), _time(*cc)
                    except (TypeError, ValueError):
                        raise ValueError('Give the new hours as times, e.g. 2:00 PM to 5:30 PM.')
                    if ends <= starts:
                        raise ValueError('The closing time must be after the resumption time.')
                    sess, _ = AttendanceSession.objects.update_or_create(
                        tenant=t, name=request.POST['new_name'].strip()[:60], defaults={'starts_at': starts, 'ends_at': ends})
                elif str(request.POST.get('session') or '').isdigit():
                    sess = AttendanceSession.objects.filter(tenant=t, pk=request.POST['session']).first()
                elif request.POST.get('session') != 'school':
                    raise ValueError('Choose the hours.')
                n = c.classes.update(attendance_session=sess)
                m = c.staff.update(attendance_session=sess) if request.POST.get('staff_too') else 0
                messages.success(request, f'{n} class{"es" if n != 1 else ""}' + (f' and {m} staff' if m else '')
                                 + f' now follow {sess or "the school’s main hours"}.')
        except (ValueError, KeyError, analysis.GradingError, assessment.AssessmentError, score_parts.PartsError) as problem:
            messages.error(request, str(problem))
        forget()
        return redirect(here)

    scheme_own = AssessmentScheme.objects.filter(tenant=t, campus=c).first()
    scheme = scheme_own or AssessmentScheme.for_tenant(t)
    grading_own = list(Grading.objects.filter(tenant=t, campus=c).order_by('-min_score'))
    grading_school = list(Grading.objects.filter(tenant=t, campus__isnull=True).order_by('-min_score'))
    sheet_own = ResultSheetSettings.objects.filter(tenant=t, campus=c).first()
    skills_own = list(Skill.objects.filter(tenant=t, campus=c).order_by('category', 'name'))
    rec_marking, rec_grading = RECOMMENDED.get(c.kind, RECOMMENDED['OTHER'])
    from academics.models import Term
    from users.models import AttendanceSession
    from .models import SectionTerm
    own_dates = {d.term_id: d for d in SectionTerm.objects.filter(campus=c)}
    terms = list(Term.objects.select_related('session').order_by('-session__name', 'start_date')[:9])
    date_rows = [{'term': tm, 'own': own_dates.get(tm.pk)} for tm in terms]
    hours_now = sorted({str(cl.attendance_session or 'School’s main hours') for cl in c.classes.select_related('attendance_session')})
    # A learner of this section with results this term, to preview its report sheet on
    from results.models import TermResult
    sample = (TermResult.objects.filter(class_assigned__in=c.classes.all(), term=term, is_not_offering=False)
              .select_related('student').order_by('class_assigned__name', 'student__full_name').first()
              if term else None)
    return render(request, 'saas_admin/school/campus_detail.html', {
        'sample': sample, 'term': term, 'section_staff': c.staff.order_by('full_name'),
        'other_sections': Campus.objects.filter(tenant=t).exclude(pk=c.pk).order_by('name'),
        'layout_now': getattr(sheet_own or ResultSheetSettings.objects.filter(tenant=t, campus__isnull=True).first(),
                              'layout', 'standard'),
        'c': c, 'tab': tab, 'tabs': SECTION_TABS, 'kinds': Campus.KINDS,
        'classes': c.classes.order_by('name'), 'scheme': scheme, 'scheme_own': scheme_own,
        'columns': [(k, getattr(scheme, f'{k}_label'), getattr(scheme, f'{k}_max')) for k in AssessmentScheme.COLUMNS],
        'marking_presets': assessment.PRESETS, 'rec_marking': rec_marking,
        'grading_own': grading_own, 'grading_school': grading_school, 'grading_presets': analysis.PRESETS,
        'rec_grading': rec_grading, 'band_rows': (grading_own or grading_school) + [None] * 3,
        'sheet_own': sheet_own, 'themes': ResultSheetSettings.THEME_CHOICES, 'layouts': ResultSheetSettings.LAYOUTS,
        'part_rows': score_parts.of(scheme_own) + [None] * 4 if scheme_own else [],
        'part_total': score_parts.raw_max(scheme_own) if scheme_own else 0,
        'cbt_types': score_parts.CBT_TYPES,
        'active_columns': [(k, getattr(scheme, f'{k}_label')) for k in AssessmentScheme.COLUMNS
                           if getattr(scheme, f'{k}_max')],
        'sheet_school': ResultSheetSettings.objects.filter(tenant=t, campus__isnull=True).first(),
        'skills_own': skills_own, 'skills_school': list(Skill.objects.filter(tenant=t, campus__isnull=True)
                                                        .order_by('category', 'name')),
        'date_rows': date_rows, 'hours_now': hours_now,
        'attendance_sessions': AttendanceSession.objects.filter(tenant=t),
    })
