import numpy as np

from apps.speakers.recluster import match_clusters, recluster

from .fakes import voice_vector


def noisy(voice, rng, noise=0.15):
    v = voice_vector(voice) + rng.normal(0, noise, len(voice_vector(voice)))
    return v / np.linalg.norm(v)


def test_groups_turns_by_voice_in_order_of_appearance():
    rng = np.random.default_rng(0)
    voices = [1, 0, 1, 2, 0, 1, 2, 0]
    embeddings = np.stack([noisy(v, rng) for v in voices])
    result = recluster(embeddings, np.full(len(voices), 3.0), threshold=0.55, max_speakers=10)
    assert result.labels.tolist() == [0, 1, 0, 2, 1, 0, 2, 1]
    assert result.seconds.tolist() == [9.0, 9.0, 6.0]


def test_short_turns_join_the_nearest_voice_and_tiny_clusters_dissolve():
    rng = np.random.default_rng(1)
    voices = [0, 1, 0, 1, 2, 0, 1]
    seconds = np.array([5, 5, 5, 5, 0.5, 5, 5], dtype=float)  # voice 2 says one short word
    embeddings = np.stack([noisy(v, rng) for v in voices])
    result = recluster(embeddings, seconds, threshold=0.55, max_speakers=10)
    assert len(result.centroids) == 2  # 0.5 s is too little to be a participant
    assert result.labels[[0, 2, 5]].tolist() == [0, 0, 0]


def test_respects_max_speakers():
    rng = np.random.default_rng(2)
    voices = [0, 1, 2, 3, 4] * 2
    embeddings = np.stack([noisy(v, rng, 0.05) for v in voices])
    result = recluster(embeddings, np.full(10, 4.0), threshold=0.55, max_speakers=3)
    assert len(result.centroids) <= 3


def test_match_clusters_keeps_known_speakers():
    centroids = np.stack([voice_vector(1), voice_vector(0), voice_vector(3)])
    profiles = [voice_vector(0), None, voice_vector(1)]
    assert match_clusters(centroids, profiles, threshold=0.5) == {0: 2, 1: 0}  # voice 3 is new


def test_empty_input():
    result = recluster(np.zeros((0, 5)), np.zeros(0), threshold=0.55, max_speakers=10)
    assert len(result.labels) == 0
