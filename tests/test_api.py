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


def test_stream_sends_retract_when_a_reply_is_caught_and_stores_only_the_new_reply(tmp_path) -> None:
    client, provider = make_client(tmp_path, ["얘, 너 서울 사람이니?\n\nWait—I should not invent facts.", "얘, 너 어디서 왔니?"])

    response = client.post("/chat/stream", json={"message": "나 울타리 엮는 게 처음이야."})
    events = [json.loads(line[len("data: "):]) for line in response.text.split("\n\n") if line]

    kinds = [e["type"] for e in events]
    cut = kinds.index("retract")
    assert events[cut] == {"type": "retract"}  # 걸린 이유는 화면으로 보내지 않는다
    assert "Wait" not in response.text
    assert "".join(e["text"] for e in events[cut + 1 :] if e["type"] == "text") == "얘, 너 어디서 왔니?"
    cid = events[0]["conversation_id"]
    client2, provider2 = make_client(tmp_path, ["응"])
    client2.post("/chat", json={"message": "또", "conversation_id": cid})
    assert [m.content for m in provider2.calls[0]["messages"]][:2] == ["나 울타리 엮는 게 처음이야.", "얘, 너 어디서 왔니?"]


def test_root_serves_the_chat_page_without_touching_the_model(tmp_path) -> None:
    client, provider = make_client(tmp_path, [])

    response = client.get("/")

    assert response.status_code == 200 and response.headers["content-type"].startswith("text/html")
    assert "/chat/stream" in response.text and "retract" in response.text  # 화면이 스트리밍과 지우기 신호를 다룬다
    assert "http://" not in response.text and "https://" not in response.text  # 밖에서 받아 오는 것이 없다
    assert provider.calls == []


def test_chat_page_font_is_served_from_this_server_with_its_license(tmp_path) -> None:
    client, _ = make_client(tmp_path, [])

    font = client.get("/static/PretendardVariable.woff2")
    license_text = client.get("/static/Pretendard-LICENSE.txt")

    assert font.status_code == 200 and font.content[:4] == b"wOF2"
    assert license_text.status_code == 200 and "SIL OPEN FONT LICENSE" in license_text.text.upper()
    assert "/static/PretendardVariable.woff2" in client.get("/").text


def test_reply_calling_her_home_by_the_narrators_name_is_thrown_away_and_asked_again(tmp_path) -> None:
    client, provider = make_client(tmp_path, ["마름이지. 점순네 땅 부치는 사람들 관리하는 거.", "마름이지. 그건 왜 묻니?"])

    reply = client.post("/chat", json={"message": "너희 집은 무슨 일을 하는 집이야?"}).json()

    assert reply["reply"] == "마름이지. 그건 왜 묻니?"
    assert len(provider.calls) == 2


def test_thrown_away_replies_are_kept_in_the_store_with_why_but_not_sent_to_the_screen(tmp_path) -> None:
    # 2026-12-07: 버린 답이 엔진 메모리에만 있어서 서버를 끄면 사라졌다. 이제 대화 기록에 최종 답과 함께 남는다.
    client, _ = make_client(tmp_path, ["마름이지. 점순네 땅 부치는 사람들 관리하는 거.", "마름이지. 그건 왜 묻니?"])

    reply = client.post("/chat", json={"message": "너희 집은 무슨 일을 하는 집이야?"}).json()

    kept = ChatStore(tmp_path / "test.sqlite").discarded(reply["conversation_id"])
    assert kept == [("마름이지. 점순네 땅 부치는 사람들 관리하는 거.", "제 집을 남의 집처럼 부름: 점순네", "code")]
    assert "점순네" not in json.dumps(reply, ensure_ascii=False)


def test_stream_keeps_the_cut_off_part_of_a_thrown_away_reply(tmp_path) -> None:
    client, _ = make_client(tmp_path, ["얘, 너 서울 사람이니?\n\nWait—I should not invent facts.", "얘, 너 어디서 왔니?"])

    response = client.post("/chat/stream", json={"message": "나 울타리 엮는 게 처음이야."})
    cid = json.loads(response.text.split("\n\n")[0][len("data: "):])["conversation_id"]

    [(content, reason, checker)] = ChatStore(tmp_path / "test.sqlite").discarded(cid)
    # 걸린 데서 끊었으므로 받은 데까지만 남는다. 토큰 수는 알 수 없어 0이다.
    assert content.startswith("얘, 너 서울 사람이니?") and "Wait" in reason and checker == "code"


def test_turn_that_passes_at_once_leaves_no_thrown_away_reply(tmp_path) -> None:
    client, _ = make_client(tmp_path, ["왜 불러?", "점순이다."])

    first = client.post("/chat", json={"message": "얘"}).json()
    client.post("/chat", json={"message": "넌 누구니", "conversation_id": first["conversation_id"]})

    assert ChatStore(tmp_path / "test.sqlite").discarded(first["conversation_id"]) == []
