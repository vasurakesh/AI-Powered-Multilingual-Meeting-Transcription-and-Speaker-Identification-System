"""
Whole-meeting speaker re-clustering, used by post-meeting refinement.

Live diarization has to decide who is speaking as each utterance arrives, so an
early, short or noisy turn can create an extra "Person N". After the meeting every
turn is known, so all turns are clustered together:

1. Agglomerative clustering (average linkage, cosine distance) of the turns long
   enough to give a reliable voice embedding, capped at the meeting's maximum
   number of speakers.
2. A few rounds of reassigning every turn (short ones too) to the nearest voice
   centroid. Clusters with too little speech to be a participant are dissolved
   into their nearest neighbour in this step.
3. `match_clusters` links the new clusters to the speakers found live, so names
   given during the meeting are kept.

Plain numpy over precomputed embeddings, so it is tested without models.
"""

from dataclasses import dataclass

import numpy as np

# Agglomerative clustering is O(n^2) in memory; longer meetings cluster the longest
# turns and assign the rest to the nearest centroid.
MAX_CLUSTERED_TURNS = 3000


@dataclass
class Clustering:
    labels: np.ndarray  # cluster per turn, 0..k-1 in order of first appearance
    centroids: np.ndarray  # k x dim, L2-normalised
    seconds: np.ndarray  # speech per cluster


def _normalise(vectors: np.ndarray) -> np.ndarray:
    return vectors / np.maximum(np.linalg.norm(vectors, axis=-1, keepdims=True), 1e-9)


def _centroids(embeddings, seconds, labels, k):
    out = np.zeros((k, embeddings.shape[1]), dtype=np.float64)
    np.add.at(out, labels, embeddings * seconds[:, None])
    return _normalise(out)


def recluster(
    embeddings: np.ndarray,
    seconds: np.ndarray,
    *,
    threshold: float,
    max_speakers: int,
    min_turn_seconds: float = 1.0,
    min_speaker_seconds: float = 3.0,
    min_speaker_share: float = 0.02,
    rounds: int = 3,
) -> Clustering:
    """
    Cluster turns (rows of `embeddings`, L2-normalised, in chronological order) into speakers.
    `threshold` is the cosine distance at which clusters stop merging. A cluster needs at least
    `min_speaker_seconds` and `min_speaker_share` of all speech to remain a speaker of its own.
    """
    from scipy.cluster.hierarchy import fcluster, linkage

    n = len(embeddings)
    if n == 0:
        return Clustering(np.zeros(0, dtype=int), np.zeros((0, 0)), np.zeros(0))
    embeddings = _normalise(np.asarray(embeddings, dtype=np.float64))
    seconds = np.asarray(seconds, dtype=np.float64)

    reliable = np.where(seconds >= min_turn_seconds)[0]
    if len(reliable) < 2:
        reliable = np.arange(n)
    if len(reliable) > MAX_CLUSTERED_TURNS:
        reliable = np.sort(reliable[np.argsort(-seconds[reliable])[:MAX_CLUSTERED_TURNS]])

    if len(reliable) == 1:
        initial = np.zeros(1, dtype=int)
    else:
        tree = linkage(embeddings[reliable], method="average", metric="cosine")
        initial = fcluster(tree, t=threshold, criterion="distance") - 1
        if initial.max() + 1 > max_speakers:
            initial = fcluster(tree, t=max_speakers, criterion="maxclust") - 1
    k = int(initial.max()) + 1
    centroids = _centroids(embeddings[reliable], seconds[reliable], initial, k)

    total = float(seconds.sum())
    floor = max(min_speaker_seconds, min_speaker_share * total)
    labels = np.argmax(embeddings @ centroids.T, axis=1)
    for _ in range(max(1, rounds)):
        per_cluster = np.bincount(labels, weights=seconds, minlength=len(centroids))
        keep = per_cluster >= floor
        if not keep.any():
            keep = per_cluster == per_cluster.max()
        centroids = _centroids(embeddings, seconds, labels, len(centroids))[keep]
        labels = np.argmax(embeddings @ centroids.T, axis=1)

    # Number clusters in order of first appearance, dropping any left empty.
    order: dict[int, int] = {}
    for label in labels:
        order.setdefault(int(label), len(order))
    labels = np.array([order[int(label)] for label in labels], dtype=int)
    k = len(order)
    return Clustering(labels, _centroids(embeddings, seconds, labels, k), np.bincount(labels, weights=seconds))


def match_clusters(centroids: np.ndarray, profiles: list[np.ndarray | None], *, threshold: float) -> dict[int, int]:
    """
    Pair new clusters with existing speakers (by index into `profiles`) so that the total
    voice similarity is highest; pairs below `threshold` stay unmatched. Returns {cluster: speaker index}.
    """
    from scipy.optimize import linear_sum_assignment

    usable = [i for i, p in enumerate(profiles) if p is not None]
    if not usable or len(centroids) == 0:
        return {}
    matrix = centroids @ _normalise(np.stack([profiles[i] for i in usable]).astype(np.float64)).T
    rows, cols = linear_sum_assignment(-matrix)
    return {int(r): usable[int(c)] for r, c in zip(rows, cols, strict=True) if matrix[r, c] >= threshold}
