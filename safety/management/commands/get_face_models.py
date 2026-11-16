"""Download (and check) the two OpenCV face models used by the staff clock-in selfie check."""
import hashlib
import urllib.request

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from safety.faces import MODELS


class Command(BaseCommand):
    help = 'Download the face models for the clock-in selfie check into FACE_MODEL_DIR (skips ones already there).'

    def handle(self, *args, **options):
        folder = settings.FACE_MODEL_DIR
        folder.mkdir(parents=True, exist_ok=True)
        for name, (url, sha) in MODELS.items():
            path = folder / name
            if path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == sha:
                self.stdout.write(f'{name}: already here')
                continue
            self.stdout.write(f'{name}: downloading…')
            with urllib.request.urlopen(url, timeout=120) as r:      # noqa: S310 — fixed https address
                data = r.read()
            if hashlib.sha256(data).hexdigest() != sha:
                raise CommandError(f'{name}: the download does not match the expected file. Nothing was saved.')
            tmp = path.with_suffix('.part')
            tmp.write_bytes(data)
            tmp.replace(path)
            self.stdout.write(self.style.SUCCESS(f'{name}: saved ({len(data) // 1024} KB)'))
        from safety import faces
        self.stdout.write(self.style.SUCCESS('Face matching is ready.' if faces.available()
                                             else 'OpenCV is not installed: pip install -r requirements.txt'))
