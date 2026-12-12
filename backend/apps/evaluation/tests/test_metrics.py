import shutil
import subprocess

import pytest

from apps.evaluation.metrics import (
    HypSegment,
    RefSegment,
    chrf,
    diarization_error,
    edit_distance,
    normalise,
    score,
)
from apps.evaluation.replay import browser_chunks


def test_normalise_ignores_case_punctuation_and_nukta():
    assert normalise("Hello, World!  Two") == "hello world 2"
    assert normalise("ज़्यादातर शब्दों।") == normalise("ज्यादातर शब्दों")


def test_edit_distance():
    assert edit_distance("a b c".split(), "a x c d".split()) == 2
    assert edit_distance([], ["a"]) == 1


def test_chrf_bounds():
    assert chrf([("the cat sat", "the cat sat")]) == pytest.approx(100.0)
    assert chrf([("the cat sat", "xyz")]) == pytest.approx(0.0)
    partial = chrf([("the cat sat on the mat", "the cat sat")])
    assert 30 < partial < 80


def test_der_perfect_and_confused():
    ref = [RefSegment(0, 10, "A", "en", ""), RefSegment(10, 20, "B", "en", "")]
    same = [HypSegment(0, 10, "1", "en", "", ""), HypSegment(10, 20, "2", "en", "", "")]
    assert diarization_error(ref, same).der == pytest.approx(0.0)
    assert diarization_error(ref, same).mapping == {"1": "A", "2": "B"}
    one = [HypSegment(0, 20, "1", "en", "", "")]
    d = diarization_error(ref, one)
    assert d.confusion == pytest.approx(0.5, abs=0.01) and d.der == pytest.approx(0.5, abs=0.01)
    half = [HypSegment(0, 10, "1", "en", "", "")]
    assert diarization_error(ref, half).missed == pytest.approx(0.5, abs=0.01)


def test_score_whole_meeting():
    ref = [
        RefSegment(0.0, 4.0, "A", "en", "good morning everyone"),
        RefSegment(5.0, 9.0, "B", "hi", "हमें काम पूरा करना है", "We need to finish the work."),
    ]
    hyp = [
        HypSegment(0.1, 2.0, "1", "en", "Good morning", "Good morning"),
        HypSegment(2.0, 4.0, "1", "en", "every one.", "every one."),
        HypSegment(5.2, 9.0, "2", "hi", "हमें काम पूरा करना है।", "We need to finish the work."),
    ]
    m = score(ref, hyp)
    assert m["wer"] == {"en": pytest.approx(66.67, abs=0.01), "hi": 0.0}  # "everyone" -> "every one"
    assert m["translation_chrf"] == pytest.approx(100.0)
    assert m["language_accuracy"] == 100.0
    assert m["speakers_found"] == 2 and m["speaker_attribution_accuracy"] == 100.0
    assert m["timestamp_start_error_median"] == pytest.approx(0.15)


def test_unlabelled_reference_skips_speaker_metrics():
    ref = [RefSegment(0, 2, "", "hi", "नमस्ते", "hello")]
    m = score(ref, [HypSegment(0, 2, "1", "en", "Namaste", "Hello")])
    assert m["der"] is None and m["speaker_attribution_accuracy"] is None
    assert m["language_confusions"] == {"hi->en": 1}


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_browser_chunks_rebuild_the_stream(tmp_path):
    wav = tmp_path / "tone.wav"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=12", str(wav)], check=True
    )
    chunks = browser_chunks(wav, tmp_path)
    assert len(chunks) == 3
    assert [c.start for c in chunks] == [0.0, 5.0, 10.0] and chunks[-1].end == pytest.approx(12.0, abs=0.05)
    assert chunks[0].data.startswith(b"\x1a\x45\xdf\xa3")
    joined = tmp_path / "joined.webm"
    joined.write_bytes(b"".join(c.data for c in chunks))
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(joined)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert float(out.stdout) == pytest.approx(12.0, abs=0.1)
