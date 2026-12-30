"""The school's 30th anniversary (1997 – 2027), shown across the portal until ANNIVERSARY_UNTIL.

Every page gets `anniversary` (None once it is over, or when ANNIVERSARY_UNTIL is empty): the home page, the
sign-in pages, the dashboards' top bar, the report cards and the emails use it, and /30-years/ is the page to share.
The artwork is in static/images/anniversary/: "dark" for the navy pages, "light" for paper and emails.
"""
from datetime import date

from django.conf import settings
from django.shortcuts import redirect, render
from django.templatetags.static import static
from django.utils import timezone

CELEBRATION = {
    'years': 30,
    'since': 1997,
    'to': 2027,
    'title': 'Celebrating 30 Years of Excellence',
    'tagline': 'Shaping minds, building character and inspiring greatness.',
    'motto': 'First Among Equals since 1997',
    'caption': ('Celebrating 30 Years of Excellence: Intercontinental Group of Schools, shaping minds, building '
                'character and inspiring greatness. First Among Equals since 1997.'),
    'pillars': [('lightbulb', 'Shaping minds'), ('shield-check', 'Building character'),
                ('stars', 'Inspiring greatness')],
}


def current(today=None):
    """The celebration while it runs, else None."""
    until = (getattr(settings, 'ANNIVERSARY_UNTIL', '') or '').strip()
    if not until:
        return None
    try:
        last = date.fromisoformat(until)
    except ValueError:
        return None
    return CELEBRATION if (today or timezone.localdate()) <= last else None


def context(request):
    return {'anniversary': current()}


def absolute(path):
    """A static file's full address, for emails (they are read away from the site)."""
    return settings.SITE_URL.rstrip('/') + static(path)


def email_band():
    """The anniversary line at the foot of every email, or '' once it is over."""
    a = current()
    if not a:
        return ''
    return (
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="max-width:600px;margin:18px auto 0;border-collapse:collapse;font-family:Arial,Helvetica,sans-serif">'
        '<tr><td align="center" style="padding:16px 18px;background:#fffbeb;border:1px solid #f4d21f;border-radius:12px">'
        f'<img src="{absolute("images/anniversary/30-light-240.png")}" width="150" alt="30th Anniversary, '
        f'{a["since"]} to {a["to"]}" style="display:block;margin:0 auto 8px;border:0;height:auto">'
        f'<div style="font-size:15px;font-weight:bold;color:#1d1450">{a["title"]}</div>'
        f'<div style="font-size:12px;color:#5b5675;margin-top:3px">{a["tagline"]} {a["motto"]}.</div>'
        '</td></tr></table>')


def with_band(html):
    """Add the anniversary line to an HTML email, before </body> when there is one."""
    band = email_band()
    if not band or not html or 'data-anniversary' in html:
        return html
    band = band.replace('<table ', '<table data-anniversary="1" ', 1)
    low = html.lower()
    at = low.rfind('</body>')
    return html[:at] + band + html[at:] if at != -1 else html + band


def page(request):
    """/30-years/: the celebration, to share."""
    a = current()
    if not a:
        return redirect('users:home')
    from saas_admin.services import landing_content
    from users.views import _landing_facts
    facts = _landing_facts(getattr(request, 'tenant', None))
    return render(request, 'anniversary/page.html', {
        'home': landing_content(getattr(request, 'tenant', None)),
        'stats': facts['stats'], 'admissions_open': facts['admissions_open'],
        'share_url': request.build_absolute_uri(request.path),
        'share_image': request.build_absolute_uri(static('images/anniversary/30-share.jpg')),
    })
