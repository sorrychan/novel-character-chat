from charbot.chat.engine import ChatEngine
from charbot.providers import FakeProvider


def test_persona_goes_in_as_system_prompt() -> None:
    provider = FakeProvider(["왜 불러?"])

    ChatEngine(provider, "fake", persona="너는 점순이다.").reply("얘")

    assert provider.calls[0]["system"] == "너는 점순이다."


def test_earlier_turns_are_sent_with_the_new_message() -> None:
    provider = FakeProvider(["첫 답", "둘째 답"])
    engine = ChatEngine(provider, "fake", persona="p")

    engine.reply("첫 말")
    engine.reply("둘째 말")

    sent = [(m.role, m.content) for m in provider.calls[1]["messages"]]
    assert sent == [("user", "첫 말"), ("assistant", "첫 답"), ("user", "둘째 말")]


def test_only_recent_turns_are_sent_but_history_keeps_everything() -> None:
    provider = FakeProvider([f"답{i}" for i in range(5)])
    engine = ChatEngine(provider, "fake", persona="p", max_recent_turns=2)

    for i in range(5):
        engine.reply(f"말{i}")

    sent = [m.content for m in provider.calls[4]["messages"]]
    assert sent == ["말3", "답3", "말4"]  # 직전 한 번의 주고받기 + 이번 말
    assert provider.calls[4]["messages"][0].role == "user"
    assert len(engine.history) == 10


class FakeRetriever:
    def search(self, query: str):
        from charbot.retrieval.retriever import Passage

        return [Passage(source="s", para_start=3, para_end=4, text=f"'{query}'로 찾은 대목")]


def test_retrieved_passage_is_appended_to_persona() -> None:
    provider = FakeProvider(["답"])
    engine = ChatEngine(provider, "fake", persona="너는 점순이다.", retriever=FakeRetriever())

    engine.reply("감자")

    system = provider.calls[0]["system"]
    assert system.startswith("너는 점순이다.")
    assert "'감자'로 찾은 대목" in system
    assert engine.last_passages[0].para_start == 3


def summarizing_engine(provider: FakeProvider) -> ChatEngine:
    # 최근 2번을 그대로 두고, 밀려난 대화를 1번씩 요약한다.
    return ChatEngine(
        provider, "chat-model", persona="p",
        max_recent_turns=2, summary_model="summary-model", character_name="점순이", summary_batch=1,
    )


def test_old_turns_are_folded_into_summary_before_they_drop_out() -> None:
    provider = FakeProvider(["답1", "답2", "답3", "상대는 서울에서 왔다고 했다.", "답4"])
    engine = summarizing_engine(provider)

    for i in range(1, 5):
        engine.reply(f"말{i}")

    summary_call, chat_call = provider.calls[3], provider.calls[4]
    # 요약은 따로 정한 모델로, 가장 오래된 주고받기만 넣어서 한다.
    assert summary_call["model"] == "summary-model"
    request = summary_call["messages"][0].content
    assert "상대: 말1" in request and "점순이: 답1" in request
    assert "말2" not in request
    # 그 뒤의 답변 호출에는 요약이 들어가고, 요약된 대화는 메시지에서 빠진다.
    assert "상대는 서울에서 왔다고 했다." in chat_call["system"]
    assert [m.content for m in chat_call["messages"]] == ["말2", "답2", "말3", "답3", "말4"]
    assert len(engine.summary_responses) == 1


def test_next_summary_is_built_on_the_previous_one() -> None:
    provider = FakeProvider(["답1", "답2", "답3", "요약 하나", "답4", "요약 둘", "답5"])
    engine = summarizing_engine(provider)

    for i in range(1, 6):
        engine.reply(f"말{i}")

    second_request = provider.calls[5]["messages"][0].content
    assert "요약 하나" in second_request and "상대: 말2" in second_request
    assert engine.summary == "요약 둘"


def test_no_summary_call_without_summary_model() -> None:
    provider = FakeProvider([f"답{i}" for i in range(6)])
    engine = ChatEngine(provider, "fake", persona="p", max_recent_turns=2)

    for i in range(6):
        engine.reply(f"말{i}")

    assert len(provider.calls) == 6
    assert engine.summary == ""


def test_streamed_reply_is_recorded_like_a_normal_reply() -> None:
    provider = FakeProvider(["왜 불러?", "또 왜?"])
    engine = ChatEngine(provider, "fake", persona="p")

    pieces = [p for p in engine.reply_stream("얘") if isinstance(p, str)]
    engine.reply("얘 2")

    assert "".join(pieces) == "왜 불러?"
    # 스트리밍으로 받은 답도 기록에 남아서 다음 호출에 같이 간다.
    assert [m.content for m in provider.calls[1]["messages"]] == ["얘", "왜 불러?", "얘 2"]


def test_reply_abandoned_midway_is_not_recorded() -> None:
    engine = ChatEngine(FakeProvider(["왜 불러?"]), "fake", persona="p")

    stream = engine.reply_stream("얘")
    next(stream)  # 첫 조각만 받고 그만둔다(사용자가 화면을 닫은 경우)
    stream.close()

    assert engine.history == []
