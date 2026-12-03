import json

import pytest
from fastapi.testclient import TestClient

from charbot.api.main import create_app
from charbot.providers import FakeProvider
from charbot.storage.chat_store import ChatStore


def make_client(tmp_path, replies: list[str]) -> tuple[TestClient, FakeProvider]:
    provider = FakeProvider(replies)

    def dependencies() -> dict:
        return {
            "provider": provider,
            "store": ChatStore(tmp_path / "test.sqlite"),
            "persona": "너는 점순이다.",
            "models": {"small": "fake-small", "large": "fake-large"},
            "make_retriever": lambda: pytest.fail("검색을 켜지 않았는데 임베딩 모델을 불러오려 했다"),
        }

    return TestClient(create_app(dependencies)), provider


def test_first_message_starts_a_conversation_and_second_continues_it(tmp_path) -> None:
    client, provider = make_client(tmp_path, ["왜 불러?", "점순이다."])

    first = client.post("/chat", json={"message": "얘"}).json()
    second = client.post("/chat", json={"message": "넌 누구니", "conversation_id": first["conversation_id"]}).json()

    assert first["reply"] == "왜 불러?"
    assert second["conversation_id"] == first["conversation_id"]
    assert [m.content for m in provider.calls[1]["messages"]] == ["얘", "왜 불러?", "넌 누구니"]


def test_model_is_fixed_when_the_conversation_starts(tmp_path) -> None:
    client, provider = make_client(tmp_path, ["답1", "답2"])

    cid = client.post("/chat", json={"message": "얘", "model": "large"}).json()["conversation_id"]
    client.post("/chat", json={"message": "또", "conversation_id": cid, "model": "small"})

    assert [call["model"] for call in provider.calls] == ["fake-large", "fake-large"]


def test_stream_sends_start_text_pieces_and_done(tmp_path) -> None:
    client, _ = make_client(tmp_path, ["감자 세 개"])

    response = client.post("/chat/stream", json={"message": "뭘 들었니"})
    events = [json.loads(line[len("data: "):]) for line in response.text.split("\n\n") if line]

    assert response.headers["content-type"].startswith("text/event-stream")
    assert events[0]["type"] == "start"
    assert "".join(e["text"] for e in events if e["type"] == "text") == "감자 세 개"
    assert events[-1]["type"] == "done" and events[-1]["output_tokens"] > 0


def test_conversation_survives_a_server_restart(tmp_path) -> None:
    client, _ = make_client(tmp_path, ["왜 불러?"])
    stream = client.post("/chat/stream", json={"message": "얘"})
    cid = json.loads(stream.text.split("\n\n")[0][len("data: "):])["conversation_id"]

    restarted, provider = make_client(tmp_path, ["점순이다."])  # 같은 DB 파일로 새 서버를 띄운다
    restarted.post("/chat", json={"message": "넌 누구니", "conversation_id": cid})

    assert [m.content for m in provider.calls[0]["messages"]] == ["얘", "왜 불러?", "넌 누구니"]


def test_unknown_conversation_is_404(tmp_path) -> None:
    client, _ = make_client(tmp_path, [])

    assert client.post("/chat", json={"message": "얘", "conversation_id": 999}).status_code == 404


def test_empty_message_is_rejected(tmp_path) -> None:
    client, _ = make_client(tmp_path, [])

    assert client.post("/chat", json={"message": ""}).status_code == 422
