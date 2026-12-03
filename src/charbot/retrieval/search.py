"""임베딩 벡터끼리의 코사인 유사도로 가까운 청크를 찾는다.

벡터 DB를 쓰지 않는 이유: 청크가 수백 개뿐이라 전부와 한 번씩 비교해도 순식간이다.
"""
import numpy as np


def rank_by_similarity(query_vector: np.ndarray, chunk_vectors: np.ndarray) -> list[int]:
    """청크 번호를 질문과 가까운 순서로 돌려준다.

    벡터는 길이가 1로 맞춰져 있다고 본다(임베딩할 때 정규화한다).
    그러면 내적이 곧 코사인 유사도라서 곱셈 한 번으로 끝난다.
    """
    scores = chunk_vectors @ query_vector
    return [int(i) for i in np.argsort(-scores)]
