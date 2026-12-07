import pytest

from charbot.eval.runner import MemoryConfig, persona_key
from charbot.eval.works import WORKS, check_run


def test_default_run_writes_the_first_round_files_unchanged() -> None:
    work = WORKS["jeomsun"]

    assert work.result_path("judge.json").name == "jeomsun_judge.json"
    assert work.result_path("judge.json", "memory").name == "jeomsun_memory_judge.json"


@pytest.mark.parametrize(
    "configs, models, view",
    [(["persona"], ["small", "large"], False), (["rag"], ["small"], False), (["rag"], ["small", "large"], True)],
)
def test_other_conditions_without_a_run_name_stop_before_touching_files(configs, models, view) -> None:
    with pytest.raises(SystemExit, match="--run"):
        check_run(None, configs, models, view)


def test_first_round_condition_and_named_runs_pass() -> None:
    check_run(None, ["rag"], ["small", "large"], False)
    check_run("memory", ["persona", "fulltext", "rag"], ["small"], True)


def test_persona_key_matches_what_run_eval_stores() -> None:
    # run_eval.py는 MemoryConfig를 직접 만들어 답에 지문을 남긴다. 채점 쪽이 다른 머리말로 지문을 내면 답을 못 찾는다.
    work = WORKS["jeomsun"]
    stored = persona_key(work.persona(True), MemoryConfig(name="fulltext", header=work.pack.full_text))

    assert work.persona_key("fulltext", shift_view=True) == stored
    assert work.persona_key("rag", shift_view=True) != work.persona_key("rag")


def test_published_jeomsun_table_is_still_what_the_readme_shows() -> None:
    # 2026-12-07: 실험별로 결과 파일을 나눈 뒤에도 1차 비교표(README에 실린 숫자)가 한 글자도 바뀌지 않는지 본다.
    # 실제 결과 파일을 읽는다. 이 테스트가 깨지면 기존 채점 파일이 덮어써졌거나 다른 답이 섞인 것이다.
    from charbot.eval.judge import JudgementStore
    from charbot.eval.report import join_scores, load_key, read_excluded, read_human_sheet, summarize_quality
    from charbot.eval.runner import AnswerStore

    work = WORKS["jeomsun"]
    rows = join_scores(
        read_human_sheet(work.result_path("scoring_sheet_human.csv"), read_excluded(work.result_path("scoring_excluded.json"))),
        load_key(work.result_path("scoring_key.json")),
        AnswerStore(work.result_path("answers.json")).answers,
        JudgementStore(work.result_path("judge.json")).items,
    )
    summary = summarize_quality(rows)

    got = {s: (q.count, round(q.tone_human, 2), round(q.tone_judge, 2), round(q.facts_human, 2), round(q.facts_judge, 2)) for s, q in summary.items()}
    assert got == {"large": (23, 4.73, 4.64, 4.91, 4.87), "small": (23, 4.68, 3.95, 4.43, 4.09)}
