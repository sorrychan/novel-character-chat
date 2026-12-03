import json

import pytest

from charbot.extraction.extractor import ExtractionError
from charbot.extraction.merge import Item, SourcedEvidence, build_facts, pick_quotes, request_consolidation
from charbot.providers import FakeProvider


def item(text: str, source: str, basis: str = "사실") -> Item:
    return Item(text=text, basis=basis, evidence=[SourcedEvidence(quote=f"{source}의 구절", para=1, source=source)])


ITEMS = [item("관찰력이 뛰어나다", "01"), item("작은 것도 놓치지 않는다", "02"), item("차갑다고 화자는 본다", "01", "화자의 판단")]


def reply(*consolidated: dict) -> str:
    return json.dumps({"items": list(consolidated)}, ensure_ascii=False)


def test_prompt_lists_items_with_numbers_and_basis() -> None:
    provider = FakeProvider(["{}"])

    request_consolidation(provider, "fake", "Holmes의 성격", ITEMS, max_items=5, language="English")

    prompt = provider.calls[0]["messages"][0].content
    assert "[1] (사실) 작은 것도 놓치지 않는다" in prompt
    assert "English" in provider.calls[0]["system"]


def test_evidence_is_copied_from_the_supporting_items_not_written_by_the_model() -> None:
    raw = reply({"text": "He is a sharp observer.", "basis": "사실", "support": [0, 1]})

    facts, notes = build_facts(raw, ITEMS)

    assert notes == []
    assert facts[0]["text"] == "He is a sharp observer."
    # 근거는 묶인 두 서술의 원래 구절 그대로이고, 서로 다른 편에서 왔다.
    assert [(e["source"], e["quote"]) for e in facts[0]["evidence"]] == [("01", "01의 구절"), ("02", "02의 구절")]
    assert facts[0]["support_count"] == 2


def test_merging_across_basis_is_reported() -> None:
    raw = reply({"text": "He is cold.", "basis": "사실", "support": [0, 2]})

    _, notes = build_facts(raw, ITEMS)

    assert any("basis가 다른" in n for n in notes)


def test_fact_whose_support_cannot_be_traced_is_dropped() -> None:
    raw = reply({"text": "He plays chess.", "basis": "사실", "support": [99]})

    facts, notes = build_facts(raw, ITEMS)

    assert facts == [] and any("없는 번호" in n for n in notes)


def test_broken_response_keeps_raw_text() -> None:
    with pytest.raises(ExtractionError) as excinfo:
        build_facts('{"items": [{"text": "x"}]}', ITEMS)

    assert excinfo.value.raw.startswith('{"items"')


def test_quotes_are_picked_by_number_and_never_rewritten() -> None:
    quotes = [SourcedEvidence(quote=q, para=i, source="01") for i, q in enumerate(["You see, but you do not observe.", "Quite so.", "Come, Watson."])]

    picked = pick_quotes('{"ids": [2, 0, 2, 7]}', quotes)

    assert [p["quote"] for p in picked] == ["Come, Watson.", "You see, but you do not observe."]
