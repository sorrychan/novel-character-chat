import pytest

from charbot.providers import FakeProvider, Message


def ask(provider: FakeProvider, question: str):
    return provider.generate(
        model="fake-small",
        system="너는 점순이다.",
        messages=[Message(role="user", content=question)],
        max_tokens=100,
    )


def test_replies_come_back_in_order() -> None:
    provider = FakeProvider(["첫째 답", "둘째 답"])

    assert ask(provider, "하나").text == "첫째 답"
    assert ask(provider, "둘").text == "둘째 답"


def test_response_carries_model_and_token_counts() -> None:
    response = ask(FakeProvider(["감자 세 개"]), "뭘 들고 있니")

    assert response.model == "fake-small"
    assert response.input_tokens > 0
    assert response.output_tokens == 3


def test_calls_are_recorded() -> None:
    """추출·대화 테스트에서 프롬프트에 무엇이 들어갔는지 확인하려면 받은 요청이 남아 있어야 한다."""
    provider = FakeProvider(["답"])
    ask(provider, "닭은 어쨌니")

    assert len(provider.calls) == 1
    assert provider.calls[0]["system"] == "너는 점순이다."
    assert provider.calls[0]["messages"][0].content == "닭은 어쨌니"


def test_extra_call_fails_loudly() -> None:
    provider = FakeProvider(["답"])
    ask(provider, "하나")

    with pytest.raises(AssertionError):
        ask(provider, "둘")


def test_stream_gives_pieces_then_the_full_response() -> None:
    from charbot.providers import LLMResponse

    provider = FakeProvider(["감자 세 개"])

    items = list(
        provider.stream(model="fake", system="s", messages=[Message(role="user", content="q")], max_tokens=10)
    )

    *pieces, last = items
    assert all(isinstance(p, str) for p in pieces) and len(pieces) > 1
    assert isinstance(last, LLMResponse)
    assert "".join(pieces) == last.text == "감자 세 개"
