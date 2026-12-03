"""터미널에서 캐릭터와 대화한다. 한 번 말할 때마다 LLM을 1번 부른다.

실행: uv run python scripts/chat_cli.py small     # 또는 large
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
from charbot.extraction.schemas import ExtractionResult
from charbot.providers import AnthropicProvider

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
    engine = ChatEngine(AnthropicProvider(), model, persona)

    print(f"{NAME}와 대화한다({model}). 빈 줄에서 Enter를 치면 끝난다.\n")
    turns = []
    while True:
        try:
            user_text = input("나> ").strip()
        except (EOFError, KeyboardInterrupt):  # Ctrl+D나 Ctrl+C로 끝내도 대화는 저장한다
            break
        if not user_text:
            break
        response = engine.reply(user_text)
        print(f"{NAME}> {response.text.strip()}\n")
        turns.append(
            {
                "user": user_text,
                "reply": response.text,
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "elapsed_sec": round(response.elapsed_sec, 1),
            }
        )

    if turns:
        # 대화를 남겨 두는 이유: 말투나 지어낸 내용을 나중에 다시 읽고 따져 보려고.
        out = ROOT / f"data/processed/{SOURCE}/chat_{size}_{datetime.now():%m%d_%H%M%S}.json"
        out.write_text(
            json.dumps({"model": model, "listener": LISTENER, "turns": turns}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n저장: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
