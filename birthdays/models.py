"""Birthday wishes: colleagues and teachers write to a member of staff or a student on their birthday."""
from django.conf import settings
from django.db import models

from tenants.managers import TenantManager, TenantModelMixin


class Wish(TenantModelMixin, models.Model):
    STICKERS = ['🎂', '🎉', '🎈', '🎁', '🥳', '🌟', '💐', '❤️', '🙏', '👏']
    year = models.PositiveSmallIntegerField(help_text='The birthday this wish is for')
    staff = models.ForeignKey('users.Staff', on_delete=models.CASCADE, null=True, blank=True, related_name='birthday_wishes')
    student = models.ForeignKey('users.Student', on_delete=models.CASCADE, null=True, blank=True,
                                related_name='birthday_wishes')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    sticker = models.CharField(max_length=8, default='🎂')
    message = models.CharField(max_length=400)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = TenantManager()

    class Meta:
        ordering = ['created_at']
        constraints = [
            models.UniqueConstraint(fields=['author', 'staff', 'year'], condition=models.Q(staff__isnull=False),
                                    name='one_wish_per_colleague_per_birthday'),
            models.UniqueConstraint(fields=['author', 'student', 'year'], condition=models.Q(student__isnull=False),
                                    name='one_wish_per_student_birthday'),
        ]

    def __str__(self):
        return f'{self.sticker} for {self.staff or self.student} ({self.year})'
