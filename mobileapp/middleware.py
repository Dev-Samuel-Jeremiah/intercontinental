"""
mobileapp/middleware.py
───────────────────────
MobileAppMiddleware — makes the portal behave well inside the Android / iPhone app.

The app is a native shell around this website, so every page, fix and new
feature released here appears in the app at once, with no store update.

For requests that come from the app (its User-Agent contains APP_USER_AGENT):
  * request.is_app is True (templates can use it too)
  * a signed-in person stays signed in between app launches for APP_SESSION_DAYS
    of inactivity, instead of being signed out whenever the phone closes the app
  * every HTML page gets /static/js/app-bridge.js, which wires up the phone's
    features: push notifications, the back button, downloads, links that
    should open outside the app, and the "please update" prompt

Requests from ordinary browsers are untouched.
"""
import hashlib
import re

from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static

_HEAD_CLOSE = re.compile(rb'</head\s*>', re.IGNORECASE)
_bridge_tag = {'value': None}


def bridge_tag():
    if _bridge_tag['value'] is None:
        # Versioned by content, so a new release reaches phones despite nginx's 30-day static cache.
        version = ''
        path = finders.find('js/app-bridge.js')
        if path:
            with open(path, 'rb') as fh:
                version = hashlib.sha1(fh.read()).hexdigest()[:10]
        src = static('js/app-bridge.js') + (f'?v={version}' if version else '')
        _bridge_tag['value'] = f'<script src="{src}" id="app-bridge" defer></script>'.encode()
    return _bridge_tag['value']


def is_app_request(request):
    token = getattr(settings, 'APP_USER_AGENT', '')
    return bool(token) and token in request.META.get('HTTP_USER_AGENT', '')


class MobileAppMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.is_app = is_app_request(request)
        response = self.get_response(request)
        if not request.is_app:
            return response
        self._keep_signed_in(request)
        self._inject_bridge(response)
        return response

    @staticmethod
    def _keep_signed_in(request):
        days = getattr(settings, 'APP_SESSION_DAYS', 0)
        user = getattr(request, 'user', None)
        session = getattr(request, 'session', None)
        if not days or session is None or not getattr(user, 'is_authenticated', False):
            return
        if session.get_expire_at_browser_close():
            session.set_expiry(int(days) * 86400)

    @staticmethod
    def _inject_bridge(response):
        if getattr(response, 'streaming', False) or response.status_code in (204, 304):
            return
        if 'text/html' not in response.get('Content-Type', ''):
            return
        if response.get('Content-Disposition', '').startswith('attachment'):
            return
        content = response.content
        if b'id="app-bridge"' in content:
            return
        content, n = _HEAD_CLOSE.subn(bridge_tag() + b'</head>', content, count=1)
        if n:
            response.content = content
            if response.has_header('Content-Length'):
                response['Content-Length'] = str(len(content))
