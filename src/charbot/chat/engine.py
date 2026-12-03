"""대화 엔진. 페르소나 + 최근 대화 + 원문 검색을 쓴다(3단 메모리 중 2단).

대화 요약은 이 클래스에 이어서 붙인다.
"""
from typing import Protocol

from charbot.chat import prompts
from charbot.providers import LLMResponse, Message, Provider
from charbot.retrieval.retriever import Passage


class PassageSearch(Protocol):
    """엔진이 원문 검색에 바라는 것은 search 하나뿐이다. 테스트에서는 가짜를 넣는다."""

    def search(self, query: str) -> list[Passage]: ...


class ChatEngine:
    def __init__(
        self,
        provider: Provider,
        model: str,
        persona: str,
        retriever: PassageSearch | None = None,
        retrieved_header: str = prompts.RETRIEVED,
        max_recent_turns: int = 10,
        max_tokens: int = 2000,
    ) -> None:
        self._provider = provider
        self._model = model
        self._persona = persona
        # None이면 원문 검색 없이 페르소나만으로 답한다. 메모리 구성 비교에서 "페르소나만" 조건이 이것이다.
        self._retriever = retriever
        # 찾은 대목 앞에 붙이는 머리말. 문구에 따라 답이 크게 달라져서 바꿔 가며 비교할 수 있게 열어 둔다.
        self._retrieved_header = retrieved_header
        self.last_passages: list[Passage] = []  # 직전 답에 쓴 대목. 무엇을 보고 답했는지 따져 볼 때 쓴다.
        self._max_recent_turns = max_recent_turns
        # 모델이 생각하는 데 쓰는 토큰도 여기에 포함된다. 너무 작으면 답이 비어서 온다.
        self._max_tokens = max_tokens
        self.history: list[Message] = []  # 전체 대화. 모델에는 이 중 최근 것만 보낸다.

    def recent_messages(self, user_text: str) -> list[Message]:
        """모델에 보낼 메시지. 최근 N번의 주고받기 + 이번 사용자 말.

        전체를 보내지 않는 이유: 대화가 길어질수록 매번 드는 입력 토큰이 계속 늘어난다.
        잘려 나간 앞부분은 나중에 대화 요약이 맡는다.
        """
        # history는 항상 (사용자, 캐릭터) 쌍으로 쌓이므로 짝수 개를 자르면 사용자 말부터 시작한다.
        recent = self.history[-2 * (self._max_recent_turns - 1) :] if self._max_recent_turns > 1 else []
        return [*recent, Message(role="user", content=user_text)]

    def system_prompt(self, user_text: str) -> str:
        """페르소나 뒤에 이번 말과 관련된 원문 대목을 붙인다. 대목은 말할 때마다 새로 찾는다."""
        self.last_passages = self._retriever.search(user_text) if self._retriever else []
        if not self.last_passages:
            return self._persona
        passages = "\n\n---\n\n".join(p.text for p in self.last_passages)
        return self._persona + "\n\n" + self._retrieved_header.format(passages=passages)

    def reply(self, user_text: str) -> LLMResponse:
        response = self._provider.generate(
            model=self._model,
            system=self.system_prompt(user_text),
            messages=self.recent_messages(user_text),
            max_tokens=self._max_tokens,
        )
        # 호출이 성공한 뒤에만 기록한다. 실패했을 때 사용자 말만 남으면 쌍이 깨진다.
        self.history.append(Message(role="user", content=user_text))
        self.history.append(Message(role="assistant", content=response.text))
        return response
