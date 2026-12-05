"""
saas_admin/services.py
──────────────────────
School-level tools that came from the old platform layer: branding, the in-app
help centre and tours, notices, data export, nightly backups and restore, and
sections (stored as campuses: Nursery & Primary, Secondary, Darun).

The SaaS parts — sign-up, plans, billing, coupons, agents, add-ons, custom
domains, support tickets to the vendor, impersonation and offboarding — have
been removed from this dedicated installation.
"""
import io
import json
import logging
import re
import zipfile
from datetime import date

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.html import escape

from tenants.models import Tenant

from .models import Article, Backup, Branding, Campus, DataExport, Notice, Tour, TourSeen

log = logging.getLogger(__name__)


class PlatformError(ValueError):
    pass


def is_platform(user):
    """Server administrators: superusers with no school record (created with createsuperuser)."""
    return bool(getattr(user, 'is_authenticated', False) and user.is_superuser and not user.tenant_id)


def _email(to, subject, html):
    from communications.services import send_email
    return send_email(to, subject, html)


def platform_emails():
    """Who gets technical and security alerts: ADMIN_EMAIL, IT_ALERT_EMAILS and server administrators."""
    from users.models import User
    raw = getattr(settings, 'IT_ALERT_EMAILS', '') or getattr(settings, 'PLATFORM_SUPPORT_EMAILS', '')
    extra = [e.strip() for e in raw.split(',') if e.strip()] if isinstance(raw, str) else []
    extra += [email for _name, email in getattr(settings, 'ADMINS', []) if email]
    staff = list(User.objects.filter(is_superuser=True, tenant__isnull=True, is_active=True).exclude(email='')
                 .values_list('email', flat=True))
    return sorted(set(extra + staff))


def school_admin_emails(tenant):
    from hr.services import admins_emails
    out = set(admins_emails(tenant))
    if tenant.owner_email:
        out.add(tenant.owner_email)
    return sorted(out)


# ─────────────────────────────────────────────────────────────────────────────
# Branding
# ─────────────────────────────────────────────────────────────────────────────

HEX = re.compile(r'^#[0-9a-fA-F]{6}$')


def save_branding(tenant, data, favicon=None):
    b, _ = Branding.objects.get_or_create(tenant=tenant)
    for f in ('primary', 'accent'):
        v = (data.get(f) or '').strip()
        if v and not HEX.match(v):
            raise PlatformError('Colours must look like #1f6feb.')
        setattr(b, f, v)
    b.brand_name = (data.get('brand_name') or '').strip()[:80]
    b.login_message = (data.get('login_message') or '').strip()[:255]
    b.email_from_name = (data.get('email_from_name') or '').strip()[:80]
    b.hide_powered_by = True
    if favicon:
        b.favicon = favicon
    b.save()
    return b


# ─────────────────────────────────────────────────────────────────────────────
# The public home page: hero background (picture or video) and campus photos
# ─────────────────────────────────────────────────────────────────────────────

LANDING_PHOTO_DEFAULTS = [
    ('images/landing/gallery-lab.jpg', 'Academics', 'Science & innovation'),
    ('images/landing/gallery-makerspace.jpg', 'Hi-Tech Academy', 'The MakerSpace'),
    ('images/landing/gallery-sports.jpg', 'Sports', 'Pitches & courts'),
]
# Intercontinental Schools, Government House (Tarauni), Kano — the secondary school as mapped on OpenStreetMap
DEFAULT_MAP_LOCATION = '11.978936,8.553712'
IMAGE_LIMIT = 5 * 1024 * 1024
VIDEO_LIMIT = 20 * 1024 * 1024        # nginx accepts uploads up to 20 MB on this page


def _check_image(upload, what):
    import os
    from PIL import Image, UnidentifiedImageError
    if os.path.splitext(upload.name)[1].lower() not in ('.jpg', '.jpeg', '.png', '.webp'):
        raise PlatformError(f'{what}: use a JPG, PNG or WebP picture.')
    if upload.size > IMAGE_LIMIT:
        raise PlatformError(f'{what}: the picture must be smaller than 5 MB.')
    try:
        Image.open(upload).verify()
    except (UnidentifiedImageError, OSError, SyntaxError):
        raise PlatformError(f'{what}: that file is not a picture we can read.')
    upload.seek(0)


def _check_video(upload):
    import os
    ext = os.path.splitext(upload.name)[1].lower()
    if ext not in ('.mp4', '.webm'):
        raise PlatformError('Background video: use an MP4 or WebM file.')
    if upload.size > VIDEO_LIMIT:
        raise PlatformError('Background video: it must be smaller than 20 MB — a short, silent clip of 10–20 seconds is best.')
    head = upload.read(16)
    upload.seek(0)
    if not ((ext == '.mp4' and head[4:8] == b'ftyp') or (ext == '.webm' and head[:4] == b'\x1a\x45\xdf\xa3')):
        raise PlatformError('Background video: that file is not a real MP4 or WebM video.')


def _replace(obj, field, upload):
    old = getattr(obj, field)
    if old:
        old.delete(save=False)
    setattr(obj, field, upload)


def save_landing(tenant, data, files):
    """Save the home-page settings from the Branding page. Raises PlatformError with a plain message."""
    from .models import LandingPage
    page, _ = LandingPage.objects.get_or_create(tenant=tenant)
    uploads = {name: files.get(name) for name in ('hero_image', 'hero_video', 'photo1', 'photo2', 'photo3')}
    names = {'hero_image': 'Background picture', 'photo1': 'Campus photo 1', 'photo2': 'Campus photo 2',
             'photo3': 'Campus photo 3'}
    for name, upload in uploads.items():                   # check everything before changing anything
        if upload:
            _check_video(upload) if name == 'hero_video' else _check_image(upload, names[name])
    for name, upload in uploads.items():
        if upload:
            _replace(page, name, upload)
        elif data.get(f'remove_{name}') and getattr(page, name):
            _replace(page, name, None)
    page.use_video = bool(data.get('use_video')) and bool(page.hero_video)
    if 'map_location' in data:
        page.map_location = (data.get('map_location') or '').strip()[:200]
    for n in (1, 2, 3):
        setattr(page, f'photo{n}_label', (data.get(f'photo{n}_label') or '').strip()[:40])
        setattr(page, f'photo{n}_title', (data.get(f'photo{n}_title') or '').strip()[:60])
    page.save()
    return page


SLIDE_LIMIT = 400
SLIDE_WIDTH = 1920          # the full photo, shown when a card is opened
CARD_WIDTH = 720            # the card on the home page


def _slide_files(upload):
    """(full photo, card copy): turned the right way up, no wider than 1920 / 720 px, saved as JPEG."""
    import io
    import os
    from django.core.files.base import ContentFile
    from PIL import Image, ImageOps
    upload.seek(0)
    img = ImageOps.exif_transpose(Image.open(upload))
    if img.mode not in ('RGB', 'L'):
        img = img.convert('RGB')
    name = os.path.splitext(os.path.basename(upload.name))[0][:60] or 'photo'
    out = []
    for width, quality in ((SLIDE_WIDTH, 84), (CARD_WIDTH, 80)):
        copy = img if img.width <= width else img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)
        buf = io.BytesIO()
        copy.save(buf, 'JPEG', quality=quality, optimize=True, progressive=True)
        out.append(ContentFile(buf.getvalue(), name=f'{name}.jpg'))
    return out


def add_slides(tenant, uploads):
    """Add photos to the home-page carousel. A file that is not a usable picture is skipped and named.
    Returns (added, skipped) where skipped is a list of plain reasons."""
    from django.db.models import Max
    from .models import LandingSlide
    uploads = [u for u in uploads if u]
    if not uploads:
        raise PlatformError('Choose one or more photos to add.')
    have = LandingSlide.objects.filter(tenant=tenant).count()
    if have >= SLIDE_LIMIT:
        raise PlatformError(f'The carousel already holds {SLIDE_LIMIT} photos, the most it can. Delete some first.')
    room = SLIDE_LIMIT - have
    skipped = [f'{u.name}: over the limit of {SLIDE_LIMIT} photos' for u in uploads[room:]]
    order = (LandingSlide.objects.filter(tenant=tenant).aggregate(m=Max('order'))['m'] or 0) + 1
    added = []
    for upload in uploads[:room]:
        try:
            _check_image(upload, upload.name)
            full, card = _slide_files(upload)
        except PlatformError as problem:
            skipped.append(str(problem))
            continue
        except Exception:
            skipped.append(f'{upload.name}: that file is not a picture we can read.')
            continue
        added.append(LandingSlide.objects.create(tenant=tenant, image=full, thumb=card, order=order))
        order += 1
    return added, skipped


def bulk_slides(tenant, ids, op):
    """Hide, show or delete many photos at once."""
    from .models import LandingSlide
    slides = LandingSlide.objects.filter(tenant=tenant, pk__in=[i for i in ids if str(i).isdigit()])
    n = slides.count()
    if not n:
        raise PlatformError('Tick the photos first.')
    if op == 'delete':
        for s in slides:
            s.image.delete(save=False)
            if s.thumb:
                s.thumb.delete(save=False)
        slides.delete()
    elif op in ('hide', 'show'):
        slides.update(active=op == 'show')
    else:
        raise PlatformError('Choose what to do with the ticked photos.')
    return n


def save_slides(tenant, data):
    """Titles, captions, order and show/hide for every slide, from one form."""
    from .models import LandingSlide
    for slide in LandingSlide.objects.filter(tenant=tenant):
        k = str(slide.pk)
        if f'title_{k}' not in data:
            continue
        slide.title = (data.get(f'title_{k}') or '').strip()[:80]
        slide.caption = (data.get(f'caption_{k}') or '').strip()[:160]
        slide.active = bool(data.get(f'active_{k}'))
        try:
            slide.order = max(0, min(999, int(data.get(f'order_{k}') or slide.order)))
        except ValueError:
            pass
        slide.save()


def move_slide(tenant, pk, step):
    """Swap a slide with its neighbour (step -1 = earlier, +1 = later), then number them 1, 2, 3…"""
    from .models import LandingSlide
    slides = list(LandingSlide.objects.filter(tenant=tenant))
    i = next((n for n, s in enumerate(slides) if s.pk == pk), None)
    if i is not None and 0 <= i + step < len(slides):
        slides[i], slides[i + step] = slides[i + step], slides[i]
    for n, s in enumerate(slides, start=1):
        if s.order != n:
            s.order = n
            s.save(update_fields=['order'])


def delete_slide(tenant, pk):
    from .models import LandingSlide
    slide = LandingSlide.objects.filter(tenant=tenant, pk=pk).first()
    if slide is None:
        raise PlatformError('That photo has already been removed.')
    slide.image.delete(save=False)
    if slide.thumb:
        slide.thumb.delete(save=False)
    slide.delete()


HERO_DEFAULTS = {
    'eyebrow': 'Welcome to',
    'title': 'Intercontinental *Schools* Kano',
    'text': 'From their first steps in early years to their final exams in secondary school, every child at '
            'Intercontinental learns from dedicated teachers, grows in faith and character, and leaves ready to lead.',
}


def hero_title_html(title):
    """The headline with *starred* words in gold italics; everything else is shown as plain text."""
    from django.utils.html import escape
    from django.utils.safestring import mark_safe
    return mark_safe(re.sub(r'\*([^*\n]+)\*', r'<em>\1</em>', escape(title)))


def save_hero_text(tenant, data):
    """The welcome line, headline and paragraph at the top of the home page."""
    from .models import LandingPage
    title = ' '.join((data.get('hero_title') or '').split())
    if not title.replace('*', '').strip():
        raise PlatformError('Give the home page a headline, e.g. "Intercontinental *Schools* Kano".')
    if title.count('*') % 2:
        raise PlatformError('The headline has an odd number of * stars: put one before and one after the gold words.')
    page, _ = LandingPage.objects.get_or_create(tenant=tenant)
    page.hero_eyebrow = ' '.join((data.get('hero_eyebrow') or '').split())[:60]
    page.hero_title = title[:120]
    page.hero_text = (data.get('hero_text') or '').strip()[:500]
    page.save(update_fields=['hero_eyebrow', 'hero_title', 'hero_text', 'updated_at'])
    return page


WHY_DEFAULTS = {
    'eyebrow': 'Why parents choose us',
    'title': 'The Intercontinental *difference*',
    'text': 'Everything a child needs to grow in knowledge, faith and character, in one school.',
}


WHY_TEXT_LENGTH = 1000


def save_why_heading(tenant, data):
    """The heading of the "Why parents choose us" section: small line, headline (*stars* for gold words) and
    the sentence under it. Empty boxes keep the built-in wording."""
    from .models import LandingPage
    title = ' '.join((data.get('why_title') or '').split())
    if title.count('*') % 2:
        raise PlatformError('The headline has an odd number of * stars: put one before and one after the gold words.')
    page, _ = LandingPage.objects.get_or_create(tenant=tenant)
    page.why_eyebrow = ' '.join((data.get('why_eyebrow') or '').split())[:60]
    page.why_title = title[:120]
    text = ' '.join((data.get('why_text') or '').split())
    if len(text) > WHY_TEXT_LENGTH:
        raise PlatformError(f'The sentence under the headline can have up to {WHY_TEXT_LENGTH} characters '
                            f'(this one has {len(text)}). Nothing was cut: shorten it a little and save again.')
    page.why_text = text
    page.save(update_fields=['why_eyebrow', 'why_title', 'why_text', 'updated_at'])
    return page


ABOUT_DEFAULTS = {
    'eyebrow': 'About the school',
    'title': 'Room to learn, *grow and lead*',
    'text': 'A calm campus set apart from the city, with the facilities pupils need to discover what they are '
            'capable of — in the classroom, the lab and on the sports field.',
    'points': ['Dedicated teachers who know every child by name', 'English, Arabic and French throughout the school',
               'Results, attendance and fees online for every family'],
    'badge_title': 'Four wings',
    'badge_text': 'One standard of excellence',
}
ABOUT_POINTS_MAX = 6
ABOUT_POINT_LENGTH = 300


def save_about(tenant, data, files):
    """The About section: label, headline (*stars* for gold words), paragraph, up to six points, the badge and
    the two collage photos. Empty text keeps the built-in wording; a removed photo brings the built-in one back."""
    from .models import LandingPage
    title = ' '.join((data.get('about_title') or '').split())
    if title.count('*') % 2:
        raise PlatformError('The headline has an odd number of * stars: put one before and one after the gold words.')
    # A tick, bullet or dash typed at the start is left out: the page draws its own tick
    points = [' '.join(re.sub(r'^\s*[✓✔☑•·▪●*\-–—]+\s*', '', p).split()) for p in (data.get('about_points') or '').splitlines()]
    points = [p for p in points if p]
    if len(points) > ABOUT_POINTS_MAX:
        raise PlatformError(f'Keep it to {ABOUT_POINTS_MAX} points or fewer, so the section stays easy to read.')
    if any(len(p) > ABOUT_POINT_LENGTH for p in points):
        raise PlatformError(f'Each point can have up to {ABOUT_POINT_LENGTH} characters.')
    uploads = {n: files.get(f'about_photo{n}') for n in (1, 2)}
    for n, upload in uploads.items():                      # check every photo before changing anything
        if upload:
            _check_image(upload, f'About photo {n}')
    page, _ = LandingPage.objects.get_or_create(tenant=tenant)
    page.about_eyebrow = ' '.join((data.get('about_eyebrow') or '').split())[:60]
    page.about_title = title[:120]
    page.about_text = (data.get('about_text') or '').strip()[:700]
    page.about_points = '\n'.join(points)
    page.about_badge_title = ' '.join((data.get('about_badge_title') or '').split())[:40]
    page.about_badge_text = ' '.join((data.get('about_badge_text') or '').split())[:80]
    for n, upload in uploads.items():
        field = f'about_photo{n}'
        if upload:
            _replace(page, field, _slide_files(upload)[0])
        elif data.get(f'remove_about_photo{n}') and getattr(page, field):
            _replace(page, field, None)
    page.save()
    return page


SOCIAL = [('facebook', 'Facebook', 'facebook.com'), ('instagram', 'Instagram', 'instagram.com'),
          ('tiktok', 'TikTok', 'tiktok.com')]


def _social_url(name, label, site, raw):
    """A full link to the school's page: accepts the address, or just the name (with or without @)."""
    from django.core.exceptions import ValidationError
    from django.core.validators import URLValidator
    raw = (raw or '').strip()
    if not raw:
        return ''
    if raw.startswith('@') or ('/' not in raw and '.' not in raw):
        handle = raw.lstrip('@')
        raw = f'https://www.{site}/@{handle}' if name == 'tiktok' else f'https://www.{site}/{handle}'
    if not raw.startswith(('http://', 'https://')):
        raw = 'https://' + raw
    try:
        URLValidator(schemes=['http', 'https'])(raw)
    except ValidationError:
        raise PlatformError(f'{label}: that is not a web address. Paste the link to the school\'s page.')
    host = raw.split('://', 1)[1].split('/', 1)[0].lower()
    if not (host == site or host.endswith('.' + site) or (name == 'facebook' and host.endswith('fb.com'))):
        raise PlatformError(f'{label}: the link should be on {site}.')
    return raw[:200]


def _community_url(raw):
    """The invite link of the school's WhatsApp community, group or channel."""
    from django.core.exceptions import ValidationError
    from django.core.validators import URLValidator
    raw = (raw or '').strip()
    if not raw:
        return ''
    if not raw.startswith(('http://', 'https://')):
        raw = 'https://' + raw
    try:
        URLValidator(schemes=['http', 'https'])(raw)
    except ValidationError:
        raise PlatformError('WhatsApp community: that is not a web address. Paste the invite link from WhatsApp.')
    host = raw.split('://', 1)[1].split('/', 1)[0].lower()
    if host not in ('chat.whatsapp.com', 'whatsapp.com', 'www.whatsapp.com', 'wa.me'):
        raise PlatformError('WhatsApp community: paste the invite link from WhatsApp, '
                            'e.g. https://chat.whatsapp.com/AbCdEf123.')
    return 'https://' + raw.split('://', 1)[1][:190]


def save_social(tenant, data):
    from .models import LandingPage
    links = {name: _social_url(name, label, site, data.get(name)) for name, label, site in SOCIAL}
    community = _community_url(data.get('whatsapp_community')) if 'whatsapp_community' in data else None
    page, _ = LandingPage.objects.get_or_create(tenant=tenant)
    for name, url in links.items():
        setattr(page, f'{name}_url', url)
    fields = [f'{n}_url' for n, _, _ in SOCIAL] + ['updated_at']
    if community is not None:
        page.whatsapp_community_url = community
        fields.append('whatsapp_community_url')
    page.save(update_fields=fields)
    return page


NUMBER_CARDS = [('students', 'Students', 'learning with us this session'),
                ('teachers', 'Teachers', 'dedicated to every child'),
                ('classes', 'Classes', 'kept small on purpose'),
                ('sections', 'Sections', 'one standard across them all')]


def school_numbers(tenant):
    """The Numbers that speak cards: the live count from the records, the school's own number if it set
    one (with a + after it if wanted, e.g. 900+), and whether the card is shown.
    [{key, label, note, live, number, own, plus, typed, show}]"""
    from users.models import ENROLLED_STATUSES, Class, Staff, Student
    from .models import Campus, LandingPage
    live = {
        'students': Student.objects.filter(tenant=tenant, status__in=ENROLLED_STATUSES).count(),
        'teachers': Staff.objects.filter(tenant=tenant, role__in=Staff.TEACHERS, user__is_active=True).count(),
        'classes': Class.objects.filter(tenant=tenant).count(),
        'sections': Campus.objects.filter(tenant=tenant, active=True).count(),
    }
    page = LandingPage.objects.filter(tenant=tenant).first()
    saved = (page.numbers if page else None) or {}
    out = []
    for key, label, note in NUMBER_CARDS:
        cfg = saved.get(key) or {}
        own = cfg.get('number')
        plus = '+' if own is not None and cfg.get('plus') else ''
        out.append({'key': key, 'label': label, 'note': note, 'live': live[key], 'own': own, 'plus': plus,
                    'typed': f'{own:,}{plus}' if own is not None else '',
                    'number': own if own is not None else live[key], 'show': cfg.get('show', True)})
    return out


def save_numbers(tenant, data):
    """Show or hide each card, and an optional number of the school's own (empty = count from the records)."""
    from .models import LandingPage
    numbers = {}
    for key, label, _ in NUMBER_CARDS:
        raw = (data.get(f'number_{key}') or '').replace(',', '').replace(' ', '').strip()
        plus = raw.endswith('+')
        raw = raw.rstrip('+')
        own = None
        if raw:
            if not raw.isdigit() or int(raw) > 1_000_000:
                raise PlatformError(f'{label}: type a whole number such as 900 or 900+, or leave it empty to count '
                                    f'from the records.')
            own = int(raw)
        numbers[key] = {'show': bool(data.get(f'show_{key}')), 'number': own, 'plus': plus and own is not None}
    page, _ = LandingPage.objects.get_or_create(tenant=tenant)
    page.numbers = numbers
    page.save(update_fields=['numbers', 'updated_at'])
    return page


WHY_CARDS = ['Early Years & Preschool', 'Primary & Secondary Education', 'Darunnoor Islamiyya',
             'HI-Tech Academy', 'STEM & Innovation', 'Bus Service']
WHY_ICON_SIDE = 256


def _icon_file(upload):
    """A square-ish web-sized PNG (keeps a transparent background), turned the right way up."""
    import io
    import os
    from django.core.files.base import ContentFile
    from PIL import Image, ImageOps
    upload.seek(0)
    img = ImageOps.exif_transpose(Image.open(upload))
    img = img.convert('RGBA') if img.mode in ('P', 'LA', 'RGBA') else img.convert('RGB')
    img.thumbnail((WHY_ICON_SIDE, WHY_ICON_SIDE), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, 'PNG', optimize=True)
    name = os.path.splitext(os.path.basename(upload.name))[0][:40] or 'icon'
    return ContentFile(out.getvalue(), name=f'{name}.png')


def set_why_icon(tenant, n, upload):
    """Put a picture in card n (1–6) of Why parents choose us; None removes it (the icon comes back)."""
    from .models import LandingPage
    if n not in range(1, len(WHY_CARDS) + 1):
        raise PlatformError('Choose one of the six cards.')
    page, _ = LandingPage.objects.get_or_create(tenant=tenant)
    field = f'why_icon{n}'
    if upload is None:
        if not getattr(page, field):
            raise PlatformError('That card already shows its built-in icon.')
        _replace(page, field, None)
    else:
        _check_image(upload, WHY_CARDS[n - 1])
        _replace(page, field, _icon_file(upload))
    page.save()
    return page


def landing_content(tenant):
    """What the home page shows, with the built-in pictures wherever nothing was uploaded."""
    from django.templatetags.static import static
    from .models import LandingPage
    page = LandingPage.objects.filter(tenant=tenant).first() if tenant else None
    hero_image = page.hero_image.url if page and page.hero_image else static('images/landing/campus.jpg')
    video = page.hero_video.url if page and page.use_video and page.hero_video else ''
    photos = []
    for n, (default, label, title) in enumerate(LANDING_PHOTO_DEFAULTS, start=1):
        img = getattr(page, f'photo{n}') if page else None
        photos.append({'url': img.url if img else static(default),
                       'label': (getattr(page, f'photo{n}_label') if page else '') or label,
                       'title': (getattr(page, f'photo{n}_title') if page else '') or title})
    from urllib.parse import quote
    where = (page.map_location if page and page.map_location else '') or DEFAULT_MAP_LOCATION
    q = quote(where)
    from types import SimpleNamespace
    from .models import LandingSlide
    slides = list(LandingSlide.objects.filter(tenant=tenant, active=True)) if tenant else []
    if not slides:          # until the school adds its own, the carousel shows the home page's own pictures
        slides = [SimpleNamespace(image=SimpleNamespace(url=url), card_url=url, title=title, caption=caption)
                  for url, title, caption in [(hero_image, 'Our campus', 'A calm place to learn, set apart from the city')] +
                  [(p['url'], p['title'], p['label']) for p in photos]]
    hero_photos = [hero_image] + [s.image.url for s in slides if s.image.url != hero_image][:5]
    return {'hero_image': hero_image, 'hero_video': video, 'photos': photos, 'page': page, 'slides': slides,
            'hero_photos': hero_photos,
            'about': {
                'eyebrow': (page.about_eyebrow if page else '') or ABOUT_DEFAULTS['eyebrow'],
                'title': hero_title_html((page.about_title if page else '') or ABOUT_DEFAULTS['title']),
                'title_raw': (page.about_title if page else '') or ABOUT_DEFAULTS['title'],
                'text': (page.about_text if page else '') or ABOUT_DEFAULTS['text'],
                'points': ([re.sub(r'^\s*[✓✔☑•·▪●*\-–—]+\s*', '', p) for p in page.about_points.splitlines() if p.strip()]
                           if page and page.about_points else ABOUT_DEFAULTS['points']),
                'points_text': '\n'.join([p for p in page.about_points.splitlines() if p.strip()]
                                         if page and page.about_points else ABOUT_DEFAULTS['points']),
                'badge_title': (page.about_badge_title if page else '') or ABOUT_DEFAULTS['badge_title'],
                'badge_text': (page.about_badge_text if page else '') or ABOUT_DEFAULTS['badge_text'],
                'photo1': page.about_photo1.url if page and page.about_photo1 else photos[0]['url'],
                'photo2': page.about_photo2.url if page and page.about_photo2 else photos[2]['url'],
                'own_photo1': bool(page and page.about_photo1), 'own_photo2': bool(page and page.about_photo2),
            },
            'community': page.whatsapp_community_url if page else '',
            'why': {
                'eyebrow': (page.why_eyebrow if page else '') or WHY_DEFAULTS['eyebrow'],
                'title': hero_title_html((page.why_title if page else '') or WHY_DEFAULTS['title']),
                'title_raw': (page.why_title if page else '') or WHY_DEFAULTS['title'],
                'text': (page.why_text if page else '') or WHY_DEFAULTS['text'],
            },
            'social': [{'name': n, 'label': label, 'url': getattr(page, f'{n}_url')}
                       for n, label, _ in SOCIAL if page and getattr(page, f'{n}_url')],
            'hero_eyebrow': (page.hero_eyebrow if page else '') or HERO_DEFAULTS['eyebrow'],
            'hero_title': hero_title_html((page.hero_title if page else '') or HERO_DEFAULTS['title']),
            'hero_title_raw': (page.hero_title if page else '') or HERO_DEFAULTS['title'],
            'hero_text': (page.hero_text if page else '') or (tenant.motto if tenant and tenant.motto else '')
                         or HERO_DEFAULTS['text'],
            'why_icons': {n: getattr(page, f'why_icon{n}').url for n in range(1, len(WHY_CARDS) + 1)
                          if page and getattr(page, f'why_icon{n}')},
            'map_location': where,
            'map_embed': f'https://www.google.com/maps?q={q}&z=17&output=embed',
            'map_link': f'https://www.google.com/maps/dir/?api=1&destination={q}'}


# ─────────────────────────────────────────────────────────────────────────────
# Help centre, tours, notices, export, backup/restore
# ─────────────────────────────────────────────────────────────────────────────

def render_body(text):
    """Very small, safe formatter for help articles: ## headings, - bullets, blank-line paragraphs."""
    out, bullets = [], []

    def flush():
        if bullets:
            out.append('<ul>' + ''.join(f'<li>{escape(b)}</li>' for b in bullets) + '</ul>')
            bullets.clear()
    for block in re.split(r'\n\s*\n', (text or '').strip()):
        for line in block.splitlines():
            s = line.strip()
            if s.startswith('- '):
                bullets.append(s[2:])
                continue
            flush()
            if s.startswith('## '):
                out.append(f'<h3>{escape(s[3:])}</h3>')
            elif s:
                out.append(f'<p>{escape(s)}</p>')
        flush()
    return ''.join(out)


def search_articles(q='', module=''):
    qs = Article.objects.filter(published=True)
    if q:
        for word in q.split()[:6]:
            qs = qs.filter(Q(title__icontains=word) | Q(body__icontains=word) | Q(summary__icontains=word))
    if module:
        qs = qs.filter(module=module)
    return qs


def tour_for(user, path):
    if not getattr(user, 'is_authenticated', False):
        return None
    seen = TourSeen.objects.filter(user=user).values_list('tour_id', flat=True)
    aud = ['ALL']
    if getattr(user, 'is_student', False):
        aud.append('STUDENT')
    elif getattr(user, 'is_staff_user', False) or user.is_superuser:
        aud.append('STAFF')
        if user.is_superuser:
            aud.append('ADMIN')
    for t in Tour.objects.filter(active=True, audience__in=aud).exclude(pk__in=seen).order_by('-path_prefix'):
        if path.startswith(t.path_prefix):
            return t
    return None


def notices_for(user, tenant):
    if not getattr(user, 'is_authenticated', False) or tenant is None:
        return []
    now = timezone.now()
    qs = Notice.objects.filter(starts__lte=now).filter(Q(ends__isnull=True) | Q(ends__gte=now)) \
        .exclude(dismissals__user=user)
    out = []
    for n in qs:
        if n.audience == 'ADMINS' and not user.is_superuser:
            continue
        if n.audience == 'STAFF' and not (user.is_superuser or getattr(user, 'is_staff_user', False)):
            continue
        out.append(n)
    return out


# ─────────────────────────────────────────────────────────────────────────────
# F435 export, F436 backup/restore, offboarding
# ─────────────────────────────────────────────────────────────────────────────

def tenant_models():
    """Every installed model that carries a tenant FK (school data)."""
    from django.apps import apps
    out = []
    for m in apps.get_models():
        if m._meta.app_label in ('tenants', 'admin', 'sessions', 'contenttypes', 'auth'):
            continue
        if m._meta.app_label == 'saas_admin' and m._meta.label not in ('saas_admin.Campus', 'saas_admin.Branding'):
            continue
        if m._meta.label in ('security.UserSession',):      # live session keys never leave the server
            continue
        f = next((f for f in m._meta.fields if f.name == 'tenant'), None)
        if f is not None and getattr(f.related_model, '_meta', None) and f.related_model._meta.label == 'tenants.Tenant':
            out.append(m)
    return out


def _qs(model, tenant):
    return model._base_manager.filter(tenant=tenant)


def build_export(export):
    """A ZIP with one CSV per table of the school's data (files such as photos are not included)."""
    import csv
    from django.core.files.base import ContentFile
    tenant = export.tenant
    buf = io.BytesIO()
    counts = {}
    try:
        with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
            for m in tenant_models():
                qs = _qs(m, tenant)
                n = qs.count()
                if not n:
                    continue
                fields = [f for f in m._meta.concrete_fields
                          if f.name not in ('password', 'term_password', 'parent_term_password')]
                s = io.StringIO()
                w = csv.writer(s)
                w.writerow([f.attname for f in fields])
                for row in qs.values_list(*[f.attname for f in fields]).iterator():
                    w.writerow(['' if v is None else v for v in row])
                z.writestr(f'{m._meta.app_label}/{m.__name__}.csv', s.getvalue())
                counts[m._meta.label] = n
            z.writestr('README.txt', f'Data export for {tenant.name}, {timezone.now():%d %B %Y %-I:%M %p}.\n'
                                     f'One CSV file per table. Passwords are not included.\n')
        export.file.save(f'export-{tenant.subdomain}.zip', ContentFile(buf.getvalue()), save=False)
        export.size, export.tables, export.status = len(buf.getvalue()), counts, 'READY'
    except Exception as problem:
        log.exception('Export failed')
        export.status, export.error = 'FAILED', str(problem)[:255]
    export.finished_at = timezone.now()
    export.save()
    return export


def request_export(tenant, user):
    if DataExport.objects.filter(tenant=tenant, status='QUEUED').exists():
        raise PlatformError('An export is already being prepared.')
    ex = DataExport.objects.create(tenant=tenant, requested_by=user)
    from lms_project.tasks import run_in_background
    run_in_background(build_export, ex)
    return ex


def make_backup(tenant, kind='AUTO'):
    from django.core import serializers
    from django.core.files.base import ContentFile
    objs = []
    for m in tenant_models():
        objs.extend(_qs(m, tenant))
    from users.models import User
    users = list(User.objects.filter(tenant=tenant))
    data = serializers.serialize('json', users + objs)
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('backup.json', data)
    b = Backup(tenant=tenant, kind=kind, size=len(raw.getvalue()), rows=len(users) + len(objs))
    b.file.save(f'backup-{tenant.subdomain}-{timezone.now():%Y%m%d%H%M}.zip', ContentFile(raw.getvalue()), save=False)
    b.save()
    keep = Backup.objects.filter(tenant=tenant, kind='AUTO').order_by('-created_at')[14:]
    for old in keep:
        old.file.delete(save=False)
        old.delete()
    return b


def restore_backup(backup, dry_run=True):
    """
    Put back rows from a backup that no longer exist (e.g. records deleted by mistake). Rows still present are left
    untouched, so this never overwrites newer changes. Returns {'missing': n, 'restored': n, 'failed': n}.
    """
    from django.core import serializers
    with backup.file.open('rb') as fh, zipfile.ZipFile(fh) as z:
        data = z.read('backup.json').decode()
    missing, restored, failed = 0, 0, 0
    items = list(serializers.deserialize('json', data))
    for obj in items:
        model = type(obj.object)
        if model._base_manager.filter(pk=obj.object.pk).exists():
            continue
        missing += 1
        if dry_run:
            continue
        try:
            with transaction.atomic():
                obj.save()
            restored += 1
        except Exception:
            failed += 1
    if not dry_run:
        backup.restored_at = timezone.now()
        backup.restore_note = f'{restored} restored, {failed} failed'
        backup.save(update_fields=['restored_at', 'restore_note'])
    return {'missing': missing, 'restored': restored, 'failed': failed}


# ─────────────────────────────────────────────────────────────────────────────
# Sections (campus records): Nursery & Primary, Secondary, Darun
# ─────────────────────────────────────────────────────────────────────────────

def campus_summary(tenant):
    from users.models import ENROLLED_STATUSES, Student
    rows = []
    for c in Campus.objects.filter(tenant=tenant).prefetch_related('classes', 'staff'):
        ids = list(c.classes.values_list('pk', flat=True))
        rows.append({'campus': c, 'classes': len(ids), 'staff': c.staff.count(),
                     'students': Student._base_manager.filter(tenant=tenant, class_assigned_id__in=ids,
                                                              status__in=ENROLLED_STATUSES).count()})
    return rows


def campus_class_ids(request):
    """Class ids for the campus picked in the session (None = all campuses)."""
    from results.sections import section_class_ids
    mine = section_class_ids(request.user)
    if mine is not None:                      # a section's own head/staff: always their section
        return list(mine)
    cid = request.session.get('campus_id')
    if not cid:
        return None
    c = Campus.objects.filter(tenant=request.tenant, pk=cid).first()
    return list(c.classes.values_list('pk', flat=True)) if c else None


def assign_class(campus, cls):
    for other in cls.campuses.exclude(pk=campus.pk):
        other.classes.remove(cls)
    campus.classes.add(cls)


# ─────────────────────────────────────────────────────────────────────────────
# Nightly job
# ─────────────────────────────────────────────────────────────────────────────

def nightly():
    """A backup of the school's data (the last 14 nightly backups are kept)."""
    out = {'backups': 0}
    for t in Tenant.objects.all():
        try:
            make_backup(t)
            out['backups'] += 1
        except Exception:
            log.exception('Nightly backup failed for %s', t.name)
    return out


def date_or(raw, default=None):
    try:
        return date.fromisoformat(raw or '')
    except ValueError:
        return default


def to_json(v):
    return json.dumps(v, default=str)
