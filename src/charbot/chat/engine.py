"""대화 엔진. 페르소나에 3단 메모리(최근 대화 / 대화 요약 / 원문 검색)를 붙여 답을 만든다.

요약과 검색은 각각 끌 수 있다. 메모리 구성 비교에서 조건을 하나씩 바꾸기 위해서다.
"""
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Protocol

from charbot.chat import prompts
from charbot.chat.guard import check_with_llm
from charbot.providers import LLMResponse, Message, Provider
from charbot.providers.base import Effort
from charbot.retrieval.retriever import Passage


logger = logging.getLogger(__name__)

# 답을 받아 걸린 이유를 돌려주는 검사(안 걸리면 None). 예: guard.check_only_hangul
ReplyCheck = Callable[[str], str | None]


@dataclass(frozen=True)
class Retract:
    """스트리밍 도중에 내놓는 신호: 이번 답으로 지금까지 흘려보낸 글자를 버려라. 곧 새 답이 이어진다.

    화면 쪽에서는 이 신호를 받으면 쓰던 말풍선을 지우고 "입력 중" 표시로 바꾸면 된다.
    왜 걸렸는지는 담지 않는다. 걸린 이유에는 새어 나온 글이 들어 있어서 화면으로 보내면 안 된다.
    """


@dataclass(frozen=True)
class Discarded:
    """검사에 걸려 버린 답 하나와 걸린 까닭. 대화 기록(SQLite)에 최종 답과 함께 남긴다.

    2026-12-07: 버린 답과 이유를 엔진 메모리에만 들고 있어서 서버를 끄면 사라졌고, 버린 답(대화 내내 쌓임)과
    이유(턴마다 비움)를 따로 들고 있어 어느 이유가 어느 답의 것인지 짝지을 수 없었다. 그래서 셋을 한 묶음으로 둔다.
    """

    response: LLMResponse  # 스트리밍 도중에 끊은 답은 받은 데까지의 글만 있고 토큰은 0이다.
    reason: str
    checker: str           # "code"(코드 검사) 또는 "llm"(LLM 검사)


def _settled(text: str) -> str:
    """마지막 공백까지의 글. 아직 끝나지 않은 마지막 낱말은 뺀다.

    글자 조각은 낱말 중간에서 끊겨 온다. "AI"가 "A"와 "I"로 나뉘어 오면 "A"만 보고 로마자라고 걸게 되므로,
    낱말이 끝난 데까지만 검사하고 내보낸다. 화면은 낱말 하나만큼 늦게 따라온다.
    """
    return text[: max(text.rfind(" "), text.rfind("\n")) + 1]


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
        reply_check: ReplyCheck | None = None,
        guard_model: str | None = None,
        fallback_reply: str = prompts.FALLBACK_REPLY,
        effort: Effort | None = None,
        no_thinking: bool = False,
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
        # 답을 만드는 호출에만 쓴다. 요약과 LLM 검사에는 넘기지 않는다(한 번에 한 가지만 바꿔서 재려고). None이면 모델에 맡긴다.
        self._effort = effort
        # 답을 만드는 호출에서 모델이 생각하지 못하게 끈다. 진단용이다(2026-12-08). 서버와 평가 실행기는 쓰지 않는다.
        self._no_thinking = no_thinking
        self.history: list[Message] = []  # 전체 대화. 모델에는 이 중 최근 것만 보낸다.

        # 답을 내보내기 전의 검사. 작은 모델이 가끔 답을 검토하는 글을 본문에 이어 쓰기 때문에 둔다(docs/experiments.md 12/4).
        # reply_check: 코드로 하는 검사. 인물마다 규칙이 달라서(점순이는 로마자 금지) 밖에서 받는다. None이면 검사하지 않는다.
        #   평가 실행기는 이걸 주지 않는다. 모델이 낸 답 그대로를 채점해야 하기 때문이다.
        # guard_model: LLM 검사에 쓸 모델. 답마다 호출과 시간이 더 들어서 기본은 끈다(None).
        self._reply_check = reply_check
        self._guard_model = guard_model
        self._fallback_reply = fallback_reply
        self.discarded: list[LLMResponse] = []        # 검사에 걸려 버린 답. 비용을 셀 때 빠뜨리지 않으려고 남긴다.
        self.guard_responses: list[LLMResponse] = []  # LLM 검사에 쓴 호출
        self.last_guard_reasons: list[str] = []       # 직전 답을 만들면서 걸린 이유들. 비어 있으면 한 번에 통과한 것이다.
        self.last_discarded: list[Discarded] = []     # 직전 답을 만들면서 버린 답. 대화 기록에 남길 때 쓴다.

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
        """답을 받아 검사하고, 걸리면 한 번 다시 받는다. 두 번 다 걸리면 미리 써 둔 말을 내보낸다.

        걸린 부분만 잘라 내지 않고 답 전체를 버린다. 샌 답을 보면 앞쪽의 대사가 바로 모델이 틀렸다고 본 부분이고,
        고친 답을 끝내 쓰지 않은 것도 있었다.
        """
        self._fold_old_turns()
        # 검색은 한 번만 한다. 다시 받을 때도 같은 대목을 보고 답하게 한다.
        system, messages = self.system_prompt(user_text), self.recent_messages(user_text)
        self._start_turn()
        for _ in range(2):
            response = self._provider.generate(
                model=self._model, system=system, messages=messages, max_tokens=self._max_tokens, effort=self._effort,
                no_thinking=self._no_thinking,
            )
            # 값싼 코드 검사를 먼저 하고, 통과한 답만 LLM 검사에 보낸다.
            checker, reason = "code", self._code_problem(response.text)
            if reason is None:
                checker, reason = "llm", self._llm_problem(response.text)
            if reason is None:
                self._record(user_text, response)
                return response
            self._discard(response, reason, checker)
        # 실제 호출 두 번은 discarded에 들어 있다. 이 응답은 모델을 부르지 않았으므로 토큰과 시간이 0이다.
        fallback = LLMResponse(text=self._fallback_reply, model=self._model, input_tokens=0, output_tokens=0, elapsed_sec=0.0)
        self._record(user_text, fallback)
        return fallback

    def _start_turn(self) -> None:
        self.last_guard_reasons = []
        self.last_discarded = []

    def _discard(self, response: LLMResponse, reason: str, checker: str) -> None:
        self.last_guard_reasons.append(reason)
        self.last_discarded.append(Discarded(response=response, reason=reason, checker=checker))
        self.discarded.append(response)
        logger.warning("답이 검사에 걸려 버린다(%s). 버린 답=%r", reason, response.text)

    def _code_problem(self, text: str) -> str | None:
        return self._reply_check(text) if self._reply_check is not None else None

    def _llm_problem(self, text: str) -> str | None:
        if self._guard_model is None:
            return None
        verdict, response = check_with_llm(self._provider, self._guard_model, self._character_name, text)
        self.guard_responses.append(response)
        if verdict is None:
            # 판정을 모르면 섞였다고 친다. 통과시키면 검사 모델이 깨진 응답을 낼 때마다 검사가 조용히 꺼지는 셈이 된다.
            return "LLM 검사의 판정을 읽지 못했다"
        return f"LLM 검사: {verdict.part}" if verdict.has_outside_text else None

    def reply_stream(self, user_text: str) -> Iterator[str | Retract | LLMResponse]:
        """reply와 같은 일을 하되 답을 글자 조각으로 흘려보낸다. 마지막에 LLMResponse가 나온다.

        검사에 걸리면 Retract를 내놓고 새 답을 이어서 흘려보낸다. 다 모았다가 검사하고 보내지 않는 이유:
        그러면 첫 글자까지 답 전체를 기다려야 한다(1~5초). 대신 화면 쪽이 Retract를 받으면 말풍선을 지운다.
        - 코드 검사는 글자가 올 때마다 한다. 검사를 통과한 데까지만 내보내므로 걸린 글자 자체는 화면에 가지 않는다.
          (그 앞에 이미 나간 대사는 화면에 보였다가 지워진다.)
        - LLM 검사는 답이 끝나야 할 수 있다. 켜 두면 걸린 답이 통째로 화면에 보였다가 지워진다.
        """
        self._fold_old_turns()
        system, messages = self.system_prompt(user_text), self.recent_messages(user_text)
        self._start_turn()
        for _ in range(2):
            text, sent, reason, final = "", 0, None, None
            checker = "code"
            stream = self._provider.stream(
                model=self._model, system=system, messages=messages, max_tokens=self._max_tokens, effort=self._effort,
                no_thinking=self._no_thinking,
            )
            try:
                for piece in stream:
                    if isinstance(piece, LLMResponse):
                        final = piece
                        break
                    text += piece
                    settled = _settled(text)
                    reason = self._code_problem(settled)
                    if reason is not None:
                        break
                    if len(settled) > sent:
                        yield settled[sent:]
                        sent = len(settled)
            finally:
                # 걸려서 중간에 그만둘 때 모델이 남은 답을 계속 만들지 않게 연결을 닫는다.
                stream.close()
            if final is None and reason is None:
                return  # Provider가 최종 응답 없이 끝났다. 기록하지 않는다.
            if reason is None:
                reason = self._code_problem(final.text)  # 마지막 낱말까지 넣어 한 번 더
            if reason is None:
                if len(final.text) > sent:
                    yield final.text[sent:]
                checker, reason = "llm", self._llm_problem(final.text)
            if reason is None:
                self._record(user_text, final)
                yield final
                return
            # 중간에 끊은 답은 최종 응답이 없어서 토큰 수를 알 수 없다. 받은 글자만 남기고 토큰은 0으로 둔다.
            self._discard(
                final or LLMResponse(text=text, model=self._model, input_tokens=0, output_tokens=0, elapsed_sec=0.0),
                reason, checker,
            )
            yield Retract()
        fallback = LLMResponse(text=self._fallback_reply, model=self._model, input_tokens=0, output_tokens=0, elapsed_sec=0.0)
        self._record(user_text, fallback)
        yield self._fallback_reply
        yield fallback

    def _record(self, user_text: str, response: LLMResponse) -> None:
        # 호출이 성공한 뒤에만 기록한다. 실패하거나 중간에 끊겼을 때 사용자 말만 남으면 쌍이 깨진다.
        self.history.append(Message(role="user", content=user_text))
        self.history.append(Message(role="assistant", content=response.text))
