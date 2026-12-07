"""
tenants/settings_views.py
──────────────────────────
Self-service "Settings" page for the school admin — lets them upload their
own logo/motto (shown across the portal and on result sheets via
`tenant.logo` / `tenant.motto`, already wired into templates/results/term_results.html)
and customize result-sheet specifics: grading scale and head-teacher signature.

School administrators do not use Django's own /admin/ site, so this is
their self-service page.
"""
from django.contrib import messages
from django.db import IntegrityError
from django.shortcuts import render, redirect

from tenants.decorators import school_admin_required as _require_admin
from results.models import Grading, HeadTeacherSignature, Skill, ResultSheetSettings
from users.models import Subject


_CLOCK_QR = '/settings/#clock-qr'
_SLIDES = '/settings/#slides'
_WHY = '/settings/#why-icons'


@_require_admin
def school_settings(request):
    tenant = request.tenant

    if request.method == 'POST':
        action = request.POST.get('action')

        # ── Branding: school name, logo, motto, address, phone ──────────
        if action == 'save_branding':
            # NOTE: this updates Tenant.name only — the display name used
            # everywhere (dashboards, result sheets, receipts, emails,
            # __str__). It intentionally never touches tenant.subdomain,
            # which is the portal's URL slug and is not editable here.
            school_name = request.POST.get('school_name', '').strip()
            if not school_name:
                messages.error(request, "School name cannot be empty.")
                return redirect('school_settings:home')
            if len(school_name) > 255:
                messages.error(request, "School name is too long (max 255 characters).")
                return redirect('school_settings:home')

            from django.core.exceptions import ValidationError
            from django.core.validators import validate_email
            from tenants.models import Tenant
            email = request.POST.get('email', '').strip().lower()
            fields = ['name', 'motto', 'address', 'phone', 'logo', 'updated_at']
            if 'email' in request.POST:
                try:
                    validate_email(email)
                except ValidationError:
                    messages.error(request, "Enter the school's email address, e.g. info@yourschool.com.")
                    return redirect('school_settings:home')
                if Tenant.objects.filter(email__iexact=email).exclude(pk=tenant.pk).exists():
                    messages.error(request, 'That email address is already used by another school on the platform.')
                    return redirect('school_settings:home')
                tenant.email = email
                fields.append('email')
            tenant.name    = school_name
            tenant.motto   = request.POST.get('motto', '').strip()
            tenant.address = request.POST.get('address', '').strip()
            tenant.phone   = request.POST.get('phone', '').strip()
            if request.FILES.get('logo'):
                tenant.logo = request.FILES['logo']
            tenant.save(update_fields=fields)
            messages.success(request, "Branding updated.")
            return redirect('school_settings:home')

        # ── Home page photo slides ──────────────────────────────────────
        elif action in ('add_slides', 'save_slides', 'move_slide', 'delete_slide', 'bulk_slides'):
            from django.http import JsonResponse
            from saas_admin import services as site
            batch = request.headers.get('x-requested-with') == 'XMLHttpRequest'     # the uploader sends photos in batches
            try:
                if action == 'add_slides':
                    added, skipped = site.add_slides(tenant, request.FILES.getlist('slides'))
                    if batch:
                        return JsonResponse({'ok': True, 'added': len(added), 'skipped': skipped})
                    if added:
                        messages.success(request, f'{len(added)} photo{"s" if len(added) != 1 else ""} added to the carousel.')
                    if skipped:
                        messages.error(request, 'Not added: ' + '; '.join(skipped[:8]) + (' …' if len(skipped) > 8 else ''))
                elif action == 'bulk_slides':
                    op = request.POST.get('op')
                    n = site.bulk_slides(tenant, request.POST.getlist('pick'), op)
                    messages.success(request, f'{n} photo{"s" if n != 1 else ""} ' +
                                     {'delete': 'deleted', 'hide': 'hidden', 'show': 'shown'}[op] + '.')
                elif action == 'save_slides':
                    site.save_slides(tenant, request.POST)
                    messages.success(request, 'Slideshow saved.')
                elif action == 'move_slide':
                    site.move_slide(tenant, int(request.POST.get('slide') or 0), -1 if request.POST.get('dir') == 'up' else 1)
                else:
                    site.delete_slide(tenant, int(request.POST.get('slide') or 0))
                    messages.success(request, 'Photo removed from the slideshow.')
            except site.PlatformError as problem:
                if batch:
                    return JsonResponse({'ok': False, 'message': str(problem)})
                messages.error(request, str(problem))
            return redirect(_SLIDES)

        # ── The About section of the home page ──────────────────────────
        elif action == 'save_about':
            from saas_admin import services as site
            try:
                site.save_about(tenant, request.POST, request.FILES)
                messages.success(request, 'Home page About section saved.')
            except site.PlatformError as problem:
                messages.error(request, str(problem))
            return redirect('/settings/#about-section')

        # ── The heading of "Why parents choose us" ──────────────────────
        elif action == 'save_why_heading':
            from saas_admin import services as site
            try:
                site.save_why_heading(tenant, request.POST)
                messages.success(request, 'The "Why parents choose us" heading is saved.')
            except site.PlatformError as problem:
                messages.error(request, str(problem))
            return redirect('/settings/#why-icons')

        # ── The welcome text at the top of the home page ────────────────
        elif action == 'save_hero_text':
            from saas_admin import services as site
            try:
                site.save_hero_text(tenant, request.POST)
                messages.success(request, 'Home page welcome text saved.')
            except site.PlatformError as problem:
                messages.error(request, str(problem))
            return redirect('/settings/#hero-text')

        # ── Social media links ──────────────────────────────────────────
        elif action == 'save_social':
            from saas_admin import services as site
            try:
                site.save_social(tenant, request.POST)
                messages.success(request, 'Social media links saved.')
            except site.PlatformError as problem:
                messages.error(request, str(problem))
            return redirect('/settings/#social')

        # ── Numbers that speak: show / hide and the school's own numbers ─
        elif action == 'save_numbers':
            from saas_admin import services as site
            try:
                site.save_numbers(tenant, request.POST)
                messages.success(request, 'Home page numbers saved.')
            except site.PlatformError as problem:
                messages.error(request, str(problem))
            return redirect('/settings/#numbers')

        # ── Pictures for the Why parents choose us cards ────────────────
        elif action in ('why_icon', 'why_icon_remove'):
            from saas_admin import services as site
            try:
                n = int(request.POST.get('card') or 0)
            except ValueError:
                n = 0
            try:
                if action == 'why_icon':
                    if not request.FILES.get('icon'):
                        raise site.PlatformError('Choose a picture first.')
                    site.set_why_icon(tenant, n, request.FILES['icon'])
                    messages.success(request, f'Picture saved for "{site.WHY_CARDS[n - 1]}".')
                else:
                    site.set_why_icon(tenant, n, None)
                    messages.success(request, f'"{site.WHY_CARDS[n - 1]}" shows its built-in icon again.')
            except site.PlatformError as problem:
                messages.error(request, str(problem))
            return redirect(_WHY)

        # ── Staff clock-in QR: on school grounds only, or a new code ────
        elif action == 'save_clock_qr':
            from decimal import Decimal, InvalidOperation
            from safety.services import settings_for
            cfg = settings_for(tenant)
            try:
                lat, lng = request.POST.get('school_latitude', '').strip(), request.POST.get('school_longitude', '').strip()
                cfg.school_latitude = Decimal(lat).quantize(Decimal('0.000001')) if lat else None
                cfg.school_longitude = Decimal(lng).quantize(Decimal('0.000001')) if lng else None
                if (cfg.school_latitude is not None and not -90 <= cfg.school_latitude <= 90) or \
                        (cfg.school_longitude is not None and not -180 <= cfg.school_longitude <= 180):
                    raise ValueError
                cfg.clock_radius_m = max(30, min(2000, int(request.POST.get('clock_radius_m') or 150)))
            except (ValueError, InvalidOperation):
                messages.error(request, "Check the school's location and the allowed distance.")
                return redirect(_CLOCK_QR)
            cfg.qr_on_premises = bool(request.POST.get('qr_on_premises'))
            cfg.clock_one_person_per_phone = bool(request.POST.get('clock_one_person_per_phone'))
            cfg.clock_own_phone_only = bool(request.POST.get('clock_own_phone_only'))
            if request.POST.get('clock_selfie') in ('OFF', 'PHOTO', 'MATCH'):
                cfg.clock_selfie = request.POST['clock_selfie']
            try:
                cfg.clock_selfie_keep_days = max(7, min(365, int(request.POST.get('clock_selfie_keep_days') or 60)))
            except ValueError:
                pass
            if cfg.qr_on_premises and (cfg.school_latitude is None or cfg.school_longitude is None):
                messages.error(request, "Set the school's location first: stand in the school compound and tap "
                                        "“Use my current position”, then save.")
                return redirect(_CLOCK_QR)
            cfg.save()
            messages.success(request, 'Clock-in QR saved. ' + (
                f'It now works only within {cfg.clock_radius_m} m of the school.' if cfg.qr_on_premises
                else 'It works from anywhere.'))
            return redirect(_CLOCK_QR)

        elif action == 'new_clock_qr':
            from idcards.models import ReceptionStation
            ReceptionStation.objects.filter(is_active=True).update(is_active=False)
            ReceptionStation.get_or_create_default(tenant)
            messages.success(request, 'A new clock-in QR is ready and the old one no longer works. '
                                      'Download or print the new one and replace the poster.')
            return redirect(_CLOCK_QR)

        # ── Result customization: head teacher signature ───────────────
        elif action == 'save_signature':
            if request.FILES.get('signature'):
                sig = HeadTeacherSignature.objects.first()
                if sig:
                    sig.signature = request.FILES['signature']
                    sig.save(update_fields=['signature'])
                else:
                    HeadTeacherSignature.objects.create(
                        tenant=tenant, signature=request.FILES['signature'])
                messages.success(request, "Signature updated.")
            else:
                messages.error(request, "Please choose an image to upload.")
            return redirect('school_settings:home')

        # ── Result customization: grading scale ─────────────────────────
        elif action == 'add_grade':
            grade       = request.POST.get('grade', '').strip().upper()
            min_score   = request.POST.get('min_score', '').strip()
            description = request.POST.get('description', '').strip()
            if not grade or not min_score:
                messages.error(request, "Grade and minimum score are required.")
            else:
                try:
                    Grading.objects.create(
                        tenant=tenant, grade=grade, campus=None,
                        min_score=min_score, description=description,
                    )
                    messages.success(request, f"Grade '{grade}' added.")
                except (IntegrityError, ValueError):
                    messages.error(
                        request,
                        f"Couldn't add '{grade}' at {min_score}+ — check it isn't "
                        "a duplicate and the score is a valid number."
                    )
            return redirect('school_settings:home')

        elif action == 'delete_grade':
            Grading.objects.filter(pk=request.POST.get('grade_id'), campus__isnull=True).delete()
            from results.sections import forget
            forget()
            messages.success(request, "Grade removed.")
            return redirect('school_settings:home')

        # ── Subjects ─────────────────────────────────────────────────
        elif action == 'add_subject':
            name        = request.POST.get('name', '').strip()
            code        = request.POST.get('code', '').strip()
            description = request.POST.get('description', '').strip()
            if not name:
                messages.error(request, "Subject name is required.")
            else:
                try:
                    Subject.objects.create(
                        tenant=tenant, name=name,
                        code=code or None, description=description or None,
                    )
                    messages.success(request, f"Subject '{name}' added.")
                except IntegrityError:
                    messages.error(request, f"'{name}' is already a subject at your school.")
            return redirect('school_settings:home')

        elif action == 'delete_subject':
            from users.safeguards import subject_refusal
            subject = Subject.objects.filter(pk=request.POST.get('subject_id')).first()
            refusal = subject_refusal(subject) if subject else ''
            if refusal:                               # never erase scores by deleting their subject
                messages.error(request, refusal)
            elif subject:
                subject.delete()
                messages.success(request, "Subject removed.")
            return redirect('school_settings:home')

        # ── Skills & Behaviour ───────────────────────────────────────
        elif action == 'add_skill':
            name     = request.POST.get('skill_name', '').strip()
            category = request.POST.get('category', '').strip()
            if not name or category not in ('skill', 'behaviour'):
                messages.error(request, "Name and category are required.")
            else:
                try:
                    Skill.objects.create(tenant=tenant, name=name, category=category, campus=None)
                    messages.success(request, f"'{name}' added.")
                except IntegrityError:
                    messages.error(request, f"'{name}' already exists.")
            return redirect('school_settings:home')

        elif action == 'delete_skill':
            Skill.objects.filter(pk=request.POST.get('skill_id'), campus__isnull=True).delete()
            messages.success(request, "Removed.")
            return redirect('school_settings:home')

        # ── Result Sheet Layout ─────────────────────────────────────────
        elif action == 'save_result_layout':
            rs, _ = ResultSheetSettings.objects.get_or_create(tenant=tenant, campus=None)
            theme = request.POST.get('theme', '').strip()
            if theme in dict(ResultSheetSettings.THEME_CHOICES):
                rs.theme = theme
            rs.show_ca_breakdown      = 'show_ca_breakdown' in request.POST
            rs.show_class_average     = 'show_class_average' in request.POST
            rs.show_position          = 'show_position' in request.POST
            rs.show_subject_position  = 'show_subject_position' in request.POST
            rs.show_skills_section    = 'show_skills_section' in request.POST
            rs.show_behaviour_section = 'show_behaviour_section' in request.POST
            rs.footer_note            = request.POST.get('footer_note', '').strip()
            rs.save()
            messages.success(request, "Result sheet layout updated.")
            return redirect('school_settings:home')

    grading_scale = Grading.objects.filter(campus__isnull=True).order_by('-min_score')     # the school's own
    signature     = HeadTeacherSignature.objects.first()
    subjects      = Subject.objects.all().order_by('name')
    skills        = Skill.objects.filter(category='skill', campus__isnull=True).order_by('name')
    behaviours    = Skill.objects.filter(category='behaviour', campus__isnull=True).order_by('name')
    result_settings, _ = ResultSheetSettings.objects.get_or_create(tenant=tenant, campus=None)
    from idcards.models import ReceptionStation
    from safety.services import settings_for
    from saas_admin.models import LandingSlide
    from saas_admin.services import SLIDE_LIMIT, WHY_CARDS, landing_content, school_numbers
    landing = landing_content(tenant)

    return render(request, 'tenants/school/settings.html', {
        'tenant':          tenant,
        'grading_scale':   grading_scale,
        'signature':       signature,
        'subjects':        subjects,
        'skills':          skills,
        'behaviours':      behaviours,
        'result_settings': result_settings,
        'theme_choices':   ResultSheetSettings.THEME_CHOICES,
        'station':         ReceptionStation.get_or_create_default(tenant),
        'slides':          LandingSlide.objects.filter(tenant=tenant),
        'hero':            landing,
        'about_photos':    [(n, landing['about'][f'photo{n}'], landing['about'][f'own_photo{n}']) for n in (1, 2)],
        'numbers':         school_numbers(tenant),
        'why_cards':       [{'n': n, 'title': title, 'pic': landing.get('why_icons', {}).get(n)}
                            for n, title in enumerate(WHY_CARDS, start=1)],
        'slide_limit':     SLIDE_LIMIT,
        'safety':          settings_for(tenant),
        'faces_ready':     _faces_ready(),
        **_handbook_context(tenant),
    })


def _faces_ready():
    from safety import faces
    return faces.available()


def _handbook_context(tenant):
    from hr.views_handbook import settings_context
    try:
        return settings_context(tenant)
    except Exception:                                   # noqa: BLE001 — the settings page must always open
        return {'handbook': None}