"""실제 API를 부르는 테스트. 비용이 들기 때문에 기본 실행에서 빠지고 `uv run pytest -m live`로만 돈다."""
import pytest

from charbot.config import get_settings
from charbot.providers import AnthropicProvider, Message


@pytest.mark.live
def test_small_model_answers_and_reports_usage() -> None:
    settings = get_settings()

    response = AnthropicProvider().generate(
        model=settings.model_small,
        system="한 단어로만 답한다.",
        messages=[Message(role="user", content="하늘은 무슨 색이야?")],
        max_tokens=300,
    )

    assert response.text.strip() != ""
    assert response.input_tokens > 0
    assert response.output_tokens > 0
    assert response.elapsed_sec > 0


@pytest.mark.live
def test_small_model_streams_pieces_then_usage() -> None:
    from charbot.providers import LLMResponse

    settings = get_settings()

    items = list(
        AnthropicProvider().stream(
            model=settings.model_small,
            system="한 문장으로만 답한다.",
            messages=[Message(role="user", content="하늘은 왜 파래?")],
            max_tokens=500,
        )
    )

    *pieces, last = items
    assert isinstance(last, LLMResponse)
    assert "".join(pieces) == last.text != ""
    assert last.output_tokens > 0
