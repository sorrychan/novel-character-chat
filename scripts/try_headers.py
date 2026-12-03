"""찾은 대목 앞에 붙이는 머리말을 바꿔 가며 같은 질문에 대한 답을 비교한다.

실행: uv run python scripts/try_headers.py small     # 또는 large
- 질문 7개 × 머리말 3가지 = LLM 호출 21번. 질문마다 새 대화로 묻는다(앞 대화의 영향이 없게).
- 검색 결과는 세 머리말에 똑같이 들어간다. 달라지는 것은 머리말 문구뿐이다.
"""
import json
import logging
import sys
from pathlib import Path

from charbot.chat import prompts
from charbot.chat.engine import ChatEngine
from charbot.chat.persona import build_persona
from charbot.config import get_settings
from charbot.extraction.chunking import RETRIEVAL_KO
from charbot.extraction.schemas import ExtractionResult
from charbot.providers import AnthropicProvider
from charbot.retrieval.embedder import EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS, LocalEmbedder
from charbot.retrieval.retriever import build_retriever

logging.basicConfig(level=logging.WARNING)

ROOT = Path(__file__).resolve().parents[1]
SOURCE, NAME, LISTENER = "dongbaekkot", "점순이", "동리에 새로 이사 온 또래"

# 질문을 두 종류로 나눈다. 말을 거는 사람은 "새로 이사 온 또래"라서 원작의 일을 모른다.
# - 모르는 사람의 질문: 그 설정에 맞는 질문
# - 아는 척하는 질문: 원작의 일을 이미 아는 것처럼 묻는다("그 집", "그 애"가 누구인지도 밝히지 않는다).
#   이런 질문에는 "넌 그걸 어떻게 아니?", "그 집이 어디?"처럼 되묻는 게 자연스럽다.
# 처음에는 아는 척하는 질문만 넣고 답이 이상하다고 봤는데, 질문이 설정과 어긋난 탓일 수 있어서 나눴다.
QUESTIONS = [
    ("모르는 사람", "너희 집 닭이 싸움을 그렇게 잘한다며?"),
    ("모르는 사람", "닭한테 고추장을 먹이면 힘이 세진다는 말, 들어 봤어?"),
    ("모르는 사람", "너 호드기 불 줄 알아?"),
    ("모르는 사람", "아까 누가 널 막 부르던데, 어머니셔?"),
    ("아는 척", "그 집 닭한테 고추장은 누가 먹였어?"),
    ("아는 척", "그 애가 고추장 먹이는 거 네가 직접 봤어?"),
    ("아는 척", "그 애한테 감자 준 적 있어?"),
]

HEADERS = {
    # A: 12/3 14:19 대화에 쓴 처음 문구
    "A 처음": (
        "[원작에서 찾은 대목]\n"
        "방금 들은 말과 관련해 원작에서 찾은 대목이다. 네가 겪은 일을 떠올리는 데 쓴다. "
        "문장을 그대로 읊지 말고, 이 대목에도 위의 기록에도 없는 일은 지어내지 않는다.\n\n{passages}"
    ),
    # B: 화자 시점이라는 설명을 덧붙인 지금 문구
    "B 지금": prompts.RETRIEVED,
    # C: 대목을 "남이 쓴 글"로 내놓고, 설명하지 말고 받아치라고 적은 문구
    "C 남의 글": (
        "[원작의 한 대목]\n"
        "아래는 원작에서 이야기를 들려주는 인물이 쓴 글이다. 글 속의 '나'와 '우리'는 그 인물과 그 집을 가리킨다. "
        "너를 가리키는 말이 아니다. 이 글로 네가 겪은 일을 떠올리되, 네가 그 자리에 없었던 일은 직접 본 것처럼 말하지 않는다. "
        "글을 풀이하거나 따지지 말고 너답게 한두 문장으로 받아친다. 글에도 위의 기록에도 없는 일은 지어내지 않는다.\n\n{passages}"
    ),
}


def main() -> None:
    size = sys.argv[1] if len(sys.argv) > 1 else "small"
    settings = get_settings()
    model = {"small": settings.model_small, "large": settings.model_large}[size]

    work = json.loads((ROOT / "data/processed/characters.json").read_text(encoding="utf-8"))[SOURCE]
    persona = build_persona(work["title"], ExtractionResult.model_validate(work), NAME, LISTENER)
    embedder = LocalEmbedder(EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS)
    retriever = build_retriever(ROOT / "data/processed" / SOURCE, RETRIEVAL_KO, embedder)
    provider = AnthropicProvider()

    results = []
    for kind, question in QUESTIONS:
        print(f"\n나> {question}   ({kind})")
        for label, header in HEADERS.items():
            engine = ChatEngine(provider, model, persona, retriever=retriever, retrieved_header=header)
            response = engine.reply(question)
            text = response.text.strip().replace("\n", " / ")
            print(f"  [{label}] {text}")
            results.append(
                {
                    "kind": kind,
                    "question": question,
                    "header": label,
                    "reply": response.text,
                    "passages": [[p.para_start, p.para_end] for p in engine.last_passages],
                    "output_tokens": response.output_tokens,
                }
            )

    out = ROOT / f"data/processed/{SOURCE}/header_variants_{size}.json"
    out.write_text(json.dumps({"model": model, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n저장: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
