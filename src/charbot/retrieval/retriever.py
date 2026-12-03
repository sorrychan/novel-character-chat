"""질문과 가까운 원문 대목을 찾아 돌려준다.

작게 찾고 조금 넓혀서 준다: 청크 단위로 찾은 뒤 앞뒤 문단을 붙인다.
대화가 많은 글은 대사 한 줄이 문단 하나라서, 질문("시집가야지?")과 답("염려 마서유")이
서로 다른 청크로 갈라지는 일이 있었다(docs/experiments.md 2026-12-03).
"""
import hashlib
from pathlib import Path
from typing import Protocol

import numpy as np
from pydantic import BaseModel

from charbot.extraction.chunking import Chunk, chunk_paragraphs, load_paragraphs
from charbot.retrieval.search import rank_by_similarity


class Embedder(Protocol):
    """Retriever가 임베딩 모델에 바라는 것. 테스트에서는 가짜를 넣는다."""

    name: str

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...
    def embed_query(self, text: str) -> np.ndarray: ...


class Passage(BaseModel):
    source: str
    para_start: int
    para_end: int
    text: str


def merge_spans(
    spans: list[tuple[str, int, int]], neighbor_paras: int, para_counts: dict[str, int]
) -> list[tuple[str, int, int]]:
    """(파일, 첫 문단, 끝 문단) 구간을 앞뒤로 넓히고, 겹치거나 맞닿은 구간은 하나로 합친다.

    합치는 이유: 비슷한 대목이 여럿 뽑히면 같은 문단이 프롬프트에 두 번 들어간다.
    결과는 원문 순서다. 유사도 순으로 섞어 놓으면 모델이 앞뒤 사정을 읽기 어렵다.
    """
    widened = sorted(
        (source, max(0, start - neighbor_paras), min(para_counts[source] - 1, end + neighbor_paras))
        for source, start, end in spans
    )
    merged: list[tuple[str, int, int]] = []
    for source, start, end in widened:
        if merged and merged[-1][0] == source and start <= merged[-1][2] + 1:
            merged[-1] = (source, merged[-1][1], max(merged[-1][2], end))
        else:
            merged.append((source, start, end))
    return merged


class Retriever:
    def __init__(
        self,
        embedder: Embedder,
        paragraphs: dict[str, list[str]],
        chunks: list[Chunk],
        cache_dir: Path | None = None,
    ) -> None:
        self._embedder = embedder
        self._paragraphs = paragraphs  # 파일 이름 → 문단 목록. 앞뒤 문단을 붙일 때 쓴다.
        self._chunks = chunks
        self._vectors = self._load_or_embed(cache_dir)

    def _load_or_embed(self, cache_dir: Path | None) -> np.ndarray:
        """청크 임베딩은 한 번 계산해 파일로 두고 다시 쓴다(홈즈 641개에 20초 넘게 걸린다).

        파일 이름에 모델 이름과 청크 내용의 해시를 넣는다. 모델이나 청크가 바뀌면
        이름이 달라져서, 예전 임베딩을 잘못 읽는 일이 없다.
        """
        texts = [c.text for c in self._chunks]
        if cache_dir is None:
            return self._embedder.embed_documents(texts)
        key = hashlib.sha1("\n".join([self._embedder.name, *texts]).encode("utf-8")).hexdigest()[:12]
        path = cache_dir / f"embeddings_{key}.npy"
        if path.exists():
            return np.load(path)
        vectors = self._embedder.embed_documents(texts)
        np.save(path, vectors)
        return vectors

    def search(self, query: str, top_k: int = 3, neighbor_paras: int = 1) -> list[Passage]:
        # 기본값 3개, 앞뒤 1문단: 확인용 질문 18개에서 1개→3개는 효과가 컸고(6→12),
        # 앞뒤 문단은 1문단까지만 효과가 있었다(12→13). 출발점일 뿐 최적값이 아니다.
        order = rank_by_similarity(self._embedder.embed_query(query), self._vectors)
        spans = [
            (self._chunks[i].source, self._chunks[i].para_start, self._chunks[i].para_end)
            for i in order[:top_k]
        ]
        para_counts = {source: len(paras) for source, paras in self._paragraphs.items()}
        return [
            Passage(
                source=source,
                para_start=start,
                para_end=end,
                text="\n\n".join(self._paragraphs[source][start : end + 1]),
            )
            for source, start, end in merge_spans(spans, neighbor_paras, para_counts)
        ]


class FullText:
    """검색하지 않고 원문 전체를 돌려준다. 메모리 구성 비교에서 "원문 전체 주입" 조건에 쓴다.

    Retriever와 같은 search를 갖게 해서 대화 엔진은 둘을 구분하지 않는다.
    """

    def __init__(self, paragraphs: dict[str, list[str]]) -> None:
        self._paragraphs = paragraphs

    def search(self, query: str) -> list[Passage]:
        return [
            Passage(source=source, para_start=0, para_end=len(paras) - 1, text="\n\n".join(paras))
            for source, paras in sorted(self._paragraphs.items())
        ]


def build_retriever(corpus_dir: Path, chunking: dict, embedder: Embedder) -> Retriever:
    """정리된 원문 폴더(문단 한 줄씩인 파일들)로 Retriever를 만든다."""
    paragraphs: dict[str, list[str]] = {}
    chunks: list[Chunk] = []
    for path in sorted(corpus_dir.glob("[0-9]*.txt")):
        _, paragraphs[path.stem] = load_paragraphs(path)
        chunks += chunk_paragraphs(path.stem, paragraphs[path.stem], **chunking)
    return Retriever(embedder, paragraphs, chunks, cache_dir=corpus_dir)
