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
