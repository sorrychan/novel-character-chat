"""답을 내보내기 전에 코드로 하는 검사. 모델을 부르지 않는다.

작은 모델이 가끔 캐릭터로 말한 뒤에 "Wait—I should not invent facts..."처럼 답을 검토하는 글을 본문에 이어 쓴다
(12/4 측정: 울타리 질문 63번 중 3번). 프롬프트로는 0을 보장할 수 없어서, 규칙으로 적을 수 있는 것은 코드로 막는다.

이 검사가 보장하는 것은 "규칙에 걸리는 답"까지다. 한국어로 쓴 검토 글처럼 규칙에 안 걸리는 모양은 통과한다.
"""
import re

_LATIN = re.compile(r"[A-Za-z]+")

# 로마자여도 걸지 않는 낱말. "진지하게 AI인지 물으면 연기를 멈추고 사실대로 말한다"는 규칙이 다른 규칙보다 앞선다.
# 그 답에는 "AI"라는 글자가 들어가므로, 이것까지 막으면 검사가 그 규칙을 어기게 만든다(12/4: 평가 답 4개가 여기에 걸렸다).
ALLOWED = frozenset({"AI"})


def latin_words(reply: str) -> list[str]:
    """답에 들어 있는 로마자 낱말들(ALLOWED는 뺀다). 서양 글자를 모르는 인물(점순이)의 답에는 하나도 없어야 한다.

    한 글자짜리도 잡는다. 인물이 서양 글자를 모른다는 규칙이 "두 글자부터"일 이유가 없어서다.
    """
    return [word for word in _LATIN.findall(reply) if word not in ALLOWED]


def check_no_latin(reply: str) -> str | None:
    """걸리면 이유를, 안 걸리면 None을 돌려준다.

    걸린 부분만 잘라 내지 않는 이유: 샌 답을 보면 앞쪽의 캐릭터 대사가 바로 모델이 틀렸다고 본 부분이고,
    고친 답을 끝내 쓰지 않은 것도 있다. 그래서 걸리면 답 전체를 버리고 새로 받아야 한다(그 일은 엔진이 한다).
    """
    words = latin_words(reply)
    if not words:
        return None
    return f"로마자 {len(words)}개: {' '.join(words[:6])}{' ...' if len(words) > 6 else ''}"
