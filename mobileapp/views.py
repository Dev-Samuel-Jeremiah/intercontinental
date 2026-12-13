"""
mobileapp/views.py
──────────────────
The few pages the Android / iPhone app needs besides the portal itself.

  /app/               where the app opens: the welcome pages the first time, then the school's home page (as on
                      the website, where people tap Sign in), or straight to the dashboard when signed in
  /app/config/        what the app should know (minimum version, store links, push on/off)
  /app/device/        the app registers its push token here after sign-in
  /download/          the desktop app downloads (the "Get the app" section of the home page)
  /download/<kind>/   the current installer for that kind of computer (stable links to share)
"""
import json

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from . import desktop, push
from .models import AppDevice


WELCOMED = 'app_welcomed'          # set by the welcome pages once they have been seen on this phone


@never_cache
def start(request):
    if request.user.is_authenticated:
        return redirect('dashboard:router')
    if request.COOKIES.get(WELCOMED) == '1' and not request.GET.get('welcome'):
        return redirect('users:home')          # the school's home page, exactly like the website
    return render(request, 'mobileapp/start.html', {
        'phone': getattr(settings, 'SCHOOL_PHONE', ''),
    })


@never_cache
def config(request):
    return JsonResponse({
        'min_version': settings.APP_MIN_VERSION,
        'latest_version': settings.APP_LATEST_VERSION,
        'android_url': settings.APP_ANDROID_URL,
        'ios_url': settings.APP_IOS_URL,
        'push': push.enabled(),
        'register_url': reverse('mobileapp:register_device'),
        'start_url': reverse('mobileapp:start'),
        'signed_in': request.user.is_authenticated,
        # The desktop app (desktop/): a newer installer than its own version is offered from the downloads page
        'desktop_latest_version': desktop.latest_version(),
        'desktop_min_version': settings.DESKTOP_MIN_VERSION,
        'downloads_page': request.build_absolute_uri(reverse('download')),
    })


def downloads(request):
    """The desktop app downloads live on the home page, so the link can be shared."""
    return redirect(reverse('users:home') + '#app')


def download_file(request, kind):
    url = desktop.file_url(kind)
    if not url:
        raise Http404
    return redirect(url)


@login_required
@require_POST
def register_device(request):
    try:
        data = json.loads(request.body or b'{}')
    except ValueError:
        return JsonResponse({'ok': False, 'error': 'Bad request'}, status=400)
    token = str(data.get('token') or '').strip()
    platform = data.get('platform')
    if not token or len(token) > 512 or platform not in (AppDevice.ANDROID, AppDevice.IOS):
        return JsonResponse({'ok': False, 'error': 'Missing token or platform'}, status=400)
    tenant = getattr(request, 'tenant', None) or getattr(request.user, 'tenant', None)
    AppDevice.objects.update_or_create(token=token, defaults={
        'user': request.user, 'tenant': tenant, 'platform': platform, 'active': True,
        'app_version': str(data.get('app_version') or '')[:20],
        'device_name': str(data.get('device_name') or '')[:120],
    })
    # Remembered so signing out on this phone stops its notifications (see apps.py).
    request.session['app_push_token'] = token
    return JsonResponse({'ok': True})
