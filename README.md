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
   │  HTTPS /api/*       WSS /ws/*
   ▼
nginx (nginx container) ── terminates HTTPS on 443, redirects port 80 to HTTPS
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
| `nginx`    | HTTPS entry point (ports 80 and 443), self-signed or your own certificate |
| `frontend` | nginx serving the built React app and reverse-proxying the API  |
| `backend`  | Django REST API, WebSockets, admin; runs migrations on start    |
| `worker`   | Celery worker for background jobs (assembling recordings)        |
| `asr-worker` | Celery worker running Faster-Whisper (one model per container)  |
| `beat`     | Celery beat: recovery of interrupted work, retention policy     |
| `db-backup` | Database backup to `./backups` every 24 h (kept 14 days)       |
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
short clip; see [docs/TESTING.md](docs/TESTING.md) for WER and latency measured in Phase 8.

The model is downloaded from Hugging Face into the `models` volume the first time the
`asr-worker` starts (`python manage.py download_models` does it by hand). For a server with
no internet access, run it once where there is access, copy the volume, and set `HF_HUB_OFFLINE=1`.

## What Phase 4 delivers: speaker identification

- **Real diarization, by voice.** Every utterance is turned into Pyannote speaker embeddings
  (`pyannote/wespeaker-voxceleb-resnet34-LM`, run locally in the `asr-worker`). Speaker labels
  come from the voice, never from turn order.
- **Speaker changes without a pause.** Each utterance is scanned with 1.5 s windows. When the
  voice changes, the utterance is split at the quietest point nearby. Each speaker turn then
  gets its own language detection, transcription and translation.
- **Consistent IDs for the whole meeting.** Each speaker has a voice profile: a running
  average of their embeddings, stored in the database. A new voice is compared with every
  profile. It becomes **Person N+1** only if it matches none of them and is at least 1 s
  long. Person 1 speaking again after Person 2 is still Person 1.
  - Profiles that turn out to be the same voice are merged automatically. Speakers you have
    named are never merged automatically.
  - Each meeting has a cap on speakers (`max_speakers`, default 10).
- **Speaker management.**
  - The meeting page lists every detected speaker with speaking time, share of the meeting
    and number of turns.
  - You can rename a speaker (Person 1 → Chairman).
  - You can merge two speakers who are really one person.
  - You can reassign one turn to another speaker or to a new speaker, which undoes a wrong
    merge. Manual reassignments are marked, and later refinement keeps them.
  - Every change is audit-logged and pushed live to everyone viewing the meeting.
- **Speaker-wise chronological transcript.** Each turn sits under its speaker's heading in
  that speaker's colour. Turns stay in time order, and are never grouped by speaker.
- **Isolation.** If diarization fails, transcription continues without speaker labels.
- **Local only.** Pyannote 4's usage metrics (sent to pyannote.ai by default) are switched
  off (`PYANNOTE_METRICS_ENABLED=0`).

No Hugging Face token is needed: the embedding model is not gated. Overlapping speech, where
two people talk at once, goes to the dominant voice. Detecting overlap needs Pyannote's
segmentation model, which is gated, so it comes with full-meeting refinement in Phase 6.

### Measured accuracy

Measured on a 4-vCPU VM, through the same live windowing the worker uses. DER is the
diarization error rate (lower is better), scored with `pyannote.metrics` using a 0.25 s collar
and overlapping speech excluded.

| Test audio | Speakers | Speakers found | DER | Of which wrong speaker |
|---|---|---|---|---|
| LibriSpeech conversation, 4.7 min, 30 turns | 2 | 2 | 2.7% | 0.0% |
| LibriSpeech conversation, 6.1 min, 45 turns | 5 | 5 | 3.1% | 0.1% |
| LibriSpeech conversation, 9 min, 70 turns | 10 | 10 | 4.2% | 0.0% |
| AMI meeting EN2002b, first 10 min, one distant microphone (array 1, channel 1) | 4 | 10 | 26.8% | 8.6% |
| Browser run: Hindi and English, 64 s (see below) | 4 | 4 | n/a | 8 of 8 turns correct |

Notes on these results:

- In the LibriSpeech conversations, 30% of speaker changes had a gap shorter than 0.5 s.
  The remaining error is mostly speech that voice activity detection missed.
- AMI is a real meeting recorded from one microphone in the middle of the table. It is far
  harder:
  - Half of the extra speakers had less than 7 s of speech in total. They are short
    backchannels such as "yeah" and "mm-hmm" that did not match their speaker's profile.
  - The rest come from a real participant being split across two IDs, so merging
    duplicates matters here.
  - Expect noisy conference rooms to need the merge button now and then, until Phase 6
    re-clusters the whole meeting after it ends.
- Speaker embeddings took about 4% of real time on CPU (19 s for 9 min of audio).
- In the browser run, the browser played four voices through a fake microphone: two
  English (LibriSpeech) and two Hindi (FLEURS). One Hindi speaker returned later, and
  one English reply followed with only 0.3 s of silence. All 8 turns got the right person.

Tuning (`.env`):

- `DIARIZATION_MATCH_THRESHOLD` (0.45): lower it if one person keeps getting new IDs. Raise
  it if different people are merged.
- `DIARIZATION_DUPLICATE_THRESHOLD` (0.5): profiles at least this similar are treated as one
  person.

## What Phase 5 delivers: live dashboard

The meeting page is the live dashboard, for the person recording and for anyone the meeting
is shared with. Viewers get the same live view without the recording controls.

- **Live, chronological, speaker-wise transcript.** Recognised speech arrives over the
  WebSocket and is appended without reloading. Every turn sits under its speaker's heading,
  in that speaker's colour, with a timestamp beside each line. Turns stay in time order, so a
  speaker who talks again gets a new turn further down.
- **Scroll freely.**
  - The newest line stays in view while you are at the bottom.
  - When you scroll back, a "N new lines" button appears. It takes you to the latest line.
- **Left panel.**
  - Recording duration, recording and processing status, and controls.
  - Audio processing: how far the transcript trails the audio ("Transcribed 01:03 of 01:05
    received"). It is pushed live as `transcript.progress`. After Stop it shows the
    percentage of remaining audio being transcribed.
  - Speaker list, with the person speaking now highlighted.
  - Meeting details.
- **Right panel.** Speaker statistics (time, share and turns, with rename and merge), the
  language being spoken now, upload status and the recording file.
- **Header.** Number of speakers, languages heard and start time.
- **Home dashboard.** A "Live now" list of meetings that are recording, with a link to each
  live transcript.
- **Survives dropped connections.** When the live link comes back after a drop, the page
  reloads the transcript and speaker list. Changes made while it was offline appear, such as
  a speaker renamed or merged by someone else.
- **Long meetings.** Each speaker turn re-renders only when it changes, so new lines do not
  redraw the whole transcript.

Measured on a 4-vCPU VM with Chrome:

| Check | Result |
|---|---|
| Owner and a read-only viewer, 64 s meeting with 4 speakers | Both showed the same 8 turns with the same speaker headings |
| Web server killed mid-meeting, speaker renamed while it was down, server restarted | Recording continued. Viewer reconnected after about 10 s and showed the new name |
| 3,000-line, 4-hour meeting with 10 speakers (production build) | Page opens in 2.2 s. 20 new lines pushed live caused no long main-thread tasks |

## What Phase 6 delivers: post-meeting refinement

After **Stop**, once the live transcript has caught up with the audio, the recording is
processed again as a whole, and the result replaces the live (draft) transcript. It starts
automatically; the meeting shows **Refining** with a progress bar until the transcript is
marked **Final**.

- **Full re-transcription.** The final recording (`meeting.wav`) is transcribed again,
  with the same per-utterance language detection and Hindi→English translation as the live
  pass. `REFINE_WHISPER_MODEL` can name a larger model for this pass only (for example
  `small` live and `medium` or `large-v3` afterwards). With `REFINE_TRANSCRIBE=false` the
  live text is kept and only speakers are refined, which is much faster.
- **Re-transcribe with another model.** On a finished meeting, **Re-transcribe** opens a
  dialog to pick any Whisper model installed on the server (for example `large-v3` when
  `medium` missed words) and runs the whole final pass again with it: full transcription,
  translation and speaker matching. Manual edits are kept. Only models in the models volume
  are offered (`WHISPER_MODEL_CHOICES`, plus `WHISPER_MODEL` and `REFINE_WHISPER_MODEL`);
  add more to the offline bundle with `EXTRA_WHISPER_MODELS="small large-v3"`. Picking a
  model other than the live one makes the speech worker load it; if that worker also serves
  live meetings, it switches models between slices, so other live meetings run slower during
  the run (a separate final-pass worker, `REFINE_QUEUE=refine`, avoids this).
- **Speakers matched across the whole meeting.** Live diarization decides who is speaking
  utterance by utterance, so a short or noisy first turn can create an extra "Person N".
  Refinement clusters every speaker turn of the meeting together, dissolves "speakers" with
  too little speech to be a participant, links the result to the speakers found live (names
  given during the meeting are kept) and numbers them in order of first speech.
- **Timestamps reconciled.** Final timestamps come from each take's measured position in
  the final recording, so they match the downloadable audio.
- **Missing speech recovered.** Passages the live pass never transcribed (for example while
  the AI worker was restarting) are picked up, and the summary says how many.
- **Readability.** Sentences start with a capital and end with punctuation (`।` for Hindi).
  `TRANSCRIPT_REMOVE_FILLERS=true` also drops "um", "uh", "hmm" from the English text.
- **Manual edits win.** Click the pencil beside a line to correct its text (original and
  English). Edited lines are marked "Edited by …", keep the automatic text (shown on hover)
  and can be reverted. Refinement never overwrites an edited line or a speaker a person
  assigned by hand. **Refine again** re-runs the pass at any time, keeping edits.
- **Never at the expense of recording.** Refinement runs on the AI worker in slices of
  `REFINE_SLICE_SECONDS` of audio and re-queues itself in between, so live transcription of
  another meeting is not held up. If the worker restarts it continues where it stopped
  (`recover_stalled_refinements` in Celery beat re-queues a lost run). If it fails, the live
  transcript stays as it was and the error is shown with a **Retry** button. The original
  recording is never modified.

Measured on a 4-vCPU VM, CPU only, with the AI worker's internet access blocked
(`HF_HUB_OFFLINE=1`, proxy pointed at a closed port):

| Check | Result |
|---|---|
| 64 s meeting, 4 speakers (2 English, 2 Hindi), recorded in Chrome; `small` live, `medium` for refinement | Refinement took 75 s. Speakers 4 live, 4 final (correct). Hindi translations improved, e.g. "There were lots of wood there." became "The wood was very expensive." |
| Same meeting: one line corrected by hand, then **Refine again** | The edit was kept, marked "Edited by admin", with the automatic text on hover |
| Internet use | No requests from the web page to anything but the server; no Hugging Face requests in any worker log |

Speaker re-clustering on the Phase 4 evaluation set (speakers found, then diarization error rate):

| Recording | Live | After refinement |
|---|---|---|
| LibriSpeech, 5 speakers | 5 found, DER 3.1% | 5 found, DER 3.1% |
| LibriSpeech, 10 speakers | 10 found, DER 4.2% | 10 found, DER 4.2% |
| AMI far-field meeting (10 min, 4 speakers) | 10 found, DER 26.8% | 5 found, DER 28.0% |

On the far-field recording, refinement removes most of the extra "people" the live pass
created, at the cost of slightly more confusion between the two most similar voices.
Most of the remaining error there is speech missed or falsely detected by voice-activity
detection, not speaker confusion; Phase 8 measured it further (see
[docs/TESTING.md](docs/TESTING.md#optimisations-made-from-these-results)).

## Transcribing an uploaded audio file

**Transcribe a file** in the side menu takes an existing recording instead of a live meeting:

1. Drop or choose a file: MP3, WAV, M4A, AAC, OGG, OPUS, FLAC, WMA, AMR, WebM, or the
   audio track of a video file (anything FFmpeg can read), up to 2 GB (`UPLOAD_MAX_BYTES`).
2. Pick the speech recognition model. Only Whisper models installed on the server are
   listed (`WHISPER_MODEL_CHOICES`, plus `WHISPER_MODEL` and `REFINE_WHISPER_MODEL`); the
   default is the final-pass model. If a small model gets words wrong, transcribe the file
   again with a larger one (or use **Re-transcribe** on its meeting page).
3. **Transcribe.** The browser sends the file in parts of `UPLOAD_PART_BYTES` (16 MB), so
   the web server's 200 MB request limit never applies and a dropped connection only
   repeats one part. The server converts it with FFmpeg, then the same post-meeting pass as
   a recorded meeting transcribes it (Hindi→English translation included) and identifies
   the speakers.
4. When it finishes, **Download PDF** and **Download Word** appear (timestamps count from
   the start of the file). The file also becomes a meeting, so its transcript page, speaker
   names, search, analytics and every other download format work as usual, and
   **Original uploaded file** downloads it exactly as uploaded.

You can leave the page once the upload is done; progress continues on the server and the
file is listed under **Recent uploads**. An upload the browser never finished is deleted
after `UPLOAD_ABANDON_HOURS` (24) by the daily clean-up. Conversion runs on the `worker`
container, transcription on the speech worker (or the final-pass worker with
`REFINE_QUEUE=refine`), so a long file waits its turn with live meetings like a refinement
does. Measured locally: a 460 MB WAV (40 min) uploaded in 2 s over the loopback and was
converted in 7 s; a 78 s MP3 was transcribed with `small` on 4 vCPUs in 40 s.

## Dictation (one person)

**Dictation** in the side menu is a meeting without the meeting: press **Start dictation**, speak, and the
words appear as text a few seconds after you say them (Hindi is translated to English, as in meetings).
Pause and Resume work as in a meeting. Press **Stop** and the whole recording is transcribed again by the
post-meeting refinement, with `REFINE_WHISPER_MODEL`. When the final text is ready it can be copied or
downloaded as Word, PDF or TXT, written as plain paragraphs (a pause of 2.5 s or more starts a new one)
without speaker headings or timestamps. **Edit text** opens it in the meeting editor for corrections.

A dictation is stored as a meeting with `source=dictation` and one speaker (`POST /api/dictations/`), so
it uses the same models, workers, recording endpoints and downloads; it needs nothing to be installed.
Dictations are listed on the Dictation page only, not under Meetings or in Analytics
(`GET /api/meetings/?source=dictation`, or `source=all` for everything). Microphone access needs HTTPS
from other computers, as for meetings.

## What Phase 7 delivers: downloads and export

Every finished meeting has a **Download** button on its page and a download icon in the
meeting list. It offers:

| Kind | Format | Contents |
|---|---|---|
| Transcript | PDF | Print-ready: title, date, time, duration, languages, a speaker table (speaking time, share, turns), then each turn with its timestamps. Colours match the dashboard. |
| Transcript | Word (DOCX) | The same content, editable |
| Transcript | Text (TXT) | `MEETING TITLE:`, `DATE:`, … then `PERSON 1 (Chairman)` / `[10:05:12]` / text, as in the specification. UTF-8 with BOM and Windows line endings so Notepad shows Hindi correctly. |
| Transcript | Subtitles (SRT) | Cues timed against the downloadable recording, "Name: text", at most two lines per cue |
| Transcript | Data (JSON) | Meeting, speakers, speaker turns and every segment (original and English text, language, times, edit flags) |
| Recording | WAV | The processed meeting audio (48 kHz mono) |
| Recording | MP3 | The same, smaller (LAME VBR quality 2) |
| Recording | Original | The browser's WebM recording, untouched; a ZIP if the meeting has several takes (after a reload or microphone change) |

Options in the menu:

- **English** or **Original + English** (Hindi line, then its English translation).
- **Time of day** (`[10:05:12]`, in the browser's time zone) or **Since start** (`[00:02:15]`).

How it works:

- Files are built in the background by the `default` Celery worker and kept in
  `EXPORTS_ROOT/<meeting id>/`. Asking again for the same file with the same options
  reuses it unless the transcript, speaker names or audio changed since; an outdated copy
  is replaced. The WAV and a single-take original are served straight from the recording.
- Speakers appear in chronological order with consecutive lines merged into turns, and
  renamed speakers show as `PERSON 2 (Chairman)`. Manual edits are used; a transcript
  that is still being refined is labelled "Draft transcript".
- Downloads are authorised like the meeting itself (owner, admin, or a user allowed to
  view it). The browser gets a signed link that names the file and user and expires after
  `EXPORT_LINK_SECONDS` (default 5 minutes). Each download is written to the audit log.
- Everything works offline. The PDF fonts (Noto Sans and Noto Sans Devanagari, SIL Open
  Font License) are in the repository, and Hindi is shaped with HarfBuzz, so conjuncts and
  vowel signs print correctly. DOCX uses the fonts on the reader's PC ("Nirmala UI" for
  Hindi on Windows).

Checked in a real browser on a 64 s, 4-speaker English/Hindi meeting: all eight files
downloaded from the meeting page; the PDF and DOCX open with correct Hindi, and the WAV
(64.1 s), MP3 (64.2 s) and WebM play.

## Minutes of Meeting (Generate MoM)

When a meeting is transcribed and refined completely, the meeting page shows **Generate MoM**.
It reads the final (English) transcript and lists the meeting's **Action Points** (tasks,
requests, promises, follow-ups) and **Info Points** (facts, figures, decisions, updates,
announcements) in a table:

| S.No | Content | Category | Person | Date & Time |
|---|---|---|---|---|
| 1 | Vikram will send a formal reminder letter to Sharma Traders by Monday and copy the finance head. | Action Point | Vikram | Due: 21 Dec 2026 |
| 2 | Line two was down for six hours on Tuesday due to a motor failure; it is running normally now. | Info Point | Person 3 | 17 Dec 2026, 2:32 PM |

- **Person**: for an action point, who has to do it (the name used in the meeting, or the
  speaker who offered); for an info point, the speaker who said it.
- **Date & Time**: for an action point with a deadline, the deadline, worked out from the meeting
  date ("by Monday", "tomorrow 5 pm", "20th December", "end of the month"); otherwise when the
  point was said in the meeting.
- The table can be corrected on the page (edit, add, delete rows) and downloaded as
  **Excel (.xlsx)** or **Word (.docx)**, including the edits. If the transcript or speaker names
  change later, the page says so and offers **Generate again**.

The points are found by a local language model, **Qwen3-4B-Instruct-2507** (Apache 2.0),
converted to int8 for CTranslate2, the engine that already runs Whisper. Nothing leaves the
server. `scripts/offline-bundle.sh` downloads and converts it into the bundle (about 4 GB; the
conversion needs about 16 GB of RAM on the online PC); `MINUTES_MODEL=none` leaves it out. It
runs on the worker that makes the final transcript (`MINUTES_QUEUE`, `MINUTES_DEVICE`).

Speed, measured on a 4-vCPU server without a GPU: a 26-turn, 600-word meeting took 3 minutes,
so a one-hour meeting takes roughly 30–40 minutes on CPU. On a GPU it should take a minute or
two (not measured). `MINUTES_MODEL=Qwen/Qwen2.5-1.5B-Instruct` is about 3× faster on CPU but
found only half the points in the same test. If the model is not installed, Generate MoM still
works with simple keyword rules and says so on the page; the System page shows whether the
model is installed.

## What Phase 8 delivers: testing, search, analytics and operations

**Measured results.** [docs/TESTING.md](docs/TESTING.md) records how the application was
tested and what was actually measured on a 4-vCPU machine with no GPU, running offline:
English, Hindi and mixed meetings, 2, 5 and 10 speakers, overlapping speech, a real
far-field meeting, a 92-minute meeting and several meetings at once. In short:

| | Measured |
|---|---|
| English word error rate (final transcript) | 1.8–2.4% (4.4% on the 92-minute meeting) |
| Hindi word error rate / character error rate (final) | 21% / 8% |
| Hindi to English translation (chrF, final) | 48.7 |
| Language detected correctly (English / Hindi) | 100% of speech |
| Speakers found (2, 5 and 10 people) | all of them |
| Speaker error rate, DER (clean audio, final) | 4–8% |
| Sentence start time | median 0.1–0.3 s from the true start |
| Live transcript delay on CPU | about 5–20 s behind the speaker (one meeting at a time) |
| Final transcript on CPU | about 0.8 × the meeting length for English, 1.6–2.1 × for Hindi |

These are results on public test recordings, not guarantees. Run the same tools on your own
hardware and recordings before relying on them.

**Evaluation tools** (`apps/evaluation`, all offline):

- `python manage.py replay_meeting meeting.json` plays a recording into the running
  application exactly as a browser would (WebM chunks every 5 s, in real time or faster),
  waits for the live and final transcripts and scores them against a reference.
  `--parallel N` replays N meetings at once.
- `python manage.py score_report` re-scores a saved report.
- `scripts/eval/build_test_meetings.py` builds the test meetings from public datasets (run
  it on a PC with internet access and copy the output over).

**Optimisation.** Sentence times now come from the voice-activity boundaries rather than
Whisper's rounded timestamps, which lowered the speaker error rate (DER) on the 5-speaker
meeting from 9.8% to 7.8%. A gain boost for quiet far-field microphones was measured and
dropped, because it confused speakers more than it helped (details in TESTING.md).

**Search.** The meeting list has two new filters: **Words said in the meeting** searches every
transcript (original and English text) and shows the matching line with its time and
speaker, and **Speaker** finds meetings by a speaker's name or number (`Person 3`). On
PostgreSQL the transcript search uses a trigram index, so it stays fast with many meetings.

**Analytics page.** Totals (meetings, recorded hours, speakers, speaking turns), meetings
and hours per month, a table of recent meetings, and for any meeting each speaker's
speaking time, share, number of turns and longest turn.

**System page** (admins). Health of the database, Redis and each Celery worker, waiting
jobs per queue, the speech, speaker and refinement settings in use, retention settings and
disk use for recordings, exports and models.

**Retention and clean-up.** A scheduled job (every 6 hours, in the `beat` container, which
now always runs) applies `RETENTION_AUDIO_DAYS` (delete recordings but keep transcripts),
`RETENTION_MEETING_DAYS` (delete whole meetings) and `RETENTION_EXPORT_DAYS` (default 7).
`0` keeps forever, which is the default for meetings and audio. Every deletion is written to
the audit log. Deleting a meeting now also deletes its files, and the 5-second upload chunks
are removed once a recording is finalised (set `KEEP_CHUNK_FILES=true` to keep them).

**Backups.** The `db-backup` container dumps the database to `./backups` every
`BACKUP_INTERVAL_HOURS` (default 24) and keeps `BACKUP_KEEP_DAYS` (default 14).
`scripts/restore-db.sh <file>` restores a dump (it asks you to type `RESTORE` first), and
`scripts/backup-files.sh` archives the recordings and exports. Copy `./backups` and the
archive to another disk.

## Quick start (Docker)

Requirements: Docker Engine 24+ with Docker Compose v2. 4 CPU cores and 8 GB RAM are
enough for Phase 1; AI phases need more (see [Hardware](#hardware-requirements)).

```bash
cp .env.example .env
# Edit .env: set DJANGO_SECRET_KEY, DJANGO_ADMIN_PASSWORD and POSTGRES_PASSWORD,
# and PUBLIC_HOSTNAME to the IP address or DNS name people will open (e.g. 192.168.1.20).
# This server has internet access: let the AI worker download its models on first start.
sed -i 's/^HF_HUB_OFFLINE=.*/HF_HUB_OFFLINE=0/' .env
docker compose up -d --build
docker compose ps          # wait until backend shows "healthy"
```

For a server **without internet access**, see [Offline installation](#offline-installation).

Open `https://<PUBLIC_HOSTNAME>` (for example <https://localhost>) and sign in with `DJANGO_ADMIN_USERNAME` /
`DJANGO_ADMIN_PASSWORD`. The first administrator is created automatically on first
start; later changes to those variables do not modify an existing administrator.

Useful commands:

```bash
docker compose logs -f backend worker
docker compose exec backend python manage.py createsuperuser
docker compose exec backend python manage.py shell
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d   # GPU worker
```

### Offline installation

The application never needs the internet at runtime: speech recognition, translation and
speaker identification run on the server, and the web page loads no external fonts or
scripts. `HF_HUB_OFFLINE=1` (the default) stops the AI libraries from even trying to
connect. Only building the images and fetching the AI models needs a connection, so do that
once on any PC with internet and Docker, then copy the result to the server.

On a PC **with** internet (Linux, macOS or Windows with WSL; Docker running):

```bash
git clone <this repository> && cd <repository>
WHISPER_MODEL=medium scripts/offline-bundle.sh /path/to/usb/meetscribe-offline
# Includes the Minutes of Meeting model (MINUTES_MODEL, default Qwen/Qwen3-4B-Instruct-2507).
# Optional: REFINE_WHISPER_MODEL=large-v3 to add a larger model for the final pass,
#           EXTRA_WHISPER_MODELS="small large-v3" for more models to pick in Re-transcribe,
#           GPU=1 to include the NVIDIA GPU worker image.
```

The bundle (about 10–12 GB with `medium` and the minutes model) contains the Docker images, the AI models and the
application files. The script checks that the models load with networking disabled.

On the offline server (Docker Engine 24+ with Compose v2 already installed):

```bash
cd /path/to/usb/meetscribe-offline
./install.sh /opt/meetscribe        # loads images, copies models, creates .env with random secrets
cd /opt/meetscribe
nano .env                           # set PUBLIC_HOSTNAME and DJANGO_ADMIN_PASSWORD
docker compose up -d --no-build
```

To upgrade, build a new bundle and run `./install.sh /opt/meetscribe` again: it keeps your
`.env`, database and recordings, then `docker compose up -d --no-build` restarts with the
new version. If a model is missing, the AI worker's log says which one
(`docker compose logs asr-worker`); recording keeps working regardless.

### If a meeting shows "Audio processing failed"

The recording is always kept; only the transcript is missing. The meeting page shows the
reason under the error, and the **System** page (admins) shows whether each AI model is
installed.

- **"The Whisper model '…' is not installed on this server"**: the server is offline and the
  model named in `WHISPER_MODEL` or `REFINE_WHISPER_MODEL` is not in the models volume.
  Either set those to a model the bundle contains (the bundle holds the `WHISPER_MODEL`,
  `REFINE_WHISPER_MODEL` and `EXTRA_WHISPER_MODELS` it was built with, `medium` by default), or build a bundle with that model and run
  `scripts/offline-install.sh` again. Check with
  `docker compose exec asr-worker python manage.py download_models`, which lists missing
  models without going online.
- **Anything else**: look at the speech worker's log,
  `docker compose logs --tail 200 asr-worker`, and for recording problems
  `docker compose logs --tail 200 worker backend`. The `asr-worker` also lists missing
  models with `MODEL MISSING` when it starts.

After fixing the cause, restart the worker (`docker compose restart asr-worker`) and press
**Retry** on the meeting page. That transcribes the whole recording again.

### GPU mode

CPU is the default, and the application never needs a GPU to start. On a host with an
NVIDIA GPU, its driver and the
[NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/),
`docker-compose.gpu.yml` builds the CUDA image (`meetscribe-backend:gpu`) for the speech
workers and gives them the GPU:

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

Put `COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml` in `.env` to make plain
`docker compose` commands use it. An offline bundle built with `GPU=1` does this for you.

- **Supported cards:** Pascal (for example Quadro P6000, GTX 10xx) and newer. The image uses
  the CUDA 12.6 PyTorch wheels, because the CUDA 12.8 wheels no longer run on Pascal. For RTX 50
  (Blackwell) cards, set `TORCH_INDEX=https://download.pytorch.org/whl/cu128` before building.
  The driver must support CUDA 12 (version 525 or later; 550–580 recommended for Pascal).
- **Precision** is chosen automatically. Cards from Volta (compute capability 7.0) onward use
  `float16`. Pascal cards cannot run Whisper in `float16`, so they use `int8_float32`. Set
  `WHISPER_COMPUTE_TYPE` to override (for example `float32`).
- **Two GPUs:** add `COMPOSE_PROFILES=second-gpu` and `REFINE_QUEUE=refine` to `.env`. Both
  cards then transcribe live meetings. The `asr-worker` on GPU `GPU_LIVE_DEVICE` (default 0)
  does live transcription only. `asr-worker-2` on GPU `GPU_REFINE_DEVICE` (default 1) does live
  transcription and every final pass. Meetings held at the same time are spread over both
  cards, and a final pass never holds up live transcription on the first card. One meeting's
  live transcript is produced in order, a piece at a time, so a single meeting uses one card at
  any moment. On a GPU each worker keeps its Whisper models loaded (`WHISPER_KEEP_MODELS`).
- **Models:** on a GPU, `large-v3` is practical. It needs about 3 GB of GPU memory in
  `int8_float32` and is clearly better than `medium` for Hindi. A typical setup is
  `WHISPER_MODEL=medium` live and `REFINE_WHISPER_MODEL=large-v3` for the final transcript.
  With two large GPUs, `large-v3` can be used live too. Use `replay_meeting`
  (docs/TESTING.md) to check that it keeps up. Do not use `turbo`, because it cannot
  translate.

Step-by-step commands for an offline server with GPUs: [docs/GPU-OFFLINE-DEPLOY.md](docs/GPU-OFFLINE-DEPLOY.md).

Check that Docker can see the GPUs with
`docker run --rm --gpus all --entrypoint nvidia-smi meetscribe-backend:gpu`. The `asr-worker`
log names the device and precision when it loads a model (`Loading Whisper model … on cuda`).

### HTTPS

The `nginx` service serves the application over HTTPS on port 443 and redirects plain
HTTP on port 80 to HTTPS. Browsers only allow microphone access on HTTPS (or
`localhost`), so always open the HTTPS address when recording from another machine.
WebSockets automatically use `wss://`.

1. Set `PUBLIC_HOSTNAME` in `.env` to the IP address or DNS name that users type in the
   browser. It is added to `DJANGO_ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`
   automatically, and it is the name on the generated certificate.
2. Certificate:
   - **Self-signed (default).** If `nginx/certs/` is empty, the container creates a
     self-signed certificate for `PUBLIC_HOSTNAME` on first start. Each browser shows a
     warning once: choose *Advanced* → *Proceed*. After you change `PUBLIC_HOSTNAME`,
     delete `nginx/certs/fullchain.pem` and `nginx/certs/privkey.pem` and run
     `docker compose restart nginx` to generate a new one.
   - **Your own certificate.** Put `fullchain.pem` (certificate plus chain) and
     `privkey.pem` in `nginx/certs/`, then run `docker compose restart nginx`.
3. Ports default to 80 and 443. If they are taken, set `HTTP_PORT` / `HTTPS_PORT` in
   `.env` (for example `HTTPS_PORT=8443`, then open `https://<host>:8443`).

Upgrading from an earlier version: the app used to be on `http://<host>:8080`. Add
`PUBLIC_HOSTNAME`, `HTTP_PORT=80` and `HTTPS_PORT=443` to your existing `.env` (see
`.env.example`), set `SECURE_COOKIES=true`, and change `http://` origins in
`CSRF_TRUSTED_ORIGINS` / `CORS_ALLOWED_ORIGINS` to `https://`.

Keep `SECURE_SSL_REDIRECT=false`: nginx already redirects to HTTPS, and Django's own
redirect would break the internal health checks. To enable HSTS once you use a trusted
certificate, set `SECURE_HSTS_SECONDS=31536000`.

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
| GET | `/api/meetings/{id}/speakers/` | viewer | Detected speakers with speaking time, segments and turns |
| PATCH | `/api/meetings/{id}/speakers/{speaker_id}/` | owner/admin | Rename: `{"speaker_name": "Chairman"}` |
| POST | `/api/meetings/{id}/speakers/merge/` | owner/admin | Same person twice: `{"source": 5, "target": 2}` |
| PATCH | `/api/meetings/{id}/transcript/{segment_id}/speaker/` | owner/admin | Correct a segment: `{"speaker": 3}` or `{"new_speaker": true}` |
| PATCH | `/api/meetings/{id}/transcript/{segment_id}/` | owner/admin | Correct text: `{"original_text": "…", "english_text": "…"}` (automatic text kept) |
| POST | `/api/meetings/{id}/transcript/{segment_id}/revert/` | owner/admin | Back to the automatic text |
| POST | `/api/meetings/{id}/refine/` | owner/admin | Run post-meeting refinement again (edits are kept) |
| POST | `/api/dictations/` | user | Start a dictation: `{"title"?, "transcription_mode"?}`; returns a one-speaker meeting (`source=dictation`) to record with the recording endpoints |
| POST | `/api/uploads/` | user | Start transcribing a file: `{"file_name", "size_bytes", "whisper_model", "title"?, "max_speakers"?, "transcription_mode"?}`; returns the new meeting and `part_bytes` |
| GET / PUT | `/api/uploads/{id}/?offset=N` | viewer / owner | Bytes received so far / the next part as the raw body (`application/octet-stream`); 409 with `received_bytes` if out of order |
| POST | `/api/uploads/{id}/complete/` | owner/admin | All parts sent: convert and transcribe |
| GET / POST | `/api/meetings/{id}/exports/` | viewer | List exports / request one: `{"file_type": "pdf", "mode": "original_and_english", "timestamps": "clock", "tz": "Asia/Kolkata"}` (200 when ready, 202 while building). Types: `pdf`, `docx`, `txt`, `srt`, `json`, `wav`, `mp3`, `original`, `mom_xlsx`, `mom_docx` (Minutes of Meeting) |
| GET / POST | `/api/meetings/{id}/minutes/` | viewer / owner | Minutes of Meeting with its items / generate them from the final transcript (202; progress in `progress`) |
| POST | `/api/meetings/{id}/minutes/items/` | owner/admin | Add a row: `{"category": "action", "content": "…", "person": "…", "due_at": "…", "due_has_time": true}` |
| PATCH / DELETE | `/api/meetings/{id}/minutes/items/{item_id}/` | owner/admin | Correct or remove a row |
| GET | `/api/meetings/{id}/exports/{export_id}/` | viewer | Export status; `download_url` once ready |
| GET | `/api/downloads/{token}/` | signed link | The file itself (link expires after `EXPORT_LINK_SECONDS`) |
| GET | `/api/analytics/?date_from=&date_to=` | user | Totals, recording hours by month and per-meeting speakers/turns, for the meetings the user can see |
| GET | `/api/analytics/meetings/{id}/` | viewer | Speaker-wise speaking time, share of the meeting, turns, average and longest turn |
| GET | `/api/system/` | admin | Effective configuration, workers, waiting tasks and disk space |
| WS | `/ws/meetings/{id}/?token=<access>` | viewer | Live `recording.status`, `transcript.segment`, `transcript.progress`, `speakers.updated`, `refine.progress`, `transcript.refined` and `minutes.updated` events |
| GET | `/api/audit-logs/` | admin | Audit trail |
| GET | `/api/health/live/`, `/api/health/ready/` | anyone | Liveness / readiness (DB + Redis) |
| WS | `/ws/ping/?token=<access>` | user | Authenticated WebSocket check |

Meeting list filters: `search` (title), `date_from`, `date_to` (YYYY-MM-DD), `status`, `source` (`recording` or `upload`),
`transcript` (words said, original or English; each result then has `transcript_match`) and
`speaker` (a speaker name, or `Person 3`).

## Configuration

All settings come from environment variables; see [`.env.example`](.env.example) for the
full list with comments. Key ones: `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`,
`CSRF_TRUSTED_ORIGINS`, `POSTGRES_*`, `JWT_ACCESS_MINUTES`, `JWT_REFRESH_HOURS`,
`WEB_CONCURRENCY`, `CELERY_CONCURRENCY`, `AI_DEVICE`, `MEETING_DEFAULT_MAX_SPEAKERS`,
`HF_HUB_OFFLINE`, `REFINE_ENABLED`, `REFINE_TRANSCRIBE`, `REFINE_WHISPER_MODEL`, `WHISPER_MODEL_CHOICES`, `UPLOAD_MAX_BYTES`, `UPLOAD_PART_BYTES`, `UPLOAD_ABANDON_HOURS`, `TRANSCRIPT_REMOVE_FILLERS`, `EXPORT_LINK_SECONDS`,
`RETENTION_AUDIO_DAYS`, `RETENTION_MEETING_DAYS`, `RETENTION_EXPORT_DAYS`, `KEEP_CHUNK_FILES`,
`BACKUP_INTERVAL_HOURS`, `BACKUP_KEEP_DAYS`.

## Hardware requirements

Measured on a 4-vCPU, 16 GB RAM cloud VM with no GPU (full results in
[docs/TESTING.md](docs/TESTING.md)):

- **Live transcription with `small` keeps up with one meeting**, 5–20 s behind the speaker,
  for 92 minutes without falling further behind. Three meetings at once also worked, but up
  to about a minute behind.
- **The final transcript with `medium`** takes about 0.8 × the meeting length for English
  and 1.6–2.1 × for Hindi or mixed meetings (it translates as well).
- **Memory, peak:** `asr-worker` 2.1 GB while live, 4.0–4.3 GB during the final pass (both
  models loaded); `default` worker 0.33 GB; backend 0.15 GB; PostgreSQL under 1 GB; Redis
  under 20 MB.

| Deployment | CPU | RAM | GPU | What to expect |
|---|---|---|---|---|
| Web app only (no AI) | 2 cores | 4 GB | none | Recording, playback, export |
| Small team, CPU | 4 cores | 8 GB (16 GB comfortable) | none | One live meeting at a time; final transcript in about the meeting length |
| Several meetings, CPU | 8–16 cores | 16–32 GB | none | Run one `asr-worker` per 4 cores for parallel meetings |
| Busy or large-model | 8 cores | 32 GB | NVIDIA, 8–16 GB VRAM | Several live meetings, `large-v3` model, final transcript in minutes |

Only the 4-core row was measured. The other rows are estimates based on it, so check them
with `replay_meeting` (see docs/TESTING.md) on your own hardware.

**Disk:** the processed recording (48 kHz mono WAV) is about **345 MB per hour** and the
browser's original WebM about 21 MB per hour, so plan roughly 0.4 GB per meeting hour. Add about
2 GB for the AI models (`tiny`, `small`, `medium` and the speaker model; `large-v3` adds
3 GB), the Docker images, and database backups (`./backups`).

## Roadmap

1. **Project setup**: Docker, React, Django, PostgreSQL, Redis, authentication ✓
2. **Audio recording**: browser microphone capture, continuous chunked upload, storage ✓
3. **Speech recognition**: Faster-Whisper, English/Hindi, translation, timestamps ✓
4. **Speaker diarization**: Pyannote embeddings, consistent speaker IDs, speaker management ✓
5. **Live dashboard**: live speaker-wise transcript, processing progress, viewers, reconnection ✓
6. **Post-processing**: full re-transcription, whole-meeting speaker matching, transcript editing, offline installation ✓
7. **Download and export**: WAV/MP3/original, TXT/DOCX/PDF/SRT/JSON, signed download links ✓
8. **Testing and optimisation**: measured accuracy and load ([docs/TESTING.md](docs/TESTING.md)), transcript search, analytics, backups, retention ✓ ← *this phase*

## Repository layout

```
backend/            Django project (config/, apps/accounts, meetings, recordings, transcription, speakers, exports, analytics, evaluation, core)
frontend/           React + TypeScript (Vite) app, nginx config
nginx/              HTTPS entry point (Dockerfile, config template, certificate script, certs/)
scripts/            offline-bundle.sh / offline-install.sh, db-backup.sh, restore-db.sh, backup-files.sh, eval/build_test_meetings.py
docs/TESTING.md     How the application was tested and the measured results
docker-compose.yml  Full stack (CPU)
docker-compose.gpu.yml  Optional NVIDIA GPU override
.env.example        Sample configuration
```
