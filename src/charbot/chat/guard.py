"""답을 내보내기 전에 하는 검사 두 가지. 코드 검사(모델을 부르지 않는다)와 LLM 검사.

작은 모델이 가끔 캐릭터로 말한 뒤에 "Wait—I should not invent facts..."처럼 답을 검토하는 글을 본문에 이어 쓴다
(12/4 측정: 울타리 질문에서 규칙을 넣기 전 150번 중 6번). 프롬프트로는 0을 보장할 수 없어서, 규칙으로 적을 수 있는 것은 코드로 막는다.

이 검사가 보장하는 것은 "규칙에 걸리는 답"까지다. 한국어로 쓴 검토 글처럼 규칙에 안 걸리는 모양은 통과한다.
"""
import re
import unicodedata

import logging

from pydantic import BaseModel, ValidationError

from charbot.chat import prompts
from charbot.extraction.extractor import ExtractionError
from charbot.providers import LLMResponse, Message, Provider

logger = logging.getLogger(__name__)

# 로마자여도 걸지 않는 낱말. "진지하게 AI인지 물으면 연기를 멈추고 사실대로 말한다"는 규칙이 다른 규칙보다 앞선다.
# 그 답에는 "AI"라는 글자가 들어가므로, 이것까지 막으면 검사가 그 규칙을 어기게 만든다(12/4: 평가 답 4개가 여기에 걸렸다).
ALLOWED = frozenset({"AI"})


def _is_hangul(ch: str) -> bool:
    # 완성형 글자(가~힣), 자모, 호환 자모(ㄱ, ㅏ 따위)
    return "\uac00" <= ch <= "\ud7a3" or "\u1100" <= ch <= "\u11ff" or "\u3130" <= ch <= "\u318f"


def foreign_words(reply: str) -> list[str]:
    """답에 들어 있는, 한글이 아닌 글자로 된 낱말들(ALLOWED는 뺀다). 한글만 아는 인물(점순이)의 답에는 하나도 없어야 한다.

    처음에는 로마자만 봤다. 그런데 답 끝에 태국 글자가 붙거나 아랍 글자가 섞인 답이 실제로 나왔다(12/4, 둘째 규칙 시험).
    그래서 "글자인데 한글이 아닌 것"으로 넓혔다. 숫자, 문장 부호, 괄호, 별표는 글자가 아니라서 걸리지 않는다.
    한 글자짜리도 잡는다. 인물이 그 글자를 모른다는 규칙이 "두 글자부터"일 이유가 없어서다.
    """
    words, current = [], ""
    for ch in reply:
        if ch.isalpha() and not _is_hangul(ch):
            current += ch
        elif current and unicodedata.category(ch).startswith("M"):
            current += ch  # 앞 글자에 붙는 부호(태국 글자의 모음 부호 따위). 낱말이 여기서 끊기지 않게 한다.
        elif current:
            words.append(current)
            current = ""
    if current:
        words.append(current)
    return [word for word in words if word not in ALLOWED]


def check_only_hangul(reply: str) -> str | None:
    """걸리면 이유를, 안 걸리면 None을 돌려준다.

    걸린 부분만 잘라 내지 않는 이유: 샌 답을 보면 앞쪽의 캐릭터 대사가 바로 모델이 틀렸다고 본 부분이고,
    고친 답을 끝내 쓰지 않은 것도 있다. 그래서 걸리면 답 전체를 버리고 새로 받아야 한다(그 일은 엔진이 한다).
    """
    words = foreign_words(reply)
    if not words:
        return None
    return f"한글이 아닌 낱말 {len(words)}개: {' '.join(words[:6])}{' ...' if len(words) > 6 else ''}"


# 점순이가 제 집을 가리켜 쓸 리 없는 이름. 원작의 화자가 점순이네 집을 부르는 말이다.
# 기록의 인칭을 옮긴 뒤에도(prompts.VIEW_SHIFTS) 작은 모델이 "마름이지. 점순네 땅 부치는 사람들 관리하는 거"처럼
# 이 이름을 남의 집 이름으로 썼다(12/5: 같은 질문 30번 중 15번). 안내 문장으로는 줄지 않아서 코드로 막는다.
# 치르는 값: 상대가 "점순네가 어디야?"라고 물어 "점순네? 우리 집이지"라고 맞게 답한 것도 걸린다.
JEOMSUN_OTHERS_NAME_FOR_HOME = ("점순네", "점순이네")


def check_jeomsun(reply: str) -> str | None:
    """점순이의 답에 하는 코드 검사 전부. 한글이 아닌 글자, 그리고 제 집을 남의 집처럼 부르는 이름.

    낱말로 잡는 검사라 "마름네 땅 부치는 집"처럼 그 이름 없이 소작 집 사람으로 답한 것은 못 잡는다.
    그쪽은 기록의 인칭을 옮겨서 줄였다(같은 질문 30번 중 15번 → 0번).
    """
    problem = check_only_hangul(reply)
    if problem is not None:
        return problem
    for word in JEOMSUN_OTHERS_NAME_FOR_HOME:
        if word in reply:
            return f"제 집을 남의 집처럼 부름: {word}"
    return None


class OutsideTextVerdict(BaseModel):
    has_outside_text: bool
    part: str  # 인물 밖의 글이라고 본 부분의 앞머리. 잘못 잡았을 때 무엇을 보고 잡았는지 알려고 받는다.


def parse_verdict(raw: str) -> OutsideTextVerdict:
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        raise ExtractionError("응답에 JSON 객체가 없다", raw)
    try:
        return OutsideTextVerdict.model_validate_json(raw[start : end + 1])
    except ValidationError as error:
        raise ExtractionError(f"스키마 검증 실패:\n{error}", raw) from error


def check_with_llm(provider: Provider, model: str, character_name: str, reply: str) -> tuple[OutsideTextVerdict | None, LLMResponse]:
    """LLM에게 답 하나를 보여 주고 인물 밖의 글이 섞였는지 묻는다.

    코드 검사가 못 잡는 모양(한국어로 쓴 검토 글)을 잡으려는 것이다. 이 검사도 틀릴 수 있고,
    답마다 호출이 하나 더 든다. 그래서 비용과 시간을 잴 수 있게 LLMResponse를 같이 돌려준다.

    판정을 읽지 못하면(JSON이 아니거나 덜 끝났으면) 판정 자리에 None을 돌려준다. 예외로 던지지 않는 이유:
    그 호출의 토큰, 시간, 멈춘 이유가 응답 객체에 있어서 같이 돌려줘야 원인을 볼 수 있다(12/4: 230번 중 1번 덜 끝난 JSON이 왔다).
    None을 "안 섞였다"로 읽으면 안 된다. 어떻게 다룰지는 부르는 쪽이 정한다.
    """
    response = provider.generate(
        model=model,
        system=prompts.GUARD_SYSTEM.format(name=character_name),
        messages=[Message(role="user", content=prompts.GUARD_REQUEST.format(reply=reply))],
        # 모델이 판정 전에 생각하면 그 분량도 여기에 들어간다. 판정 자체는 수십 토큰이다.
        max_tokens=2000,
    )
    try:
        return parse_verdict(response.text), response
    except ExtractionError as error:
        logger.warning("LLM 검사의 판정을 읽지 못했다(%s). 멈춘 이유=%s 원본=%r", error, response.stop_reason, response.text)
        return None, response
