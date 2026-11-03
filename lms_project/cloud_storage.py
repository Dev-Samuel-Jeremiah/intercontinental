"""
lms_project/cloud_storage.py
────────────────────────────
Uploaded files on Cloudflare R2 instead of the server's disk.

Two buckets, so nothing private can ever be reached by a public address:

  R2_PUBLIC_BUCKET   logos, home page photos and other public pictures. Served from the
                     bucket's own web address (R2_PUBLIC_DOMAIN, e.g. media.yourschool.com),
                     or by signed links when no web address is set.
  R2_PRIVATE_BUCKET  everything that is checked before it is shown: staff records, student
                     documents, passports, payment proofs, moments, e-books… The site checks
                     who is asking, then hands over a link that works for a few minutes.

Nothing changes until R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY and a bucket are
set. Without R2_PRIVATE_BUCKET, private files stay on the server. Existing files are copied
across with `python manage.py media_to_r2`.
"""
from django.conf import settings

try:                                   # only needed once R2 is switched on
    from storages.backends.s3 import S3Storage
except ImportError:                    # without django-storages R2 simply stays off
    S3Storage = None

LINK_SECONDS = 15 * 60          # how long a private file's link works once handed over


def _keys():
    if S3Storage is None:
        return False
    return all(getattr(settings, k, '') for k in ('R2_ACCOUNT_ID', 'R2_ACCESS_KEY_ID', 'R2_SECRET_ACCESS_KEY'))


def public_on():
    return _keys() and bool(getattr(settings, 'R2_PUBLIC_BUCKET', '')) and not getattr(settings, 'TESTING', False)


def private_on():
    return _keys() and bool(getattr(settings, 'R2_PRIVATE_BUCKET', '')) and not getattr(settings, 'TESTING', False)


def _options(bucket, location, **extra):
    return dict(bucket_name=bucket, location=location,
                access_key=settings.R2_ACCESS_KEY_ID, secret_key=settings.R2_SECRET_ACCESS_KEY,
                endpoint_url=f'https://{settings.R2_ACCOUNT_ID}.r2.cloudflarestorage.com',
                region_name='auto', signature_version='s3v4', addressing_style='path',
                default_acl=None, file_overwrite=False, **extra)


class R2PublicStorage(S3Storage or object):
    """Public pictures. With R2_PUBLIC_DOMAIN they load straight from Cloudflare's network."""

    def __init__(self, **kw):
        domain = (getattr(settings, 'R2_PUBLIC_DOMAIN', '') or '').strip().rstrip('/')
        domain = domain.split('://', 1)[-1]
        super().__init__(**_options(settings.R2_PUBLIC_BUCKET, 'media', custom_domain=domain or None,
                                    querystring_auth=not domain, querystring_expire=7 * 24 * 3600,
                                    object_parameters={'CacheControl': 'public, max-age=31536000'}, **kw))


class _PrivateBase(S3Storage or object):
    def __init__(self, location, **kw):
        super().__init__(**_options(settings.R2_PRIVATE_BUCKET, location, querystring_auth=True,
                                    querystring_expire=LINK_SECONDS, **kw))

    def link(self, name, seconds=LINK_SECONDS, download_as=None, content_type=None):
        """A link to the file that works for `seconds` — handed over only after the site's own checks."""
        params = {}
        if download_as:
            params['ResponseContentDisposition'] = f'attachment; filename="{download_as}"'
        if content_type:
            params['ResponseContentType'] = content_type
        return super().url(name, parameters=params or None, expire=seconds)


class R2PrivateStorage(_PrivateBase):
    """Files with no public address (the cloud twin of users.models.PrivateStorage)."""

    def __init__(self, **kw):
        super().__init__('private', **kw)

    def url(self, name, *a, **kw):
        raise ValueError('Private files have no URL; serve them through a checked view.')


class R2SignedStorage(_PrivateBase):
    """Personal files behind the site's own signed links (the cloud twin of SignedMediaStorage)."""

    def __init__(self, **kw):
        super().__init__('signed', **kw)

    def url(self, name, *a, **kw):
        from security.media import signed_url
        return signed_url(name)
