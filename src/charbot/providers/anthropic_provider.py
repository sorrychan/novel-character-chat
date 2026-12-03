"""Anthropic API 구현. anthropic SDK를 import하는 곳은 이 파일 하나뿐이다.

SDK 사용법 확인: https://platform.claude.com/docs/en/api/messages 와
설치된 SDK(anthropic 2.16.0)의 messages.create 시그니처 (2026-12-02).
"""
import logging
import time
from collections.abc import Iterator

import anthropic

from charbot.config import get_settings
from charbot.providers.base import LLMResponse, Message, Provider

logger = logging.getLogger(__name__)


class AnthropicProvider(Provider):
    def __init__(self) -> None:
        # 키는 여기서만 꺼내 SDK에 넘긴다. 로그나 예외 메시지에 넣지 않는다.
        api_key = get_settings().anthropic_api_key.get_secret_value()
        self._client = anthropic.Anthropic(api_key=api_key)

    def generate(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        max_tokens: int,
    ) -> LLMResponse:
        started = time.perf_counter()
        message = self._client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[m.model_dump() for m in messages],
        )
        return self._to_response(message, time.perf_counter() - started, max_tokens)

    def stream(
        self,
        *,
        model: str,
        system: str,
        messages: list[Message],
        max_tokens: int,
    ) -> Iterator[str | LLMResponse]:
        started = time.perf_counter()
        with self._client.messages.stream(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[m.model_dump() for m in messages],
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
        )
        logger.info(
            "LLM 호출 model=%s 입력=%d 출력=%d 토큰 %.1f초",
            response.model, response.input_tokens, response.output_tokens, response.elapsed_sec,
        )
        if message.stop_reason == "max_tokens":
            # 답이 중간에 잘렸다는 뜻이다. JSON 추출에서는 검증 실패의 원인이 되므로 눈에 띄게 남긴다.
            logger.warning("max_tokens(%d)에 걸려 응답이 잘렸다. model=%s", max_tokens, response.model)
        return response
