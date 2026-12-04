"""영어로 된 답과 원문 근거를 한국어로 풀이한다. 채점하는 사람이 내용을 확인할 때 읽는 보조 자료다.

풀이는 원문이 아니다. 채점은 영어 답과 영어 원문을 기준으로 하고, 풀이는 뜻을 따라가는 데만 쓴다.
모델이 옮긴 글이라 틀릴 수 있으므로 채점 화면에서도 영어 글 바로 아래에 나란히 보여 준다.
검색이나 페르소나에는 쓰지 않는다(데이터 규칙: 번역본을 원문으로 쓰지 않는다).
"""
import hashlib
import json
from pathlib import Path

from charbot.providers import LLMResponse, Message, Provider

GLOSS_SYSTEM = """영어로 된 글을 한국어로 풀이한다. 소설 속 인물을 연기하는 챗봇의 답을 채점하는 사람이, 그 글이 무슨 내용인지 확인하려고 읽는다.

지킬 것
1. 뜻을 빠짐없이, 문장 순서대로 옮긴다. 줄이거나 간추리지 않는다.
2. 글에 없는 내용을 보태지 않는다. 글의 내용이 사실과 다르거나 이상해 보여도 고치지 않고 적힌 대로 옮긴다. 설명이나 의견을 덧붙이지 않는다.
3. 사람 이름, 땅 이름, 가게나 물건의 이름은 영어 그대로 둔다. 숫자도 그대로 둔다.
4. 멋을 내거나 말투를 살리려 하지 않는다. 평범한 "~다"체로 쓴다.
5. 줄 앞에 [01_scandal_in_bohemia 2] 같은 표시가 있으면 그대로 두고 그 뒤를 풀이한다. 괄호 안의 몸짓 묘사도 풀이한다.
6. 풀이만 출력한다."""


def gloss_key(text: str) -> str:
    # 프롬프트를 고치면 열쇠가 달라져서 다시 풀이하게 된다.
    return hashlib.sha1((GLOSS_SYSTEM + "\n" + text).encode("utf-8")).hexdigest()[:12]


def gloss(provider: Provider, model: str, text: str) -> LLMResponse:
    return provider.generate(
        model=model,
        system=GLOSS_SYSTEM,
        messages=[Message(role="user", content=text)],
        # 한국어 풀이는 영어 원문보다 토큰이 많이 든다. 가장 긴 근거(500낱말쯤)도 잘리지 않을 만큼 준다.
        max_tokens=6000,
    )


class GlossStore:
    """풀이를 JSON 파일 하나에 모아 둔다. 같은 글은 다시 풀이하지 않는다."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self.items: dict[str, dict] = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else {}

    def find(self, text: str) -> str | None:
        item = self.items.get(gloss_key(text))
        return item["gloss"] if item else None

    def add(self, text: str, response: LLMResponse) -> None:
        self.items[gloss_key(text)] = {
            "text": text, "gloss": response.text.strip(), "model": response.model,
            "input_tokens": response.input_tokens, "output_tokens": response.output_tokens,
            "stop_reason": response.stop_reason,
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self.items, ensure_ascii=False, indent=2), encoding="utf-8")
