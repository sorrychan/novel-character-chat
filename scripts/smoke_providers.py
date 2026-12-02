"""비교 대상 모델 두 개가 실제로 응답하는지 한 번씩 불러 본다(호출 2번).

실행: uv run python scripts/smoke_providers.py
"""
import logging

from charbot.config import get_settings
from charbot.providers import AnthropicProvider, Message

# Provider가 남기는 토큰·시간 로그를 터미널에서 보려고 INFO로 연다.
# SDK(httpx2)의 요청 로그는 필요 없어서 끈다.
logging.basicConfig(level=logging.INFO, format="%(message)s")
logging.getLogger("httpx2").setLevel(logging.WARNING)


def main() -> None:
    settings = get_settings()
    provider = AnthropicProvider()
    for model in [settings.model_small, settings.model_large]:
        response = provider.generate(
            model=model,
            system="한 문장으로만 답한다.",
            messages=[Message(role="user", content="너는 어떤 모델이야?")],
            max_tokens=300,
        )
        print(f"  → {response.text.strip()}\n")


if __name__ == "__main__":
    main()
