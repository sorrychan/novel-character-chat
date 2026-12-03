from charbot.eval.questions import EvalQuestion
from charbot.eval.runner import AnswerStore, MemoryConfig, run_eval
from charbot.providers import FakeProvider
from charbot.retrieval.retriever import FullText

QUESTIONS = [
    EvalQuestion(id="q1", type="설정 일관성", question="몇 살이니?", look_for="열일곱"),
    EvalQuestion(id="q2", type="말투 유지", question="이름이 뭐야?", look_for="반말"),
]
MODELS = {"small": "fake-small", "large": "fake-large"}


def run(provider, store, persona="너는 점순이다.", configs=None, **kwargs):
    return run_eval(
        questions=QUESTIONS, provider=provider, models=MODELS, persona=persona,
        configs=configs or [MemoryConfig(name="persona")], store=store, **kwargs,
    )


def test_every_question_is_asked_once_per_condition_in_a_fresh_conversation(tmp_path) -> None:
    provider = FakeProvider(["답"] * 4)

    answers = run(provider, AnswerStore(tmp_path / "a.json"))

    assert [(a.model_size, a.question_id) for a in answers] == [
        ("small", "q1"), ("small", "q2"), ("large", "q1"), ("large", "q2"),
    ]
    # 질문마다 새 대화라서 앞 질문이 메시지에 섞이지 않는다.
    assert all(len(call["messages"]) == 1 for call in provider.calls)


def test_saved_answers_are_not_generated_again(tmp_path) -> None:
    run(FakeProvider(["처음 답"] * 4), AnswerStore(tmp_path / "a.json"))

    provider = FakeProvider([])  # 답을 하나도 준비하지 않았다. 호출이 생기면 실패한다.
    answers = run(provider, AnswerStore(tmp_path / "a.json"))

    assert provider.calls == []
    assert {a.reply for a in answers} == {"처음 답"}


def test_changed_persona_gets_new_answers_and_keeps_old_ones(tmp_path) -> None:
    store = AnswerStore(tmp_path / "a.json")
    run(FakeProvider(["옛 답"] * 4), store)

    answers = run(FakeProvider(["새 답"] * 4), store, persona="너는 고쳐 쓴 점순이다.")

    assert {a.reply for a in answers} == {"새 답"}
    assert len(store.answers) == 8


def test_limit_stops_new_calls_but_run_can_be_resumed(tmp_path) -> None:
    store = AnswerStore(tmp_path / "a.json")

    first = run(FakeProvider(["답"] * 3), store, limit=3)
    rest = run(FakeProvider(["답"]), store)

    assert len(first) == 3 and len(rest) == 4


def test_full_text_config_puts_whole_text_in_the_prompt(tmp_path) -> None:
    provider = FakeProvider(["답"] * 4)
    config = MemoryConfig(name="fulltext", retriever=FullText({"s": ["첫 문단.", "끝 문단."]}), header="[전문]\n{passages}")

    answers = run(provider, AnswerStore(tmp_path / "a.json"), configs=[config])

    assert "첫 문단.\n\n끝 문단." in provider.calls[0]["system"]
    assert answers[0].passages == [(0, 1)]


def test_reworded_question_is_asked_again(tmp_path) -> None:
    store = AnswerStore(tmp_path / "a.json")
    run(FakeProvider(["옛 답"] * 4), store)
    reworded = [QUESTIONS[0].model_copy(update={"question": "너 몇 살이야?"}), QUESTIONS[1]]

    provider = FakeProvider(["새 답"] * 2)
    answers = run_eval(
        questions=reworded, provider=provider, models=MODELS, persona="너는 점순이다.",
        configs=[MemoryConfig(name="persona")], store=store,
    )

    # 같은 번호라도 문장이 바뀐 질문만 다시 묻는다.
    assert len(provider.calls) == 2
    assert [a.reply for a in answers] == ["새 답", "옛 답", "새 답", "옛 답"]
