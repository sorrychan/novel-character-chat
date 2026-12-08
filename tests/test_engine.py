from charbot.chat.engine import ChatEngine, Retract
from charbot.chat.guard import check_only_hangul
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


# --- 답을 내보내기 전의 검사 ---

LEAKED = "얘, 너 서울 사람이니?\n\nWait—I should not invent facts."
CLEAN = "얘, 너 어디서 왔니?"
OUTSIDE = '{"has_outside_text": true, "part": "잠깐, 사실을"}'
INSIDE = '{"has_outside_text": false, "part": ""}'


def test_without_a_check_the_reply_goes_out_as_it_came() -> None:
    provider = FakeProvider([LEAKED])
    engine = ChatEngine(provider, "small", "페르소나")

    assert engine.reply("안녕").text == LEAKED  # 평가 실행기가 이 조건이다
    assert len(provider.calls) == 1


def test_caught_reply_is_thrown_away_and_asked_again_with_the_same_prompt() -> None:
    provider = FakeProvider([LEAKED, CLEAN])
    engine = ChatEngine(provider, "small", "페르소나", reply_check=check_only_hangul)

    response = engine.reply("나 울타리 엮는 게 처음이야.")

    assert response.text == CLEAN
    assert [m.content for m in engine.history] == ["나 울타리 엮는 게 처음이야.", CLEAN]  # 버린 답은 대화에 남지 않는다
    assert [r.text for r in engine.discarded] == [LEAKED]
    assert "Wait" in engine.last_guard_reasons[0]
    assert provider.calls[0]["system"] == provider.calls[1]["system"]


def test_two_caught_replies_in_a_row_give_the_prewritten_line() -> None:
    provider = FakeProvider([LEAKED, LEAKED])
    engine = ChatEngine(provider, "small", "페르소나", reply_check=check_only_hangul, fallback_reply="뭐라구?")

    response = engine.reply("안녕")

    assert (response.text, response.input_tokens, response.output_tokens) == ("뭐라구?", 0, 0)
    assert engine.history[-1].content == "뭐라구?"
    assert len(engine.discarded) == 2 and len(provider.calls) == 2  # 세 번째는 부르지 않는다


def test_llm_check_is_off_unless_a_guard_model_is_given() -> None:
    provider = FakeProvider([CLEAN])
    engine = ChatEngine(provider, "small", "페르소나", reply_check=check_only_hangul)

    engine.reply("안녕")

    assert len(provider.calls) == 1 and engine.guard_responses == []


def test_llm_check_runs_only_on_replies_that_pass_the_code_check() -> None:
    # 순서: 답(로마자 → 코드 검사에서 걸림, LLM 검사 안 감) → 답 → LLM 검사(섞였다) ... 두 번 걸렸으니 미리 써 둔 말
    provider = FakeProvider([LEAKED, "얘, 너 어디서 왔니?\n\n잠깐, 사실을 지어내면 안 된다.", OUTSIDE])
    engine = ChatEngine(provider, "small", "페르소나", reply_check=check_only_hangul, guard_model="guard", character_name="점순이", fallback_reply="뭐라구?")

    response = engine.reply("안녕")

    assert response.text == "뭐라구?"
    assert [c["model"] for c in provider.calls] == ["small", "small", "guard"]
    assert len(engine.guard_responses) == 1 and engine.last_guard_reasons[1] == "LLM 검사: 잠깐, 사실을"


def test_unreadable_llm_verdict_counts_as_caught() -> None:
    unfinished = '{"has_outside_text": false, "part": ""'  # 닫는 중괄호가 없다
    provider = FakeProvider([CLEAN, unfinished, CLEAN, INSIDE])
    engine = ChatEngine(provider, "small", "페르소나", guard_model="guard", character_name="점순이")

    response = engine.reply("안녕")

    assert response.text == CLEAN
    assert engine.last_guard_reasons == ["LLM 검사의 판정을 읽지 못했다"]
    assert len(engine.discarded) == 1 and len(engine.guard_responses) == 2


# --- 스트리밍에서의 검사 ---

def test_stream_without_a_check_sends_the_whole_reply_in_pieces() -> None:
    engine = ChatEngine(FakeProvider(["감자 세 개 줄게"]), "small", "페르소나")

    pieces = list(engine.reply_stream("얘"))

    assert "".join(p for p in pieces if isinstance(p, str)) == "감자 세 개 줄게"
    assert not any(isinstance(p, Retract) for p in pieces)


def test_stream_stops_at_the_caught_word_retracts_and_streams_a_new_reply() -> None:
    provider = FakeProvider([LEAKED, CLEAN])
    engine = ChatEngine(provider, "small", "페르소나", reply_check=check_only_hangul)

    pieces = list(engine.reply_stream("나 울타리 엮는 게 처음이야."))

    cut = next(i for i, p in enumerate(pieces) if isinstance(p, Retract))
    before = "".join(p for p in pieces[:cut] if isinstance(p, str))
    after = "".join(p for p in pieces[cut + 1 :] if isinstance(p, str))
    assert check_only_hangul(before) is None  # 걸린 글자는 한 자도 나가지 않았다
    assert before.startswith("얘, 너 서울")  # 그 앞의 대사는 나갔다가 지워진다
    assert after == CLEAN
    assert pieces[-1].text == CLEAN and engine.history[-1].content == CLEAN
    assert len(engine.discarded) == 1 and "Wait" in engine.last_guard_reasons[0]


def test_stream_does_not_trip_on_an_allowed_word_split_across_pieces() -> None:
    # FakeProvider는 두 글자씩 끊어 보낸다. "나는 AI야."에서 "A"와 "I"가 다른 조각에 실린다.
    reply = "나는 AI야. 연기는 여기서 멈출게."
    engine = ChatEngine(FakeProvider([reply]), "small", "페르소나", reply_check=check_only_hangul)

    pieces = list(engine.reply_stream("너 진짜 사람 맞아?"))

    assert not any(isinstance(p, Retract) for p in pieces)
    assert "".join(p for p in pieces if isinstance(p, str)) == reply


def test_stream_caught_twice_ends_with_the_prewritten_line() -> None:
    engine = ChatEngine(FakeProvider([LEAKED, LEAKED]), "small", "페르소나", reply_check=check_only_hangul, fallback_reply="뭐라구?")

    pieces = list(engine.reply_stream("안녕"))

    assert sum(isinstance(p, Retract) for p in pieces) == 2
    assert pieces[-2] == "뭐라구?" and pieces[-1].text == "뭐라구?"
    assert engine.history[-1].content == "뭐라구?"


def test_stream_with_llm_check_retracts_after_the_full_reply_was_shown() -> None:
    korean_leak = "얘, 너 어디서 왔니?\n\n잠깐, 사실을 지어내면 안 된다."
    provider = FakeProvider([korean_leak, OUTSIDE, CLEAN, INSIDE])
    engine = ChatEngine(provider, "small", "페르소나", reply_check=check_only_hangul, guard_model="guard", character_name="점순이")

    pieces = list(engine.reply_stream("안녕"))

    cut = next(i for i, p in enumerate(pieces) if isinstance(p, Retract))
    assert "".join(p for p in pieces[:cut] if isinstance(p, str)) == korean_leak  # LLM 검사는 답이 끝나야 해서 다 보인 뒤에 지워진다
    assert pieces[-1].text == CLEAN


def test_effort_goes_to_the_reply_call_but_not_to_the_summary_call() -> None:
    provider = FakeProvider(["답1", "답2", "답3", "요약", "답4"])
    engine = ChatEngine(
        provider, "chat-model", persona="p", effort="high",
        max_recent_turns=2, summary_model="summary-model", character_name="점순이", summary_batch=1,
    )

    for i in range(1, 5):
        engine.reply(f"말{i}")

    # 답을 만드는 호출만 바꾼다. 요약까지 바뀌면 무엇 때문에 답이 달라졌는지 가릴 수 없다.
    assert [call["effort"] for call in provider.calls] == ["high", "high", "high", None, "high"]


def test_without_effort_the_request_is_left_to_the_model() -> None:
    provider = FakeProvider(["답", "답"])
    engine = ChatEngine(provider, "fake", persona="p")

    engine.reply("말")
    list(engine.reply_stream("말"))

    assert [call["effort"] for call in provider.calls] == [None, None]


def test_streamed_reply_carries_the_effort_too() -> None:
    provider = FakeProvider(["답"])

    list(ChatEngine(provider, "fake", persona="p", effort="low").reply_stream("말"))

    assert provider.calls[0]["effort"] == "low"


def test_each_turn_pairs_thrown_away_replies_with_their_reasons_and_starts_empty() -> None:
    # 2026-12-07: discarded는 대화 내내 쌓이고 last_guard_reasons는 턴마다 비워져서 둘을 짝지을 수 없었다.
    provider = FakeProvider([LEAKED, "얘, 너 어디서 왔니?\n\n잠깐, 사실을 지어내면 안 된다.", OUTSIDE, CLEAN, INSIDE])
    engine = ChatEngine(provider, "small", "페르소나", reply_check=check_only_hangul, guard_model="guard", character_name="점순이")

    engine.reply("안녕")
    assert [(d.response.text, d.checker) for d in engine.last_discarded] == [
        (LEAKED, "code"), ("얘, 너 어디서 왔니?\n\n잠깐, 사실을 지어내면 안 된다.", "llm"),
    ]
    assert [d.reason for d in engine.last_discarded] == engine.last_guard_reasons

    engine.reply("또")  # 한 번에 통과한 턴: 앞 턴의 버린 답이 남아 있지 않다
    assert engine.last_discarded == [] and len(engine.discarded) == 2


def test_thinking_is_turned_off_only_when_asked() -> None:
    provider = FakeProvider(["답", "답", "답"])

    ChatEngine(provider, "fake", persona="p").reply("말")
    off = ChatEngine(provider, "fake", persona="p", no_thinking=True)
    off.reply("말")
    list(off.reply_stream("말"))

    assert [call["no_thinking"] for call in provider.calls] == [False, True, True]
