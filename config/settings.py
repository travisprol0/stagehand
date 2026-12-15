"""Django settings for stagehand (Talos monitor)."""

import os
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.environ.get("SECRET_KEY", "django-insecure-dev-only-change-me")

DEBUG = os.environ.get("DEBUG", "False").lower() in ("true", "1", "yes")

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "monitor",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


def _database_from_url(url: str) -> dict:
    parsed = urlparse(url)
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": parsed.path.lstrip("/"),
        "USER": parsed.username or "",
        "PASSWORD": parsed.password or "",
        "HOST": parsed.hostname or "",
        "PORT": str(parsed.port or 5432),
    }


def _database_from_env() -> dict:
    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        return _database_from_url(database_url)
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "stagehand"),
        "USER": os.environ.get("POSTGRES_USER", "stagehand"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", "stagehand"),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5433"),
    }


DATABASES = {"default": _database_from_env()}

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.environ.get("TIME_ZONE", "America/New_York")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATIC_ROOT.mkdir(parents=True, exist_ok=True)
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Monitor settings (used by later tickets)
HOST_NAME = os.environ.get("HOST_NAME", "talos")
METRICS_INTERVAL_SECONDS = int(os.environ.get("METRICS_INTERVAL_SECONDS", "10"))
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")
GITHUB_ORG = os.environ.get("GITHUB_ORG", "")
GITHUB_REPO = os.environ.get("GITHUB_REPO", "")
GITHUB_API_URL = os.environ.get("GITHUB_API_URL", "https://api.github.com")
# Minutes a heavy CI request may wait for an idle Talos before the dashboard flags it.
HEAVY_STALL_MINUTES = int(os.environ.get("HEAVY_STALL_MINUTES", "15"))


def _remote_hosts_from_env(env) -> dict[str, str]:
    """Map remote host name -> SSH target from REMOTE_HOSTS + REMOTE_<NAME>_SSH.

    Example: REMOTE_HOSTS=hermes REMOTE_HERMES_SSH=twelvetwo@192.168.50.65
    Empty REMOTE_HOSTS means local-only monitoring (the default).
    """
    import re

    from django.core.exceptions import ImproperlyConfigured

    names = [n.strip().lower() for n in env.get("REMOTE_HOSTS", "").split(",")]
    hosts: dict[str, str] = {}
    for name in filter(None, names):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", name):
            raise ImproperlyConfigured(
                f"REMOTE_HOSTS entry {name!r} is not a valid host name"
            )
        if name == env.get("HOST_NAME", "talos"):
            raise ImproperlyConfigured(
                f"REMOTE_HOSTS must not include HOST_NAME ({name!r})"
            )
        key = f"REMOTE_{name.upper().replace('-', '_')}_SSH"
        target = env.get(key, "").strip()
        if not target:
            raise ImproperlyConfigured(
                f"{key} is required for REMOTE_HOSTS entry {name!r}"
            )
        hosts[name] = target
    return hosts


REMOTE_HOSTS = _remote_hosts_from_env(os.environ)
