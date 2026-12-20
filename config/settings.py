"""
Django settings for the AquaMind project.

`config` is the main project; the five apps listed in INSTALLED_APPS hold the features.
Machine-specific values come from environment variables, read from a `.env` file (see .env.example).
Without POSTGRES_DB, the project uses SQLite, which is enough for development and for CI.
"""
import os
from pathlib import Path

# The project root folder (the one that contains manage.py).
BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Loads a simple .env file (KEY=value lines) into the environment, without an extra package."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    """Reads a true/false environment variable ("1", "true", "yes" or "on" mean true)."""
    return os.environ.get(name, str(default)).lower() in {"1", "true", "yes", "on"}


# ---------------------------------------------------------------------------
# Security: development defaults. A real deployment sets these in .env.
# ---------------------------------------------------------------------------
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = [h for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h]

# ---------------------------------------------------------------------------
# Applications: Django's built-in apps, then the five AquaMind apps
# ---------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # AquaMind apps
    "accounts",          # Whole team: technician and audit manager profiles, login and sign-up
    "infrastructure",    # Eya: sites, zones, pipes, pumps, work orders, 3D view, failure risk
    "consumption",       # Adem: meters, readings, CSV import, leak detection, forecast, tariffs, bills
    "quality_leaks",     # Mostapha: water tests, alert rules, leak incidents
    "sustainability",    # Ebrahim: targets, projects, measured benefits, budget optimisation, audits
]

# Run on every request: security headers, sessions, CSRF protection, login, messages.
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# The main URL file; it sends each address prefix to one app's urls.py with include().
ROOT_URLCONF = "config.urls"

# Shared templates are in templates/; each app also has its own templates/ folder (APP_DIRS).
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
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

# ---------------------------------------------------------------------------
# Database: PostgreSQL when POSTGRES_DB is set in .env, otherwise SQLite
# ---------------------------------------------------------------------------
if os.environ.get("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["POSTGRES_DB"],
            "USER": os.environ.get("POSTGRES_USER", "aquamind"),
            "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
            "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
            "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

# Refuse passwords that are too short, too common, only digits or too close to the username.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Language and time: English interface; dates stored in UTC and shown in Tunis time.
LANGUAGE_CODE = "en-us"
TIME_ZONE = "Africa/Tunis"
USE_I18N = True
USE_TZ = True

# Static files are part of the code (CSS, JavaScript); media files are created while the app runs.
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"   # filled by collectstatic, for deployment
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"   # not shared on the web: trained AI models and reports

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Tests use an empty, temporary AI model folder (see config/test_runner.py).
TEST_RUNNER = "config.test_runner.IsolatedMLTestRunner"

# Login: these are URL names from config/urls.py.
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "home"
LOGOUT_REDIRECT_URL = "login"

# ---------------------------------------------------------------------------
# AquaMind settings
# ---------------------------------------------------------------------------

# Folder of the AI models trained by "python manage.py train_models" or the Train button, saved with joblib.
# Not in git (media/ is in .gitignore). When a model file is missing, a simple rule is used instead.
AQUAMIND_ML_DIR = Path(os.environ.get("AQUAMIND_ML_DIR", str(MEDIA_ROOT / "ml")))
# Explicit path of the failure-risk model; empty means AQUAMIND_ML_DIR / "failure_risk.joblib".
AQUAMIND_FAILURE_MODEL_PATH = os.environ.get("AQUAMIND_FAILURE_MODEL_PATH", "")

# Unit prices used by estimate_replacement_cost() on pipes and pumps.
# EXAMPLE VALUES: to be replaced with validated prices (quotes, official price list).
AQUAMIND_REPLACEMENT_COSTS = {
    "pipe_tnd_per_m_per_100mm": {
        "HDPE": 60,
        "PVC": 45,
        "Galvanized steel": 110,
        "Cast iron": 140,
        # Former French names, for pipes entered before the app was translated.
        "PEHD": 60,
        "Acier galvanisé": 110,
        "Fonte": 140,
        "default": 80,
    },
    "pipe_install_tnd_per_m": 25,
    "pump_tnd_per_kw": 900,
    "pump_fixed_tnd": 600,
}
