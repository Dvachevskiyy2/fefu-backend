import os
from pathlib import Path
from secrets import token_urlsafe
from tempfile import NamedTemporaryFile


def local_secret_key():
    path = Path(__file__).resolve().parent.parent / ".django-secret-key"
    if not path.exists():
        # При одновременном запуске процессов сохраняем только первый готовый ключ.
        with NamedTemporaryFile(dir=path.parent, prefix=path.name, delete=False) as tmp:
            tmp.write(token_urlsafe(48).encode("ascii"))
        try:
            os.link(tmp.name, path)
        except FileExistsError:
            pass
        finally:
            os.unlink(tmp.name)
    return path.read_text(encoding="ascii").strip()


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY") or local_secret_key()
DEBUG = False
LANGUAGE_CODE = "ru"
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "[::1]"]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.sessions",
    "club",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "club.middleware.ApiSessionMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "club.middleware.ApiLoginRequiredMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
]
# Для локального запуска по HTTP флаг не нужен.
SESSION_COOKIE_SECURE = os.getenv("DJANGO_HTTPS") == "1"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_FAILURE_VIEW = "club.auth_views.csrf_failure"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
APPEND_SLASH = False
ROOT_URLCONF = "club.urls"
WSGI_APPLICATION = "club.wsgi.application"
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("POSTGRES_DB", "club"),
        "USER": os.getenv("POSTGRES_USER", "club"),
        "PASSWORD": os.getenv("POSTGRES_PASSWORD", "club-dev"),
        "HOST": os.getenv("POSTGRES_HOST", "127.0.0.1"),
        "PORT": os.getenv("POSTGRES_PORT", "5432"),
        "OPTIONS": {
            "connect_timeout": 5,
            "options": "-c lock_timeout=2s -c statement_timeout=4s",
        },
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

DATA_UPLOAD_MAX_MEMORY_SIZE = 64 * 1024
DATA_UPLOAD_MAX_NUMBER_FIELDS = 16
REQUEST_TIMEOUT = 3
