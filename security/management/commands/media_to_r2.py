"""
Copy the files already on the server to Cloudflare R2, once R2 is set up in the settings.

    python manage.py media_to_r2 --dry-run     # count what would be copied
    python manage.py media_to_r2               # copy (files already in R2 are skipped)

Public media goes to the public bucket; private and personal files to the private bucket.
Personal files still in the public media folder (from before signed links) go to the private
bucket too. Nothing on the server is deleted: keep it until the site has been checked.
"""
import mimetypes
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from lms_project import cloud_storage


class Command(BaseCommand):
    help = 'Copy existing uploaded files from the server to Cloudflare R2.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Only count the files.')

    def handle(self, *args, **opts):
        if not cloud_storage.public_on() and not cloud_storage.private_on():
            raise CommandError('R2 is not set up: add R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY and '
                               'the bucket names to the .env file first.')
        from security.media import protected_fields, signed_root
        dry = opts['dry_run']
        jobs = []                                          # (local path, storage, name in the storage)
        media, private, signed = str(settings.MEDIA_ROOT), str(settings.PRIVATE_MEDIA_ROOT), signed_root()
        personal = set()
        for model, field in protected_fields():
            personal.update(model._base_manager.exclude(**{field: ''}).exclude(**{f'{field}__isnull': True})
                            .values_list(field, flat=True))
        if cloud_storage.public_on():
            public = cloud_storage.R2PublicStorage()
            for path, name in self._walk(media):
                if name not in personal:
                    jobs.append((path, public, name))
        else:
            self.stdout.write('No public bucket set: public media stays on the server.')
        if cloud_storage.private_on():
            priv, sign = cloud_storage.R2PrivateStorage(), cloud_storage.R2SignedStorage()
            for path, name in self._walk(private, skip=signed):
                jobs.append((path, priv, name))
            for path, name in self._walk(signed):
                jobs.append((path, sign, name))
            for name in personal:                          # personal files left in the public folder
                path = os.path.join(media, name)
                if os.path.isfile(path) and not os.path.isfile(os.path.join(signed, name)):
                    jobs.append((path, sign, name))
        else:
            self.stdout.write('No private bucket set: private and personal files stay on the server.')

        copied = skipped = failed = 0
        for n, (path, storage, name) in enumerate(jobs, start=1):
            try:
                if storage.exists(name):
                    skipped += 1
                    continue
                if not dry:
                    key = storage._normalize_name(storage._clean_name(name))
                    extra = {'ContentType': mimetypes.guess_type(name)[0] or 'application/octet-stream'}
                    extra.update(getattr(storage, 'object_parameters', {}) or {})
                    storage.bucket.upload_file(path, key, ExtraArgs=extra)
                copied += 1
            except Exception as problem:
                failed += 1
                self.stderr.write(f'  {name}: {problem}')
            if n % 100 == 0:
                self.stdout.write(f'  {n} of {len(jobs)} checked…')
        verb = 'would copy' if dry else 'copied'
        self.stdout.write(self.style.SUCCESS(
            f'{len(jobs)} files: {verb} {copied}, already in R2 {skipped}, failed {failed}.'))

    @staticmethod
    def _walk(root, skip=None):
        skip = os.path.abspath(skip) if skip else None
        for folder, dirs, files in os.walk(root):
            if skip and os.path.abspath(folder).startswith(skip):
                dirs[:] = []
                continue
            for f in files:
                path = os.path.join(folder, f)
                yield path, os.path.relpath(path, root).replace(os.sep, '/')
