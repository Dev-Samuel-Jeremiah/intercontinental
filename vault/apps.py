from django.apps import AppConfig


class VaultConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'vault'
    verbose_name = 'Learning Vault (instructional materials archive)'

    def ready(self):
        from . import models  # noqa: F401  (connects the file clean-up)
