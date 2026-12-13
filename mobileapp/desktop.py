"""
mobileapp/desktop.py
────────────────────
The desktop app (desktop/): which installers are published, for the "Get the app"
section of the home page, the /download/ links and the app's "new version" notice.

desktop/scripts/publish.sh uploads the installers to DESKTOP_DOWNLOADS_DIR/desktop/<version>/
and writes DESKTOP_DOWNLOADS_DIR/desktop.json; nginx serves that folder at /downloads/.
A kind of computer with no installer published yet is simply not offered.
"""
import json
import os

from django.conf import settings

# kind → how it is offered. Order is the order on the page.
KINDS = {
    'windows': {'label': 'Windows', 'detail': 'Windows 10 and 11 (64-bit)', 'icon': 'windows', 'family': 'windows',
                'kind': 'Installer (.exe)'},
    'windows_legacy': {'label': 'Windows 7 / 8', 'detail': 'Windows 7, 8 and 8.1, and 32-bit PCs', 'icon': 'windows',
                       'family': 'windows', 'kind': 'Installer (.exe)'},
    'macos': {'label': 'macOS', 'detail': 'macOS 12 Monterey or newer · Apple silicon and Intel', 'icon': 'apple',
              'family': 'mac', 'kind': 'Disk image (.dmg)'},
    'macos_legacy': {'label': 'Older Macs', 'detail': 'macOS 10.13 High Sierra to 11 Big Sur (Intel)', 'icon': 'apple',
                     'family': 'mac', 'kind': 'Disk image (.dmg)'},
    'linux_appimage': {'label': 'Linux', 'detail': 'Any 64-bit Linux · AppImage, no installation needed',
                       'icon': 'ubuntu', 'family': 'linux', 'kind': 'AppImage'},
    'linux_deb': {'label': 'Ubuntu / Debian', 'detail': 'Ubuntu, Debian, Mint, Zorin… (64-bit)', 'icon': 'ubuntu',
                  'family': 'linux', 'kind': 'Package (.deb)'},
}

_cache = {'mtime': None, 'data': {}}


def _manifest_path():
    return os.path.join(str(settings.DESKTOP_DOWNLOADS_DIR), 'desktop.json')


def manifest():
    """The published manifest, re-read whenever the file changes. {} when nothing is published."""
    path = _manifest_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    if _cache['mtime'] != mtime:
        try:
            with open(path, encoding='utf-8') as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {}
        _cache.update(mtime=mtime, data=data if isinstance(data, dict) else {})
    return _cache['data']


def _size(n):
    try:
        return f'{int(n) / 1048576:.0f} MB'
    except (TypeError, ValueError):
        return ''


def downloads():
    """[{key, label, detail, icon, family, kind, version, size, url, file_url}] for each published installer."""
    files = manifest().get('files') or {}
    out = []
    for key, info in KINDS.items():
        entry = files.get(key)
        if not isinstance(entry, dict) or not entry.get('file'):
            continue
        out.append({**info, 'key': key, 'version': entry.get('version', ''), 'size': _size(entry.get('size')),
                    'file_url': settings.DESKTOP_DOWNLOADS_URL + str(entry['file']).lstrip('/'),
                    'url': f'/download/{key}/'})
    return out


def file_url(key):
    entry = (manifest().get('files') or {}).get(key)
    if key not in KINDS or not isinstance(entry, dict) or not entry.get('file'):
        return None
    return settings.DESKTOP_DOWNLOADS_URL + str(entry['file']).lstrip('/')


def latest_version():
    return str(manifest().get('version') or '')
