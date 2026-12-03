import numpy as np

from charbot.retrieval.search import rank_by_similarity


def test_closest_chunk_comes_first() -> None:
    chunks = np.array([[1.0, 0.0], [0.0, 1.0], [0.6, 0.8]], dtype=np.float32)
    query = np.array([0.0, 1.0], dtype=np.float32)

    assert rank_by_similarity(query, chunks) == [1, 2, 0]
