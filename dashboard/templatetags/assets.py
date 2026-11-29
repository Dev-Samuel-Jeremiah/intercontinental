"""
{% asset 'css/portal.css' %} → /static/css/portal.css?v=1a2b3c4d

The browser keeps static files for 30 days (nginx); the ?v= part is the file's fingerprint, so a changed file is
fetched again straight after a deploy while an unchanged one comes from the browser's cache — pages carry only
their own content, not the sidebar's styles and scripts every time.
"""
import hashlib
from functools import lru_cache

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@lru_cache(maxsize=64)
def _fingerprint(path):
    found = finders.find(path)
    if not found:
        return ''
    with open(found, 'rb') as fh:
        return hashlib.md5(fh.read()).hexdigest()[:10]


@register.simple_tag
def asset(path):
    v = _fingerprint(path)
    return static(path) + (f'?v={v}' if v else '')
