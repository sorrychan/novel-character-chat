"""SDK 응답을 LLMResponse로 바꾸는 부분만 본다. 네트워크와 키를 쓰지 않는다."""
import anthropic

from charbot.providers.anthropic_provider import AnthropicProvider


def sdk_message(content: list[dict], usage: dict) -> anthropic.types.Message:
    return anthropic.types.Message.model_validate(
        {"id": "msg_1", "type": "message", "role": "assistant", "model": "m", "content": content,
         "stop_reason": "end_turn", "stop_sequence": None, "usage": usage}
    )


def convert(message: anthropic.types.Message):
    # 생성자는 .env의 키를 읽는다. 여기서는 변환 메서드만 필요해서 생성자를 거치지 않는다.
    return AnthropicProvider.__new__(AnthropicProvider)._to_response(message, 1.234, 2000)


def test_thinking_block_is_left_out_of_text_but_recorded() -> None:
    message = sdk_message(
        [{"type": "thinking", "thinking": "", "signature": "s"}, {"type": "text", "text": "뭐? 그것도 모르니?"}],
        {"input_tokens": 100, "output_tokens": 50, "output_tokens_details": {"thinking_tokens": 40}},
    )

    response = convert(message)

    assert response.text == "뭐? 그것도 모르니?"
    assert (response.thinking_tokens, response.block_types) == (40, ["thinking", "text"])
    assert response.stop_reason == "end_turn"


def test_response_without_token_details_counts_zero_thinking() -> None:
    message = sdk_message([{"type": "text", "text": "답"}], {"input_tokens": 1, "output_tokens": 1})

    response = convert(message)

    assert (response.thinking_tokens, response.block_types) == (0, ["text"])


def test_effort_is_left_out_of_the_request_unless_given() -> None:
    from charbot.providers.anthropic_provider import _effort_option

    # 주지 않았을 때 요청이 지금까지와 한 글자도 달라지지 않아야 앞서 받은 답과 나란히 놓을 수 있다.
    assert _effort_option(None) == {}
    assert _effort_option("high") == {"output_config": {"effort": "high"}}


def test_thinking_is_left_to_the_model_unless_turned_off() -> None:
    from charbot.providers.anthropic_provider import _thinking_option

    assert _thinking_option(False) == {}
    assert _thinking_option(True) == {"thinking": {"type": "disabled"}}
