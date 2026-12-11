#!/usr/bin/env python3
"""
Build the test meetings used for the Phase 8 accuracy and load measurements.

Run on a PC with internet access (the sources are public datasets), then copy the
output folder to the server and replay it there:

    python scripts/eval/build_test_meetings.py --data ~/eval-sources --out ~/eval-meetings
    docker compose cp ~/eval-meetings backend:/tmp/eval
    docker compose exec backend python manage.py replay_meeting /tmp/eval/*.json

Sources (downloaded into --data when missing):
- LibriSpeech test-clean (English read speech, 40 speakers, speaker IDs and text)
- FLEURS hi_in / en_us dev (Hindi sentences with English translations of the same sentence)
- IndicTTS Hindi (one male and one female Hindi speaker, with text)
- AMI IHM/SDM test meeting EN2002b (a real far-field meeting; speaker turns only)

Each meeting is a 16 kHz mono WAV plus a JSON reference for manage.py replay_meeting.
Needs: numpy, soundfile, scipy, pyarrow, requests (pip install numpy soundfile scipy pyarrow requests).
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import random
import sys
import tarfile
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import soundfile as sf
from scipy.signal import resample_poly

SR = 16000
HF = "https://huggingface.co/datasets"
SOURCES = {
    "libri_test_clean.parquet": f"{HF}/openslr/librispeech_asr/resolve/refs%2Fconvert%2Fparquet/clean/test/0000.parquet",
    "ami_test0.parquet": f"{HF}/diarizers-community/ami/resolve/refs%2Fconvert%2Fparquet/sdm/test/0000.parquet",
    "fleurs/hi_dev.tsv": f"{HF}/google/fleurs/resolve/main/data/hi_in/dev.tsv",
    "fleurs/hi_dev.tar.gz": f"{HF}/google/fleurs/resolve/main/data/hi_in/audio/dev.tar.gz",
    "fleurs/en_dev.tsv": f"{HF}/google/fleurs/resolve/main/data/en_us/dev.tsv",
    "indictts_hi_female.parquet": f"{HF}/SPRINGLab/IndicTTS-Hindi/resolve/main/data/train-00002-of-00010.parquet",
    "indictts_hi_male.parquet": f"{HF}/SPRINGLab/IndicTTS-Hindi/resolve/main/data/train-00006-of-00010.parquet",
}


def fetch(data: Path) -> None:
    import requests

    for name, url in SOURCES.items():
        path = data / name
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        print(f"downloading {name}", file=sys.stderr)
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            tmp = path.with_suffix(path.suffix + ".part")
            with tmp.open("wb") as f:
                for block in r.iter_content(1 << 20):
                    f.write(block)
            tmp.replace(path)


def decode(raw: bytes) -> np.ndarray:
    audio, sr = sf.read(io.BytesIO(raw), dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != SR:
        audio = resample_poly(audio, SR, sr).astype(np.float32)
    peak = float(np.abs(audio).max()) or 1.0
    return audio * min(1.0, 0.7 / peak)  # similar loudness for every speaker


def speech_regions(audio: np.ndarray, gap: float = 0.5) -> list[tuple[float, float]]:
    """
    Where the (clean, single-speaker) utterance actually has speech: 10 ms frames within
    40 dB of the loudest frame, pauses shorter than `gap` bridged. Recordings start and end
    with silence, so this gives the speaker-turn boundaries a diarization reference needs.
    """
    hop = SR // 100
    frames = len(audio) // hop
    if frames == 0:
        return []
    rms = np.sqrt(np.mean(audio[: frames * hop].reshape(frames, hop) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    active = db > max(db.max() - 40.0, -55.0)
    regions, start, last = [], None, None
    for i, on in enumerate(active):
        if on:
            if start is None:
                start = i
            elif last is not None and (i - last) * 0.01 > gap:
                regions.append((start, last + 1))
                start = i
            last = i
    if start is not None:
        regions.append((start, last + 1))
    pad = 0.05
    return [
        (max(0.0, a * 0.01 - pad), min(len(audio) / SR, b * 0.01 + pad)) for a, b in regions if (b - a) * 0.01 >= 0.1
    ]


# ---------------------------------------------------------------------------
# Utterance pools: speaker -> list of {"audio", "text", "language", "english"}
# ---------------------------------------------------------------------------
def libri(data: Path) -> dict[str, list[dict]]:
    rows = pq.read_table(data / "libri_test_clean.parquet", columns=["audio", "speaker_id", "text", "id"]).to_pylist()
    pool: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: r["id"]):
        pool.setdefault(f"en-{r['speaker_id']}", []).append(
            {"raw": r["audio"]["bytes"], "text": r["text"].lower(), "language": "en", "english": ""}
        )
    return pool


def indictts(data: Path, limit: int = 120) -> dict[str, list[dict]]:
    pool = {}
    for gender in ("female", "male"):
        t = pq.read_table(data / f"indictts_hi_{gender}.parquet").slice(0, limit).to_pylist()
        pool[f"hi-{gender}"] = [
            {"raw": r["audio"]["bytes"], "text": r["text"], "language": "hi", "english": ""} for r in t
        ]
    return pool


def fleurs(data: Path) -> list[dict]:
    """Hindi sentences with the English text of the same sentence (one recording per sentence)."""
    english = {}
    with (data / "fleurs/en_dev.tsv").open(encoding="utf-8") as f:
        for row in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            english.setdefault(row[0], row[2])
    wanted, seen = {}, set()
    with (data / "fleurs/hi_dev.tsv").open(encoding="utf-8") as f:
        for row in csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            if row[0] in english and row[0] not in seen:
                seen.add(row[0])
                wanted[f"dev/{row[1]}"] = {"text": row[2], "english": english[row[0]], "language": "hi"}
    out = []
    with tarfile.open(data / "fleurs/hi_dev.tar.gz") as tar:
        for member in tar:
            if member.name in wanted:
                item = dict(wanted[member.name])
                item["raw"] = tar.extractfile(member).read()
                out.append(item)
    return out


# ---------------------------------------------------------------------------
# Meeting assembly
# ---------------------------------------------------------------------------
class Meeting:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        self.pieces: list[np.ndarray] = []
        self.segments: list[dict] = []
        self.t = 0.0

    def pause(self, short_share: float = 0.3) -> None:
        rng = self.rng
        gap = rng.uniform(0.15, 0.45) if rng.random() < short_share else rng.uniform(0.8, 1.8)
        self.pieces.append(np.zeros(int(gap * SR), np.float32))
        self.t += gap

    def say(self, speaker: str, item: dict, max_seconds: float = 35.0) -> None:
        audio = decode(item["raw"])
        if len(audio) > max_seconds * SR:
            return
        self.pieces.append(audio)
        regions = speech_regions(audio) or [(0.0, len(audio) / SR)]
        self.segments.append(
            {
                "start": round(self.t + regions[0][0], 3),
                "end": round(self.t + regions[-1][1], 3),
                "speech": [[round(self.t + a, 3), round(self.t + b, 3)] for a, b in regions],
                "speaker": speaker,
                "language": item["language"],
                "text": item["text"],
                "english": item.get("english", ""),
            }
        )
        self.t += len(audio) / SR

    def overlap_next(self, seconds: float) -> None:
        """Start the next utterance `seconds` before the previous one ends (simultaneous speech)."""
        n = int(seconds * SR)
        self.t -= seconds
        self.pieces.append(-n)  # marker resolved in write()

    def write(self, out: Path, name: str, title: str, unlabelled: bool = False) -> None:
        total = int(round(self.t * SR)) + SR
        mix = np.zeros(total + 60 * SR, np.float32)
        pos = 0
        for piece in self.pieces:
            if isinstance(piece, int):
                pos += piece
                continue
            mix[pos : pos + len(piece)] += piece
            pos += len(piece)
        mix = np.clip(mix[: pos + int(0.5 * SR)], -1, 1)
        sf.write(out / f"{name}.wav", mix, SR, subtype="PCM_16")
        segments = self.segments
        if unlabelled:
            segments = [dict(s, speaker="") for s in segments]
        ref = {"title": title, "audio": f"{name}.wav", "segments": segments}
        (out / f"{name}.json").write_text(json.dumps(ref, ensure_ascii=False, indent=1), encoding="utf-8")
        speakers = len({s["speaker"] for s in self.segments})
        print(f"{name}: {len(mix) / SR / 60:.1f} min, {len(self.segments)} utterances, {speakers} speakers")


def conversation(pool, speakers, turns, seed, *, overlap_share=0.0):
    m = Meeting(seed)
    used = dict.fromkeys(speakers, 0)
    order = list(speakers)  # everyone speaks once, then any order with repeats
    while len(order) < turns:
        order.append(m.rng.choice([s for s in speakers if s != order[-1]]))
    for i, spk in enumerate(order):
        items = pool[spk]
        item = items[used[spk] % len(items)]
        used[spk] += 1
        if i and overlap_share and m.rng.random() < overlap_share:
            m.overlap_next(m.rng.uniform(1.0, 2.5))
        else:
            m.pause()
        m.say(spk, item)
    return m


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True, help="Folder for the downloaded sources")
    parser.add_argument("--out", type=Path, required=True, help="Folder for the test meetings")
    parser.add_argument("--long-minutes", type=float, default=120, help="Length of the long-meeting test")
    args = parser.parse_args()
    args.data.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)
    fetch(args.data)

    en = libri(args.data)
    hi = indictts(args.data)
    rng = random.Random(8)
    english_speakers = sorted(en)

    conversation(en, rng.sample(english_speakers, 2), 24, 1).write(args.out, "en_2spk", "English, 2 speakers")
    conversation(en, rng.sample(english_speakers, 5), 40, 2).write(args.out, "en_5spk", "English, 5 speakers")
    conversation(en, rng.sample(english_speakers, 10), 60, 3).write(args.out, "en_10spk", "English, 10 speakers")
    conversation(hi, ["hi-female", "hi-male"], 30, 4).write(args.out, "hi_2spk", "Hindi, 2 speakers")
    mixed = {**hi, **{s: en[s] for s in rng.sample(english_speakers, 2)}}
    conversation(mixed, sorted(mixed), 36, 5).write(args.out, "mixed_4spk", "Hindi and English, 4 speakers")
    overlap = {s: en[s] for s in rng.sample(english_speakers, 3)}
    conversation(overlap, sorted(overlap), 30, 6, overlap_share=0.35).write(
        args.out, "overlap_3spk", "English, 3 speakers talking over each other"
    )

    # Hindi sentences with reference translations; FLEURS has no speaker IDs, so no speaker scoring.
    m = Meeting(7)
    for item in fleurs(args.data)[:45]:
        m.pause()
        m.say("?", item)
    m.write(args.out, "hi_translation", "Hindi translation (FLEURS)", unlabelled=True)

    # A real far-field meeting (AMI EN2002b, single distant microphone), first 10 minutes.
    t = pq.read_table(args.data / "ami_test0.parquet").slice(0, 1).to_pylist()[0]
    audio = decode(t["audio"]["bytes"])[: 600 * SR]
    sf.write(args.out / "ami_far_field.wav", audio, SR, subtype="PCM_16")
    segments = [
        {"start": s, "end": min(e, 600.0), "speaker": spk, "language": "en", "text": ""}
        for s, e, spk in zip(t["timestamps_start"], t["timestamps_end"], t["speakers"], strict=True)
        if s < 600
    ]
    ref = {"title": "AMI far-field meeting (speakers only)", "audio": "ami_far_field.wav", "segments": segments}
    (args.out / "ami_far_field.json").write_text(json.dumps(ref, indent=1), encoding="utf-8")
    print(f"ami_far_field: 10 min, {len(segments)} turns, {len({s['speaker'] for s in segments})} speakers")

    # Long meeting: 10 speakers, every utterance once, until the requested length.
    speakers = rng.sample(english_speakers, 10)
    m = Meeting(9)
    queue = {s: list(en[s]) for s in speakers}
    previous = None
    while m.t < args.long_minutes * 60 and any(queue.values()):
        choices = [s for s in speakers if queue[s] and s != previous] or [s for s in speakers if queue[s]]
        previous = m.rng.choice(choices)
        m.pause()
        m.say(previous, queue[previous].pop(0))
    m.write(args.out, "long_10spk", f"Long meeting, 10 speakers ({args.long_minutes:.0f} min target)")


if __name__ == "__main__":
    main()
