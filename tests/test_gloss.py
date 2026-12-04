from charbot.eval.gloss import GlossStore, gloss
from charbot.providers import FakeProvider


def test_gloss_sends_the_text_alone_and_asks_not_to_fix_or_add() -> None:
    provider = FakeProvider(["우리는 Baker Street에 방을 얻어 산다."])

    response = gloss(provider, "small", "We keep rooms in Baker Street.")

    call = provider.calls[0]
    assert call["messages"][0].content == "We keep rooms in Baker Street."
    assert "고치지 않고" in call["system"] and "보태지 않는다" in call["system"]
    assert response.text == "우리는 Baker Street에 방을 얻어 산다."


def test_store_returns_a_saved_gloss_and_nothing_for_a_new_text(tmp_path) -> None:
    provider = FakeProvider(["풀이"])
    store = GlossStore(tmp_path / "gloss.json")
    store.add("text one", gloss(provider, "small", "text one"))

    reopened = GlossStore(tmp_path / "gloss.json")

    assert reopened.find("text one") == "풀이" and reopened.find("text two") is None
