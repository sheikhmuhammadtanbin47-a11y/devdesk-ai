import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Online, the real secret comes from the server's own settings
# (an environment variable) - it is never written in the code.
# On this laptop the old line is kept as a local fallback.
SECRET_KEY = os.environ.get(
    'SECRET_KEY', 'django-insecure-devdesk-ai-key-for-local-testing')

# Locally the site runs in debug mode. Online, the server sets
# DEBUG=False in its own settings.
DEBUG = os.environ.get('DEBUG', 'True') == 'True'

ALLOWED_HOSTS = os.environ.get('ALLOWED_HOSTS', '*').split(',')

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'core',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'devdesk_ai.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'devdesk_ai.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': BASE_DIR / 'db.sqlite3',
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

STATIC_URL = 'static/'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

AUTH_USER_MODEL = 'core.User'
LOGIN_REDIRECT_URL = '/'

# ============================================================
# Login stays alive while you work (added) - the 72-hour clock
# restarts with every use, so you are never logged out in the
# middle of work. Left alone, the login ends by itself 72
# hours after the last use. Closing the browser does NOT log
# you out.
# ============================================================
SESSION_COOKIE_AGE = 60 * 60 * 72
SESSION_SAVE_EVERY_REQUEST = True
SESSION_EXPIRE_AT_BROWSER_CLOSE = False


# ============================================================
# ONLINE SETTINGS (added) - everything below only wakes up on
# the server. On this laptop nothing changes: no DATABASE_URL
# in the air, so the local sqlite file keeps working as before.
# ============================================================

# The hosting server speaks HTTPS to the visitor and plain HTTP
# to the app - this line lets Django know the visit is secure.
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Online database (Neon): the server hands the address over in
# an environment variable called DATABASE_URL. If it is there,
# the app uses that database instead of the local file.
_db_url = os.environ.get('DATABASE_URL')
if _db_url:
    try:
        import dj_database_url
        DATABASES = {'default': dj_database_url.parse(
            _db_url, conn_max_age=600, ssl_require=True)}
    except ImportError:
        pass

# Static files (the admin pages' CSS and such) for online use.
STATIC_ROOT = BASE_DIR / 'staticfiles'
try:
    import whitenoise  # noqa: F401
    if 'whitenoise.middleware.WhiteNoiseMiddleware' not in MIDDLEWARE:
        MIDDLEWARE.insert(
            1, 'whitenoise.middleware.WhiteNoiseMiddleware')
    STORAGES = {
        'default': {
            'BACKEND': 'django.core.files.storage.FileSystemStorage',
        },
        'staticfiles': {
            'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage',
        },
    }
except ImportError:
    pass
