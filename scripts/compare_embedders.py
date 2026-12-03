"""임베딩 모델 후보를 우리 원문으로 비교한다. 전부 로컬에서 돌고 API는 부르지 않는다.

실행: uv run python scripts/compare_embedders.py
- 처음 실행하면 모델을 내려받는다(~/.cache/huggingface).
- 질문마다 "정답 문단이 든 청크가 몇 번째로 나왔는지"를 재고, 질문 묶음별로 정리한다.
"""
import json
import time
from pathlib import Path

from charbot.extraction.chunking import RETRIEVAL, RETRIEVAL_KO, Chunk, chunk_paragraphs, load_paragraphs
from charbot.retrieval.embedder import LocalEmbedder
from charbot.retrieval.search import rank_by_similarity

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "data/eval/retrieval_probe.json"
OUT = ROOT / "data/processed/embedder_comparison.json"

# 질문 쪽 사용법은 각 모델 카드에서 확인했다(2026-12-03).
CANDIDATES = [
    # 모델 카드 예시에는 model_kwargs={"dtype": "auto"}가 있는데 일부러 뺐다.
    # 그 설정은 가중치를 반정밀도(bf16)로 올리는데, 맥의 GPU(MPS)는 bf16 지원이 고르지 않다.
    # 빼면 float32로 올라가서 맥에서도 평범하게 돈다. 메모리를 조금 더 쓸 뿐이다.
    {"name": "microsoft/harrier-oss-v1-270m", "query_kwargs": {"prompt_name": "web_search_query"}},
    {"name": "ibm-granite/granite-embedding-311m-multilingual-r2"},
    # BAAI/bge-m3도 기준선으로 비교했다(12/3). 가장 낮았고 파일이 2.27GB라 목록에서 뺐다. 결과는 docs/experiments.md에 있다.
]

CHUNKING = {"sherlock": RETRIEVAL, "dongbaekkot": RETRIEVAL_KO}


def load_chunks(corpus: str) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted((ROOT / "data/processed" / corpus).glob("[0-9]*.txt")):
        _, paragraphs = load_paragraphs(path)
        chunks += chunk_paragraphs(path.stem, paragraphs, **CHUNKING[corpus])
    return chunks


def first_hit_rank(order: list[int], chunks: list[Chunk], file: str, gold_paras: list[int]) -> int:
    """정답 문단을 담은 청크가 처음 나오는 순위(1부터)."""
    for rank, index in enumerate(order, 1):
        c = chunks[index]
        if c.source == file and any(c.para_start <= p <= c.para_end for p in gold_paras):
            return rank
    raise ValueError(f"{file}의 문단 {gold_paras}을 담은 청크가 없다")


def describe(chunk: Chunk) -> dict:
    return {
        "source": chunk.source,
        "paras": [chunk.para_start, chunk.para_end],
        "words": chunk.word_count,
        "text": chunk.text[:300],
    }


def main() -> None:
    items = json.loads(PROBE.read_text(encoding="utf-8"))["items"]
    corpora = {name: load_chunks(name) for name in CHUNKING}
    for name, chunks in corpora.items():
        print(f"{name}: 청크 {len(chunks)}개")

    results = []
    for candidate in CANDIDATES:
        name = candidate["name"]
        print(f"\n== {name}")
        try:
            started = time.perf_counter()
            embedder = LocalEmbedder(name, candidate.get("query_kwargs"), candidate.get("model_kwargs"))
            load_sec = time.perf_counter() - started

            started = time.perf_counter()
            vectors = {c: embedder.embed_documents([ch.text for ch in chunks]) for c, chunks in corpora.items()}
            embed_sec = time.perf_counter() - started
        except Exception as error:  # 한 모델이 안 돌아도 나머지 비교는 계속한다. 무엇이 안 됐는지는 그대로 보여 준다.
            print(f"  실패: {type(error).__name__}: {error}")
            results.append({"model": name, "error": f"{type(error).__name__}: {error}"})
            continue

        ranks: dict[str, list[int]] = {}
        details = []
        for item in items:
            chunks = corpora[item["corpus"]]
            order = rank_by_similarity(embedder.embed_query(item["question"]), vectors[item["corpus"]])
            rank = first_hit_rank(order, chunks, item["file"], item["gold_paras"])
            ranks.setdefault(item["group"], []).append(rank)
            # 틀린 질문에서 무엇이 대신 올라왔는지 보려고 위쪽 청크와 정답 청크의 앞부분을 남긴다.
            gold = chunks[order[rank - 1]]
            details.append(
                {
                    "id": item["id"],
                    "question": item["question"],
                    "rank": rank,
                    "gold": describe(gold),
                    "top": [describe(chunks[i]) for i in order[:5]],
                }
            )

        print(f"  불러오기 {load_sec:.1f}초, 청크 임베딩 {embed_sec:.1f}초, 벡터 {vectors['sherlock'].shape[1]}차원")
        summary = {}
        for group, rs in ranks.items():
            summary[group] = {
                "n": len(rs),
                "top1": sum(r == 1 for r in rs),
                "top3": sum(r <= 3 for r in rs),
                "ranks": rs,
            }
            print(f"  {group}: 1위 {summary[group]['top1']}/{len(rs)}, 3위 안 {summary[group]['top3']}/{len(rs)}, 순위 {rs}")
        results.append(
            {"model": name, "load_sec": round(load_sec, 1), "embed_sec": round(embed_sec, 1), "summary": summary, "details": details}
        )

    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n→ {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
