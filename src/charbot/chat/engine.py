"""대화 엔진. 페르소나에 3단 메모리(최근 대화 / 대화 요약 / 원문 검색)를 붙여 답을 만든다.

요약과 검색은 각각 끌 수 있다. 메모리 구성 비교에서 조건을 하나씩 바꾸기 위해서다.
"""
from collections.abc import Iterator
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
        summary_model: str | None = None,
        character_name: str = "",
        summary_batch: int = 5,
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

        # None이면 요약하지 않고, 오래된 대화는 그냥 빠진다.
        # 요약 모델을 대화 모델과 따로 받는 이유: 작은 모델과 큰 모델을 비교할 때
        # 요약의 품질까지 달라지면 무엇 때문에 답이 달라졌는지 가릴 수 없다.
        self._summary_model = summary_model
        self._character_name = character_name
        # 오래된 대화를 몇 번씩 모아서 요약할지. 한 번 밀려날 때마다 요약하면 말할 때마다 호출이 두 번이 된다.
        self._summary_batch = summary_batch
        self._summarized_turns = 0  # 요약에 이미 들어간 주고받기 횟수
        self.summary = ""
        self.summary_responses: list[LLMResponse] = []  # 요약에 쓴 호출. 비용을 셀 때 빠뜨리지 않으려고 남긴다.

    def recent_messages(self, user_text: str) -> list[Message]:
        """모델에 보낼 메시지. 최근 N번의 주고받기 + 이번 사용자 말.

        전체를 보내지 않는 이유: 대화가 길어질수록 매번 드는 입력 토큰이 계속 늘어난다.
        잘려 나간 앞부분은 나중에 대화 요약이 맡는다.
        """
        # history는 항상 (사용자, 캐릭터) 쌍으로 쌓이므로 짝수 개를 자르면 사용자 말부터 시작한다.
        recent = self.history[2 * self._summarized_turns :]
        if self._summary_model is None:
            recent = recent[-2 * (self._max_recent_turns - 1) :] if self._max_recent_turns > 1 else []
        return [*recent, Message(role="user", content=user_text)]

    def _fold_old_turns(self) -> None:
        """요약에 아직 안 들어간 대화가 충분히 쌓이면, 가장 오래된 묶음을 요약에 합친다.

        요약을 처음부터 다시 만들지 않고 "이전 요약 + 새로 밀려난 대화"로 고쳐 쓴다.
        그래야 대화가 아무리 길어져도 요약 호출의 입력이 일정하다.
        """
        if self._summary_model is None:
            return
        pending_turns = len(self.history) // 2 - self._summarized_turns
        if pending_turns < self._max_recent_turns + self._summary_batch:
            return
        start = 2 * self._summarized_turns
        old = self.history[start : start + 2 * self._summary_batch]
        lines = [
            f"{'상대' if m.role == 'user' else self._character_name}: {m.content}" for m in old
        ]
        request = f"이전 요약:\n{self.summary or '(없음)'}\n\n새로 요약에 넣을 대화:\n" + "\n".join(lines)
        response = self._provider.generate(
            model=self._summary_model,
            system=prompts.SUMMARY_SYSTEM.format(name=self._character_name),
            messages=[Message(role="user", content=request)],
            max_tokens=self._max_tokens,
        )
        self.summary = response.text.strip()
        self.summary_responses.append(response)
        self._summarized_turns += self._summary_batch

    def system_prompt(self, user_text: str) -> str:
        """페르소나 뒤에 대화 요약과, 이번 말과 관련된 원문 대목을 붙인다. 대목은 말할 때마다 새로 찾는다."""
        self.last_passages = self._retriever.search(user_text) if self._retriever else []
        parts = [self._persona]
        if self.summary:
            parts.append(prompts.SUMMARY_SECTION.format(summary=self.summary))
        if self.last_passages:
            passages = "\n\n---\n\n".join(p.text for p in self.last_passages)
            parts.append(self._retrieved_header.format(passages=passages))
        return "\n\n".join(parts)

    def reply(self, user_text: str) -> LLMResponse:
        self._fold_old_turns()
        response = self._provider.generate(
            model=self._model,
            system=self.system_prompt(user_text),
            messages=self.recent_messages(user_text),
            max_tokens=self._max_tokens,
        )
        self._record(user_text, response)
        return response

    def reply_stream(self, user_text: str) -> Iterator[str | LLMResponse]:
        """reply와 같은 일을 하되 답을 글자 조각으로 흘려보낸다. 마지막에 LLMResponse가 나온다."""
        self._fold_old_turns()
        for piece in self._provider.stream(
            model=self._model,
            system=self.system_prompt(user_text),
            messages=self.recent_messages(user_text),
            max_tokens=self._max_tokens,
        ):
            if isinstance(piece, LLMResponse):
                self._record(user_text, piece)
            yield piece

    def _record(self, user_text: str, response: LLMResponse) -> None:
        # 호출이 성공한 뒤에만 기록한다. 실패하거나 중간에 끊겼을 때 사용자 말만 남으면 쌍이 깨진다.
        self.history.append(Message(role="user", content=user_text))
        self.history.append(Message(role="assistant", content=response.text))
