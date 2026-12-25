import os
import secrets
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
env = os.getenv
VAST_LIVE = env("VAST_LIVE", "1") == "1"
PROD = env("PRODUCTION") == "1"
SECRET_KEY = env("SECRET_KEY") or secrets.token_urlsafe(48)
SITE = env("SITE", "http://127.0.0.1:8077").rstrip("/")
if PROD and (
    len(env("SECRET_KEY", "")) < 48 or not SITE.startswith("https://") or not env("POSTGRES_HOST")
):
    raise ImproperlyConfigured("Check SECRET_KEY, SITE and POSTGRES_HOST")
ALLOWED_HOSTS = [SITE.split("/")[2].split(":")[0], "localhost", "127.0.0.1"]
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = PROD
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_AGE = 14400
SECURE_REFERRER_POLICY = "same-origin"
ROOT_URLCONF = "radar.urls"
INSTALLED_APPS = [
    "django.contrib." + s for s in "admin auth contenttypes sessions messages staticfiles".split()
] + ["radar"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "radar.guard.Guard",
]
TEMPLATES = [
    dict(
        BACKEND="django.template.backends.django.DjangoTemplates",
        DIRS=[BASE_DIR / "templates"],
        APP_DIRS=True,
        OPTIONS={
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    )
]
DATABASES = {
    "default": dict(
        ENGINE="django.db.backends.sqlite3", NAME=BASE_DIR / "local.sqlite3", OPTIONS={"timeout": 15}
    )
}
if env("POSTGRES_HOST"):
    DATABASES["default"] = dict(
        ENGINE="django.db.backends.postgresql",
        NAME="radar",
        USER="radar",
        PASSWORD=os.environ["POSTGRES_PASSWORD"],
        HOST=env("POSTGRES_HOST"),
        CONN_MAX_AGE=60,
        CONN_HEALTH_CHECKS=True,
    )
LANGUAGE_CODE = "ru"
TIME_ZONE = "UTC"
TELEGRAM_REVIEW = env("TELEGRAM_REVIEW", "1" if env("TELEGRAM_OWNER_ID") else "0") == "1"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "assets"]
WHITENOISE_USE_FINDERS = True
DATA_UPLOAD_MAX_NUMBER_FIELDS = 150
CSRF_TRUSTED_ORIGINS = [SITE]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation." + s}
    for s in [
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
        "UserAttributeSimilarityValidator",
    ]
]
RETENTION = int(env("RETENTION", "90"))
if not 1 <= RETENTION <= 3650:
    raise ImproperlyConfigured("RETENTION")
EXTRA_DOMAINS = env("EXTRA_DOMAINS", "").split(",")
