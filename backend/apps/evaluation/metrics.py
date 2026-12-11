"""
Accuracy metrics for a transcribed meeting, compared with a hand-made reference.

Everything here is plain Python + NumPy/SciPy so it runs on the offline server:
- word error rate (WER) and character error rate (CER),
- chrF for translation quality (character n-gram F-score, as in sacreBLEU),
- diarization error rate (DER) and speaker attribution accuracy,
- language identification accuracy and timestamp error.

A reference is a list of RefSegment (what was said, by whom, when). A hypothesis is a
list of HypSegment as the application produced it.
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment


@dataclass
class RefSegment:
    start: float
    end: float
    speaker: str
    language: str
    text: str  # what was said, in its own language
    english: str = ""  # reference English (translation for non-English speech)
    # Where within [start, end] there is actually speech (pauses inside a sentence left out).
    # Used for speaker metrics; None means the whole segment.
    speech: list[tuple[float, float]] | None = None

    def regions(self) -> list[tuple[float, float]]:
        return self.speech or [(self.start, self.end)]


@dataclass
class HypSegment:
    start: float
    end: float
    speaker: str | None
    language: str
    original_text: str
    english_text: str


# ---------------------------------------------------------------------------
# Text normalisation and edit distance
# ---------------------------------------------------------------------------
_NUMBER_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
}  # fmt: skip


def normalise(text: str) -> str:
    """Lower-case, drop punctuation (including the Devanagari danda) and extra spaces."""
    text = unicodedata.normalize("NFC", text).lower()
    text = text.replace("‌", "").replace("‍", "")
    # Nukta forms are often written either way (ज़ / ज); compare without them.
    text = unicodedata.normalize("NFC", unicodedata.normalize("NFD", text).replace("़", ""))
    text = "".join(" " if unicodedata.category(c)[0] in "PS" else c for c in text)
    words = [_NUMBER_WORDS.get(w, w) for w in text.split()]
    return " ".join(words)


def edit_distance(ref: list, hyp: list) -> int:
    """Levenshtein distance between two token lists."""
    if not ref:
        return len(hyp)
    previous = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, start=1):
        current = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, start=1):
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (r != h))
        previous = current
    return previous[-1]


@dataclass
class ErrorRate:
    errors: int = 0
    total: int = 0

    def add(self, ref: list, hyp: list) -> None:
        self.errors += edit_distance(ref, hyp)
        self.total += len(ref)

    @property
    def rate(self) -> float | None:
        return self.errors / self.total if self.total else None


def words(text: str) -> list[str]:
    return normalise(text).split()


def chars(text: str) -> list[str]:
    return list(normalise(text).replace(" ", ""))


# ---------------------------------------------------------------------------
# chrF (Popović 2015), corpus level, n = 1..6, beta = 2, as sacreBLEU computes it
# ---------------------------------------------------------------------------
def _ngrams(text: str, n: int) -> Counter:
    text = text.replace(" ", "")
    return Counter(text[i : i + n] for i in range(len(text) - n + 1))


def chrf(pairs: list[tuple[str, str]], max_n: int = 6, beta: float = 2.0) -> float | None:
    """Corpus chrF (0-100) for (reference, hypothesis) pairs."""
    if not pairs:
        return None
    matches = np.zeros(max_n)
    hyp_total = np.zeros(max_n)
    ref_total = np.zeros(max_n)
    for ref, hyp in pairs:
        ref, hyp = " ".join(ref.split()), " ".join(hyp.split())
        for n in range(1, max_n + 1):
            r, h = _ngrams(ref, n), _ngrams(hyp, n)
            matches[n - 1] += sum((r & h).values())
            hyp_total[n - 1] += sum(h.values())
            ref_total[n - 1] += sum(r.values())
    scores = []
    for n in range(max_n):
        if ref_total[n] == 0:
            continue
        precision = matches[n] / hyp_total[n] if hyp_total[n] else 0.0
        recall = matches[n] / ref_total[n]
        if precision + recall == 0:
            scores.append(0.0)
        else:
            scores.append((1 + beta**2) * precision * recall / (beta**2 * precision + recall))
    return 100 * float(np.mean(scores)) if scores else None


# ---------------------------------------------------------------------------
# Matching hypothesis segments to reference segments
# ---------------------------------------------------------------------------
def overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    return max(0.0, min(a_end, b_end) - max(a_start, b_start))


def assign(ref: list[RefSegment], hyp: list[HypSegment]) -> list[int | None]:
    """For each hypothesis segment, the reference segment it overlaps most (None if none)."""
    out: list[int | None] = []
    for h in hyp:
        best, best_overlap = None, 0.0
        for i, r in enumerate(ref):
            o = overlap(h.start, h.end, r.start, r.end)
            if o > best_overlap:
                best, best_overlap = i, o
        if best is None:  # no overlap at all: the nearest reference segment, if within 1 s
            gaps = [(min(abs(h.start - r.end), abs(r.start - h.end)), i) for i, r in enumerate(ref)]
            if gaps and min(gaps)[0] <= 1.0:
                best = min(gaps)[1]
        out.append(best)
    return out


# ---------------------------------------------------------------------------
# Speaker metrics
# ---------------------------------------------------------------------------
FRAME = 0.01  # 10 ms


def _frames(segments, labels, length: int, index: dict[str, int]) -> np.ndarray:
    grid = np.zeros((length, len(index)), dtype=bool)
    for (start, end), label in zip(segments, labels, strict=True):
        if label is None:
            continue
        grid[int(round(start / FRAME)) : int(round(end / FRAME)), index[label]] = True
    return grid


@dataclass
class Diarization:
    der: float
    missed: float
    false_alarm: float
    confusion: float
    reference_speech: float
    mapping: dict[str, str] = field(default_factory=dict)  # hypothesis speaker -> reference speaker


def diarization_error(
    ref: list[RefSegment], hyp: list[HypSegment], collar: float = 0.0, skip_overlap: bool = False
) -> Diarization:
    """
    Frame-based DER with the optimal one-to-one speaker mapping (as in NIST md-eval and
    pyannote.metrics). Overlapping reference speech counts once per speaker. `collar`
    seconds around each reference boundary are not scored; with `skip_overlap`, neither is
    time where several reference speakers talk at once (pyannote.metrics `skip_overlap`).
    """
    ref_ids = {s: i for i, s in enumerate(sorted({r.speaker for r in ref}))}
    hyp_ids = {s: i for i, s in enumerate(sorted({h.speaker for h in hyp if h.speaker is not None}))}
    end = max([r.end for r in ref] + [h.end for h in hyp] + [0.0])
    length = int(round(end / FRAME)) + 1
    regions = [(region, r.speaker) for r in ref for region in r.regions()]
    R = _frames([a for a, _ in regions], [b for _, b in regions], length, ref_ids)
    H = _frames([(h.start, h.end) for h in hyp], [h.speaker for h in hyp], length, hyp_ids)
    scored = np.ones(length, dtype=bool)
    if collar > 0:
        c = int(round(collar / FRAME))
        for region, _ in regions:
            for t in region:
                f = int(round(t / FRAME))
                scored[max(0, f - c) : f + c] = False
    if skip_overlap:
        scored &= R.sum(axis=1) <= 1
    R, H = R[scored], H[scored]
    n_ref, n_hyp = R.sum(axis=1), H.sum(axis=1)
    total = float(n_ref.sum())

    mapping: dict[str, str] = {}
    correct = 0.0
    if ref_ids and hyp_ids:
        co = R.T.astype(np.int64) @ H.astype(np.int64)  # frames where ref speaker i and hyp j both speak
        rows, cols = linear_sum_assignment(-co)
        ref_names, hyp_names = list(ref_ids), list(hyp_ids)
        for i, j in zip(rows, cols, strict=True):
            if co[i, j] > 0:
                mapping[hyp_names[j]] = ref_names[i]
                correct += co[i, j]
    missed = float(np.maximum(n_ref - n_hyp, 0).sum())
    false_alarm = float(np.maximum(n_hyp - n_ref, 0).sum())
    confusion = float(np.minimum(n_ref, n_hyp).sum()) - correct
    der = (missed + false_alarm + confusion) / total if total else 0.0
    return Diarization(
        der=der,
        missed=missed / total if total else 0.0,
        false_alarm=false_alarm / total if total else 0.0,
        confusion=confusion / total if total else 0.0,
        reference_speech=total * FRAME,
        mapping=mapping,
    )


def _overlap_share(ref: list[RefSegment]) -> float:
    """Share of reference speech (counted per speaker) during which someone else also talks."""
    ids = {s: i for i, s in enumerate(sorted({r.speaker for r in ref}))}
    end = max([r.end for r in ref] + [0.0])
    regions = [(region, r.speaker) for r in ref for region in r.regions()]
    grid = _frames([a for a, _ in regions], [b for _, b in regions], int(round(end / FRAME)) + 1, ids)
    n = grid.sum(axis=1)
    return float(n[n > 1].sum() / n.sum()) if n.sum() else 0.0


# ---------------------------------------------------------------------------
# Whole-meeting report
# ---------------------------------------------------------------------------
def _pct(x: float | None) -> float | None:
    return None if x is None else round(100 * x, 2)


def score(ref: list[RefSegment], hyp: list[HypSegment]) -> dict:
    """All metrics for one meeting. Rates are percentages."""
    owner = assign(ref, hyp)
    by_ref: dict[int, list[HypSegment]] = {i: [] for i in range(len(ref))}
    unmatched: list[HypSegment] = []
    for h, i in zip(hyp, owner, strict=True):
        (by_ref[i] if i is not None else unmatched).append(h)

    # Recognition: original-language text against what was said.
    wer: dict[str, ErrorRate] = {}
    cer: dict[str, ErrorRate] = {}
    english_wer = ErrorRate()  # the English transcript of English speech
    translations: list[tuple[str, str]] = []
    for i, r in enumerate(ref):
        got = sorted(by_ref[i], key=lambda h: h.start)
        original = " ".join(h.original_text for h in got)
        english = " ".join(h.english_text for h in got)
        wer.setdefault(r.language, ErrorRate()).add(words(r.text), words(original))
        cer.setdefault(r.language, ErrorRate()).add(chars(r.text), chars(original))
        if r.language == "en":
            english_wer.add(words(r.text), words(english))
        elif r.english:
            translations.append((r.english, english))
    for h in unmatched:  # speech the reference does not have: all insertions
        rate = wer.setdefault(h.language, ErrorRate())
        rate.errors += len(words(h.original_text))

    # Language identification, weighted by duration.
    lang_right = lang_total = 0.0
    confusions: Counter = Counter()
    for h, i in zip(hyp, owner, strict=True):
        if i is None:
            continue
        seconds = max(h.end - h.start, 0.0)
        lang_total += seconds
        if h.language == ref[i].language:
            lang_right += seconds
        else:
            confusions[f"{ref[i].language}->{h.language}"] += 1

    # Speakers (only when the reference says who spoke).
    labelled = all(r.speaker for r in ref)
    dia = diarization_error(ref, hyp) if labelled else None
    dia_collar = diarization_error(ref, hyp, collar=0.25) if labelled else None
    dia_single = diarization_error(ref, hyp, collar=0.25, skip_overlap=True) if labelled else None
    attributed = attributed_right = 0.0
    for i, r in enumerate(ref if labelled else []):
        seconds: Counter = Counter()
        for h in by_ref[i]:
            seconds[h.speaker] += overlap(h.start, h.end, r.start, r.end)
        if not seconds:
            continue
        speaker, _ = seconds.most_common(1)[0]
        attributed += r.end - r.start
        if speaker is not None and dia.mapping.get(speaker) == r.speaker:
            attributed_right += r.end - r.start

    # Timestamps: start of the first hypothesis segment of each reference segment.
    start_errors = [abs(min(h.start for h in by_ref[i]) - r.start) for i, r in enumerate(ref) if by_ref[i]]
    end_errors = [abs(max(h.end for h in by_ref[i]) - r.end) for i, r in enumerate(ref) if by_ref[i]]

    found = sum(1 for i in range(len(ref)) if by_ref[i])
    return {
        "reference_segments": len(ref),
        "hypothesis_segments": len(hyp),
        "reference_segments_found": found,
        "speech_seconds": round(sum(r.end - r.start for r in ref), 1),
        "wer": {lang: _pct(e.rate) for lang, e in sorted(wer.items())},
        "cer": {lang: _pct(e.rate) for lang, e in sorted(cer.items())},
        "wer_words": {lang: e.total for lang, e in sorted(wer.items())},
        "english_transcript_wer": _pct(english_wer.rate),
        "translation_chrf": None if not translations else round(chrf(translations), 1),
        "translation_segments": len(translations),
        "language_accuracy": _pct(lang_right / lang_total) if lang_total else None,
        "language_confusions": dict(confusions),
        "speakers_reference": len({r.speaker for r in ref}) if labelled else None,
        "speakers_found": len({h.speaker for h in hyp if h.speaker is not None}),
        "der": _pct(dia.der) if dia else None,
        "der_missed": _pct(dia.missed) if dia else None,
        "der_false_alarm": _pct(dia.false_alarm) if dia else None,
        "der_confusion": _pct(dia.confusion) if dia else None,
        "der_collar_0_25": _pct(dia_collar.der) if dia_collar else None,
        # Collar and overlapping speech excluded, as in many published benchmarks (and Phase 4).
        "der_collar_no_overlap": _pct(dia_single.der) if dia_single else None,
        "overlap_share": _pct(_overlap_share(ref)) if labelled else None,
        "speaker_attribution_accuracy": _pct(attributed_right / attributed) if attributed else None,
        "timestamp_start_error_median": round(float(np.median(start_errors)), 2) if start_errors else None,
        "timestamp_start_error_p90": round(float(np.percentile(start_errors, 90)), 2) if start_errors else None,
        "timestamp_end_error_median": round(float(np.median(end_errors)), 2) if end_errors else None,
    }
