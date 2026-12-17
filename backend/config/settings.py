"""
Django settings for the meeting transcription backend.

Every deployment-specific value comes from environment variables (see the
repository's .env.example). Defaults are safe for local development only.
"""

import os
from datetime import timedelta
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


def env_int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


# ---------------------------------------------------------------------------
# Core
# ---------------------------------------------------------------------------
DEBUG = env_bool("DJANGO_DEBUG", False)
SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-only-insecure-secret-key-change-me"
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is off.")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third party
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "channels",
    # Local
    "apps.core",
    "apps.accounts",
    "apps.meetings",
    "apps.recordings",
    "apps.transcription",
    "apps.speakers",
    "apps.exports",
    "apps.analytics",
    "apps.minutes",
    "apps.evaluation",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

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

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------
DATABASES = {
    "default": dj_database_url.parse(
        env("DATABASE_URL", f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
        conn_max_age=env_int("DB_CONN_MAX_AGE", 60),
        conn_health_checks=True,
    )
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.ScopedRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "login": env("LOGIN_THROTTLE_RATE", "10/min"),
    },
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env_int("JWT_ACCESS_MINUTES", 15)),
    "REFRESH_TOKEN_LIFETIME": timedelta(hours=env_int("JWT_REFRESH_HOURS", 12)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

# ---------------------------------------------------------------------------
# CORS / CSRF / security
# ---------------------------------------------------------------------------
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://localhost:8080")
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "http://localhost:5173,http://localhost:8080")
# The name or IP address users open (served over HTTPS by the nginx service) is always allowed.
PUBLIC_HOSTNAME = env("PUBLIC_HOSTNAME", "")
if PUBLIC_HOSTNAME:
    _https_port = env("HTTPS_PORT", "443")
    _origin = f"https://{PUBLIC_HOSTNAME}" + ("" if _https_port == "443" else f":{_https_port}")
    if PUBLIC_HOSTNAME not in ALLOWED_HOSTS and "*" not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(PUBLIC_HOSTNAME)
    if _origin not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(_origin)

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
USE_X_FORWARDED_HOST = env_bool("USE_X_FORWARDED_HOST", True)
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", False)
SESSION_COOKIE_SECURE = env_bool("SECURE_COOKIES", not DEBUG)
CSRF_COOKIE_SECURE = env_bool("SECURE_COOKIES", not DEBUG)
SECURE_HSTS_SECONDS = env_int("SECURE_HSTS_SECONDS", 0)
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# ---------------------------------------------------------------------------
# Redis, Channels, Celery
# ---------------------------------------------------------------------------
REDIS_URL = env("REDIS_URL")

# Read timeout for the live-update (Channels) connections to Redis. Channels waits up to 5 s
# for each message with a blocking Redis read, and redis-py 8 also defaults to a 5 s read
# timeout, so idle WebSocket connections crashed with "Timeout reading from redis:6379" and
# live updates stopped. This must stay well above 5 s.
REDIS_SOCKET_TIMEOUT = float(env("REDIS_SOCKET_TIMEOUT", "30"))

if REDIS_URL:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {
                "hosts": [
                    {
                        "address": REDIS_URL,
                        "socket_timeout": REDIS_SOCKET_TIMEOUT,
                        "socket_connect_timeout": 5,
                        "socket_keepalive": True,
                    }
                ]
            },
        }
    }
else:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

CELERY_BROKER_URL = env("CELERY_BROKER_URL", REDIS_URL or "memory://")
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", REDIS_URL or "cache+memory://")
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", not REDIS_URL)
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TRACK_STARTED = True
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = env("TIME_ZONE", "Asia/Kolkata")

# ---------------------------------------------------------------------------
# I18N / time
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = env("TIME_ZONE", "Asia/Kolkata")
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static, media and storage paths (mounted as Docker volumes)
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = Path(env("STATIC_ROOT", str(BASE_DIR / "staticfiles")))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
if DEBUG:
    STORAGES["staticfiles"] = {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}

# Media is never served publicly: downloads will go through authorised API views.
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))
RECORDINGS_ROOT = Path(env("RECORDINGS_ROOT", str(MEDIA_ROOT / "recordings")))
EXPORTS_ROOT = Path(env("EXPORTS_ROOT", str(MEDIA_ROOT / "exports")))
# Download links for recordings and transcripts are signed and expire after this many seconds.
EXPORT_LINK_SECONDS = env_int("EXPORT_LINK_SECONDS", 300)

# Retention policy, applied daily by Celery Beat (0 = keep forever).
RETENTION_AUDIO_DAYS = env_int("RETENTION_AUDIO_DAYS", 0)  # recordings; transcripts stay
RETENTION_MEETING_DAYS = env_int("RETENTION_MEETING_DAYS", 0)  # whole meetings, transcripts included
RETENTION_EXPORT_DAYS = env_int("RETENTION_EXPORT_DAYS", 7)  # generated downloads (rebuilt on request)
# Keep each uploaded 5 s chunk file after the recording is finalized (they duplicate the take streams).
KEEP_CHUNK_FILES = env_bool("KEEP_CHUNK_FILES", False)
MODELS_ROOT = Path(env("MODELS_ROOT", str(BASE_DIR / "models")))

# ---------------------------------------------------------------------------
# Application settings
# ---------------------------------------------------------------------------
MEETING_DEFAULT_MAX_SPEAKERS = env_int("MEETING_DEFAULT_MAX_SPEAKERS", 10)
MEETING_MAX_SPEAKERS_LIMIT = env_int("MEETING_MAX_SPEAKERS_LIMIT", 20)
AI_DEVICE = env("AI_DEVICE", "cpu")  # "cpu" or "cuda"; used from Phase 3

# Audio recording (Phase 2)
FFMPEG_BINARY = env("FFMPEG_BINARY", "ffmpeg")
FFPROBE_BINARY = env("FFPROBE_BINARY", "ffprobe")
AUDIO_CHUNK_MAX_BYTES = env_int("AUDIO_CHUNK_MAX_BYTES", 10 * 1024 * 1024)
AUDIO_ALLOWED_MIME_TYPES = env_list("AUDIO_ALLOWED_MIME_TYPES", "audio/webm,audio/ogg,audio/mp4")
AUDIO_FINAL_SAMPLE_RATE = env_int("AUDIO_FINAL_SAMPLE_RATE", 48000)
# Audio files uploaded for transcription (any format FFmpeg can read). The browser sends them in
# parts of UPLOAD_PART_BYTES, so the web server's request size limit (200 MB) is never reached.
UPLOAD_MAX_BYTES = env_int("UPLOAD_MAX_BYTES", 2 * 1024 * 1024 * 1024)
UPLOAD_PART_BYTES = env_int("UPLOAD_PART_BYTES", 16 * 1024 * 1024)
# An upload that has not received data for this long is deleted (the browser was closed mid-upload).
UPLOAD_ABANDON_HOURS = env_int("UPLOAD_ABANDON_HOURS", 24)
# After Stop, wait this long without new chunks before finalizing a take whose last chunk is unknown.
RECORDING_FINALIZE_GRACE_SECONDS = env_int("RECORDING_FINALIZE_GRACE_SECONDS", 60)
# Finalize anyway (marking gaps) if chunks are still missing after this long.
RECORDING_FINALIZE_MAX_WAIT_SECONDS = env_int("RECORDING_FINALIZE_MAX_WAIT_SECONDS", 1800)

# Speech recognition (Phase 3) - Faster-Whisper, fully local
ASR_ENABLED = env_bool("ASR_ENABLED", True)
# tiny, base, small, medium, large-v3 (or a local path). medium or large-v3 recommended for Hindi.
# Note: "turbo"/"large-v3-turbo" cannot translate, so do not use them when Hindi is expected.
WHISPER_MODEL = env("WHISPER_MODEL", "medium")
WHISPER_DEVICE = env("WHISPER_DEVICE", AI_DEVICE)
# Empty = automatic: int8 on CPU; on an NVIDIA GPU float16 when it supports it (Volta, compute
# capability 7.0, and newer), otherwise int8_float32 (Pascal cards such as the Quadro P6000).
WHISPER_COMPUTE_TYPE = env("WHISPER_COMPUTE_TYPE", "")
# Keep every Whisper model a worker has loaded (live and final-pass models) instead of swapping
# them. Default: on with a GPU (plenty of memory, slow to reload), off on CPU (saves RAM).
WHISPER_KEEP_MODELS = env_bool("WHISPER_KEEP_MODELS", WHISPER_DEVICE == "cuda")
WHISPER_CPU_THREADS = env_int("WHISPER_CPU_THREADS", 0)  # 0 = all cores
WHISPER_BEAM_SIZE = env_int("WHISPER_BEAM_SIZE", 5)
WHISPER_DOWNLOAD_ROOT = env("WHISPER_DOWNLOAD_ROOT", "")  # default: Hugging Face cache (HF_HOME)
# Whisper models a person may pick for one run (re-transcribe a meeting, transcribe an uploaded file).
# Only those installed in the models volume are offered; WHISPER_MODEL and REFINE_WHISPER_MODEL always count.
WHISPER_MODEL_CHOICES = env_list("WHISPER_MODEL_CHOICES", "tiny,base,small,medium,large-v2,large-v3")
ASR_LANGUAGES = env_list("ASR_LANGUAGES", "en,hi")
ASR_MIXED_LANGUAGE_THRESHOLD = float(env("ASR_MIXED_LANGUAGE_THRESHOLD", "0.2"))
ASR_MIN_WINDOW_SECONDS = float(env("ASR_MIN_WINDOW_SECONDS", "6"))
ASR_MAX_WINDOW_SECONDS = float(env("ASR_MAX_WINDOW_SECONDS", "28"))
ASR_MIN_PAUSE_MS = env_int("ASR_MIN_PAUSE_MS", 500)
# A pause at least this long starts a new utterance (language is detected per utterance).
ASR_UTTERANCE_PAUSE_MS = env_int("ASR_UTTERANCE_PAUSE_MS", 700)
ASR_MAX_UTTERANCE_SECONDS = float(env("ASR_MAX_UTTERANCE_SECONDS", "25"))

# Speaker diarization (Phase 4) - Pyannote speaker embeddings, fully local
DIARIZATION_ENABLED = env_bool("DIARIZATION_ENABLED", True)
# Ungated, CC-BY-4.0 speaker-embedding model (or a local path). No Hugging Face token needed.
DIARIZATION_EMBEDDING_MODEL = env("DIARIZATION_EMBEDDING_MODEL", "pyannote/wespeaker-voxceleb-resnet34-LM")
DIARIZATION_DEVICE = env("DIARIZATION_DEVICE", AI_DEVICE)
# Default upper bound on speakers per meeting (each meeting can set its own max_speakers).
DIARIZATION_MAX_SPEAKERS = env_int("DIARIZATION_MAX_SPEAKERS", 10)
# Cosine similarity a voice needs to a known speaker's profile to be that speaker.
DIARIZATION_MATCH_THRESHOLD = float(env("DIARIZATION_MATCH_THRESHOLD", "0.45"))
# Speaker changes inside an utterance: windows closer than this (cosine distance) are the same voice.
DIARIZATION_CHANGE_THRESHOLD = float(env("DIARIZATION_CHANGE_THRESHOLD", "0.7"))
# Two speakers whose voice profiles are at least this similar are merged automatically (one person split in two).
DIARIZATION_DUPLICATE_THRESHOLD = float(env("DIARIZATION_DUPLICATE_THRESHOLD", "0.5"))
# Speaker turns shorter than this are merged into a neighbour; a new speaker needs at least this much speech.
DIARIZATION_MIN_TURN_SECONDS = float(env("DIARIZATION_MIN_TURN_SECONDS", "1.0"))
# Post-meeting refinement (Phase 6): after the recording is finalized, reprocess it as a whole.
# All speech turns of the meeting are clustered together; turns closer than this (cosine distance) are one voice.
DIARIZATION_RECLUSTER_THRESHOLD = float(env("DIARIZATION_RECLUSTER_THRESHOLD", "0.55"))
# A speaker found live keeps its number and name if the refined voice is at least this similar.
DIARIZATION_KEEP_SPEAKER_SIMILARITY = float(env("DIARIZATION_KEEP_SPEAKER_SIMILARITY", "0.3"))
REFINE_ENABLED = env_bool("REFINE_ENABLED", True)
# true: transcribe the whole recording again (best result, takes about as long as live transcription).
# false: keep the live text and only refine speakers and timestamps (fast).
REFINE_TRANSCRIBE = env_bool("REFINE_TRANSCRIBE", True)
# Whisper model for the final pass; empty = WHISPER_MODEL. A larger model (e.g. large-v3) is more accurate
# but must be available offline too (python manage.py download_models --model large-v3).
REFINE_WHISPER_MODEL = env("REFINE_WHISPER_MODEL", "")
# Audio processed per task run. Refinement re-queues itself between slices, so live meetings are not held up.
REFINE_SLICE_SECONDS = float(env("REFINE_SLICE_SECONDS", "300"))
REFINE_WINDOW_SECONDS = float(env("REFINE_WINDOW_SECONDS", "60"))
# Remove filler words (um, uh, erm, hmm) from the English text of the final transcript.
TRANSCRIPT_REMOVE_FILLERS = env_bool("TRANSCRIPT_REMOVE_FILLERS", False)

# Pyannote 4 sends usage metrics to pyannote.ai unless disabled; keep everything local by default.
os.environ["PYANNOTE_METRICS_ENABLED"] = "1" if env_bool("PYANNOTE_METRICS_ENABLED", False) else "0"

# Queue for the post-meeting pass. "asr" (default): the speech worker does live and final
# transcription in turn. "refine": a second speech worker (for example on a second GPU, see
# docker-compose.gpu.yml) does only the final pass, so neither worker has to swap models.
REFINE_QUEUE = env("REFINE_QUEUE", "asr")

# Minutes of Meeting (MoM): a local instruction-following model, run with CTranslate2 like Whisper,
# finds the action points and information points in the final transcript. Offline: the model is
# converted once by `python manage.py download_models` (scripts/offline-bundle.sh does this) into
# MODELS_ROOT/llm/<name>. Without it, keyword rules make a simpler first draft.
MINUTES_AI_ENABLED = env_bool("MINUTES_AI_ENABLED", True)
# Hugging Face model (converted on download) or the path of a converted model. Qwen instruct models
# (ChatML) are supported. Qwen3-4B-Instruct-2507 (Apache 2.0, 4 GB in int8) is accurate; on a CPU-only
# server Qwen/Qwen2.5-1.5B-Instruct is about 4x faster but misses and misattributes more points.
MINUTES_MODEL = env("MINUTES_MODEL", "Qwen/Qwen3-4B-Instruct-2507")
MINUTES_DEVICE = env("MINUTES_DEVICE", WHISPER_DEVICE)
MINUTES_COMPUTE_TYPE = env("MINUTES_COMPUTE_TYPE", "")  # empty = automatic, as for Whisper
MINUTES_CHUNK_WORDS = env_int("MINUTES_CHUNK_WORDS", 1200)  # transcript words given to the model at a time
MINUTES_MAX_NEW_TOKENS = env_int("MINUTES_MAX_NEW_TOKENS", 1500)
MINUTES_KEEP_MODEL = env_bool("MINUTES_KEEP_MODEL", WHISPER_KEEP_MODELS)
# Worker queue: by default the post-meeting pass queue (the second GPU when there is one).
MINUTES_QUEUE = env("MINUTES_QUEUE", REFINE_QUEUE)

CELERY_TASK_ROUTES = {
    "minutes.generate_minutes": {"queue": MINUTES_QUEUE},
    "transcription.refine_meeting": {"queue": REFINE_QUEUE},
    "transcription.*": {"queue": "asr"},
}

CELERY_BEAT_SCHEDULE = {
    "recover-stalled-finalizations": {
        "task": "recordings.recover_stalled_finalizations",
        "schedule": 600.0,
    },
    "recover-stalled-refinements": {
        "task": "transcription.recover_stalled_refinements",
        "schedule": 600.0,
    },
    "apply-retention": {
        "task": "recordings.apply_retention",
        "schedule": 6 * 3600.0,
    },
}

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
LOG_LEVEL = env("LOG_LEVEL", "INFO")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "%(asctime)s %(levelname)s [%(name)s] %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "standard"},
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        "django": {"handlers": ["console"], "level": LOG_LEVEL, "propagate": False},
        "audit": {"handlers": ["console"], "level": "INFO", "propagate": False},
    },
}
