"""
vault/models.py
───────────────
The Learning Vault: the school's archive of instructional materials. Each
material (a video, a document, slides, audio, a picture or a web link) belongs
to one subject and to one or more classes (usually every arm of a year group).
The office uploads; teachers open what belongs to the classes they teach.
"""
import os
import uuid

from django.conf import settings
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver

from tenants.managers import TenantManager, TenantModelMixin

from . import media

TERMS = [('1st Term', '1st Term'), ('2nd Term', '2nd Term'), ('3rd Term', '3rd Term')]


def _private():
    from users.models import PrivateStorage
    return PrivateStorage()


def _upload(instance, filename):
    ext = os.path.splitext(filename)[1].lower()[:8]
    return f'vault/{instance.tenant_id}/{uuid.uuid4().hex}{ext}'


class Material(TenantModelMixin, models.Model):
    # Own reverse name: classroom also has a Material, and both can't be Tenant.material_set
    tenant = models.ForeignKey('tenants.Tenant', on_delete=models.CASCADE, db_index=True, null=True, blank=True,
                               related_name='vault_materials')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    subject = models.ForeignKey('users.Subject', on_delete=models.CASCADE, related_name='vault_materials')
    classes = models.ManyToManyField('users.Class', related_name='vault_materials')
    term = models.CharField(max_length=10, choices=TERMS, blank=True, help_text='Empty: any term')
    topic = models.CharField(max_length=160, blank=True)
    kind = models.CharField(max_length=10, choices=media.KINDS, default=media.VIDEO)
    file = models.FileField(upload_to=_upload, storage=_private, max_length=255, blank=True)
    original_name = models.CharField(max_length=255, blank=True)
    size = models.BigIntegerField(default=0)
    link = models.URLField(max_length=500, blank=True)
    views = models.PositiveIntegerField(default=0)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()

    class Meta:
        ordering = ['term', 'topic', 'title']
        indexes = [models.Index(fields=['tenant', 'subject', 'kind'])]

    def __str__(self):
        return self.title

    # ── how it is shown ──
    @property
    def ext(self):
        return os.path.splitext(self.original_name or self.file.name or '')[1].lower()

    @property
    def kind_label(self):
        return media.KIND_LABEL.get(self.kind, 'File')

    @property
    def icon(self):
        return media.KIND_ICON.get(self.kind, 'bi-file-earmark')

    @property
    def is_file(self):
        return bool(self.file)

    @property
    def plays_here(self):
        """An uploaded video or audio file, played by the browser itself."""
        return self.is_file and self.kind in (media.VIDEO, media.AUDIO)

    @property
    def embed(self):
        return '' if self.is_file else media.embed_url(self.link)

    @property
    def youtube_id(self):
        return '' if self.is_file else media.youtube_id(self.link)

    @property
    def thumb(self):
        vid = self.youtube_id
        return f'https://i.ytimg.com/vi/{vid}/hqdefault.jpg' if vid else ''

    @property
    def is_pdf(self):
        return self.is_file and self.ext == '.pdf'

    @property
    def viewable_here(self):
        """Shown inside the page by the browser itself (PDF reader, player, picture, plain text): what someone who
        may not download is served. Word, Excel and PowerPoint go through the online viewer instead."""
        return self.is_file and (self.is_pdf or self.kind in (media.VIDEO, media.AUDIO, media.IMAGE) or self.ext == '.txt')

    @property
    def site(self):
        return '' if self.is_file else media.link_site(self.link)

    @property
    def size_label(self):
        return media.nice_size(self.size)

    @property
    def format_label(self):
        if self.is_file:
            return (self.ext[1:] or self.kind_label).upper()
        return self.site or 'Link'

    @property
    def content_type(self):
        import mimetypes
        return mimetypes.guess_type(self.file.name or '')[0] or 'application/octet-stream'

    @property
    def download_name(self):
        base = ''.join(c if c.isalnum() or c in ' -_.()' else '_' for c in self.title).strip() or 'material'
        return f'{base[:120]}{self.ext}'


@receiver(post_delete, sender=Material)
def _remove_file(sender, instance, **kwargs):
    if instance.file:
        try:
            instance.file.delete(save=False)
        except Exception:      # noqa: BLE001 — a missing file must not stop the delete
            pass
