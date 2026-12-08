import pytest

from charbot.chat.persona import build_persona
from charbot.extraction.schemas import ExtractionResult


def fact(text: str, basis: str = "사실") -> dict:
    return {"text": text, "basis": basis, "evidence": [{"quote": "근거", "para": 0}]}


RESULT = ExtractionResult.model_validate(
    {
        "characters": [
            {
                "name": "점순이",
                "aliases": ["점순"],
                "personality": [fact("당돌하다"), fact("여우새끼 같다", "화자의 판단")],
                "inner_feelings": [fact("상대에게 호감이 있다", "추론")],
                "speech_examples": [{"quote": "느 집엔 이거 없지?", "para": 15}],
            },
            {"name": "나", "relationships": [{"target": "점순", "description": fact("점순네 땅을 부친다")}]},
        ],
        "world": [fact("마름과 소작인이 있다")],
        "events": [{"summary": "감자를 건넨다", "evidence": [{"quote": "근거", "para": 0}]}],
    }
)


def persona(name: str = "점순이") -> str:
    return build_persona("동백꽃", RESULT, name, "처음 보는 또래")


def test_persona_carries_extracted_material() -> None:
    text = persona()

    for expected in ["당돌하다", "느 집엔 이거 없지?", "마름과 소작인이 있다", "감자를 건넨다", "처음 보는 또래"]:
        assert expected in text


def test_narrator_judgement_is_kept_apart_from_personality() -> None:
    """화자의 오해가 성격으로 들어가면 추출에서 애써 나눈 구분이 페르소나에서 다시 섞인다."""
    text = persona()

    personality = text.split("[성격]")[1].split("[")[0]
    assert "여우새끼 같다" not in personality
    assert "여우새끼 같다" in text.split("[남이 너를 두고 하는 말")[1]


def test_inner_feelings_come_with_rule_not_to_say_them() -> None:
    assert "곧이곧대로 털어놓지 않는다" in persona()
    assert "곧이곧대로 털어놓지 않는다" not in persona("나")


def test_relationship_from_other_side_is_included_by_alias() -> None:
    assert "나 쪽에서 본 너: 점순네 땅을 부친다" in persona()


def test_unnamed_narrator_note_only_for_other_characters() -> None:
    assert "지금 너에게 말을 거는 사람도 아니다" in persona()
    assert "지금 너에게 말을 거는 사람도 아니다" not in persona("나")


def test_unknown_character_is_an_error() -> None:
    with pytest.raises(KeyError):
        persona("홈즈")


def test_english_pack_writes_the_fixed_text_in_english() -> None:
    from charbot.chat import prompts

    text = build_persona("The Book", RESULT, "점순이", "a visitor", prompts.EN)

    assert "[Character]" in text and "[Rules]" in text and "The person speaking to you now: a visitor." in text
    assert "As 나 sees you: 점순네 땅을 부친다" in text
    assert "지킬 것" not in text and "너는" not in text.split("[Character]")[0]


# --- 기록의 시점 옮기기 (prompts.VIEW_SHIFTS) ---
import json
import re
from pathlib import Path

from charbot.chat import prompts

JEOMSUN_VIEW = prompts.VIEW_SHIFTS[("dongbaekkot", "점순이")]


def test_view_shift_rewrites_the_record_from_the_characters_side() -> None:
    text = build_persona("동백꽃", RESULT, "점순이", "처음 보는 또래", view=JEOMSUN_VIEW)

    # 화자 쪽에서 적은 "점순네 땅을 부친다"가 인물 쪽에서 읽히게 바뀐다.
    assert "그 애 쪽에서 본 너: 너희 집 땅을 부친다" in text
    assert "점순네" not in text


def test_view_shift_leaves_our_own_wording_and_the_original_lines_alone() -> None:
    text = build_persona("동백꽃", RESULT, "점순이", "처음 보는 또래", view=JEOMSUN_VIEW)

    assert "인물 '점순이'이다" in text          # 첫 줄의 이름은 그대로
    assert "느 집엔 이거 없지?" in text          # 원작의 대사는 그대로
    assert JEOMSUN_VIEW.narrator_note in text    # '나'가 사라졌으니 안내도 바뀐다
    assert prompts.NARRATOR_NOTE not in text


def test_without_a_view_the_persona_is_unchanged() -> None:
    assert build_persona("동백꽃", RESULT, "점순이", "처음 보는 또래", view=None) == persona()


def test_view_shift_leaves_no_narrator_side_word_in_the_real_record() -> None:
    """표는 지금의 추출 문장에 맞춰 손으로 썼다. 추출이 바뀌어 못 옮긴 낱말이 생기면 여기서 걸린다."""
    root = Path(__file__).resolve().parents[1]
    work = json.loads((root / "data/processed/characters.json").read_text(encoding="utf-8"))["dongbaekkot"]
    text = build_persona(work["title"], ExtractionResult.model_validate(work), "점순이", "또래", view=JEOMSUN_VIEW)

    # 기록 부분만 본다: 안내문 다음부터 "말 거는 사람" 앞까지, 원작 대사 묶음은 빼고.
    record = text.split(JEOMSUN_VIEW.narrator_note)[1].split("지금 너에게 말을 거는 사람")[0]
    said = record[record.index("[네가 실제로 한 말]") : record.index("[속마음")]
    record = record.replace(said, "")

    assert "점순" not in record
    # 홀로 선 '나'(나는, 나를, 나의 …)가 남아 있으면 안 된다. "하나는"의 '나'처럼 낱말 끝에 붙은 것은 센다고 치지 않는다.
    assert re.findall(r"(?<![가-힣])나(?=[는를의에와도가 :,.])", record) == []
    assert "우리" not in record
    # 받침이 달라져 조사가 어긋난 곳("너희 집는", "너희 집가")이 없어야 한다. 처음 표에서 "점순네는"을 빠뜨려 실제로 생겼다.
    assert re.findall(r"너희 집[는가를]", record) == []


def test_passage_note_goes_right_above_the_passages_and_nowhere_else() -> None:
    header = JEOMSUN_VIEW.with_passage_note(prompts.RETRIEVED)

    assert header.endswith(f"{JEOMSUN_VIEW.passage_note}\n\n{{passages}}")
    # 덧붙인 한 문장 말고는 평가 때 쓴 머리말과 같아야 한다. 달라지면 무엇 때문에 답이 바뀌었는지 가릴 수 없다.
    assert header.replace(f" {JEOMSUN_VIEW.passage_note}", "") == prompts.RETRIEVED
    assert "대목 원문" in header.format(passages="대목 원문")


def test_keeping_one_part_leaves_only_that_part_unshifted() -> None:
    """어느 묶음이 말투를 흔드는지 하나씩 되돌려 가며 재려면, 적은 묶음만 추출된 문장 그대로여야 한다."""
    from charbot.chat.persona import KEEPABLE

    root = Path(__file__).resolve().parents[1]
    work = json.loads((root / "data/processed/characters.json").read_text(encoding="utf-8"))["dongbaekkot"]
    result = ExtractionResult.model_validate(work)

    def build(view=None, keep=()):
        return build_persona(work["title"], result, "점순이", "또래", view=view, keep=frozenset(keep)).split("\n")

    plain, shifted = build(), build(JEOMSUN_VIEW)
    changed = {i for i, (a, b) in enumerate(zip(plain, shifted)) if a != b}
    kept_lines: set[int] = set()
    for part in KEEPABLE:
        one = build(JEOMSUN_VIEW, [part])
        back = {i for i in changed if one[i] == plain[i]}
        # 되돌린 줄은 옮기기 전과 같고, 나머지는 옮긴 것과 같다. 되돌린 줄이 하나도 없으면 그 이름은 하는 일이 없는 것이다.
        assert back and all(one[i] == shifted[i] for i in changed - back), part
        assert not back & kept_lines, part
        kept_lines |= back

    # 다섯을 모두 되돌리면 옮기기 전과 같다. 달라지는 곳이 이 다섯뿐이라는 뜻이다.
    assert kept_lines == changed
    assert build(JEOMSUN_VIEW, KEEPABLE) == plain
