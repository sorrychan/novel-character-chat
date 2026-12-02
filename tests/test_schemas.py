import pytest
from pydantic import ValidationError

from charbot.extraction.schemas import ExtractionResult

# 예시 구절과 문단 번호는 정리한 「동백꽃」 원문(data/processed/dongbaekkot)에서 그대로 가져왔다.
VALID = {
    "characters": [
        {
            "name": "점순이",
            "personality": [
                {
                    "text": "호의를 베풀면서도 말은 퉁명스럽게 한다",
                    "basis": "추론",
                    "evidence": [{"quote": "“느 집엔 이거 없지?”", "para": 15}],
                }
            ],
            "speech_examples": [{"quote": "“너 봄감자가 맛있단다.”", "para": 17}],
        }
    ],
    "events": [
        {
            "summary": "점순이가 '나'에게 감자를 건넨다",
            "participants": ["점순이", "나"],
            "evidence": [{"quote": "굵은 감자 세 개가 손에 뿌듯이 쥐였다.", "para": 14}],
        }
    ],
}


def test_valid_result_is_accepted() -> None:
    result = ExtractionResult.model_validate(VALID)

    assert result.characters[0].name == "점순이"
    assert result.characters[0].personality[0].basis == "추론"
    assert result.world == []  # 청크에 해당 내용이 없으면 비워 둘 수 있다


def test_fact_without_evidence_is_rejected() -> None:
    """근거 없는 서술을 받아 주면 '지어낸 내용 걸러내기'가 성립하지 않는다."""
    broken = {"world": [{"text": "마름과 소작인이 있는 산골", "basis": "사실", "evidence": []}]}

    with pytest.raises(ValidationError):
        ExtractionResult.model_validate(broken)


def test_basis_must_be_one_of_two_values() -> None:
    broken = {"world": [{"text": "산골 마을", "basis": "아마도", "evidence": [{"quote": "동리", "para": 0}]}]}

    with pytest.raises(ValidationError):
        ExtractionResult.model_validate(broken)
