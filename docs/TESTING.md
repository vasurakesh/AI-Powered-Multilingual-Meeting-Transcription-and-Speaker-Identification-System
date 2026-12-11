# Testing and measured results (Phase 8)

This document records how the application was tested and the results actually measured.
Nothing here is a predicted or vendor figure. Every number comes from running the
application end to end, as described below. Re-run the same tools on your own deployment
hardware (see [Measuring on your own hardware](#measuring-on-your-own-hardware)) before
relying on any figure, because speed depends heavily on the CPU or GPU.

## How the tests were run

**The whole application, the way a browser uses it.** `python manage.py replay_meeting`
takes a meeting recording and does the following:

1. It encodes the recording once as WebM/Opus at 48 kHz, which is what Chrome and Edge record.
2. It cuts the stream into 5-second chunks at the same points `MediaRecorder` does.
3. It creates a meeting, starts recording and uploads the chunks over the REST API in real
   time (or faster), then presses Stop.
4. Live transcription, speaker detection, finalisation and post-meeting refinement then
   run in the normal Celery workers.
5. Both transcripts are collected and scored against a hand-made reference: the live one,
   and the final one after refinement.

No step is simulated: the same code paths serve real meetings.

**Test machine.**

| | |
|---|---|
| CPU | 4 vCPU (cloud VM, x86-64) |
| RAM | 16 GB |
| GPU | none |
| Workers | one `asr-worker` (concurrency 1), one `default` worker (concurrency 2) |
| Models | `small` for live transcription, `medium` for the final transcript |
| Mode | offline (`HF_HUB_OFFLINE=1`), with no network access for the backend and workers |

**Test meetings** (built by `scripts/eval/build_test_meetings.py` from public datasets).
Each one is a single WAV file with a reference: who spoke when, what was said and, for
Hindi, the English translation.

| Meeting | Length | Speakers | Content |
|---|---|---|---|
| English, 2 speakers | 3.3 min | 2 | LibriSpeech test-clean read speech, 24 turns |
| English, 5 speakers | 7.0 min | 5 | LibriSpeech, 40 turns, speakers return after others |
| English, 10 speakers | 10.5 min | 10 | LibriSpeech, 60 turns |
| Hindi, 2 speakers | 3.6 min | 2 | IndicTTS Hindi (one female, one male speaker), 30 turns |
| Hindi and English, 4 speakers | 4.7 min | 4 | 2 Hindi + 2 English speakers taking turns (language changes with the speaker) |
| Overlapping speech, 3 speakers | 3.5 min | 3 | LibriSpeech; 35% of turns start 1 to 2.5 s before the previous one ends |
| Hindi translation | 9.2 min | not labelled | 45 FLEURS Hindi sentences with their professional English translations |
| AMI far-field meeting | 10 min | 4 | A real meeting (AMI EN2002b) from a single distant microphone; speaker turns only |
| Long meeting | 92 min | 10 | LibriSpeech, 591 turns (see [Long meetings](#long-meetings-and-load)) |

Speaker boundaries in the references come from the audio itself: each utterance is trimmed
to where its speech starts and ends, and pauses inside it are bridged when they are under 0.5 s.

**Metrics.** Everything is implemented in `apps/evaluation/metrics.py`, which runs offline.

- **WER / CER**: word and character error rate of the original-language transcript, after
  lower-casing and removing punctuation.
- **chrF**: translation quality on a 0-100 scale. It is the character n-gram F-score used
  by sacreBLEU, and our implementation matches sacreBLEU to 0.01.
- **DER**: diarization error rate, computed in 10 ms frames with the best one-to-one
  mapping between speakers. It agrees with pyannote.metrics to within 0.5% (absolute).
  Results are given with no forgiveness collar, and with the common 0.25 s collar around
  every boundary.
- **Speaker attribution**: share of reference speech whose transcript ended up under the
  right person.
- **Language accuracy**: share of transcribed speech labelled with the right language.
- **Timestamp error**: the gap between when a sentence really starts and the start time
  the transcript gives it.

## Accuracy results

The live transcript uses Whisper `small`; the final transcript re-transcribes the whole
recording with `medium` and re-clusters every speaker turn. Rates are percentages (lower is
better, except chrF, attribution and language accuracy).

### Speech recognition and translation

| Meeting | Live WER | Final WER | Final CER | Language detection |
|---|---|---|---|---|
| English, 2 speakers | 3.2 | **2.3** | 0.9 | 100% |
| English, 5 speakers | 3.0 | **1.8** | 0.8 | 100% |
| English, 10 speakers | 3.9 | **2.4** | 1.1 | 100% |
| Hindi, 2 speakers | 37.2 | **21.4** | 8.2 | 100% |
| Hindi + English, 4 speakers | en 3.1, hi 36.3 | **en 4.6, hi 21.8** | en 2.4, hi 7.1 | 100% |
| Overlapping speech | 12.5 | **12.3** | 8.9 | 100% |
| Hindi (FLEURS news sentences) | 49.0 | **35.1** | 14.9 | 100% |

| Hindi → English translation | Live (`small`) | Final (`medium`) |
|---|---|---|
| chrF, 45 FLEURS sentences | 37.7 | **48.7** |

What this means:

- **English is transcribed accurately.** Final WER is about 2%, and most of the remaining
  errors are names and spellings ("Crasweller" written as "Crestweller").
- **Hindi word error rates look high, but most errors are spelling.** The character error
  rate is 7–15%. Typical errors are वर्चुअल written as वर्चूल, or मां as मा, and similar
  variants. Long, formal news sentences (FLEURS) are harder than conversational speech.
- **Translation keeps the meaning of most sentences but not every detail.** Examples from
  the test:
  - Reference: "They are still trying to determine just how large the crash was and how
    the Earth will be affected."
    Output: "They are still trying to find out how big the crash was and how the earth
    will be affected."
  - Reference: "Robin Uthappa made the innings highest score, 70 runs in just 41 balls…"
    Output: "Robin Uthappa scored 70 runs with only 41 balls, 11 4s and 2 6s."
  - Rare names and technical terms are where it fails. For example, "ocelots" in the
    reference came out as "Lodeskand".

  A larger final model (`REFINE_WHISPER_MODEL=large-v3`, best on a GPU) improves this.
- **Language detection is reliable.** It labelled every utterance correctly in all
  meetings, including meetings where the language changes with every speaker turn.
  Code-switching inside one sentence was not measured, because there is no reference data
  for it.

### Speaker identification

| Meeting | Speakers found (live → final) | Attribution | DER live | DER final | DER final, 0.25 s collar |
|---|---|---|---|---|---|
| English, 2 speakers | 2 → 2 of 2 | 100% | 6.4 | **4.2** | 0.3 |
| English, 5 speakers | 5 → 5 of 5 | 100% | 12.5 | **9.8** | 4.5 |
| English, 10 speakers | 10 → 10 of 10 | 100% | 10.0 | **8.1** | 3.7 |
| Hindi, 2 speakers | 2 → 2 of 2 | 100% | 3.6 | **3.5** | 0.5 |
| Hindi + English, 4 speakers | 5 → 4 of 4 | 99.1% → 100% | 8.6 | **7.4** | 2.0 |
| Overlapping speech, 3 speakers | 3 → 3 of 3 | 100% | 18.1 | **15.3** | 9.4 |
| AMI far-field real meeting | 10 → 5 of 4 | 81% → 77% | 60.5 | **60.0** | 54.4 (29.6 without overlapping speech) |

What this means:

- **Every speaker was found, numbered and followed correctly in every meeting with
  reasonable microphones.** This holds up to 10 speakers, including people who speak again
  after several others. The confusion part of the DER is 0–0.5%.
- **A single distant microphone in a lively meeting (AMI) is much harder.** 58% of that
  meeting's speech overlaps, so the full DER is dominated by overlap. Live detection also
  over-splits there (10 "people" for 4); the final pass reduces this to 5. See
  optimisation 2 below.
- **What remains in the DER is mostly timing at the start and end of sentences**, not
  wrong people. With the standard 0.25 s collar it drops to 0.3–4.5%. The timing fix
  below reduces it further.
- **Talking over each other:** the application gives each moment of speech to one
  speaker. Speech that overlaps another speaker is therefore counted as missed (14.6%
  missed in that test), and words spoken over each other are partly lost (WER 12%).
  Overlap-aware diarization needs the gated pyannote segmentation models, which the
  offline deployment does not use.

### Timestamps

The start time shown for a sentence was a median of 0.1–0.27 s from the true start of
speech, and 90% of sentences were within 0.34–0.47 s.

## Optimisations made from these results

**1. Sentence timing.** Segment times came from Whisper's own segment timestamps. Those are
rounded to 20 ms, and on these tests they consistently started about 0.2 s late and ended
about 0.4 s early. Segments now take their times from the voice-activity boundaries of the
clip. Whisper's times are used only when the two disagree by more than 1 s, which means
Whisper skipped a stretch of non-speech.

Measured again after the change, with the same meetings and models:

| Meeting | DER final, before → after | DER with 0.25 s collar, before → after | WER |
|---|---|---|---|
| English, 5 speakers | 9.8 → **7.8** | 4.5 → **2.5** | unchanged (1.8) |
| AMI far-field, overlap excluded, 0.25 s collar | 29.6 → **23.0** | | |

The speaker tables above were measured before this change.

**2. Quiet, distant microphones (tried, not kept).** The AMI far-field meeting is hard for
three reasons:

- The talkers sit far from a single table microphone, so the audio is about −42 dBFS on
  average.
- 58% of its speech overlaps another speaker.
- Its reference marks even short backchannels ("yeah", "mm").

Its full DER is 55%. Most of that is overlapping speech, which the application gives to one
speaker at a time. With overlap and a 0.25 s collar excluded, as many published benchmarks
do (and as in Phase 4), the DER is **23.0%**, and 5 speakers are reported for the 4 people.

We tried raising quiet windows to a normal speech level (−25 dBFS, at most +24 dB) before
voice-activity detection. It recovered more speech (missed speech went from 46% to 42%).
However, it also raised background talk, so speakers were confused more often (confusion
went from 7.0% to 9.8%, and DER without overlap from 23.0% to 24.4%). We therefore dropped
it.

The browser's automatic gain control, which is on by default, already levels quiet
microphones in real meetings. For rooms like this one, a better microphone placement helps
more than any setting. Use one microphone per 2–3 people, or a conference speakerphone in
the middle of the table.

## Long meetings and load

All on the same 4-vCPU machine, with `small` live and `medium` for the final transcript.

**92-minute meeting, 10 speakers, recorded in real time** (LibriSpeech, 591 turns,
replayed at 1x so the browser uploads a 5 s chunk every 5 s for 92 minutes):

| | Measured |
|---|---|
| Chunk upload time | median 0.028 s, slowest 0.089 s (1,101 chunks) |
| Live transcript delay | usually 5–20 s behind the speaker, at most 33 s; it did not grow over the meeting |
| Live transcript complete | 45 s after Stop |
| Final transcript ready | 71 min after Stop (0.78 × the meeting length) |
| Live WER / final WER | 4.6% / 4.4% |
| Speakers found | 10 of 10, live and final |
| DER live / final | 15.3% / **6.1%** (with 0.25 s collar: 10.6% / 1.3%) |
| Speaker attribution live / final | 90.2% / 100% |
| Meeting page with ~600 lines | opened in 2.6 s; browser memory 127 MB |

Memory (resident, peak) during the live part: `asr-worker` 2.1 GB, `default` worker
0.3 GB, backend 0.13 GB, Redis 8 MB. During the final pass the `asr-worker` peaked at
4.0 GB, because it loads `medium` next to `small`. PostgreSQL stayed under 0.9 GB summed over
its processes (shared memory counted more than once). The 1-minute load average stayed
under 3 while recording and reached 4 during the final pass.

Disk: the processed recording (`meeting.wav`, 48 kHz mono) is 528 MB for the 92 minutes,
that is **345 MB per hour**. The browser's original WebM is about 21 MB per hour. The
5-second chunks are deleted after finalising.

**Three meetings at the same time** (three copies of the 2-speaker meeting, each in real time):

| | Meeting 1 | Meeting 2 | Meeting 3 |
|---|---|---|---|
| Upload time, slowest chunk | 0.057 s | 0.054 s | 0.060 s |
| Live transcript, most behind | 62 s | 67 s | 51 s |
| Live transcript complete after Stop | 40 s | 25 s | 30 s |
| Final transcript after Stop | 8.7 min | 3.3 min | 6.0 min |
| Final WER / DER | 2.3% / 5.4% | 2.3% / 5.4% | 2.3% / 5.4% |

The single `asr-worker` takes the three meetings in turn. Accuracy is the same as for one
meeting, but the live transcript falls up to about a minute behind instead of 5–20 s, and the
final transcripts are produced one after another. **On a 4-vCPU CPU server, plan for one
live meeting at a time, or at most three if a minute of delay is acceptable.** For more,
use a GPU (see the README) or more CPU cores with more `asr-worker` containers.

**Four-hour recording, upload only** (the `asr-worker` stopped, chunks uploaded 32 times
faster than real time, to test the recording path on its own):

| | Measured |
|---|---|
| Chunks | 2,881, all accepted in order; upload time median 0.027 s, slowest 0.134 s |
| Finalising (joining and converting to `meeting.wav`) | 107 s after Stop |
| Files | `meeting.wav` 1.38 GB (14,400.0 s exactly), original WebM 86 MB; chunk files removed |
| Memory, peak | `default` worker 0.33 GB, backend 0.15 GB |

The recording path does not depend on transcription keeping up. If the speech workers are
slow or stopped, audio is still saved in full, and the transcript catches up later.

## Measuring on your own hardware

Copy the test meetings to the server, then replay them through the running application.
Building them needs internet access, so do that on another PC.

```bash
# On a PC with internet access (downloads ~2.5 GB of public test data):
pip install numpy soundfile scipy pyarrow requests
python scripts/eval/build_test_meetings.py --data ~/eval-sources --out ~/eval-meetings

# On the server:
docker compose cp ~/eval-meetings backend:/tmp/eval
docker compose exec backend python manage.py replay_meeting /tmp/eval/en_5spk.json --speed 4 --output /tmp/eval/report.json
docker compose exec backend python manage.py replay_meeting /tmp/eval/long_10spk.json --speed 1     # real time: live lag
docker compose exec backend python manage.py replay_meeting /tmp/eval/en_2spk.json --parallel 3    # 3 meetings at once
```

- `--speed 1` uploads in real time, like a live meeting. The report then shows how far
  live transcription falls behind (`live_behind_max_seconds`). If it keeps growing, the
  hardware cannot keep up with the live model: choose a smaller `WHISPER_MODEL`, add a
  GPU, or run another `asr-worker`.
- Your own recordings can be scored too. Write a reference JSON (format in
  `apps/evaluation/replay.py`) or pass a plain audio file for a speed test only.
- Test meetings are titled `[test] …`. Delete them afterwards from the meeting list.

The unit tests (`pytest` in `backend/`, `npm test` in `frontend/`) run in CI on every
pull request. They cover the API, permissions, recording assembly, the transcription and
speaker pipeline (with fake models), exports, retention, search, analytics and these
metrics.
