"""테스트용 가짜 Provider. 네트워크를 쓰지 않고, 미리 정해 둔 답을 순서대로 돌려준다."""
from collections.abc import Iterator

from charbot.providers.base import Effort, LLMResponse, Message, Provider


class FakeProvider(Provider):
    def __init__(self, replies: list[str]) -> None:
        self._replies = list(replies)
        # 받은 요청을 그대로 남긴다. 테스트에서 "프롬프트에 무엇이 들어갔는지"를 확인하는 데 쓴다.
        self.calls: list[dict] = []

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
        self.calls.append(
            {"model": model, "system": system, "messages": messages, "max_tokens": max_tokens, "effort": effort,
             "no_thinking": no_thinking}
        )
        if not self._replies:
            # 준비한 답보다 호출이 많으면 조용히 빈 답을 주지 않고 멈춘다.
            # 예상보다 LLM을 더 부르는 버그를 테스트에서 잡기 위해서다.
            raise AssertionError(f"FakeProvider: 준비한 답이 없는데 {len(self.calls)}번째 호출이 왔다")
        text = self._replies.pop(0)
        # 토큰 수는 실제 값이 아니라 단어 수로 대신한다. 0이 아닌 값이 흘러가는지만 확인하면 된다.
        return LLMResponse(
            text=text,
            model=model,
            input_tokens=len(system.split()) + sum(len(m.content.split()) for m in messages),
            output_tokens=len(text.split()),
            elapsed_sec=0.0,
        )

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
        # 답을 두 글자씩 끊어서 내놓는다. 조각을 이어 붙이면 원래 답이 되는지 테스트할 수 있다.
        response = self.generate(model=model, system=system, messages=messages, max_tokens=max_tokens, effort=effort, no_thinking=no_thinking)
        for start in range(0, len(response.text), 2):
            yield response.text[start : start + 2]
        yield response
