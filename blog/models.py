"""
blog/models.py
──────────────
The school's public blog: news, events and stories written by administrators and shown at /blog/,
with the latest three on the home page.
"""
import math

from django.conf import settings
from django.db import models
from django.utils import timezone

from tenants.managers import TenantManager, TenantModelMixin


class BlogPost(TenantModelMixin, models.Model):
    DRAFT, PUBLISHED = 'DRAFT', 'PUBLISHED'
    STATUSES = [(DRAFT, 'Draft'), (PUBLISHED, 'Published')]

    title = models.CharField(max_length=160)
    slug = models.SlugField(max_length=180)
    excerpt = models.CharField(max_length=300, blank=True, help_text='The short summary on the cards')
    body = models.TextField(help_text='## heading, **bold**, *italics*, - list, 1. list, > quote, [text](link)')
    cover = models.ImageField(upload_to='blog/', blank=True, null=True)
    category = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default=DRAFT)
    featured = models.BooleanField(default=False, help_text='Shown large at the top of the blog')
    published_at = models.DateTimeField(null=True, blank=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='blog_posts')
    author_name = models.CharField(max_length=120, blank=True)
    views = models.PositiveIntegerField(default=0)
    likes = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()

    class Meta:
        ordering = ['-published_at', '-created_at']
        constraints = [models.UniqueConstraint(fields=['tenant', 'slug'], name='blog_post_unique_slug')]

    def __str__(self):
        return self.title

    @property
    def is_live(self):
        return self.status == self.PUBLISHED and self.published_at is not None and self.published_at <= timezone.now()

    @property
    def is_scheduled(self):
        return self.status == self.PUBLISHED and self.published_at is not None and self.published_at > timezone.now()

    @property
    def reading_minutes(self):
        return max(1, math.ceil(len((self.body or '').split()) / 200))

    @property
    def summary(self):
        if self.excerpt:
            return self.excerpt
        import re
        plain = re.sub(r'[#*>\[\]()_`-]+', ' ', self.body or '')
        plain = ' '.join(plain.split())
        return plain[:200] + ('…' if len(plain) > 200 else '')


class BlogLike(models.Model):
    """One like of a post: by a signed-in person ('u<id>') or a visitor's browser ('v<token>')."""
    post = models.ForeignKey(BlogPost, on_delete=models.CASCADE, related_name='like_set')
    visitor = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['post', 'visitor'], name='blog_like_once')]
