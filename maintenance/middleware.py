"""While maintenance mode is on, everyone except super admins gets the maintenance page (HTTP 503).
The Django admin stays open so a superuser can sign in and turn it off; static files, media and
the health check stay open too."""
from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render

from . import services


def _open_paths():
    admin = '/' + settings.ADMIN_URL.strip('/') + '/'
    return (admin, settings.STATIC_URL if settings.STATIC_URL.startswith('/') else '/' + settings.STATIC_URL,
            settings.MEDIA_URL if settings.MEDIA_URL.startswith('/') else '/' + settings.MEDIA_URL,
            '/healthz/', '/favicon.ico', '/robots.txt')


class MaintenanceModeMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not services.is_on():
            return self.get_response(request)
        if not self._let_through(request):
            return self._page(request)
        response = self.get_response(request)
        if services.is_super_admin(getattr(request, 'user', None)):
            self._remind(request, response)
        return response

    @staticmethod
    def _let_through(request):
        if services.is_super_admin(getattr(request, 'user', None)):
            return True
        return request.path_info.startswith(_open_paths())

    @staticmethod
    def _remind(request, response):
        """A small badge on the site's pages, so the super admin remembers the site is closed to others."""
        if request.path_info.startswith(_open_paths()) or getattr(response, 'streaming', False) \
                or response.status_code != 200 or 'text/html' not in response.get('Content-Type', ''):
            return
        from django.urls import reverse
        badge = ('<a href="%s" style="position:fixed;left:16px;bottom:16px;z-index:2147483000;display:inline-flex;'
                 'align-items:center;gap:8px;padding:9px 14px;border-radius:999px;background:#d9534f;color:#fff;'
                 'font:700 13px/1.2 system-ui,sans-serif;text-decoration:none;box-shadow:0 8px 20px -6px rgba(0,0,0,.5)">'
                 '&#9881; Maintenance mode is ON: only super admins can see the site</a>') % reverse('admin:index')
        content = response.content
        at = content.rfind(b'</body>')
        if at != -1:
            response.content = content[:at] + badge.encode() + content[at:]
            if response.has_header('Content-Length'):
                response['Content-Length'] = str(len(response.content))

    @staticmethod
    def _page(request):
        m = services.current()
        wants_json = (request.headers.get('x-requested-with') in ('XMLHttpRequest', 'fetch')
                      or 'application/json' in request.headers.get('Accept', ''))
        if wants_json:
            response = JsonResponse({'ok': False, 'maintenance': True, 'message': m.message}, status=503)
        else:
            response = render(request, 'maintenance/page.html', {'m': m}, status=503)
        response['Retry-After'] = '600'
        response['Cache-Control'] = 'no-store'
        return response
