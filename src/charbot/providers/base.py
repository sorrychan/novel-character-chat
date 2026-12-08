"""LLM 공통 인터페이스.

구현이 Anthropic 하나뿐인데도 인터페이스를 두는 이유는 두 가지다.
1. API 키와 비용 없이 테스트하려고(FakeProvider).
2. 나중에 다른 회사 모델을 붙일 때 추출·대화·평가 코드를 건드리지 않으려고.
"""
from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Literal

from pydantic import BaseModel

# 모델이 답하기 전에 얼마나 공들여 생각할지. Anthropic API의 output_config.effort 값 그대로다(SDK 2.16.0에서 확인, 12/4).
# 주지 않으면(None) 요청에 넣지 않고, 생각할지 말지를 모델이 요청마다 정한다. 지금까지의 평가 답은 모두 그 조건에서 받았다.
# 인자로 연 이유: 작은 모델이 생각을 안 한 답에서만 사람을 뒤섞었다(docs/experiments.md 12/4 밤). 생각을 더 하게 하면 줄어드는지 재려고.
Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Message(BaseModel):
    """대화 한 턴. system 프롬프트는 대화의 일부가 아니라 설정이라서 여기에 넣지 않고 따로 넘긴다."""

    role: Literal["user", "assistant"]
    content: str


class LLMResponse(BaseModel):
    """호출 한 번의 결과.

    텍스트만 돌려주지 않는 이유: 비용(토큰)과 응답 시간이 평가 비교표에 들어가므로
    호출하는 쪽이 따로 재지 않아도 되게 응답에 함께 담는다.
    """

    text: str
    model: str
    input_tokens: int
    output_tokens: int
    elapsed_sec: float
    # 아래 둘은 답에 캐릭터 밖의 글이 섞이는 문제를 진단하려고 남긴다(12/4).
    # 모델은 답하기 전에 생각을 할 수도, 안 할 수도 있고(요청마다 모델이 정한다), 생각한 분량은 답에는 안 보이지만 output_tokens에 들어 있다.
    thinking_tokens: int = 0     # output_tokens 중 생각에 쓴 분량
    block_types: list[str] = []  # 응답 블록의 종류를 온 순서대로. 예: ["thinking", "text"]
    stop_reason: str | None = None  # 모델이 왜 멈췄는지(end_turn, max_tokens 등). 응답이 덜 끝난 채 왔을 때 원인을 가리려고 남긴다.


class Provider(ABC):
    """LLM 회사 하나에 대한 연결. 모델은 호출할 때마다 고른다.

    모델을 생성자가 아니라 generate의 인자로 받는 이유: 같은 연결로
    작은 모델·큰 모델·채점 모델을 번갈아 부르기 때문이다.
    """

    @abstractmethod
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
        """응답 전체를 한 번에 받는다. effort를 주지 않으면 모델의 기본 동작 그대로다.

        no_thinking: 모델이 답하기 전에 생각하지 못하게 끈다. 기본(False)이면 요청에 아무것도 넣지 않는다.
        진단용으로 열었다(2026-12-08). 작은 모델은 생각을 강제로 시킬 수는 없고 끌 수만 있어서,
        "대목도 없고 생각도 안 한 답"을 받아 보려면 이 길뿐이었다(docs/experiments.md).
        """

    @abstractmethod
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
        """글자 조각을 차례로 내놓고, 맨 마지막에 LLMResponse 하나를 내놓는다.

        조각과 최종 결과를 한 줄기로 보내는 이유: 토큰 수와 걸린 시간은 응답이 다 끝나야 알 수 있다.
        따로 물어보는 메서드를 두면 "스트림을 다 읽은 뒤에만 불러야 한다"는 순서를 호출하는 쪽이 기억해야 한다.
        """
