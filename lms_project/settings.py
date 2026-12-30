"""
lms_project/settings.py — School management system (dedicated single-school install)

Everything school-specific comes from .env — see .env.example.
"""
import sys
from pathlib import Path
from decouple import Config, RepositoryEnv, Csv

BASE_DIR = Path(__file__).resolve().parent.parent
config = Config(RepositoryEnv(BASE_DIR / ".env"))

# ── Django Core ──────────────────────────────────────────────────
SECRET_KEY = config('SECRET_KEY')
DEBUG      = config('DEBUG', default=False, cast=bool)
if not DEBUG and (SECRET_KEY in ('', 'change-me') or len(SECRET_KEY) < 40):
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured('Set a real SECRET_KEY in .env before running with DEBUG=False '
                               '(see .env.example for the command that generates one).')
ALLOWED_HOSTS = config('ALLOWED_HOSTS', cast=Csv())
# Where Django's built-in admin lives. Use something hard to guess in production, e.g. 'manage-7f3k/'.
ADMIN_URL = config('ADMIN_URL', default='admin/').strip('/') + '/'

# ── AI keys ──────────────────────────────────────────────────────
# NOTE: previously loaded twice (once via python-dotenv/os.getenv, once
# via decouple). Both were reading the same .env file, so this is
# consolidated to a single source of truth (decouple).
OPENAI_API_KEY = config('OPENAI_API_KEY', default='')
GEMINI_API_KEY = config('GEMINI_API_KEY', default='')
ANTHROPIC_API_KEY = config('ANTHROPIC_API_KEY', default='')
GROQ_API_KEY = config('GROQ_API_KEY', default='')
# Which AI to try first ('openai', 'gemini', 'claude' or 'groq'); the others are fallbacks
# when they have a key. Schools can override this per feature under AI settings.
AI_DEFAULT_PROVIDER = config('AI_DEFAULT_PROVIDER', default='groq')
OPENAI_MODEL    = config('OPENAI_MODEL', default='gpt-4o-mini')
GEMINI_MODEL    = config('GEMINI_MODEL', default='gemini-2.0-flash')
ANTHROPIC_MODEL = config('ANTHROPIC_MODEL', default='claude-sonnet-4-20250514')
GROQ_MODEL      = config('GROQ_MODEL', default='openai/gpt-oss-120b')
# Groq's policy-following model for checking what students post (assistant/safety.py).
GROQ_SAFETY_MODEL = config('GROQ_SAFETY_MODEL', default='openai/gpt-oss-safeguard-20b')
# Default monthly AI allowance per school, in tokens (about 750 words per 1,000 tokens).
AI_MONTHLY_TOKENS = config('AI_MONTHLY_TOKENS', default=300000, cast=int)

# ── The school ──────────────────────────────────────────────────
# This installation runs one school. SCHOOL_SLUG is the short code it is
# stored under (created by `python manage.py setup_school`).
SCHOOL_NAME = config('SCHOOL_NAME', default='Intercontinental School Kano')
SCHOOL_SLUG = config('SCHOOL_SLUG', default='intercontinental')
# The portal's own domain, e.g. portal.intercontinentalschool.edu.ng
ROOT_DOMAIN = config('ROOT_DOMAIN', default='localhost')
# Port used in local development (e.g. 8000). Leave blank in production.
DEV_PORT    = config('DEV_PORT', default='')
_scheme = 'http' if ROOT_DOMAIN in ('localhost', '127.0.0.1') else 'https'
# Full address used in emails, SMS, QR codes and links, e.g. https://portal.example.edu.ng
SITE_URL = config('SITE_URL', default=f"{_scheme}://{ROOT_DOMAIN}{':' + DEV_PORT if DEV_PORT else ''}").rstrip('/')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'widget_tweaks',
    # School core (the single school record, branding, sections, backups)
    'tenants.apps.TenantsConfig',
    'admissions',
    'safety',
    'curriculum',
    # School apps
    'users',
    'academics.apps.AcademicsConfig',
    'cbt',
    'dashboard',
    'results',
    'classroom',
    'inventory',
    'announcement',
    'timetable',
    'finance',
    'payroll',
    'hostel',
    'communications',
    'idcards',
    'assistant',
    'helpbot',
    'analytics',
    'hr',
    'taskdesk',
    'birthdays',
    'quality',
    'family',
    'studentlife',
    'teaching',
    'transport',
    'library',
    'welfare',
    'facilities',
    'saas_admin',
    'security.apps.SecurityConfig',
    'notifications.apps.NotificationsConfig',
    'staffchat.apps.StaffchatConfig',
    'moments.apps.MomentsConfig',
    'labs.apps.LabsConfig',
    'vault.apps.VaultConfig',
    'schoolai.apps.SchoolaiConfig',
    'mobileapp.apps.MobileappConfig',
    'blog.apps.BlogConfig',
    'maintenance.apps.MaintenanceConfig',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'users.audit.CurrentUserMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'tenants.middleware.TenantMiddleware',
    # A child in two sections (Conventional and Islamiyya) sees the section they switched to
    'users.enrolments.EnrolmentMiddleware',
    # The superuser's maintenance switch (Django admin home page): closes the site to everyone else
    'maintenance.middleware.MaintenanceModeMiddleware',
    'lms_project.middleware.OneSessionPerBrowserMiddleware',
    # Android / iPhone app: keeps app users signed in and adds the phone features to every page
    'mobileapp.middleware.MobileAppMiddleware',
    'security.middleware.LoginThrottleMiddleware',
    'security.middleware.SecurityGateMiddleware',
    'security.middleware.SecurityHeadersMiddleware',
    'security.middleware.PlatformHeartbeatMiddleware',
    # Pages of sidebar sections the school has hidden from a staff role
    'dashboard.menu.MenuAccessMiddleware',
    # The app store reviewers' demo accounts see only their own demo class (security/review.py)
    'security.review.ReviewSandboxMiddleware',
    # What each signed-in person opens and sends, for the superuser's User activity page
    'security.middleware.ActivityMiddleware',
    # Last, so it sees a view's error first: a form that fails on bad input shows a message, not "Server error"
    'lms_project.friendly_errors.FriendlyFormErrorsMiddleware',
    # A bare "Access denied." line from a view becomes the school's own access page (fits phones)
    'lms_project.error_views.BrandedRefusalMiddleware',
]

ROOT_URLCONF = 'lms_project.tenant_urls'
# Branded page when a form's CSRF check fails (e.g. session expired)
CSRF_FAILURE_VIEW = 'lms_project.error_views.csrf_failure'

TEMPLATES = [{
    'BACKEND': 'django.template.backends.django.DjangoTemplates',
    'DIRS': [BASE_DIR / 'templates'],
    'APP_DIRS': True,
    'OPTIONS': {'context_processors': [
        'django.template.context_processors.debug',
        'django.template.context_processors.request',
        'django.contrib.auth.context_processors.auth',
        'django.contrib.messages.context_processors.messages',
        'academics.context_processors.active_academic_context',
        'tenants.context_processors.tenant_context',
        'saas_admin.context_processors.platform',
        'dashboard.menu.context',
        'announcement.context.announcements',
        'taskdesk.context.counts',
        'hr.context.query_counts',
        'birthdays.context.today_count',
        'teaching.my_class.context',
        'users.enrolments.context',
        'security.review.context',
        'lms_project.anniversary.context',
    ],
        'builtins': ['dashboard.templatetags.paging'],     # {% paginate %} / {% pager %} on every page
    },
}]

WSGI_APPLICATION = 'lms_project.wsgi.application'

# ── Database ─────────────────────────────────────────────────────
# Switches automatically based on DB_ENGINE in .env.
#   DB_ENGINE=sqlite       -> local dev (default, zero setup)
#   DB_ENGINE=postgresql   -> production
DB_ENGINE = config('DB_ENGINE', default='sqlite')

if DB_ENGINE == 'postgresql':
    DATABASES = {'default': {
        'ENGINE':   'django.db.backends.postgresql',
        'NAME':     config('DB_NAME'),
        'USER':     config('DB_USER'),
        'PASSWORD': config('DB_PASSWORD', default=''),
        'HOST':     config('DB_HOST', default='localhost'),
        'PORT':     config('DB_PORT', default='5432'),
        # Keep each worker thread's connection open between requests instead of
        # reconnecting every time; it is checked before reuse, so a restarted
        # database never causes errors.
        'CONN_MAX_AGE': config('DB_CONN_MAX_AGE', default=60, cast=int),
        'CONN_HEALTH_CHECKS': True,
        'OPTIONS': {
            # 'require' for a database on another machine (managed PostgreSQL)
            'sslmode': config('DB_SSLMODE', default='prefer'),
            'connect_timeout': 10,
            'application_name': SCHOOL_SLUG,
        },
    }}
else:
    # SQLite, tuned for a live site with several Gunicorn workers:
    #   WAL           readers never block the writer, and the writer never blocks readers
    #   IMMEDIATE     write transactions take the lock up front, so concurrent writers
    #                 queue (up to `timeout`) instead of failing with "database is locked"
    #   busy_timeout  how long a writer waits for the lock
    # In production keep the file outside the code folder (SQLITE_PATH), e.g.
    # /srv/intercontinental/data/db.sqlite3, so deploys never touch it.
    DATABASES = {'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': Path(config('SQLITE_PATH', default=str(BASE_DIR / 'db.sqlite3'))),
        # A file, so `manage.py test --keepdb` reuses it instead of building every table again (minutes)
        'TEST': {'NAME': str(BASE_DIR / 'test_db.sqlite3')},
        'OPTIONS': {
            'timeout': 20,
            'transaction_mode': 'IMMEDIATE',
            'init_command': ('PRAGMA journal_mode=WAL;'
                             'PRAGMA synchronous=NORMAL;'
                             'PRAGMA busy_timeout=20000;'
                             'PRAGMA foreign_keys=ON;'
                             'PRAGMA cache_size=-20000;'),
        },
    }}

# ── Cache ───────────────────────────────────────────────────────────────────
# Set REDIS_URL to share one cache across all Gunicorn workers. Without it we
# fall back to a per-process cache, which is fine for a single worker but means
# each worker caches tenants separately (status changes can take a minute to
# show up on every worker).
# ── Running the test suite ──────────────────────────────────────────────────
# Never let `manage.py test` reach a real email or SMS provider: a developer
# machine with live keys would otherwise message real parents (and bill for it).
TESTING = 'test' in sys.argv
SMS_ENABLED = config('SMS_ENABLED', default=True, cast=bool)
# Secret part of the SMS delivery-report webhook URL: /communications/dlr/<token>/ (empty = webhook off)
SMS_DLR_TOKEN = config('SMS_DLR_TOKEN', default='')
# SMS units (F246). Leave SMS_METERING off: the school pays its SMS provider directly.
SMS_METERING = config('SMS_METERING', default=False, cast=bool)
SMS_UNIT_PRICE = config('SMS_UNIT_PRICE', default='4.00')        # naira per unit
SMS_FREE_UNITS = config('SMS_FREE_UNITS', default=0, cast=int)   # given to each school once
SMS_LOW_UNITS = config('SMS_LOW_UNITS', default=200, cast=int)   # warn admins below this
SMS_BUNDLES = [500, 1000, 5000, 10000]
# WhatsApp Business Cloud API (F241) — from developers.facebook.com → your app → WhatsApp
WHATSAPP_TOKEN = config('WHATSAPP_TOKEN', default='')
WHATSAPP_PHONE_NUMBER_ID = config('WHATSAPP_PHONE_NUMBER_ID', default='')
WHATSAPP_VERIFY_TOKEN = config('WHATSAPP_VERIFY_TOKEN', default='')   # any text; also typed into Meta's webhook form
WHATSAPP_APP_SECRET = config('WHATSAPP_APP_SECRET', default='')       # checks webhook signatures
# Secret part of the inbound SMS webhook URL: /hooks/sms-inbound/<token>/ (empty = off)
SMS_INBOUND_TOKEN = config('SMS_INBOUND_TOKEN', default='')
if TESTING:
    WHATSAPP_TOKEN = WHATSAPP_PHONE_NUMBER_ID = WHATSAPP_APP_SECRET = ''
    SMS_METERING = False
if TESTING:
    EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    SMS_ENABLED = False
    # Tests create hundreds of users; the production hasher is deliberately
    # slow, which made the suite take many minutes. Never used outside tests.
    PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
    # Nor a real AI provider (cost, and flaky tests). Tests that need AI set a
    # fake key and replace the network call.
    OPENAI_API_KEY = GEMINI_API_KEY = ANTHROPIC_API_KEY = GROQ_API_KEY = ''

# ── Background work ─────────────────────────────────────────────────────────
# Bulk email/SMS runs on a small thread pool so requests return immediately.
# RUN_TASKS_EAGERLY=True runs them inline (used by the test suite).
BACKGROUND_WORKERS  = config('BACKGROUND_WORKERS', default=4, cast=int)
RUN_TASKS_EAGERLY   = config('RUN_TASKS_EAGERLY', default=False, cast=bool)

REDIS_URL = config('REDIS_URL', default='')
if REDIS_URL:
    CACHES = {'default': {
        'BACKEND': 'django.core.cache.backends.redis.RedisCache',
        'LOCATION': REDIS_URL,
        'KEY_PREFIX': config('CACHE_PREFIX', default=SCHOOL_SLUG),
    }}
else:
    CACHES = {'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'school-local',
    }}

SESSION_ENGINE = 'django.contrib.sessions.backends.db'
SESSION_COOKIE_AGE = 1209600
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_SAVE_EVERY_REQUEST = True
SESSION_COOKIE_DOMAIN = config('SESSION_COOKIE_DOMAIN', default=None)
CSRF_COOKIE_DOMAIN    = config('SESSION_COOKIE_DOMAIN', default=None)

# Must be False in dev — cookies over plain http on localhost won't be
# sent by the browser if Secure=True
SESSION_COOKIE_SECURE   = False if DEBUG else True
CSRF_COOKIE_SECURE      = False if DEBUG else True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE    = 'Lax'
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_SSL_REDIRECT = False if DEBUG else True

# Nginx terminates TLS and proxies to Gunicorn over plain HTTP.
# Without this, Django can't tell the request was HTTPS, and
# SECURE_SSL_REDIRECT=True above will cause an infinite redirect loop.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

if not DEBUG:
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_HSTS_PRELOAD = True
    X_FRAME_OPTIONS = 'DENY'

# Trust both the production domain and localhost for local dev
_is_localhost = ROOT_DOMAIN in ('localhost', '127.0.0.1')
if _is_localhost:
    CSRF_TRUSTED_ORIGINS = [
        'http://localhost:8000',
        'http://*.localhost:8000',
        'http://localhost',
        'http://*.localhost',
    ]
else:
    CSRF_TRUSTED_ORIGINS = [
        f'https://{ROOT_DOMAIN}',
        f'https://*.{ROOT_DOMAIN}',
        f'https://www.{ROOT_DOMAIN}',
    ]

AUTH_USER_MODEL = 'users.User'
LOGIN_URL = '/staff/login/'
LOGIN_REDIRECT_URL = '/dashboard/'
# Usernames are unique per school (users.User.Meta.constraints), not
# platform-wide; TenantUserManager.get_by_natural_key resolves logins.
SILENCED_SYSTEM_CHECKS = ['auth.W004']

AUTHENTICATION_BACKENDS = [
    'users.backends.ParentBackend',
    # A child in several sections: any of their logins opens their one account
    'users.backends.LinkedStudentBackend',
    'django.contrib.auth.backends.ModelBackend',
]
# ── Master passwords (legacy) ────────────────────────────────────────────────
# One shared password that signs in as ANY student / ANY parent. A single leak
# exposes every account on every school, so this is OFF unless a deployment
# explicitly turns it back on. Students and parents each have their own
# password (see users/passwords.py), which is what the login pages use.
ALLOW_MASTER_PASSWORDS  = config('ALLOW_MASTER_PASSWORDS', default=False, cast=bool)
MASTER_STUDENT_PASSWORD = config('MASTER_STUDENT_PASSWORD', default='')
MASTER_PARENT_PASSWORD  = config('MASTER_PARENT_PASSWORD', default='')

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
    {'NAME': 'security.validators.SchoolPasswordPolicy'},   # each school's own rules (F447)
]

# ── Security, privacy & compliance (security app) ───────────────────────────
# Two-step sign-in: send users the school requires it for to the set-up page.
# (Off under tests, which sign users in directly; the two-step tests switch it on themselves.)
TWO_FACTOR_ENFORCE = config('TWO_FACTOR_ENFORCE', default=True, cast=bool) and not TESTING
PLATFORM_2FA = config('PLATFORM_2FA', default='ADMINS')          # NONE | ADMINS for platform superusers
# Encrypts medical, counselling, safeguarding and support notes (F453). Set it and keep a copy safe.
FIELD_ENCRYPTION_KEY = config('FIELD_ENCRYPTION_KEY', default='')
# Signed links for personal files (F459)
SIGNED_MEDIA_HOURS = config('SIGNED_MEDIA_HOURS', default=6, cast=int)
# The app store reviewers' demonstration logins (usernames, comma separated): fenced in by security/review.py
APP_REVIEW_ACCOUNTS = config('APP_REVIEW_ACCOUNTS', default='appreview.teacher')
SIGNED_MEDIA_ACCEL = config('SIGNED_MEDIA_ACCEL', default='')     # e.g. /protected-media/ with nginx
# Content-Security-Policy (F457). CSP_REPORT_ONLY=True to try it without blocking anything.
CSP_ENABLED = config('CSP_ENABLED', default=True, cast=bool)
CSP_REPORT_ONLY = config('CSP_REPORT_ONLY', default=False, cast=bool)
CSP_EXTRA = {}            # e.g. {'script-src': ['https://example.com']}
SECURITY_CONTACT_EMAIL = config('SECURITY_CONTACT_EMAIL', default='')
# Extra addresses (comma-separated) for technical and security alerts, besides ADMIN_EMAIL.
IT_ALERT_EMAILS = config('IT_ALERT_EMAILS', default='')

# ── Android / iPhone app (mobileapp, mobile/) ──────────────────────────────
# The apps show this website, so anything released here appears in them at once.
# Must match appendUserAgent in mobile/capacitor.config.json.
APP_USER_AGENT = config('APP_USER_AGENT', default='IntercontinentalSchoolApp')
# How long the app keeps someone signed in without being used (0 = sign out when the app closes).
APP_SESSION_DAYS = config('APP_SESSION_DAYS', default=14, cast=int)
# Phones with an older app than APP_MIN_VERSION are asked to update from the store.
# Only needed after a change to the native shell itself (rare) — never for website changes.
APP_MIN_VERSION = config('APP_MIN_VERSION', default='1.0.0')
APP_LATEST_VERSION = config('APP_LATEST_VERSION', default='1.0.0')
APP_ANDROID_URL = config('APP_ANDROID_URL', default='')
APP_IOS_URL = config('APP_IOS_URL', default='')
# The school's 30th anniversary (lms_project/anniversary.py) shows across the portal until this day; empty turns it off
ANNIVERSARY_UNTIL = config('ANNIVERSARY_UNTIL', default='2027-12-31')
# The desktop app (desktop/): its installers are uploaded to this folder, which nginx serves at /downloads/
# (desktop/scripts/publish.sh writes desktop.json there). Older desktop apps than DESKTOP_MIN_VERSION are
# told the update is needed; any older than the newest published one are offered it.
DESKTOP_DOWNLOADS_DIR = config('DESKTOP_DOWNLOADS_DIR', default=str(BASE_DIR / 'downloads'))
DESKTOP_DOWNLOADS_URL = '/downloads/'
DESKTOP_MIN_VERSION = config('DESKTOP_MIN_VERSION', default='1.0.0')
# Firebase service-account JSON for push notifications; leave blank to turn pushes off.
FCM_SERVICE_ACCOUNT_FILE = config('FCM_SERVICE_ACCOUNT_FILE', default='') if not TESTING else ''

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Africa/Lagos'
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = Path(config('STATIC_ROOT', default=str(BASE_DIR / 'staticfiles')))
MEDIA_URL = '/media/'
MEDIA_ROOT = Path(config('MEDIA_ROOT', default=str(BASE_DIR / 'mediafiles')))
# Face models for the staff clock-in selfie check (downloaded by `manage.py get_face_models`)
FACE_MODEL_DIR = Path(config('FACE_MODEL_DIR', default=str(BASE_DIR / 'face_models')))
# Where backup_database writes database snapshots (keep a copy off the server too)
BACKUP_DIR = Path(config('BACKUP_DIR', default=str(BASE_DIR / 'backups')))
BACKUP_KEEP_DAYS = config('BACKUP_KEEP_DAYS', default=14, cast=int)
# Copy each backup off the server: a mounted drive/folder, and/or a command such as
# "rclone copy {file} gdrive:school-backups" ({file} is replaced by the backup's path).
BACKUP_OFFSITE_DIR = config('BACKUP_OFFSITE_DIR', default='')
BACKUP_OFFSITE_COMMAND = config('BACKUP_OFFSITE_COMMAND', default='')
# If the daily timer is missed, the site starts a backup itself once the last good one is a day old.
AUTO_BACKUP = config('AUTO_BACKUP', default=True, cast=bool) and not TESTING
# The school AI learns nightly (timer) and catches up by itself if a night is missed
SCHOOL_AI_AUTO = config('SCHOOL_AI_AUTO', default=True, cast=bool) and not TESTING
# Files that must never be reachable by URL — student documents such as birth
# certificates and medical reports. Served only through permission-checked views.
PRIVATE_MEDIA_ROOT = Path(config('PRIVATE_MEDIA_ROOT', default=str(BASE_DIR / 'private_media')))
# ── Uploaded files on Cloudflare R2 (lms_project/cloud_storage.py) ─────────────
# Leave blank to keep files on the server. R2_PUBLIC_DOMAIN is the public bucket's own
# web address (e.g. media.yourschool.com). Copy existing files with: manage.py media_to_r2
R2_ACCOUNT_ID = config('R2_ACCOUNT_ID', default='')
R2_ACCESS_KEY_ID = config('R2_ACCESS_KEY_ID', default='')
R2_SECRET_ACCESS_KEY = config('R2_SECRET_ACCESS_KEY', default='')
R2_PUBLIC_BUCKET = config('R2_PUBLIC_BUCKET', default='')
R2_PRIVATE_BUCKET = config('R2_PRIVATE_BUCKET', default='')
R2_PUBLIC_DOMAIN = config('R2_PUBLIC_DOMAIN', default='')
import importlib.util as _importlib_util
if R2_ACCOUNT_ID and R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY and R2_PUBLIC_BUCKET and not TESTING \
        and _importlib_util.find_spec('storages'):       # needs django-storages (pip install -r requirements.txt)
    STORAGES = {'default': {'BACKEND': 'lms_project.cloud_storage.R2PublicStorage'},
                'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}}
MAX_UPLOAD_SIZE = 5242880
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
EMAIL_HOST = config('EMAIL_HOST', default='smtp.gmail.com')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_HOST_USER = config('EMAIL_HOST_USER')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD')
DEFAULT_FROM_EMAIL = f"{config('EMAIL_FROM_NAME', default=SCHOOL_NAME)} <{config('EMAIL_HOST_USER')}>"
# Without a timeout, a blocked/slow SMTP connection makes send_mail() hang
# for the entire request. This bounds it to 10s.
EMAIL_TIMEOUT = config('EMAIL_TIMEOUT', default=10, cast=int)


# Where Django emails you when a 500 error happens in production
# (requires DEBUG=False and a working EMAIL_* config above).
ADMINS = [('School IT', config('ADMIN_EMAIL', default=config('EMAIL_HOST_USER')))]
SERVER_EMAIL = DEFAULT_FROM_EMAIL

# The school's own Paystack account — online fee and admission-form payments go here.
PAYSTACK_SECRET_KEY = config('PAYSTACK_SECRET_KEY', default='')
PAYSTACK_PUBLIC_KEY = config('PAYSTACK_PUBLIC_KEY', default='')

TERMII_API_KEY   = config('TERMII_API_KEY', default='')
TERMII_SENDER_ID = config('TERMII_SENDER_ID', default='')
AT_API_KEY       = config('AT_API_KEY',  default='')
AT_USERNAME      = config('AT_USERNAME', default='sandbox')
AT_SENDER_ID     = config('AT_SENDER_ID', default=None)

SCHOOL_PHONE      = config('SCHOOL_PHONE', default='')
SCHOOL_PORTAL_URL = config('SCHOOL_PORTAL_URL', default=SITE_URL)

# ── Logging ──────────────────────────────────────────────────────
# Errors go to console (captured by systemd/journalctl in production)
# instead of silently disappearing when DEBUG=False.
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'filters': {
        'require_debug_false': {'()': 'django.utils.log.RequireDebugFalse'},
    },
    'handlers': {
        'console': {'class': 'logging.StreamHandler'},
        # Emails ADMIN_EMAIL the details of every server error (live site only)
        'mail_admins': {'class': 'django.utils.log.AdminEmailHandler', 'level': 'ERROR',
                        'filters': ['require_debug_false']},
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
    'loggers': {
        'django.request': {
            'handlers': ['console'] + ([] if TESTING else ['mail_admins']),
            'level': 'ERROR',
            'propagate': False,
        },
    },
}
if TESTING:
    # Uploaded and generated files from tests go to a throwaway folder,
    # never into the real media directories.
    import tempfile as _tempfile
    MEDIA_ROOT = Path(_tempfile.mkdtemp(prefix='school-test-media-'))
    PRIVATE_MEDIA_ROOT = Path(_tempfile.mkdtemp(prefix='school-test-private-'))
