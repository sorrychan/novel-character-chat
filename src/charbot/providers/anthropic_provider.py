"""Anthropic API 구현. anthropic SDK를 import하는 곳은 이 파일 하나뿐이다.

SDK 사용법 확인: https://platform.claude.com/docs/en/api/messages 와
설치된 SDK(anthropic 2.16.0)의 messages.create 시그니처 (2026-12-02).
"""
import logging
import time
from collections.abc import Iterator

import anthropic

from charbot.config import get_settings
from charbot.providers.base import Effort, LLMResponse, Message, Provider

logger = logging.getLogger(__name__)


def _effort_option(effort: Effort | None) -> dict:
    """effort를 SDK 인자 모양으로 바꾼다. None이면 아무것도 넣지 않는다.

    None일 때 output_config 자체를 빼는 이유: 지금까지의 답은 이 인자 없이 받았다.
    빈 값이라도 넣으면 그때와 요청이 달라져서 앞뒤 결과를 나란히 놓을 수 없게 된다.
    """
    return {} if effort is None else {"output_config": {"effort": effort}}


def _thinking_option(no_thinking: bool) -> dict:
    """생각을 끄는 인자를 SDK 모양으로 바꾼다. 끄지 않으면 아무것도 넣지 않는다(effort와 같은 까닭).

    Haiku 5.5는 생각을 끄는 것(disabled)만 받고, 얼마만큼 생각하라고 정해 줄 수는 없다(budget_tokens는 400 오류).
    disabled도 effort가 high 이하일 때만 받는다. 공식 문서의 모델별 표에서 확인(2026-12-08).
    """
    return {"thinking": {"type": "disabled"}} if no_thinking else {}


class AnthropicProvider(Provider):
    def __init__(self, timeout_sec: float | None = None) -> None:
        """timeout_sec: 호출 하나를 이 시간까지만 기다린다. 넘으면 SDK가 두 번까지 다시 시도하고 그래도 안 되면 에러를 낸다.

        주지 않으면 SDK 기본값(10분)을 쓴다. 추출처럼 한 번에 1분 넘게 걸리는 호출은 기본값을 그대로 쓰고,
        몇 초면 끝나는 대화 답변에는 짧게 준다. 기본값으로 평가를 돌렸다가 아무 표시 없이 6분 넘게 멈춘 적이 있다(12/3).
        """
        # 키는 여기서만 꺼내 SDK에 넘긴다. 로그나 예외 메시지에 넣지 않는다.
        api_key = get_settings().anthropic_api_key.get_secret_value()
        options = {} if timeout_sec is None else {"timeout": timeout_sec}
        self._client = anthropic.Anthropic(api_key=api_key, **options)

    def generate(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        max_tokens: int,
        effort: Effort | None = None,
        no_thinking: bool = False,
    ) -> LLMResponse:
        started = time.perf_counter()
        message = self._client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[m.model_dump() for m in messages],
            **_effort_option(effort),
            **_thinking_option(no_thinking),
        )
        return self._to_response(message, time.perf_counter() - started, max_tokens)

    def stream(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        max_tokens: int,
        effort: Effort | None = None,
        no_thinking: bool = False,
    ) -> Iterator[str | LLMResponse]:
        started = time.perf_counter()
        with self._client.messages.stream(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[m.model_dump() for m in messages],
            **_effort_option(effort),
            **_thinking_option(no_thinking),
        ) as stream:
            # text_stream은 답의 글자 조각만 준다. 모델이 생각한 내용(thinking)은 여기로 오지 않는다.
            yield from stream.text_stream
            message = stream.get_final_message()
        yield self._to_response(message, time.perf_counter() - started, max_tokens)

    def _to_response(self, message: anthropic.types.Message, elapsed: float, max_tokens: int) -> LLMResponse:
        """SDK의 응답을 우리 LLMResponse로 바꾸고 로그를 남긴다. generate와 stream이 같이 쓴다."""
        # content는 블록 목록이고, 모델이 생각한 내용(thinking 블록)이 섞여 올 수 있다.
        # 그래서 첫 블록만 읽지 않고 text 블록만 골라 잇는다.
        text = "".join(block.text for block in message.content if block.type == "text")

        response = LLMResponse(
            text=text,
            model=message.model,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            # 소수 둘째 자리(0.01초)까지만 남긴다. 호출 한 번이 1초 안팎에서 수십 초라
            # 모델 간 속도 비교에는 충분하고, 그 아래 자리는 잴 때마다 달라지는 값이다.
            elapsed_sec=round(elapsed, 2),
            # output_tokens_details는 없을 수도 있는 값이라(SDK 타입이 None 허용) 없으면 0으로 둔다.
            thinking_tokens=(details.thinking_tokens or 0) if (details := message.usage.output_tokens_details) else 0,
            block_types=[block.type for block in message.content],
            stop_reason=message.stop_reason,
        )
        logger.info(
            "LLM 호출 model=%s 입력=%d 출력=%d(생각 %d) 토큰 %.1f초 블록=%s",
            response.model, response.input_tokens, response.output_tokens, response.thinking_tokens,
            response.elapsed_sec, "+".join(response.block_types),
        )
        if message.stop_reason == "max_tokens":
            # 답이 중간에 잘렸다는 뜻이다. JSON 추출에서는 검증 실패의 원인이 되므로 눈에 띄게 남긴다.
            logger.warning("max_tokens(%d)에 걸려 응답이 잘렸다. model=%s", max_tokens, response.model)
        return response
