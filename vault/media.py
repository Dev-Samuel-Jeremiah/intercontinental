"""
vault/media.py
──────────────
What the Learning Vault accepts and how it shows it: the file types (and how
large each may be), a quick look at a file's first bytes so a renamed file is
refused, and the video sites whose links play inside the page.
"""
import os
import re
from urllib.parse import parse_qs, urlparse

MB = 1024 * 1024

VIDEO, DOCUMENT, SLIDES, AUDIO, IMAGE, LINK = 'VIDEO', 'DOCUMENT', 'SLIDES', 'AUDIO', 'IMAGE', 'LINK'
KINDS = [(VIDEO, 'Video'), (DOCUMENT, 'Document'), (SLIDES, 'Slides'), (AUDIO, 'Audio'), (IMAGE, 'Picture'),
         (LINK, 'Web link')]
KIND_LABEL = dict(KINDS)
KIND_PLURAL = {VIDEO: 'Videos', DOCUMENT: 'Documents', SLIDES: 'Slides', AUDIO: 'Audio', IMAGE: 'Pictures',
               LINK: 'Web links'}
KIND_ICON = {VIDEO: 'bi-play-btn-fill', DOCUMENT: 'bi-file-earmark-text-fill', SLIDES: 'bi-easel2-fill',
             AUDIO: 'bi-music-note-beamed', IMAGE: 'bi-image-fill', LINK: 'bi-link-45deg'}

# extension → (kind, largest size in MB)
# Shown in Microsoft's online viewer (views.office_viewer), for those who may not download
OFFICE_EXTS = ('.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.odt', '.odp')

TYPES = {
    '.mp4': (VIDEO, 500), '.m4v': (VIDEO, 500), '.webm': (VIDEO, 500), '.mov': (VIDEO, 500),
    '.pdf': (DOCUMENT, 60), '.doc': (DOCUMENT, 60), '.docx': (DOCUMENT, 60), '.odt': (DOCUMENT, 60),
    '.rtf': (DOCUMENT, 60), '.txt': (DOCUMENT, 10), '.xls': (DOCUMENT, 60), '.xlsx': (DOCUMENT, 60),
    '.ppt': (SLIDES, 150), '.pptx': (SLIDES, 150), '.odp': (SLIDES, 150),
    '.mp3': (AUDIO, 150), '.m4a': (AUDIO, 150), '.wav': (AUDIO, 150), '.ogg': (AUDIO, 150),
    '.jpg': (IMAGE, 20), '.jpeg': (IMAGE, 20), '.png': (IMAGE, 20), '.webp': (IMAGE, 20), '.gif': (IMAGE, 20),
}
ACCEPT = ','.join(sorted(TYPES))
LARGEST_MB = max(mb for _, mb in TYPES.values())

ZIP = (b'PK\x03\x04',)
OLE = (b'\xd0\xcf\x11\xe0',)                 # old Word, Excel and PowerPoint files
SIGNATURES = {
    '.pdf': (b'%PDF',), '.docx': ZIP, '.xlsx': ZIP, '.pptx': ZIP, '.odt': ZIP, '.odp': ZIP,
    '.doc': OLE, '.xls': OLE, '.ppt': OLE, '.rtf': (b'{\\rtf',),
    '.png': (b'\x89PNG',), '.jpg': (b'\xff\xd8\xff',), '.jpeg': (b'\xff\xd8\xff',), '.gif': (b'GIF8',),
    '.webm': (b'\x1a\x45\xdf\xa3',), '.ogg': (b'OggS',), '.wav': (b'RIFF',), '.webp': (b'RIFF',),
}
FTYP = {'.mp4', '.m4v', '.mov', '.m4a'}       # "ftyp" at byte 4


class FileProblem(ValueError):
    pass


def check_file(upload):
    """(kind, extension) for an acceptable upload, or FileProblem saying what is wrong."""
    ext = os.path.splitext(upload.name or '')[1].lower()
    if ext not in TYPES:
        raise FileProblem('That type of file is not accepted. Upload a video (MP4, WEBM, MOV), a document (PDF, '
                          'Word, Excel), slides (PowerPoint), audio (MP3, M4A) or a picture (JPG, PNG).')
    kind, most = TYPES[ext]
    if upload.size > most * MB:
        raise FileProblem(f'The file is {upload.size / MB:.0f} MB; a {KIND_LABEL[kind].lower()} can be up to '
                          f'{most} MB.' + (' Put a longer video on YouTube and paste its link instead.'
                                           if kind == VIDEO else ''))
    if not upload.size:
        raise FileProblem('The file is empty.')
    head = upload.read(16)
    upload.seek(0)
    ok = True
    if ext in FTYP:
        ok = head[4:8] == b'ftyp'
    elif ext == '.mp3':
        ok = head.startswith(b'ID3') or head[:1] == b'\xff'
    elif ext in SIGNATURES:
        ok = any(head.startswith(s) for s in SIGNATURES[ext])
        if ext == '.webp':
            ok = ok and head[8:12] == b'WEBP'
    if not ok:
        raise FileProblem(f"That file isn't a real {ext[1:].upper()} file. It may be damaged or renamed.")
    return kind, ext


# ── Links ───────────────────────────────────────────────────────────────────

YT_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')


def youtube_id(url):
    try:
        u = urlparse(url)
    except ValueError:
        return ''
    host = (u.hostname or '').lower().removeprefix('www.').removeprefix('m.')
    vid = ''
    if host == 'youtu.be':
        vid = u.path.strip('/').split('/')[0]
    elif host in ('youtube.com', 'youtube-nocookie.com', 'music.youtube.com'):
        if u.path == '/watch':
            vid = (parse_qs(u.query).get('v') or [''])[0]
        else:
            parts = u.path.strip('/').split('/')
            if len(parts) >= 2 and parts[0] in ('embed', 'shorts', 'live', 'v'):
                vid = parts[1]
    return vid if YT_ID.match(vid or '') else ''


def vimeo_id(url):
    try:
        u = urlparse(url)
    except ValueError:
        return ''
    host = (u.hostname or '').lower().removeprefix('www.')
    if host not in ('vimeo.com', 'player.vimeo.com'):
        return ''
    nums = [p for p in u.path.split('/') if p.isdigit()]
    return nums[0] if nums else ''


def drive_id(url):
    try:
        u = urlparse(url)
    except ValueError:
        return ''
    if (u.hostname or '').lower() != 'drive.google.com':
        return ''
    m = re.match(r'^/file/d/([A-Za-z0-9_-]{10,})', u.path)
    if m:
        return m.group(1)
    return (parse_qs(u.query).get('id') or [''])[0] if u.path in ('/open', '/uc') else ''


def link_kind(url):
    """VIDEO for a link that plays in the page (YouTube, Vimeo, a Google Drive file), otherwise LINK."""
    return VIDEO if (youtube_id(url) or vimeo_id(url) or drive_id(url)) else LINK


def embed_url(url):
    vid = youtube_id(url)
    if vid:
        return f'https://www.youtube-nocookie.com/embed/{vid}?rel=0&modestbranding=1&playsinline=1'
    vid = vimeo_id(url)
    if vid:
        return f'https://player.vimeo.com/video/{vid}'
    vid = drive_id(url)
    if vid:
        return f'https://drive.google.com/file/d/{vid}/preview'
    return ''


def link_site(url):
    if youtube_id(url):
        return 'YouTube'
    if vimeo_id(url):
        return 'Vimeo'
    if drive_id(url):
        return 'Google Drive'
    try:
        return (urlparse(url).hostname or '').removeprefix('www.')
    except ValueError:
        return ''


def nice_size(n):
    if not n:
        return ''
    if n >= 1024 * MB:
        return f'{n / (1024 * MB):.1f} GB'
    if n >= MB:
        return f'{n / MB:.1f} MB'
    return f'{max(n // 1024, 1)} KB'
