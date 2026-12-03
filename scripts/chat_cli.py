"""터미널에서 캐릭터와 대화한다. 한 번 말할 때마다 LLM을 1번 부른다.

실행: uv run python scripts/chat_cli.py small         # 페르소나만
      uv run python scripts/chat_cli.py small rag     # 페르소나 + 원문 검색 (large도 같다)
      uv run python scripts/chat_cli.py small rag summary   # + 대화 요약
끝내기: 빈 줄에서 Enter, Ctrl+D, Ctrl+C. 끝나면 대화를 파일로 저장한다.
"""
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

from charbot.chat.engine import ChatEngine
from charbot.chat.persona import build_persona
from charbot.config import get_settings
from charbot.extraction.chunking import RETRIEVAL_KO
from charbot.extraction.schemas import ExtractionResult
from charbot.providers import AnthropicProvider
from charbot.retrieval.embedder import EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS, LocalEmbedder
from charbot.retrieval.retriever import build_retriever

logging.basicConfig(level=logging.INFO, format="    (%(message)s)")
logging.getLogger("httpx2").setLevel(logging.WARNING)

ROOT = Path(__file__).resolve().parents[1]
SOURCE, NAME, LISTENER = "dongbaekkot", "점순이", "동리에 새로 이사 온 또래"


def main() -> None:
    size = sys.argv[1] if len(sys.argv) > 1 else "small"
    settings = get_settings()
    model = {"small": settings.model_small, "large": settings.model_large}[size]

    work = json.loads((ROOT / "data/processed/characters.json").read_text(encoding="utf-8"))[SOURCE]
    persona = build_persona(work["title"], ExtractionResult.model_validate(work), NAME, LISTENER)
    use_rag = "rag" in sys.argv[2:]
    retriever = None
    if use_rag:
        print("임베딩 모델을 불러온다...")
        embedder = LocalEmbedder(EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS)
        retriever = build_retriever(ROOT / "data/processed" / SOURCE, RETRIEVAL_KO, embedder)
    use_summary = "summary" in sys.argv[2:]
    # 요약이 도는 걸 짧은 대화에서도 볼 수 있게, 요약을 켜면 최근 대화를 3번만 남기고 2번씩 요약한다.
    summary_options = (
        {"summary_model": settings.model_small, "character_name": NAME, "max_recent_turns": 3, "summary_batch": 2}
        if use_summary
        else {}
    )
    engine = ChatEngine(AnthropicProvider(), model, persona, retriever=retriever, **summary_options)

    print(f"{NAME}와 대화한다({model}, 원문 검색 {'켬' if use_rag else '끔'}, 요약 {'켬' if use_summary else '끔'}). 빈 줄에서 Enter를 치면 끝난다.\n")
    turns = []
    while True:
        try:
            user_text = input("나> ").strip()
        except (EOFError, KeyboardInterrupt):  # Ctrl+D나 Ctrl+C로 끝내도 대화는 저장한다
            break
        if not user_text:
            break
        summary_before = engine.summary
        response = engine.reply(user_text)
        if engine.summary != summary_before:
            print(f"    (요약을 고쳤다: {engine.summary})")
        for p in engine.last_passages:
            print(f"    (찾은 대목: 문단 {p.para_start}~{p.para_end})")
        print(f"{NAME}> {response.text.strip()}\n")
        turns.append(
            {
                "user": user_text,
                "reply": response.text,
                "summary": engine.summary,
                "passages": [[p.source, p.para_start, p.para_end] for p in engine.last_passages],
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "elapsed_sec": round(response.elapsed_sec, 1),
            }
        )

    if turns:
        # 대화를 남겨 두는 이유: 말투나 지어낸 내용을 나중에 다시 읽고 따져 보려고.
        out = ROOT / f"data/processed/{SOURCE}/chat_{size}{'_rag' if use_rag else ''}{'_summary' if use_summary else ''}_{datetime.now():%m%d_%H%M%S}.json"
        out.write_text(
            json.dumps({"model": model, "listener": LISTENER, "rag": use_rag, "turns": turns}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n저장: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
