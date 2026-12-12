"""Django loyiha sozlamalari — Turniket tizimi (Dev + Standalone .exe)."""

import os
import sys
from pathlib import Path

# PyInstaller (--onefile / --onedir) rejimida resurslar (templates, static) sys._MEIPASS da bo'ladi,
# doimiy ma'lumotlar (db.sqlite3, logs) esa .exe yonida saqlanadi.
IS_FROZEN = getattr(sys, "frozen", False)
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
APP_DATA_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent.parent
BASE_DIR = BUNDLE_DIR

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "django-insecure-turnstile-$ecret-key-change-in-production!")

DEBUG = os.environ.get("DJANGO_DEBUG", "True" if not IS_FROZEN else "False").lower() in ("1", "true", "yes")

ALLOWED_HOSTS = ["*"]

# ─── Ilovalar ────────────────────────────────────────────────
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # 3rd-party
    "widget_tweaks",
    # Loyiha ilovalari
    "core",
]

# ─── Middleware ───────────────────────────────────────────────
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "core.middleware.ForcePasswordChangeMiddleware",
    "core.middleware.LicenseCheckMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "turnstile_project.urls"

# ─── Shablonlar ──────────────────────────────────────────────
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.translation_context",
            ],
        },
    },
]

WSGI_APPLICATION = "turnstile_project.wsgi.application"

# ─── Ma'lumotlar bazasi ──────────────────────────────────────
_custom_db_path = os.environ.get("DJANGO_DB_PATH", "").strip()
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": Path(_custom_db_path) if _custom_db_path else (APP_DATA_DIR / "db.sqlite3"),
        "OPTIONS": {
            "timeout": 30,
        },
    }
}

# ─── Parol validatsiyasi ─────────────────────────────────────
AUTH_PASSWORD_VALIDATORS = []

# ─── Lokalizatsiya ───────────────────────────────────────────
LANGUAGE_CODE = "uz"
TIME_ZONE = "Asia/Tashkent"
USE_I18N = True
USE_TZ = True

# ─── Statik fayllar ──────────────────────────────────────────
STATIC_URL = "/static/"
STATIC_ROOT = BUNDLE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = APP_DATA_DIR / "media"
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ─── Autentifikatsiya va Rollar ──────────────────────────────
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/login/"
