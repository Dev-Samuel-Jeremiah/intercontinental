"""
safety/clock_selfie.py
──────────────────────
The selfie check at staff clock-in (General Settings → Staff Clock-in QR):

  • PHOTO: every clock-in carries a live selfie, for administrators to look through.
  • MATCH: the selfie is also compared with the person's reference face (their first clock-in selfie). A
    different face is refused; the attempt is kept with its photo, administrators are told, and they can
    accept it if it really was the person (bad light, new glasses…).

Selfies are private (administrators only) and deleted after the school's keep period; the reference face is
kept until an administrator resets it or the person leaves.
"""
from datetime import timedelta
from io import BytesIO

from django.core.cache import cache
from django.core.files.base import ContentFile
from django.utils import timezone

from . import faces
from lms_project import dates as _d

MAX_BYTES = 6 * 1024 * 1024


class SelfieRejected(Exception):
    def __init__(self, message, score=None, suspicious=False):
        super().__init__(message)
        self.score, self.suspicious = score, suspicious


def required(cfg):
    return getattr(cfg, 'clock_selfie', 'OFF') in ('PHOTO', 'MATCH')


def matching(cfg):
    return getattr(cfg, 'clock_selfie', 'OFF') == 'MATCH' and faces.available()


def read(upload):
    """The selfie's bytes, checked to be a real picture of sensible size."""
    if upload is None:
        raise SelfieRejected('Take a selfie to clock in.')
    if upload.size > MAX_BYTES:
        raise SelfieRejected('That photo is too big. Take it again.')
    data = upload.read()
    from PIL import Image
    try:
        Image.open(BytesIO(data)).verify()
    except Exception:                                       # noqa: BLE001
        raise SelfieRejected('That photo could not be read. Take it again.')
    return data


LEARN_AT = 0.45            # a match this sure is added to the person's saved faces (copes with new light, glasses…)
GALLERY_SIZE = 6
VECTOR_BYTES = 128 * 4


def references(face):
    """Every saved description of the person's face: the first one and those learned since."""
    out = [faces.from_bytes(face.embedding)] if face.embedding else []
    raw = bytes(face.gallery or b'')
    out += [faces.from_bytes(raw[i:i + VECTOR_BYTES]) for i in range(0, len(raw) - VECTOR_BYTES + 1, VECTOR_BYTES)]
    return out


def learn(face, vector):
    """Keep this description of the face too (the newest six)."""
    raw = bytes(face.gallery or b'') + faces.to_bytes(vector)
    face.gallery = raw[-GALLERY_SIZE * VECTOR_BYTES:]


def verify(staff, data, cfg):
    """Check a selfie for this member of staff. Returns (score or None, enrolled_now). The first selfie becomes
    their reference face. Raises SelfieRejected (no face, or a different face when matching is on)."""
    from idcards.models import StaffFace
    vectors = None
    if faces.available():
        try:
            vectors = faces.embeddings(data)
        except faces.FaceError as problem:
            raise SelfieRejected(str(problem))
    face = StaffFace.objects.filter(staff=staff).first()
    if face is None:
        # Every description of the first selfie (as taken, and with the light evened out) is kept, so later selfies
        # in other light still match
        StaffFace.objects.create(tenant_id=staff.tenant_id, staff=staff, photo=ContentFile(data, 'face.jpg'),
                                 embedding=faces.to_bytes(vectors[0]) if vectors else b'',
                                 gallery=b''.join(faces.to_bytes(v) for v in (vectors or [])[1:]))
        return None, True
    if not matching(cfg) or not vectors:
        return None, False
    if not face.embedding:                                  # registered before matching was set up on the server
        try:
            ref = faces.embeddings(face.photo.open('rb').read())
            face.embedding = faces.to_bytes(ref[0])
            face.gallery = b''.join(faces.to_bytes(v) for v in ref[1:]) + bytes(face.gallery or b'')
            face.save(update_fields=['embedding', 'gallery'])
        except (faces.FaceError, OSError, ValueError):
            return None, False
    score = faces.best_match(vectors, references(face))
    if score < faces.MATCH_AT:
        raise SelfieRejected(f'The face in the photo does not match {staff.full_name}. Make sure it is you, '
                             'face a window or a light, look straight at the camera and try again.', score,
                             suspicious=True)
    face.last_matched_at = timezone.now()
    fields = ['last_matched_at']
    if score >= LEARN_AT:
        learn(face, vectors[0])
        fields.append('gallery')
    face.save(update_fields=fields)
    return score, False


MAX_SHOTS = 3


def read_all(files):
    """The selfies sent with a clock-in (the phone takes up to three, a moment apart): [bytes]."""
    shots = [read(files.get('selfie'))]
    for name in ('selfie2', 'selfie3')[:MAX_SHOTS - 1]:
        if files.get(name):
            try:
                shots.append(read(files.get(name)))
            except SelfieRejected:
                continue
    return shots


def verify_best(staff, shots, cfg):
    """verify() on each photo until one matches: a blink or a blurred frame no longer fails the person.
    Returns (score, enrolled_now, the photo used). Raises the closest miss when none matches."""
    closest = None
    for data in shots:
        try:
            score, first = verify(staff, data, cfg)
            return score, first, data
        except SelfieRejected as problem:
            if closest is None or (problem.score or 0) > (closest[0].score or 0) or \
                    (problem.suspicious and not closest[0].suspicious):
                closest = (problem, data)
    problem, data = closest
    problem.photo = data
    raise problem


def attach(log, data, score):
    """Keep the selfie with the clock-in."""
    log.selfie.save('selfie.jpg', ContentFile(data), save=False)
    log.face_score = score
    log.save(update_fields=['selfie', 'face_score'])
    return log


def record_attempt(staff, data, problem, request, *, device_id='', method='QR', station=None, position=None):
    """A refused clock-in whose face did not match: kept for administrators, who are told at once."""
    from django.urls import reverse
    from idcards.models import ClockAttempt
    from notifications import services as notes
    from security import services as svc
    from security.services import client_ip, user_agent
    from .clock_devices import describe
    lat, lon, dist = position or (None, None, None)
    attempt = ClockAttempt(tenant_id=staff.tenant_id, staff=staff, face_score=problem.score, reason=str(problem)[:255],
                           method=method, station=station, device_id=device_id, ip=client_ip(request),
                           device=describe(user_agent(request)), latitude=lat, longitude=lon, distance_m=dist)
    attempt.selfie.save('attempt.jpg', ContentFile(data), save=False)
    attempt.save()
    svc.log_event('CLOCK_FACE', f'Clock-in refused for {staff.full_name}: the face did not match '
                                f'(score {problem.score:.2f})', request=request, obj=staff, category='ACCESS')
    notes.to_admins(staff.tenant, 'report', f'Face did not match at clock-in: {staff.full_name}',
                    body='Look at the photo and accept it if it really was them.',
                    url=reverse('idcards:staff_attendance_log') + '#faces', icon='person-bounding-box',
                    level='warning', dedupe=f'clock-face-{staff.pk}-{timezone.localdate():%Y%m%d}')
    return attempt


def accept(attempt, by):
    """An administrator confirms a refused attempt really was the person: the clock-in is recorded at the time
    of the attempt."""
    from idcards.models import ClockAttempt, StaffClockLog
    day_logs = (StaffClockLog.objects.filter(staff=attempt.staff, **_d.on_days('scanned_at', timezone.localtime(
        attempt.created_at).date())).filter(scanned_at__lt=attempt.created_at).order_by('scanned_at'))
    last = day_logs.last()
    direction = 'OUT' if last and last.direction == 'IN' else 'IN'
    log = StaffClockLog.objects.create(tenant_id=attempt.tenant_id, staff=attempt.staff, station=attempt.station,
                                       direction=direction, method=attempt.method, latitude=attempt.latitude,
                                       longitude=attempt.longitude, distance_m=attempt.distance_m,
                                       device_id=attempt.device_id, ip=attempt.ip, device=attempt.device,
                                       face_score=attempt.face_score)
    StaffClockLog.objects.filter(pk=log.pk).update(scanned_at=attempt.created_at)
    if attempt.selfie:
        log.selfie.save('selfie.jpg', ContentFile(attempt.selfie.open('rb').read()), save=True)
    attempt.status, attempt.decided_by, attempt.decided_at = ClockAttempt.ACCEPTED, by, timezone.now()
    attempt.save(update_fields=['status', 'decided_by', 'decided_at'])
    _learn_from(attempt)                                    # an administrator says it was them: remember this face
    return log


def _learn_from(attempt):
    from idcards.models import StaffFace
    face = StaffFace.objects.filter(staff=attempt.staff).first()
    if face is None or not attempt.selfie or not faces.available():
        return
    try:
        vector = faces.embedding(attempt.selfie.open('rb').read())
    except (faces.FaceError, OSError, ValueError):
        return
    learn(face, vector)
    face.save(update_fields=['gallery'])


THUMB_PX = 200


def _thumb_name(f):
    return f'thumbs/{f.name}'


def thumbnail(f):
    """A small copy of a private photo for lists (made once, kept beside it). Returns an open file, or None."""
    name = _thumb_name(f)
    try:
        if not f.storage.exists(name):
            from PIL import Image, ImageOps
            with f.open('rb') as src:
                img = ImageOps.exif_transpose(Image.open(src))
                img.thumbnail((THUMB_PX, THUMB_PX))
                out = BytesIO()
                img.convert('RGB').save(out, 'JPEG', quality=74, optimize=True)
            f.storage.save(name, ContentFile(out.getvalue()))
        return f.storage.open(name, 'rb')
    except Exception:                                       # noqa: BLE001 — the full photo is shown instead
        return None


def delete_photo(f):
    """Delete a private photo and its small copy."""
    if not f:
        return
    try:
        f.storage.delete(_thumb_name(f))
    except Exception:                                       # noqa: BLE001
        pass
    f.delete(save=False)


def make_reference(attempt):
    """Use an accepted attempt's photo as the person's reference face from now on."""
    from idcards.models import StaffFace
    data = attempt.selfie.open('rb').read()
    vectors = faces.embeddings(data) if faces.available() else []
    for old in StaffFace.objects.filter(staff=attempt.staff):
        delete_photo(old.photo)
    StaffFace.objects.filter(staff=attempt.staff).delete()          # a new face from now on (and nothing learned before)
    return StaffFace.objects.create(tenant_id=attempt.tenant_id, staff=attempt.staff, photo=ContentFile(data, 'face.jpg'),
                                    embedding=faces.to_bytes(vectors[0]) if vectors else b'',
                                    gallery=b''.join(faces.to_bytes(v) for v in vectors[1:]))


def purge_old(tenant, cfg):
    """Delete clock-in selfies older than the keep period (at most once a day per school)."""
    from idcards.models import ClockAttempt, StaffClockLog
    key = f'clock-selfie-purge:{tenant.pk}:{timezone.localdate():%Y%m%d}'
    if cache.get(key):
        return 0
    cache.set(key, 1, 26 * 3600)
    cutoff = timezone.now() - timedelta(days=max(1, cfg.clock_selfie_keep_days or 60))
    n = 0
    for log in StaffClockLog.objects.filter(tenant=tenant, scanned_at__lt=cutoff).exclude(selfie='').exclude(selfie=None):
        delete_photo(log.selfie)
        StaffClockLog.objects.filter(pk=log.pk).update(selfie='')
        n += 1
    for attempt in ClockAttempt.objects.filter(tenant=tenant, created_at__lt=cutoff).exclude(selfie='').exclude(selfie=None):
        delete_photo(attempt.selfie)
        ClockAttempt.objects.filter(pk=attempt.pk).update(selfie='')
        n += 1
    return n
