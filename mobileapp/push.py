"""
mobileapp/push.py
─────────────────
Push notifications to the Android and iPhone apps through Firebase Cloud Messaging.

Every notice that rings the bell on the website (notifications.services.notify /
notify_many) is also pushed to the phones of the people who can see it. Who
can see what is decided by notifications.services.visible_to, so the phone and
the bell always agree.

Set FCM_SERVICE_ACCOUNT_FILE in .env to the Firebase service-account JSON file
(Firebase console → Project settings → Service accounts → Generate new private key).
Without it, nothing is pushed and nothing else changes.

No extra packages: the Google sign-in token is signed with `cryptography` and
sent with `requests`, both already in requirements.txt.
"""
import base64
import json
import logging
import threading
import time
from collections import defaultdict
from pathlib import Path

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

FCM_SCOPE = 'https://www.googleapis.com/auth/firebase.messaging'
# More than this many new notices for one person in one go become a single summary push.
SUMMARY_AFTER = 3

_token_lock = threading.Lock()
_access = {'token': None, 'expires': 0}
_account = {'data': None}


# ─────────────────────────────────────────────────────────────────────────────
# Firebase credentials
# ─────────────────────────────────────────────────────────────────────────────

def _service_account():
    if _account['data'] is None:
        path = getattr(settings, 'FCM_SERVICE_ACCOUNT_FILE', '')
        if not path or not Path(path).is_file():
            return None
        _account['data'] = json.loads(Path(path).read_text())
    return _account['data']


def enabled():
    try:
        return _service_account() is not None
    except (OSError, ValueError):
        logger.exception('Could not read FCM_SERVICE_ACCOUNT_FILE')
        return False


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


def _signed_jwt(account):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    now = int(time.time())
    header = {'alg': 'RS256', 'typ': 'JWT'}
    claims = {'iss': account['client_email'], 'scope': FCM_SCOPE,
              'aud': account.get('token_uri', 'https://oauth2.googleapis.com/token'),
              'iat': now, 'exp': now + 3600}
    unsigned = f"{_b64(json.dumps(header).encode())}.{_b64(json.dumps(claims).encode())}"
    key = serialization.load_pem_private_key(account['private_key'].encode(), password=None)
    signature = key.sign(unsigned.encode(), padding.PKCS1v15(), hashes.SHA256())
    return f'{unsigned}.{_b64(signature)}'


def _access_token():
    with _token_lock:
        if _access['token'] and _access['expires'] > time.time() + 60:
            return _access['token']
        account = _service_account()
        resp = requests.post(account.get('token_uri', 'https://oauth2.googleapis.com/token'), data={
            'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer',
            'assertion': _signed_jwt(account),
        }, timeout=15)
        resp.raise_for_status()
        body = resp.json()
        _access.update(token=body['access_token'], expires=time.time() + int(body.get('expires_in', 3600)))
        return _access['token']


# ─────────────────────────────────────────────────────────────────────────────
# Sending
# ─────────────────────────────────────────────────────────────────────────────

def send_to_device(device, title, body='', url=''):
    """Push one message to one phone. Returns True when Firebase accepted it.
    A phone whose app was removed is switched off so it isn't tried again."""
    account = _service_account()
    if account is None:
        return False
    message = {
        'token': device.token,
        'notification': {'title': title[:160], 'body': (body or '')[:300]},
        'data': {'url': url or '/'},
        'android': {'priority': 'high', 'notification': {'channel_id': 'school', 'sound': 'default'}},
        'apns': {'payload': {'aps': {'sound': 'default'}}},
    }
    try:
        resp = requests.post(
            f"https://fcm.googleapis.com/v1/projects/{account['project_id']}/messages:send",
            headers={'Authorization': f'Bearer {_access_token()}'},
            json={'message': message}, timeout=15)
    except requests.RequestException:
        logger.warning('Push to device %s failed (network)', device.pk)
        return False
    if resp.status_code == 200:
        return True
    text = resp.text
    if resp.status_code == 404 or 'UNREGISTERED' in text or ('INVALID_ARGUMENT' in text and 'token' in text.lower()):
        type(device).objects.filter(pk=device.pk).update(active=False)
    else:
        logger.warning('Push to device %s failed: %s %s', device.pk, resp.status_code, text[:300])
    return False


def send_to_user(user, title, body='', url=''):
    """Push to every phone the person is signed in on. Returns how many accepted it."""
    from .models import AppDevice
    return sum(send_to_device(d, title, body, url) for d in AppDevice.objects.filter(user=user, active=True))


# ─────────────────────────────────────────────────────────────────────────────
# From the bell to the phone
# ─────────────────────────────────────────────────────────────────────────────

def push_notifications(tenant, notifications):
    """Called right after notices are saved. The work happens after the response is sent."""
    if tenant is None or not enabled():
        return
    ids = [n.pk for n in notifications if getattr(n, 'pk', None)]
    if not ids:
        return
    from lms_project.tasks import run_in_background
    # run_in_background keeps `tenant=` for itself (it sets the current school), so pass it on as `school=`.
    run_in_background(deliver, ids, school=tenant, tenant=tenant)


def deliver(ids, school):
    """Push the given notices to everyone who can see them and has the app."""
    from django.urls import reverse
    from notifications.models import Notification
    from notifications.services import visible_to
    from .models import AppDevice

    tenant = school
    notes = {n.pk: n for n in Notification.objects.filter(pk__in=ids, tenant=tenant)}
    if not notes:
        return 0
    devices = defaultdict(list)
    for d in AppDevice.objects.filter(tenant=tenant, active=True).select_related('user'):
        devices[d.user_id].append(d)
    if not devices:
        return 0

    # Notices for one person only need that person checked; anything wider means everyone with the app.
    if all(n.audience == Notification.USER for n in notes.values()):
        candidates = {n.recipient_id for n in notes.values()} & devices.keys()
    else:
        candidates = set(devices)

    sent = 0
    for user_id in candidates:
        user = devices[user_id][0].user
        if not user.is_active:
            continue
        mine = [notes[pk] for pk in visible_to(user, tenant).filter(pk__in=list(notes))
                .values_list('pk', flat=True)]
        if not mine:
            continue
        if len(mine) > SUMMARY_AFTER:
            pushes = [(f'{len(mine)} new notifications', mine[0].title, reverse('notifications:all'))]
        else:
            pushes = [(n.title, n.body, reverse('notifications:open', args=[n.pk]) if n.url else '/')
                      for n in mine]
        for title, body, url in pushes:
            for device in devices[user_id]:
                sent += send_to_device(device, title, body, url)
    return sent
