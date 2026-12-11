from types import SimpleNamespace as R

from apps.transcription.pipeline import speech_bounds


def test_clip_boundaries_win_over_whisper_rounding():
    # Whisper says 0.24-4.60 inside a 5.0 s voice-activity clip: use the clip.
    assert speech_bounds([R(start=0.24, end=2.0), R(start=2.0, end=4.6)], 5.0) == (0.0, 5.0)


def test_whisper_times_win_when_the_clip_has_non_speech():
    # 1.5 s of noise before and after the words: keep Whisper's times.
    assert speech_bounds([R(start=1.5, end=6.0)], 7.5) == (1.5, 6.0)
