# MeetScribe: AI-Powered Multilingual Meeting Transcription and Speaker Identification

A self-hosted web application that records long office meetings, separates speakers
(Person 1, Person 2, …), transcribes English and Hindi speech, translates it to English,
and shows a live, chronological, speaker-wise transcript. All AI runs locally
(Faster-Whisper, Pyannote Audio); no audio or text is sent to cloud services.

> **Status: Phase 3 of 8 (speech recognition).** Speaker diarization, the full live
> dashboard and post-meeting refinement are built in later phases. See [Roadmap](#roadmap).

## Architecture

```
Browser (React + TypeScript + MUI)
   │  REST /api/*        WebSocket /ws/*
   ▼
nginx (frontend container) ── serves the SPA, proxies /api, /ws, /admin
   ▼
Django + DRF + Channels (ASGI via uvicorn)  ── backend container
   │            │
   ▼            ▼
PostgreSQL     Redis ── channel layer + Celery broker
                 ▼
            Celery worker ── audio / AI processing (CPU by default, optional GPU)
```

| Container  | Purpose                                                         |
|------------|-----------------------------------------------------------------|
| `frontend` | nginx serving the built React app and reverse-proxying the API  |
| `backend`  | Django REST API, WebSockets, admin; runs migrations on start    |
| `worker`   | Celery worker for background jobs (assembling recordings)        |
| `asr-worker` | Celery worker running Faster-Whisper (one model per container)  |
| `beat`     | Celery beat (optional, `--profile beat`) for scheduled jobs     |
| `db`       | PostgreSQL 16                                                   |
| `redis`    | Redis 7 (Channels layer and Celery broker)                      |

Persistent volumes: `postgres_data`, `redis_data`, `recordings`, `exports`, `models`
(downloaded AI models are cached here so they survive container rebuilds).

## What Phase 1 delivers

- **Docker environment**: Compose stack above with health checks, restart policies,
  persistent volumes, `.env` configuration, and an optional GPU override file.
- **Django backend**: DRF REST API, Channels WebSockets with JWT authentication,
  Celery + Redis wiring, health endpoints, structured logging.
- **User authentication (Module 1)**:
  - Login / logout with JWT (short-lived access token, rotating refresh token that is
    blacklisted on logout).
  - Passwords hashed with Argon2; Django password validators (min. 10 characters, no
    common or numeric-only passwords). Login is rate limited.
  - Roles: **Administrator** and **User**. Administrators manage users (create, change
    role, reset password, deactivate). Users can edit their profile and change their password.
  - Audit log of logins, failed logins, logouts, user changes and meeting changes
    (admin-only API).
- **Meeting ownership and access**: `Meeting` model with a unique public Meeting ID (UUID),
  title, description, date/time, expected participants, maximum speakers (default 10),
  transcription mode, recording-consent flag. Owners and administrators can edit;
  owners can share a meeting read-only with other users; everyone else cannot see it.
- **React frontend**: login page, dashboard, meetings list with search/date filters and
  create/edit dialog, user management (admin), profile/password page, and a live-link
  indicator that holds an auto-reconnecting WebSocket.
- **Tests and CI**: 29 backend tests (pytest), frontend tests (Vitest), lint, and a
  GitHub Actions workflow that also builds the Docker images.

## What Phase 2 delivers: audio recording

- **Live meeting page** (`/meetings/<meeting id>`), laid out as the spec describes: controls,
  timer and microphone on the left, transcript area in the middle, audio and upload status on the right.
- **Recording controls**: Start (asks for recording consent first), Pause, Resume, Stop.
  The timer counts recorded time only; paused time is excluded.
- **Microphone selection**: any input the browser sees (built-in, USB, conference-room
  speakerphones), with switches for noise suppression, automatic gain and echo cancellation
  (off by default, since speakerphones usually cancel echo themselves), and a level meter.
- **Continuous chunked upload**: one `MediaRecorder` stream per meeting emits a chunk every
  5 seconds. Each chunk is saved to the browser's IndexedDB **before** upload and removed only
  after the server confirms it. Recording never waits for uploads or processing, so it keeps
  going until the user presses Stop.
- **Network interruptions**: uploads retry with exponential backoff (up to 30 s) and resume
  at once when the browser comes back online. Chunks survive a page reload or browser crash
  and upload when the meeting page is opened again.
- **Interrupted meetings**: if the page is reloaded, the microphone is unplugged or the PC
  restarts, the page offers **Continue recording**, which starts a new *take*. An unplugged
  microphone switches to the default microphone automatically.
- **Server storage**: chunks are written to the `recordings` volume, de-duplicated (safe to
  retry), validated (type, size, file signature) and joined in order into one stream per take.
  On Stop, a Celery task waits for chunks still in flight, then uses FFmpeg to join all takes
  into `meeting.wav` (mono, 48 kHz, 16-bit; RF64 for recordings over 4 GB). Original chunks are kept.
  Missing chunks are reported on the meeting instead of failing it.
- **Live status over WebSocket** (`/ws/meetings/<id>/`): recording state and chunk arrivals
  reach every viewer of the meeting without refreshing. Shared users can watch; only the owner
  or an administrator can record.

Known limits: on a reload or crash, up to one chunk (about 5 seconds) still buffered in the
browser can be lost. Browsers only allow microphone access on HTTPS or `localhost`.

### Storage layout

```
recordings/<meeting id>/take_001/000000.part   chunks as uploaded
recordings/<meeting id>/take_001.webm          chunks of take 1 joined in order
recordings/<meeting id>/meeting.wav            final recording (all takes)
```

Plan about 30 MB per hour for chunks plus 350 MB per hour for the 48 kHz WAV.

## What Phase 3 delivers: speech recognition

- **Faster-Whisper, fully local.** A dedicated `asr-worker` container loads the model once
  and transcribes audio while the meeting is still being recorded. Nothing is sent to a cloud service.
- **Live windows cut at pauses.** As chunks arrive, the worker decodes only the new audio,
  uses voice activity detection to find a pause, and transcribes up to it, so words are not
  cut in half. A per-take cursor and lock mean no segment is produced twice; a long monologue
  is cut at 28 s.
- **Language per utterance.** Speech is split into utterances at pauses of 0.7 s or more, and
  the language of each is detected among `ASR_LANGUAGES` (English and Hindi by default; add
  e.g. `mr,ta,bn` later). Restricting the list stops Whisper confusing Hindi with Urdu. When a
  second allowed language is also likely, the segment is marked **mixed** (Hinglish).
- **English translation.** English speech is kept as is. Other languages are transcribed in
  the original script (Devanagari for Hindi) *and* translated to English with Whisper's
  speech translation, so both transcript modes work:
  - **English**: English only.
  - **Original + English**: original speech with the English translation beneath.
- **Timestamps** for every segment and word, on the meeting timeline (pauses excluded,
  consistent across takes).
- **Live transcript panel** on the meeting page: chronological, auto-scrolling unless you
  scroll up, catches up after a reconnect, with language chips and per-language counts.
- **Isolation**: a transcription error is recorded on the take and never affects recording.

### Choosing a model

Measured on this project's test clip (71 s of alternating Hindi and English speech from
Google FLEURS) on a 4-vCPU cloud VM, int8:

| Model | Time to transcribe 71 s | Hindi → English translation |
|---|---|---|
| `small` | 38 s (about 2× faster than real time) | Often wrong ("In Kanan Desh, there were a lot of trees") |
| `medium` (default) | 158 s (about 2× slower than real time) | Good ("As there were no big forests in Kanandesh, wood was very expensive") |

English was transcribed almost word-perfectly by both. On CPU, `medium` falls behind a live
meeting and catches up afterwards; for real-time Hindi use a GPU (`docker-compose.gpu.yml`)
or more CPU cores. `large-v3` is more accurate still but needs a GPU for live use. Do **not**
use `turbo`/`large-v3-turbo`: it was trained without translation. These numbers are from one
short clip; Phase 8 measures WER and latency properly.

The model is downloaded from Hugging Face into the `models` volume the first time the
`asr-worker` starts (`python manage.py download_models` does it by hand). For a server with
no internet access, run it once where there is access, copy the volume, and set `HF_HUB_OFFLINE=1`.

## Quick start (Docker)

Requirements: Docker Engine 24+ with Docker Compose v2. 4 CPU cores and 8 GB RAM are
enough for Phase 1; AI phases need more (see [Hardware](#hardware-requirements)).

```bash
cp .env.example .env
# Edit .env: set DJANGO_SECRET_KEY, DJANGO_ADMIN_PASSWORD and POSTGRES_PASSWORD.
docker compose up -d --build
docker compose ps          # wait until backend shows "healthy"
```

Open <http://localhost:8080> and sign in with `DJANGO_ADMIN_USERNAME` /
`DJANGO_ADMIN_PASSWORD`. The first administrator is created automatically on first
start; later changes to those variables do not modify an existing administrator.

Useful commands:

```bash
docker compose logs -f backend worker
docker compose exec backend python manage.py createsuperuser
docker compose exec backend python manage.py shell
docker compose --profile beat up -d                     # also start Celery beat (re-queues stalled finalizations)
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d   # GPU worker
```

### GPU mode

CPU is the default, and the application never requires a GPU to start. On a host with
an NVIDIA GPU and the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/),
add `-f docker-compose.gpu.yml` to reserve the GPU for the worker and set
`AI_DEVICE=cuda`. (The CUDA-enabled worker image arrives with Phase 3.)

### HTTPS

Put the stack behind your organisation's TLS-terminating proxy or load balancer
(forwarding to the `frontend` port), then set in `.env`:

```
SECURE_COOKIES=true
SECURE_SSL_REDIRECT=true
SECURE_HSTS_SECONDS=31536000
CSRF_TRUSTED_ORIGINS=https://meetings.example.org
DJANGO_ALLOWED_HOSTS=meetings.example.org,backend
```

Browsers only allow microphone access on HTTPS (or `localhost`), so HTTPS is required
for recording from other machines. WebSockets automatically use `wss://` on HTTPS pages.

## Local development (without Docker)

Backend (Python 3.12+):

```bash
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export DJANGO_DEBUG=1            # uses SQLite and in-memory Channels/Celery when no DATABASE_URL/REDIS_URL
python manage.py migrate
python manage.py createsuperuser
uvicorn config.asgi:application --reload --port 8000
pytest                            # run tests
ruff check .                      # lint
```

To use PostgreSQL/Redis locally, set `DATABASE_URL` and `REDIS_URL` and start a worker
with `celery -A config worker -Q default -l INFO`.

Frontend (Node 22):

```bash
cd frontend
npm install
npm run dev       # http://localhost:5173, proxies /api and /ws to localhost:8000
npm test
npm run lint
npm run build
```

## API overview

| Method | Path | Who | Purpose |
|---|---|---|---|
| POST | `/api/auth/login/` | anyone | Get access + refresh tokens and profile |
| POST | `/api/auth/refresh/` | anyone | Rotate refresh token, new access token |
| POST | `/api/auth/logout/` | user | Blacklist refresh token |
| GET/PATCH | `/api/auth/me/` | user | View / edit own profile |
| POST | `/api/auth/change-password/` | user | Change own password |
| CRUD | `/api/auth/users/` | admin | User management (DELETE deactivates) |
| POST | `/api/auth/users/{id}/set-password/` | admin | Reset a user's password |
| CRUD | `/api/meetings/` | user | Meetings visible to the user; lookup by `meeting_id` |
| GET | `/api/meetings/{id}/recording/` | viewer | Recording status and takes |
| POST | `/api/meetings/{id}/recording/start/` | owner/admin | Start (`{"consent": true}` on first start) |
| POST | `/api/meetings/{id}/recording/pause/`, `/resume/` | owner/admin | Pause / resume |
| POST | `/api/meetings/{id}/recording/stop/` | owner/admin | Stop; body `{"final_sequences": {"1": 41}}` |
| GET / POST | `/api/meetings/{id}/chunks/` | viewer / owner | List chunks / upload one (multipart: `take`, `sequence`, `start_offset`, `end_offset`, `mime_type`, `file`) |
| GET | `/api/meetings/{id}/transcript/?after=<seconds>` | viewer | Transcript segments in time order |
| WS | `/ws/meetings/{id}/?token=<access>` | viewer | Live recording and `transcript.segment` events |
| GET | `/api/audit-logs/` | admin | Audit trail |
| GET | `/api/health/live/`, `/api/health/ready/` | anyone | Liveness / readiness (DB + Redis) |
| WS | `/ws/ping/?token=<access>` | user | Authenticated WebSocket check |

Meeting list filters: `search`, `date_from`, `date_to` (YYYY-MM-DD), `status`.

## Configuration

All settings come from environment variables; see [`.env.example`](.env.example) for the
full list with comments. Key ones: `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`,
`CSRF_TRUSTED_ORIGINS`, `POSTGRES_*`, `JWT_ACCESS_MINUTES`, `JWT_REFRESH_HOURS`,
`WEB_CONCURRENCY`, `CELERY_CONCURRENCY`, `AI_DEVICE`, `MEETING_DEFAULT_MAX_SPEAKERS`.

## Hardware requirements

These are planning estimates and will be replaced with measured results in Phase 8.

| Deployment | CPU | RAM | GPU | Notes |
|---|---|---|---|---|
| Phase 1 only | 2–4 cores | 4–8 GB | none | Web app and database |
| CPU transcription | 8+ cores | 16–32 GB | none | Slower than real time with larger Whisper models |
| GPU transcription | 8 cores | 32 GB | NVIDIA, 8–16 GB VRAM | Recommended for live transcription of long meetings |

Disk: plan roughly 1 GB per 10 hours of 16 kHz mono WAV, plus 5–10 GB for AI models.

## Roadmap

1. **Project setup**: Docker, React, Django, PostgreSQL, Redis, authentication ✓
2. **Audio recording**: browser microphone capture, continuous chunked upload, storage ✓
3. **Speech recognition**: Faster-Whisper, English/Hindi, translation, timestamps ← *this phase*
4. Speaker diarization: Pyannote, consistent speaker IDs
5. Live dashboard: WebSocket live transcript, speaker headings
6. Post-processing: full re-processing and refinement
7. Download and export: WAV/MP3, TXT/DOCX/PDF/SRT/JSON
8. Testing and optimisation: long meetings, WER/DER measurement, production hardening

## Repository layout

```
backend/            Django project (config/, apps/accounts, apps/meetings, apps/recordings, apps/transcription, apps/core)
frontend/           React + TypeScript (Vite) app, nginx config
docker-compose.yml  Full stack (CPU)
docker-compose.gpu.yml  Optional NVIDIA GPU override
.env.example        Sample configuration
```
