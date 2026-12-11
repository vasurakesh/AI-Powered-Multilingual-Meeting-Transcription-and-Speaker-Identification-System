"""
Online speaker diarization.

Two steps run for every utterance the live pipeline finds:

1. `find_turns` splits the utterance into speaker turns. Short overlapping windows
   are embedded and clustered, so a speaker change without a pause is still caught.
2. `match_speakers` links each local voice to the meeting's known speakers by
   comparing its embedding with each speaker's voice profile. Only a voice that
   matches nobody becomes a new "Person N", which keeps IDs stable for the whole
   meeting instead of creating a speaker per turn.

Both steps are plain numpy over an `embed` function, so they are tested without models.
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from apps.transcription.audio import SAMPLE_RATE

EmbedFn = Callable[[list[np.ndarray]], np.ndarray]

WINDOW_SECONDS = 1.5
HOP_SECONDS = 0.75
MAX_PROFILE_AUDIO_SECONDS = 20.0


@dataclass
class Turn:
    start: float  # seconds within the utterance
    end: float
    label: int  # local voice, 0..n-1 in order of appearance


@dataclass
class LocalVoice:
    label: int
    embedding: np.ndarray
    seconds: float


def _cluster(embeddings: np.ndarray, threshold: float) -> np.ndarray:
    if len(embeddings) < 2:
        return np.zeros(len(embeddings), dtype=int)
    from scipy.cluster.hierarchy import fcluster, linkage

    tree = linkage(embeddings, method="average", metric="cosine")
    return fcluster(tree, t=threshold, criterion="distance") - 1


def _runs(labels: list[int]) -> list[list[int]]:
    """[label, first_index, last_index] for each run of equal labels."""
    runs: list[list[int]] = []
    for i, label in enumerate(labels):
        if runs and runs[-1][0] == label:
            runs[-1][2] = i
        else:
            runs.append([label, i, i])
    return runs


def _smooth(labels: list[int], embeddings: np.ndarray, min_windows: int) -> list[int]:
    """Absorb runs shorter than `min_windows` into the neighbour whose voice is closest."""
    labels = list(labels)
    while True:
        runs = _runs(labels)
        if len(runs) < 2:
            return labels
        short = [r for r in runs if r[2] - r[1] + 1 < min_windows]
        if not short:
            return labels
        run = min(short, key=lambda r: r[2] - r[1])
        idx = runs.index(run)
        neighbours = [runs[j] for j in (idx - 1, idx + 1) if 0 <= j < len(runs)]
        mean = embeddings[run[1] : run[2] + 1].mean(axis=0)
        best = max(neighbours, key=lambda n: float(embeddings[n[1] : n[2] + 1].mean(axis=0) @ mean))
        for i in range(run[1], run[2] + 1):
            labels[i] = best[0]


def _quietest_point(audio: np.ndarray, start: float, end: float) -> float:
    """The quietest 20 ms between `start` and `end`: speaker changes almost always have a short dip."""
    frame = SAMPLE_RATE // 50
    lo = max(0, int(start * SAMPLE_RATE))
    hi = min(len(audio), int(end * SAMPLE_RATE))
    if hi - lo < 2 * frame:
        return (start + end) / 2
    segment = audio[lo:hi]
    n = len(segment) // frame
    energy = (segment[: n * frame].reshape(n, frame) ** 2).mean(axis=1)
    return (lo + (int(np.argmin(energy)) + 0.5) * frame) / SAMPLE_RATE


def find_turns(
    audio: np.ndarray, embed: EmbedFn, *, change_threshold: float, min_turn_seconds: float
) -> tuple[list[Turn], list[LocalVoice]]:
    duration = len(audio) / SAMPLE_RATE
    if duration < 2 * WINDOW_SECONDS:
        return [Turn(0.0, duration, 0)], [LocalVoice(0, embed([audio])[0], duration)]

    win = int(WINDOW_SECONDS * SAMPLE_RATE)
    starts = list(np.arange(0.0, duration - WINDOW_SECONDS, HOP_SECONDS))
    if duration - WINDOW_SECONDS - starts[-1] > 0.05:
        starts.append(duration - WINDOW_SECONDS)
    windows = [audio[int(s * SAMPLE_RATE) : int(s * SAMPLE_RATE) + win] for s in starts]
    embeddings = embed(windows)
    labels = _cluster(embeddings, change_threshold).tolist()
    labels = _smooth(labels, embeddings, max(1, round(min_turn_seconds / HOP_SECONDS)))

    turns: list[Turn] = []
    edge = 0.0
    for label, _first, last in _runs(labels):
        if last + 1 < len(starts):
            # The last window of this voice is mostly this voice, the next mostly the other one,
            # so the change is near their centres; allow some slack for windows that straddle it.
            centre, next_centre = starts[last] + WINDOW_SECONDS / 2, starts[last + 1] + WINDOW_SECONDS / 2
            end = _quietest_point(audio, max(edge + 0.3, centre - 0.5), next_centre + 0.5)
        else:
            end = duration
        turns.append(Turn(edge, end, label))
        edge = end

    # Renumber voices by first appearance, and embed each voice from all of its turns
    # (longer audio gives a steadier embedding than any single window).
    order: dict[int, int] = {}
    for turn in turns:
        turn.label = order.setdefault(turn.label, len(order))
    voices = []
    clips = []
    for label in range(len(order)):
        mine = [t for t in turns if t.label == label]
        pieces, total = [], 0.0
        for t in mine:
            take = min(t.end - t.start, MAX_PROFILE_AUDIO_SECONDS - total)
            if take <= 0:
                break
            pieces.append(audio[int(t.start * SAMPLE_RATE) : int((t.start + take) * SAMPLE_RATE)])
            total += take
        clips.append(np.concatenate(pieces))
        voices.append(LocalVoice(label, None, sum(t.end - t.start for t in mine)))
    for voice, vector in zip(voices, embed(clips), strict=True):
        voice.embedding = vector
    return turns, voices


# A voice profile keeps learning, but after this many seconds new audio moves it only slowly,
# so one noisy turn cannot drag a speaker's profile towards someone else.
PROFILE_MAX_WEIGHT_SECONDS = 120.0


def update_profile(profile: np.ndarray, weight: float, vector: np.ndarray, seconds: float) -> np.ndarray:
    """Running mean of a speaker's embeddings, weighted by seconds of speech."""
    blended = profile * min(weight, PROFILE_MAX_WEIGHT_SECONDS) + vector * seconds
    return blended / max(float(np.linalg.norm(blended)), 1e-9)


@dataclass
class KnownSpeaker:
    key: object  # Speaker pk, or a placeholder for one created during this match
    profile: np.ndarray


@dataclass
class Match:
    key: object  # a known speaker's key, or ("new", label) for a speaker to create
    similarity: float
    is_new: bool = False


def match_speakers(
    voices: list[LocalVoice],
    known: list[KnownSpeaker],
    *,
    threshold: float,
    max_speakers: int,
    min_new_seconds: float,
) -> dict[int, Match]:
    """
    Decide which known speaker each local voice is. Longer voices go first, as their
    embeddings are more reliable. A voice that matches nobody becomes a new speaker,
    unless the meeting already has `max_speakers` or the voice is too short to trust;
    then it goes to the closest known speaker.
    """
    known = list(known)
    result: dict[int, Match] = {}
    for voice in sorted(voices, key=lambda v: -v.seconds):
        scores = [float(k.profile @ voice.embedding) for k in known]
        best = int(np.argmax(scores)) if scores else -1
        if best >= 0 and scores[best] >= threshold:
            result[voice.label] = Match(known[best].key, scores[best])
            continue
        can_create = len(known) < max_speakers and (voice.seconds >= min_new_seconds or not known)
        if can_create:
            placeholder = ("new", voice.label)
            result[voice.label] = Match(placeholder, scores[best] if best >= 0 else 0.0, is_new=True)
            known.append(KnownSpeaker(placeholder, voice.embedding))  # later voices may match it
        else:
            result[voice.label] = Match(known[best].key, scores[best])
    return result


def find_duplicates(known: list[KnownSpeaker], threshold: float) -> list[tuple[object, object]]:
    """
    Pairs (keep, drop) of speakers whose voice profiles are so alike that they are
    almost certainly one person detected twice (it happens when someone's first words
    were short or noisy). The earlier speaker is kept. Profiles average many turns,
    so they are compared with a stricter threshold than single turns.
    """
    pairs = []
    dropped: set = set()
    for i, a in enumerate(known):
        if a.key in dropped:
            continue
        for b in known[i + 1 :]:
            if b.key not in dropped and float(a.profile @ b.profile) >= threshold:
                pairs.append((a.key, b.key))
                dropped.add(b.key)
    return pairs
