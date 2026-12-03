"""대화 엔진. 지금은 페르소나와 최근 대화만 쓴다(3단 메모리 중 1단).

대화 요약과 원문 검색은 이 클래스에 차례로 붙인다.
"""
from charbot.providers import LLMResponse, Message, Provider


class ChatEngine:
    def __init__(
        self,
        provider: Provider,
        model: str,
        persona: str,
        max_recent_turns: int = 10,
        max_tokens: int = 2000,
    ) -> None:
        self._provider = provider
        self._model = model
        self._persona = persona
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

    def reply(self, user_text: str) -> LLMResponse:
        response = self._provider.generate(
            model=self._model,
            system=self._persona,
            messages=self.recent_messages(user_text),
            max_tokens=self._max_tokens,
        )
        # 호출이 성공한 뒤에만 기록한다. 실패했을 때 사용자 말만 남으면 쌍이 깨진다.
        self.history.append(Message(role="user", content=user_text))
        self.history.append(Message(role="assistant", content=response.text))
        return response
