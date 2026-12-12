"""
Replay a recorded meeting through the running application, the way a browser would.

The audio is encoded once to WebM/Opus (what Chrome and Edge record), cut into 5 s pieces
at cluster boundaries, and uploaded chunk by chunk over the REST API in real time (or
faster). Live transcription, speaker detection, finalisation and refinement then run in
the normal workers. The transcripts produced live and after refinement are collected and,
when a reference is given, scored against it.
"""

from __future__ import annotations

import json
import mimetypes
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .metrics import HypSegment, RefSegment, score

CLUSTER_ID = b"\x1f\x43\xb6\x75"
CHUNK_SECONDS = 5.0
MIME = "audio/webm;codecs=opus"


# ---------------------------------------------------------------------------
# Reference files
# ---------------------------------------------------------------------------
@dataclass
class Reference:
    title: str
    audio: Path
    segments: list[RefSegment]
    speakers: int


def load_reference(path: Path) -> Reference:
    """
    {"title": "...", "audio": "meeting.wav",
     "segments": [{"start": 0.5, "end": 4.2, "speaker": "A", "language": "en",
                   "text": "what was said", "english": "translation if not English"}]}
    `audio` is relative to the JSON file. Segments without text are scored for speakers only.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    segments = [
        RefSegment(
            start=float(s["start"]),
            end=float(s["end"]),
            speaker=str(s["speaker"]),
            language=s.get("language", "en"),
            text=s.get("text", ""),
            english=s.get("english", ""),
            speech=[tuple(x) for x in s["speech"]] if s.get("speech") else None,
        )
        for s in data["segments"]
    ]
    return Reference(
        title=data.get("title") or path.stem,
        audio=(path.parent / data["audio"]).resolve(),
        segments=segments,
        speakers=len({s.speaker for s in segments}),
    )


# ---------------------------------------------------------------------------
# Browser-like chunks
# ---------------------------------------------------------------------------
@dataclass
class Chunk:
    sequence: int
    start: float
    end: float
    data: bytes


def probe_seconds(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(out.stdout.strip())


def browser_chunks(audio: Path, workdir: Path, chunk_seconds: float = CHUNK_SECONDS) -> list[Chunk]:
    """Encode like MediaRecorder (Opus in WebM, 48 kHz) and cut at cluster boundaries."""
    webm = workdir / "stream.webm"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", str(audio), "-ac", "1", "-ar", "48000", "-c:a", "libopus",
         "-b:a", "48k", "-application", "voip", "-f", "webm",
         "-cluster_time_limit", str(int(chunk_seconds * 1000)), "-cluster_size_limit", "4000000",
         str(webm)],
        check=True,
    )  # fmt: skip
    data = webm.read_bytes()
    starts = []
    pos = data.find(CLUSTER_ID)
    while pos != -1:
        starts.append(pos)
        pos = data.find(CLUSTER_ID, pos + 4)
    if not starts:
        raise RuntimeError("ffmpeg produced no WebM clusters")
    total = probe_seconds(audio)
    # The first chunk carries the WebM header with the first cluster, as in the browser.
    cuts = [0] + starts[1:] + [len(data)]
    chunks = []
    for i in range(len(cuts) - 1):
        start = min(i * chunk_seconds, total)
        end = min((i + 1) * chunk_seconds, total) if i < len(cuts) - 2 else total
        chunks.append(Chunk(i, round(start, 3), round(end, 3), data[cuts[i] : cuts[i + 1]]))
    return chunks


# ---------------------------------------------------------------------------
# A tiny API client (standard library only)
# ---------------------------------------------------------------------------
class Api:
    def __init__(self, base_url: str, token_factory):
        self.base = base_url.rstrip("/")
        self.token_factory = token_factory

    def _request(self, method: str, path: str, body: bytes | None = None, content_type: str | None = None):
        request = urllib.request.Request(self.base + path, data=body, method=method)
        request.add_header("Authorization", f"Bearer {self.token_factory()}")
        request.add_header("Accept", "application/json")
        if content_type:
            request.add_header("Content-Type", content_type)
        for attempt in range(5):
            try:
                with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310 (our own server)
                    raw = response.read()
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as exc:
                if exc.code < 500 or attempt == 4:
                    raise RuntimeError(f"{method} {path}: {exc.code} {exc.read()[:500]!r}") from exc
            except urllib.error.URLError:
                if attempt == 4:
                    raise
            time.sleep(2**attempt)
        return None

    def get(self, path: str):
        return self._request("GET", path)

    def post(self, path: str, payload: dict | None = None):
        return self._request("POST", path, json.dumps(payload or {}).encode(), "application/json")

    def upload(self, path: str, fields: dict, file_bytes: bytes, filename: str):
        boundary = uuid.uuid4().hex
        parts = []
        for name, value in fields.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
        mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {mime}\r\n\r\n".encode()
            + file_bytes
            + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode())
        return self._request("POST", path, b"".join(parts), f"multipart/form-data; boundary={boundary}")


# ---------------------------------------------------------------------------
# One replayed meeting
# ---------------------------------------------------------------------------
@dataclass
class ReplayResult:
    meeting_id: str = ""
    title: str = ""
    audio_seconds: float = 0.0
    speed: float = 1.0
    chunks: int = 0
    upload_seconds: float = 0.0
    upload_latency_median: float = 0.0
    upload_latency_max: float = 0.0
    live_behind_max: float = 0.0  # how far live transcription trailed the uploaded audio
    live_behind_at_stop: float = 0.0
    live_done_after_stop: float | None = None  # seconds from Stop until the live transcript was complete
    final_after_stop: float | None = None  # seconds from Stop until refinement finished
    processing_status: str = ""
    refine_summary: dict = field(default_factory=dict)
    live: list[dict] = field(default_factory=list)
    final: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _status(api: Api, meeting_id: str) -> dict:
    return api.get(f"/api/meetings/{meeting_id}/recording/")


def replay(
    api: Api,
    audio: Path,
    *,
    title: str,
    speakers: int = 2,
    speed: float = 1.0,
    timeout: float = 6 * 3600,
    wait: bool = True,
    log=print,
) -> ReplayResult:
    result = ReplayResult(title=title, speed=speed)
    with tempfile.TemporaryDirectory(prefix="replay-") as tmp:
        chunks = browser_chunks(audio, Path(tmp))
    result.chunks = len(chunks)
    result.audio_seconds = chunks[-1].end
    meeting = api.post(
        "/api/meetings/",
        {
            "meeting_title": title,
            "description": "Replayed by manage.py replay_meeting",
            "meeting_date": datetime.now(UTC).isoformat(),
            "expected_participants": max(1, speakers),
            "transcription_mode": "original_and_english",
            "recording_consent": True,
        },
    )
    mid = result.meeting_id = meeting["meeting_id"]
    api.post(f"/api/meetings/{mid}/recording/start/", {"consent": True})
    log(f"[{title}] meeting {mid}: {len(chunks)} chunks, {result.audio_seconds:.0f} s of audio at {speed}x")

    began = time.monotonic()
    latencies = []
    last_poll = 0.0
    last_logged = 0.0
    for chunk in chunks:
        due = began + chunk.end / speed  # a chunk exists only once its 5 s have been recorded
        if (delay := due - time.monotonic()) > 0:
            time.sleep(delay)
        sent = time.monotonic()
        api.upload(
            f"/api/meetings/{mid}/chunks/",
            {
                "take": 1,
                "sequence": chunk.sequence,
                "start_offset": chunk.start,
                "end_offset": chunk.end,
                "mime_type": MIME,
                "recorded_at": datetime.now(UTC).isoformat(),
            },
            chunk.data,
            f"chunk_{chunk.sequence:06d}.webm",
        )
        latencies.append(time.monotonic() - sent)
        if time.monotonic() - last_poll > 30:
            last_poll = time.monotonic()
            behind = _status(api, mid)["transcription"]["behind_seconds"]
            result.live_behind_max = max(result.live_behind_max, behind)
            if chunk.end - last_logged >= 600:  # a progress line every 10 minutes of audio
                last_logged = chunk.end
                log(f"[{title}] {chunk.end:.0f} s uploaded, live transcript {behind:.0f} s behind")
    result.upload_seconds = time.monotonic() - began
    latencies.sort()
    result.upload_latency_median = round(latencies[len(latencies) // 2], 3)
    result.upload_latency_max = round(latencies[-1], 3)
    status = _status(api, mid)
    result.live_behind_at_stop = status["transcription"]["behind_seconds"]
    result.live_behind_max = max(result.live_behind_max, result.live_behind_at_stop)

    stopped = time.monotonic()
    api.post(f"/api/meetings/{mid}/recording/stop/", {"final_sequences": {"1": chunks[-1].sequence}})
    if not wait:
        return result

    while time.monotonic() - stopped < timeout:
        status = _status(api, mid)
        state = status["processing_status"]
        if result.live_done_after_stop is None and state in ("post_processing", "completed", "failed"):
            result.live_done_after_stop = round(time.monotonic() - stopped, 1)
            result.live = api.get(f"/api/meetings/{mid}/transcript/")
            log(f"[{title}] live transcript complete {result.live_done_after_stop:.0f} s after Stop")
        if state in ("completed", "failed") and (
            status["refinement"]["refined_at"] or status["refinement"]["error"] or state == "failed"
        ):
            break
        if state == "completed" and status["audio_status"] in ("failed", "none"):
            break
        time.sleep(5)
    else:
        result.errors.append(f"Timed out after {timeout:.0f} s")
    result.processing_status = status["processing_status"]
    result.refine_summary = status["refinement"].get("summary") or {}
    if status["refinement"].get("error"):
        result.errors.append(f"Refinement: {status['refinement']['error']}")
    if status["refinement"]["refined_at"]:
        result.final_after_stop = round(time.monotonic() - stopped, 1)
    result.final = api.get(f"/api/meetings/{mid}/transcript/")
    log(f"[{title}] finished ({result.processing_status}) {time.monotonic() - stopped:.0f} s after Stop")
    return result


def hypothesis(segments: list[dict]) -> list[HypSegment]:
    return [
        HypSegment(
            start=float(s["start_timestamp"]),
            end=float(s["end_timestamp"]),
            speaker=None if s.get("speaker_id") is None else str(s["speaker_id"]),
            language=s.get("original_language") or "",
            original_text=s.get("original_text") or "",
            english_text=s.get("english_text") or "",
        )
        for s in segments
    ]


_SLIM_FIELDS = ("start_timestamp", "end_timestamp", "speaker_id", "original_language", "original_text", "english_text")


def _slim(segment: dict) -> dict:
    return {k: segment.get(k) for k in _SLIM_FIELDS}


def report(result: ReplayResult, reference: Reference | None) -> dict:
    out = {
        "title": result.title,
        "meeting_id": result.meeting_id,
        "audio_seconds": round(result.audio_seconds, 1),
        "speed": result.speed,
        "chunks": result.chunks,
        "upload_seconds": round(result.upload_seconds, 1),
        "upload_latency_median": result.upload_latency_median,
        "upload_latency_max": result.upload_latency_max,
        "live_behind_max_seconds": result.live_behind_max,
        "live_behind_at_stop_seconds": result.live_behind_at_stop,
        "live_done_after_stop_seconds": result.live_done_after_stop,
        "final_after_stop_seconds": result.final_after_stop,
        "processing_status": result.processing_status,
        "refine_summary": result.refine_summary,
        "errors": result.errors,
        "segments_live": len(result.live),
        "segments_final": len(result.final),
        # Kept so the run can be scored again against a corrected reference.
        "transcript_live": [_slim(s) for s in result.live],
        "transcript_final": [_slim(s) for s in result.final],
    }
    if reference is not None:
        out["reference_speakers"] = reference.speakers
        if result.live:
            out["live"] = score(reference.segments, hypothesis(result.live))
        if result.final:
            out["final"] = score(reference.segments, hypothesis(result.final))
    return out


def run_parallel(jobs: list[dict], **kwargs) -> list[ReplayResult]:
    """Several meetings at once (load test). Each job: replay() keyword arguments."""
    results: list[ReplayResult | None] = [None] * len(jobs)

    def work(i, job):
        try:
            results[i] = replay(**job, **kwargs)
        except Exception as exc:  # report and keep the other meetings going
            r = ReplayResult(title=job.get("title", ""))
            r.errors.append(repr(exc))
            results[i] = r

    threads = [threading.Thread(target=work, args=(i, job)) for i, job in enumerate(jobs)]
    for t in threads:
        t.start()
        time.sleep(1)
    for t in threads:
        t.join()
    return [r for r in results if r is not None]
