"""터미널에서 캐릭터와 대화한다. 한 번 말할 때마다 LLM을 1번 부른다.

실행: uv run python scripts/chat_cli.py small         # 페르소나만 (점순이)
      uv run python scripts/chat_cli.py small yubullan         # 유불란과 대화한다. 아래 옵션은 인물과 상관없이 같다
      uv run python scripts/chat_cli.py small rag     # 페르소나 + 원문 검색 (large도 같다)
      uv run python scripts/chat_cli.py small rag summary   # + 대화 요약
      uv run python scripts/chat_cli.py small rag stream    # 답을 글자가 오는 대로 찍는다
끝내기: 빈 줄에서 Enter, Ctrl+D, Ctrl+C. 끝나면 대화를 파일로 저장한다.
"""
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

from charbot.chat.engine import ChatEngine, Retract
from charbot.chat.guard import check_jeomsun
from charbot.chat import prompts
from charbot.chat.persona import build_persona, load_record
from charbot.config import get_settings
from charbot.extraction.chunking import RETRIEVAL_KO
from charbot.extraction.schemas import ExtractionResult
from charbot.providers import AnthropicProvider, LLMResponse
from charbot.retrieval.embedder import EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS, LocalEmbedder
from charbot.retrieval.retriever import build_retriever

logging.basicConfig(level=logging.INFO, format="    (%(message)s)")
logging.getLogger("httpx2").setLevel(logging.WARNING)

ROOT = Path(__file__).resolve().parents[1]
# 대화할 수 있는 인물. 처음에는 점순이가 상수로 박혀 있었고, 유불란을 더하면서 표로 바꿨다(2026-12-11).
# check: 답을 내보내기 전에 코드로 하는 검사. 유불란은 외래어와 한자를 쓰는 사람이라 점순이의 검사(한글만)를 쓸 수 없고, 아직 없다.
# fallback: 검사에 두 번 걸렸을 때 대신 내보내는 말. 인물의 말투로 미리 써 둔다.
CHARACTERS = {
    "jeomsun": {"source": "dongbaekkot", "name": "점순이", "listener": "동리에 새로 이사 온 또래",
                "check": check_jeomsun, "fallback": prompts.FALLBACK_REPLY},
    "yubullan": {"source": "main", "name": "유불란", "listener": "사건이 끝난 뒤 찾아온 처음 보는 손님",
                 "check": None, "fallback": "실례지만, 다시 한 번 말씀해 주시겠읍니까?"},
}


def main() -> None:
    size = sys.argv[1] if len(sys.argv) > 1 else "small"
    settings = get_settings()
    model = {"small": settings.model_small, "large": settings.model_large}[size]

    who = next((word for word in sys.argv[2:] if word in CHARACTERS), "jeomsun")
    character = CHARACTERS[who]
    SOURCE, NAME, LISTENER = character["source"], character["name"], character["listener"]
    work = load_record(ROOT / "data/processed", SOURCE)
    # 점순이는 서버와 같은 페르소나를 쓴다: 기록을 인물의 눈으로 옮긴 것(12/5). 옮기는 표가 없는 인물은 기록 그대로다.
    persona = build_persona(
        work["title"], ExtractionResult.model_validate(work), NAME, LISTENER,
        prompts.PACKS[prompts.WORK_LANGUAGE[SOURCE]], prompts.VIEW_SHIFTS.get((SOURCE, NAME)),
    )
    use_rag = "rag" in sys.argv[2:]
    retriever = None
    if use_rag:
        print("임베딩 모델을 불러온다...")
        embedder = LocalEmbedder(EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS)
        retriever = build_retriever(ROOT / "data/processed" / SOURCE, RETRIEVAL_KO, embedder)
    use_summary = "summary" in sys.argv[2:]
    use_stream = "stream" in sys.argv[2:]
    if use_stream:
        logging.getLogger("charbot.providers").setLevel(logging.WARNING)
    # 요약이 도는 걸 짧은 대화에서도 볼 수 있게, 요약을 켜면 최근 대화를 3번만 남기고 2번씩 요약한다.
    summary_options = (
        {"summary_model": settings.model_small, "character_name": NAME, "max_recent_turns": 3, "summary_batch": 2}
        if use_summary
        else {}
    )
    engine = ChatEngine(AnthropicProvider(), model, persona, retriever=retriever, reply_check=character["check"],
                        fallback_reply=character["fallback"], **summary_options)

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
        if use_stream:
            print(f"{NAME}> ", end="", flush=True)
            for piece in engine.reply_stream(user_text):
                if isinstance(piece, LLMResponse):
                    response = piece
                elif isinstance(piece, Retract):
                    # 터미널에서는 이미 찍은 글자를 지울 수 없어서 줄을 바꿔 알린다. 앱에서는 말풍선을 지운다.
                    print(f"\n    (검사에 걸려 다시 받는다: {engine.last_guard_reasons[-1]})\n{NAME}> ", end="", flush=True)
                else:
                    print(piece, end="", flush=True)
            print()
            # 스트리밍 중에는 Provider의 로그를 꺼 두었다(답 글자 뒤에 로그가 붙어 찍혀서). 끝난 뒤 여기서 찍는다.
            print(f"    (입력={response.input_tokens} 출력={response.output_tokens} 토큰 {response.elapsed_sec:.1f}초)")
        else:
            response = engine.reply(user_text)
            print(f"{NAME}> {response.text.strip()}")
            for reason in engine.last_guard_reasons:
                print(f"    (검사에 걸려 다시 받았다: {reason})")
        if engine.summary != summary_before:
            print(f"    (요약을 고쳤다: {engine.summary})")
        for p in engine.last_passages:
            print(f"    (찾은 대목: 문단 {p.para_start}~{p.para_end})")
        print()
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
            json.dumps({"model": model, "listener": LISTENER, "rag": use_rag, "summary": use_summary, "stream": use_stream, "turns": turns}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n저장: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
