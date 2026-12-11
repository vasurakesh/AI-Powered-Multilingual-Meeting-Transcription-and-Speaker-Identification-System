import numpy as np
import pytest

from apps.speakers import diarize
from apps.speakers.diarize import KnownSpeaker, LocalVoice

from .fakes import fake_embed, silence, tone, voice_vector

TURNS = {"change_threshold": 0.7, "min_turn_seconds": 1.0}
MATCH = {"threshold": 0.45, "max_speakers": 10, "min_new_seconds": 1.0}


def test_short_utterance_is_one_turn():
    turns, voices = diarize.find_turns(tone(0, 2.0), fake_embed, **TURNS)
    assert [(t.start, t.label) for t in turns] == [(0.0, 0)]
    assert len(voices) == 1 and voices[0].seconds == pytest.approx(2.0)


def test_speaker_change_without_a_clear_pause_is_split():
    # 0.1 s is far below the utterance pause (0.7 s): the turn finder must split it.
    audio = np.concatenate([tone(0, 4.0), silence(0.1), tone(1, 3.9)])
    turns, voices = diarize.find_turns(audio, fake_embed, **TURNS)
    assert [t.label for t in turns] == [0, 1]
    assert turns[0].end == pytest.approx(4.0, abs=0.4)
    assert turns[1].end == pytest.approx(8.0)
    assert float(voices[0].embedding @ voice_vector(0)) > 0.95
    assert float(voices[1].embedding @ voice_vector(1)) > 0.95


def test_returning_speaker_keeps_one_local_label():
    gap = silence(0.1)
    audio = np.concatenate([tone(0, 3.0), gap, tone(1, 3.0), gap, tone(0, 3.0)])
    turns, voices = diarize.find_turns(audio, fake_embed, **TURNS)
    assert [t.label for t in turns] == [0, 1, 0]
    assert len(voices) == 2
    assert voices[0].seconds == pytest.approx(6.1, abs=0.2)


def test_a_blip_shorter_than_a_turn_is_absorbed():
    audio = np.concatenate([tone(0, 3.0), tone(1, 0.4), tone(0, 3.0)])
    turns, _ = diarize.find_turns(audio, fake_embed, **TURNS)
    assert [t.label for t in turns] == [0]


def test_boundary_moves_to_the_quietest_point():
    audio = np.concatenate([tone(0, 3.5), silence(0.06), tone(1, 3.5)])
    turns, _ = diarize.find_turns(audio, fake_embed, **TURNS)
    assert 3.5 <= turns[0].end <= 3.56


def voice(label, v, seconds=3.0):
    return LocalVoice(label, voice_vector(v), seconds)


def test_known_voice_matches_its_speaker():
    known = [KnownSpeaker(1, voice_vector(0)), KnownSpeaker(2, voice_vector(1))]
    result = diarize.match_speakers([voice(0, 1), voice(1, 0)], known, **MATCH)
    assert result[0].key == 2 and result[1].key == 1
    assert not result[0].is_new


def test_unknown_voice_becomes_a_new_speaker():
    known = [KnownSpeaker(1, voice_vector(0))]
    result = diarize.match_speakers([voice(0, 2)], known, **MATCH)
    assert result[0].is_new and result[0].key == ("new", 0)


def test_voices_in_one_call_can_share_a_new_speaker():
    # Two local voices that are the same new person (e.g. split by the turn finder).
    result = diarize.match_speakers([voice(0, 3, 4.0), voice(1, 3, 2.0)], [], **MATCH)
    assert result[0].is_new
    assert result[1].key == result[0].key and not result[1].is_new


def test_short_unknown_voice_goes_to_nearest_speaker():
    known = [KnownSpeaker(1, voice_vector(0))]
    result = diarize.match_speakers([voice(0, 2, seconds=0.5)], known, **MATCH)
    assert result[0].key == 1 and not result[0].is_new


def test_max_speakers_is_respected():
    known = [KnownSpeaker(1, voice_vector(0)), KnownSpeaker(2, voice_vector(1))]
    result = diarize.match_speakers([voice(0, 4)], known, **{**MATCH, "max_speakers": 2})
    assert result[0].key in (1, 2) and not result[0].is_new


def test_profile_update_is_weighted_and_bounded():
    a, b = voice_vector(0), voice_vector(1)
    slight = diarize.update_profile(a, 100.0, b, 1.0)
    assert float(slight @ a) > 0.99
    capped = diarize.update_profile(a, 10_000.0, b, 120.0)
    assert float(capped @ b) > 0.6  # weight is capped, so the profile can still adapt
    assert np.linalg.norm(capped) == pytest.approx(1.0)


def test_find_duplicates():
    a = voice_vector(0)
    almost_a = diarize.update_profile(a, 10, voice_vector(1), 1)
    known = [KnownSpeaker(1, a), KnownSpeaker(2, voice_vector(1)), KnownSpeaker(3, almost_a)]
    assert diarize.find_duplicates(known, 0.5) == [(1, 3)]
