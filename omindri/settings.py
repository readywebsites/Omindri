"""
Django settings for omindri project.
Supports both Local Development (127.0.0.1:8000) and Live Production (omindri.com)
with independent databases, CORS, CSRF, and dist template serving.
"""

from pathlib import Path
import os

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(env_path: Path):
    """Lightweight .env loader (no external dependency required)."""
    if not env_path.exists():
        return
    try:
        for raw_line in env_path.read_text(encoding='utf-8').splitlines():
            line = raw_line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, val = line.split('=', 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and (key not in os.environ or not os.environ[key].strip()):
                os.environ[key] = val
    except Exception:
        pass


# Load optional backend/.env (local or live server overrides)
_load_dotenv(BASE_DIR / '.env')


def _csv_env(name: str, default=None):
    raw = os.environ.get(name, '').strip()
    if not raw:
        return list(default or [])
    return [item.strip() for item in raw.split(',') if item.strip()]


# Environment & Domain Configuration
DJANGO_ENV = os.environ.get('DJANGO_ENV', 'development').strip().lower()
IS_PRODUCTION = DJANGO_ENV == 'production'
LIVE_DOMAIN = os.environ.get('LIVE_DOMAIN', 'omindri.biz499.com').strip().lower().removeprefix('https://').removeprefix('http://').rstrip('/')
EXTRA_LIVE_DOMAINS = ['omindri.biz499.com', 'omindri.com']

# React Build Directory:
# Prefer backend/dist (deployed alongside backend), fallback to react-frontend/dist
_BACKEND_DIST_DIR = BASE_DIR / 'dist'
_FRONTEND_DIST_DIR = BASE_DIR.parent / 'react-frontend' / 'dist'
REACT_DIST_DIR = _BACKEND_DIST_DIR if (_BACKEND_DIST_DIR / 'index.html').exists() else _FRONTEND_DIST_DIR

# Security
SECRET_KEY = os.environ.get(
    'DJANGO_SECRET_KEY',
    'django-insecure-^i5g(bkqnvy3u#_7tw9s-6e&h@%nmb4x=7^wgl=7lo%9^3=l*$',
)
DEBUG = os.environ.get('DJANGO_DEBUG', 'False' if IS_PRODUCTION else 'True').strip().lower() in ('1', 'true', 'yes', 'on')

_all_live_domains = list(dict.fromkeys([LIVE_DOMAIN] + EXTRA_LIVE_DOMAINS))
_default_allowed_hosts = ['127.0.0.1', 'localhost']
for _domain in _all_live_domains:
    _default_allowed_hosts.extend([_domain, f'www.{_domain}', f'.{_domain}'])
if not IS_PRODUCTION:
    _default_allowed_hosts.append('*')

ALLOWED_HOSTS = list(dict.fromkeys(_default_allowed_hosts + _csv_env('DJANGO_ALLOWED_HOSTS')))

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'corsheaders',
    'core.apps.CoreConfig',
]

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.gzip.GZipMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

# In-memory cache for read-heavy store endpoints (auto-invalidated on admin/model edits)
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'omindri-store-cache',
        'TIMEOUT': 300,
    }
}

ROOT_URLCONF = 'omindri.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [REACT_DIST_DIR],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'omindri.wsgi.application'

# Database — Each environment (local & live server) uses its own independent SQLite DB
# Override with DJANGO_DB_PATH in backend/.env if needed.
DB_PATH = Path(os.environ.get('DJANGO_DB_PATH', str(BASE_DIR / 'db.sqlite3')))
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': DB_PATH,
    }
}

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Asia/Kolkata'
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'static'
STATICFILES_DIRS = [REACT_DIST_DIR / 'assets'] if (REACT_DIST_DIR / 'assets').exists() else []

# Media files - Stored in backend/uploaded_img
MEDIA_URL = '/uploaded_img/'
MEDIA_ROOT = BASE_DIR / 'uploaded_img'

# Origins for Local (127.0.0.1 / localhost) and Live Domain (omindri.com)
_LOCAL_ORIGINS = [
    'http://127.0.0.1:5173',
    'http://localhost:5173',
    'http://127.0.0.1:4173',
    'http://localhost:4173',
    'http://127.0.0.1:8000',
    'http://localhost:8000',
]

_LIVE_ORIGINS = []
for _domain in _all_live_domains:
    _LIVE_ORIGINS.extend([
        f'https://{_domain}',
        f'https://www.{_domain}',
        f'http://{_domain}',
        f'http://www.{_domain}',
    ])

# CORS Settings (explicit origins so credentials/cookies work cleanly on both local & live)
CORS_ALLOW_ALL_ORIGINS = False
CORS_ALLOW_CREDENTIALS = True
CORS_ALLOWED_ORIGINS = list(
    dict.fromkeys(_LIVE_ORIGINS + _LOCAL_ORIGINS + _csv_env('DJANGO_CORS_ALLOWED_ORIGINS'))
)
CORS_ALLOW_HEADERS = [
    'accept',
    'accept-encoding',
    'authorization',
    'content-type',
    'dnt',
    'origin',
    'user-agent',
    'x-csrftoken',
    'x-requested-with',
    'x-guest-id',
]

# CSRF Trusted Origins (essential for https://<domain>/admin/ and POST requests)
CSRF_TRUSTED_ORIGINS = list(
    dict.fromkeys(_LIVE_ORIGINS + _LOCAL_ORIGINS + _csv_env('DJANGO_CSRF_TRUSTED_ORIGINS'))
)

# Reverse Proxy & HTTPS Headers (for Nginx / Apache / Cloudflare on live server)
USE_X_FORWARDED_HOST = True
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Session & Cookie Settings
SESSION_COOKIE_HTTPONLY = False
SESSION_COOKIE_SAMESITE = 'Lax'
SESSION_SAVE_EVERY_REQUEST = False
SESSION_COOKIE_SECURE = IS_PRODUCTION
CSRF_COOKIE_SECURE = IS_PRODUCTION

# REST Framework settings
REST_FRAMEWORK = {
    'DEFAULT_RENDERER_CLASSES': (
        ['rest_framework.renderers.JSONRenderer']
        if IS_PRODUCTION
        else [
            'rest_framework.renderers.JSONRenderer',
            'rest_framework.renderers.BrowsableAPIRenderer',
        ]
    ),
}

# Email Configuration (Google Gmail SMTP via backend/.env)
EMAIL_BACKEND = os.environ.get(
    'EMAIL_BACKEND',
    'django.core.mail.backends.smtp.EmailBackend',
).strip()
EMAIL_HOST = os.environ.get('EMAIL_HOST', 'smtp.gmail.com').strip()
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_USE_TLS = os.environ.get('EMAIL_USE_TLS', 'True').strip().lower() in ('1', 'true', 'yes', 'on')
EMAIL_USE_SSL = os.environ.get('EMAIL_USE_SSL', 'False').strip().lower() in ('1', 'true', 'yes', 'on')
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '').strip()
EMAIL_HOST_PASSWORD = ''.join(os.environ.get('EMAIL_HOST_PASSWORD', '').split())
DEFAULT_FROM_EMAIL = (
    os.environ.get('DEFAULT_FROM_EMAIL', '').strip()
    or (f'Omindri <{EMAIL_HOST_USER}>' if EMAIL_HOST_USER else 'Omindri <no-reply@omindri.com>')
)
EMAIL_TIMEOUT = int(os.environ.get('EMAIL_TIMEOUT', '15'))

# PayU India Payment Gateway Configuration (via backend/.env)
# Defaults to Live production gateway (https://secure.payu.in/_payment).
# Set PAYU_MODE=test explicitly only when using PayU sandbox credentials.
PAYU_MERCHANT_KEY = os.environ.get('PAYU_MERCHANT_KEY', '').strip()
PAYU_MERCHANT_SALT = os.environ.get('PAYU_MERCHANT_SALT', '').strip()
PAYU_MODE = os.environ.get('PAYU_MODE', 'live').strip().lower()
PAYU_BASE_URL = (
    os.environ.get('PAYU_BASE_URL', '').strip()
    or (
        'https://test.payu.in/_payment'
        if PAYU_MODE in ('test', 'sandbox', 'uat')
        else 'https://secure.payu.in/_payment'
    )
)
PAYU_CALLBACK_BASE_URL = os.environ.get('PAYU_CALLBACK_BASE_URL', '').strip().rstrip('/')

# Shiprocket Shipping & Logistics Integration (https://app.shiprocket.in)
# Create a dedicated API User in Shiprocket -> Settings -> API -> Configure.
SHIPROCKET_BASE_URL = os.environ.get(
    'SHIPROCKET_BASE_URL',
    'https://apiv2.shiprocket.in/v1/external',
).strip().rstrip('/')
SHIPROCKET_EMAIL = os.environ.get('SHIPROCKET_EMAIL', '').strip()
SHIPROCKET_PASSWORD = os.environ.get('SHIPROCKET_PASSWORD', '').strip()
SHIPROCKET_PICKUP_LOCATION = os.environ.get('SHIPROCKET_PICKUP_LOCATION', 'Primary').strip() or 'Primary'
SHIPROCKET_PICKUP_PINCODE = os.environ.get('SHIPROCKET_PICKUP_PINCODE', '').strip()
SHIPROCKET_CHANNEL_ID = os.environ.get('SHIPROCKET_CHANNEL_ID', '').strip()
SHIPROCKET_WEBHOOK_TOKEN = os.environ.get('SHIPROCKET_WEBHOOK_TOKEN', '').strip()
SHIPROCKET_AUTO_SYNC = os.environ.get('SHIPROCKET_AUTO_SYNC', 'True').strip().lower() in ('1', 'true', 'yes', 'on')
SHIPROCKET_AUTO_ASSIGN_AWB = os.environ.get('SHIPROCKET_AUTO_ASSIGN_AWB', 'False').strip().lower() in ('1', 'true', 'yes', 'on')
SHIPROCKET_ORDER_PREFIX = os.environ.get('SHIPROCKET_ORDER_PREFIX', 'OMN-').strip() or 'OMN-'
SHIPROCKET_TIMEOUT = int(os.environ.get('SHIPROCKET_TIMEOUT', '20'))
SHIPROCKET_DEFAULT_WEIGHT_KG = float(os.environ.get('SHIPROCKET_DEFAULT_WEIGHT_KG', '0.3'))
SHIPROCKET_DEFAULT_LENGTH_CM = float(os.environ.get('SHIPROCKET_DEFAULT_LENGTH_CM', '15'))
SHIPROCKET_DEFAULT_BREADTH_CM = float(os.environ.get('SHIPROCKET_DEFAULT_BREADTH_CM', '12'))
SHIPROCKET_DEFAULT_HEIGHT_CM = float(os.environ.get('SHIPROCKET_DEFAULT_HEIGHT_CM', '6'))

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
