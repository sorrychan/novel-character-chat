import numpy as np

from charbot.extraction.chunking import chunk_paragraphs
from charbot.retrieval.retriever import Retriever, merge_spans


def test_spans_are_widened_but_stay_inside_the_text() -> None:
    assert merge_spans([("a", 0, 1), ("a", 8, 9)], 1, {"a": 10}) == [("a", 0, 2), ("a", 7, 9)]


def test_overlapping_and_touching_spans_become_one() -> None:
    spans = [("a", 6, 7), ("a", 2, 3), ("a", 4, 5)]

    assert merge_spans(spans, 0, {"a": 10}) == [("a", 2, 7)]


def test_spans_from_different_files_are_not_merged() -> None:
    assert merge_spans([("b", 0, 1), ("a", 0, 1)], 1, {"a": 5, "b": 5}) == [("a", 0, 2), ("b", 0, 2)]


class FakeEmbedder:
    """글자 '닭'과 '감자'가 몇 번 나오는지를 벡터로 쓴다. 검색 흐름만 확인하려는 것이다."""

    name = "fake"

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return np.array([self._vector(t) for t in texts], dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self._vector(text)

    def _vector(self, text: str) -> np.ndarray:
        v = np.array([text.count("닭"), text.count("감자"), 0.1], dtype=np.float32)
        return v / np.linalg.norm(v)


PARAGRAPHS = ["닭이 싸운다.", "닭이 쫓긴다.", "하늘이 맑다.", "감자를 내민다.", "“느 집엔 이거 없지?”", "산에 간다."]


def test_search_returns_matching_paragraph_with_its_neighbors() -> None:
    chunks = chunk_paragraphs("story", PARAGRAPHS, target_words=2)  # 문단 하나가 청크 하나
    retriever = Retriever(FakeEmbedder(), {"story": PARAGRAPHS}, chunks)

    passages = retriever.search("감자", top_k=1, neighbor_paras=1)

    assert [(p.para_start, p.para_end) for p in passages] == [(2, 4)]
    # 찾은 문단 바로 뒤의 대사가 같이 온다. 앞뒤 문단을 붙이는 이유가 이것이다.
    assert "“느 집엔 이거 없지?”" in passages[0].text


def test_embeddings_are_reused_from_cache(tmp_path) -> None:
    chunks = chunk_paragraphs("story", PARAGRAPHS, target_words=2)
    Retriever(FakeEmbedder(), {"story": PARAGRAPHS}, chunks, cache_dir=tmp_path)

    class MustNotEmbed(FakeEmbedder):
        def embed_documents(self, texts: list[str]) -> np.ndarray:
            raise AssertionError("저장된 임베딩이 있는데 다시 계산했다")

    retriever = Retriever(MustNotEmbed(), {"story": PARAGRAPHS}, chunks, cache_dir=tmp_path)

    assert retriever.search("닭", top_k=1, neighbor_paras=0)[0].para_start in (0, 1)
