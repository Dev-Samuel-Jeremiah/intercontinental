"""
Ask Me: every question asked (so the school sees what people struggle with and who needs access to what), and the
school's own answers to questions the built-in guides do not cover.
"""
from django.conf import settings
from django.db import models

from tenants.managers import TenantManager, TenantModelMixin


class HelpQuestion(TenantModelMixin, models.Model):
    ANSWERED, NO_ACCESS, UNKNOWN = 'ANSWERED', 'NO_ACCESS', 'UNKNOWN'
    OUTCOMES = [(ANSWERED, 'Answered'), (NO_ACCESS, 'No access'), (UNKNOWN, 'Not answered')]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='help_questions')
    role = models.CharField(max_length=40, blank=True)
    question = models.CharField(max_length=500)
    page = models.CharField(max_length=255, blank=True, help_text='The page they asked from')
    outcome = models.CharField(max_length=10, choices=OUTCOMES, default=ANSWERED)
    guide = models.CharField(max_length=60, blank=True, help_text='The guide used (or the page refused)')
    source = models.CharField(max_length=10, blank=True, help_text='guide, ai, school or none')
    answer = models.TextField(blank=True)
    helpful = models.BooleanField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = TenantManager()

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.question[:60]


class HelpAnswer(TenantModelMixin, models.Model):
    """An answer written by the school, e.g. 'When does the PTA meet?' — Ask Me uses it like a built-in guide."""
    EVERYONE, STAFF, TEACHERS, STUDENTS, PARENTS, FAMILIES = 'all', 'staff', 'teacher', 'student', 'parent', 'family'
    AUDIENCES = [(EVERYONE, 'Everyone'), (STAFF, 'All staff'), (TEACHERS, 'Teachers'), (STUDENTS, 'Students'),
                 (PARENTS, 'Parents'), (FAMILIES, 'Students and parents')]

    question = models.CharField(max_length=200)
    other_ways = models.TextField(blank=True, help_text='Other ways people ask it, one per line')
    answer = models.TextField(help_text='Steps on separate lines become a numbered list')
    audience = models.CharField(max_length=10, choices=AUDIENCES, default=EVERYONE)
    active = models.BooleanField(default=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()

    class Meta:
        ordering = ['question']

    def __str__(self):
        return self.question
