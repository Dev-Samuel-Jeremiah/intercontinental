from django.contrib.auth.backends import BaseBackend, ModelBackend
from django.contrib.auth import get_user_model
from django.conf import settings
from users.models import Student
from tenants.middleware import get_current_tenant
from users.passwords import master_password_allowed, term_password_matches

User = get_user_model()


class ParentBackend(BaseBackend):
    """
    Authenticate a parent using the student's admission_number + parent_term_password.
    The shared MASTER_PARENT_PASSWORD only works if ALLOW_MASTER_PASSWORDS is on.
    Lookup is scoped to the current tenant so parents cannot cross into other schools.
    """
    def authenticate(self, request, admission_number=None, password=None, **kwargs):
        if not admission_number or not password:
            return None

        master_pass = getattr(settings, 'MASTER_PARENT_PASSWORD', '')

        # Always scope to the current tenant to prevent cross-school access
        tenant = get_current_tenant()

        try:
            qs = Student.objects
            if tenant is not None:
                # Use the unscoped manager and filter explicitly so this also
                # works in contexts where TenantManager may not auto-scope.
                from users.models import Student as _S
                qs = _S._default_manager.filter(tenant=tenant)
            else:
                qs = Student._default_manager.all()

            student = qs.filter(admission_number__iexact=admission_number.strip()).first()
            if student is None:
                return None
            child = student            # the record whose parent password is typed

            # The parent's own password for this child. The shared master
            # password is only consulted when a deployment opts back in.
            # A child in several sections (or entered twice and merged) has one family account: any of the
            # child's admission numbers with that record's parent password opens the main record's account.
            from users.merge import current
            student = current(student)
            if student.main_record_id:
                student = student.main_record
            password_ok = (
                term_password_matches(password, child.parent_term_password)
                or term_password_matches(password, student.parent_term_password)
                or master_password_allowed(password, master_pass,
                                           who=f"parent of {student.admission_number}",
                                           tenant=tenant)
            )

            if password_ok:
                username = f"parent_{student.id}"
                parent_user, created = User.objects.get_or_create(
                    username=username,
                    defaults={
                        "email":          student.parent_email or "",
                        "is_parent":      True,
                        "is_student":     False,
                        "is_staff_user":  False,
                        "tenant":         student.tenant,
                        "first_name":     student.parent_name or "",
                    }
                )
                # Keep stored password in sync with the real term password
                real_pass = student.parent_term_password or password
                if created or not parent_user.check_password(real_pass):
                    parent_user.set_password(real_pass)
                    parent_user.save()
                return parent_user

        except Student.DoesNotExist:
            return None

    def get_user(self, user_id):
        try:
            return User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return None

class LinkedStudentBackend(ModelBackend):
    """A child in several sections has one account: signing in with the login of any of their section records (or
    of a record merged into another) opens the main record's account, which switches between the sections."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        user = super().authenticate(request, username=username, password=password, **kwargs)
        if user is None or not getattr(user, 'is_student', False):
            return None                       # not a student: the standard backend signs them in as usual
        from users.merge import current
        rec = user.student
        if rec is None:
            rec = Student._default_manager.filter(user=user).first()
        if rec is None:
            return user
        main = current(rec)
        main = main.main_record if main.main_record_id else main
        if main.user_id != user.pk and main.user.is_active:
            return main.user
        return user
