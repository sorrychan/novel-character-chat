import json

import pytest

from charbot.extraction.chunking import Chunk
from charbot.extraction.evidence import check_evidence
from charbot.extraction.extractor import ExtractionError, parse_result, request_extraction
from charbot.providers import FakeProvider

PARAGRAPHS = ["첫 문단이다. 감자를 받았다.", "“느 집엔 이거 없지?”", "닭이 싸웠다."]


def result_json(quote: str, para: int) -> str:
    return json.dumps(
        {"events": [{"summary": "감자를 받는다", "evidence": [{"quote": quote, "para": para}]}]},
        ensure_ascii=False,
    )


def test_prompt_carries_numbered_paragraphs_and_schema() -> None:
    provider = FakeProvider(["{}"])
    chunk = Chunk(source="t", index=0, para_start=5, para_end=6, text="가나다\n\n라마바")

    request_extraction(provider, "fake", "제목", chunk, max_tokens=100)

    prompt = provider.calls[0]["messages"][0].content
    assert "[5] 가나다" in prompt and "[6] 라마바" in prompt
    assert "speech_examples" in prompt  # 스키마가 프롬프트에 들어갔는지


def test_parse_accepts_json_wrapped_in_code_fence() -> None:
    raw = "```json\n" + result_json("감자를 받았다.", 0) + "\n```"

    assert parse_result(raw).events[0].summary == "감자를 받는다"


def test_parse_failure_keeps_raw_response() -> None:
    raw = '{"events": [{"summary": "근거가 없다", "evidence": []}]}'

    with pytest.raises(ExtractionError) as excinfo:
        parse_result(raw)

    assert excinfo.value.raw == raw


def test_response_without_json_is_an_error() -> None:
    with pytest.raises(ExtractionError):
        parse_result("죄송하지만 할 수 없습니다.")


def test_evidence_found_in_stated_paragraph_is_ok() -> None:
    assert check_evidence(parse_result(result_json("감자를 받았다.", 0)), PARAGRAPHS) == []


def test_wrong_paragraph_number_is_reported_with_real_location() -> None:
    problems = check_evidence(parse_result(result_json("닭이 싸웠다.", 0)), PARAGRAPHS)

    assert problems[0].kind == "문단 번호가 다름"
    assert problems[0].found_in == [2]


def test_made_up_quote_is_reported() -> None:
    problems = check_evidence(parse_result(result_json("감자를 맛있게 먹었다.", 0)), PARAGRAPHS)

    assert problems[0].kind == "원문에 없음"


def test_focus_adds_instruction_only_when_given() -> None:
    provider = FakeProvider(["{}", "{}"])
    chunk = Chunk(source="t", index=0, para_start=0, para_end=0, text="가나다")

    request_extraction(provider, "fake", "제목", chunk, max_tokens=100)
    request_extraction(provider, "fake", "제목", chunk, max_tokens=100, focus=["Sherlock Holmes", "Dr. Watson"])

    plain, focused = (call["messages"][0].content for call in provider.calls)
    assert "추가 지시" not in plain  # 「동백꽃」 추출에 쓴 프롬프트는 그대로다
    assert "Sherlock Holmes, Dr. Watson" in focused
