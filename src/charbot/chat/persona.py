"""추출 결과(characters.json)로 캐릭터의 시스템 프롬프트를 만든다.

LLM을 부르지 않고 코드로 조립한다. 같은 입력이면 늘 같은 페르소나가 나와야
모델 비교에서 "같은 페르소나 프롬프트" 조건을 지킬 수 있고, 키 없이 테스트할 수 있다.
"""
import json
import re
from pathlib import Path

from charbot.chat import prompts
from charbot.extraction.schemas import Character, ExtractionResult, Fact


def load_record(processed: Path, source: str) -> dict:
    """작품 하나의 합쳐진 추출 기록을 읽는다. processed는 data/processed 폴더다.

    「동백꽃」과 홈즈의 기록은 저장소에 올리는 characters.json에 함께 들어 있다.
    「마인」의 기록은 원문 구절이 수백 개 들어 있어서 저장소에 올리지 않는 자리(data/processed/main)에 따로 쓴다(2026-12-10).
    그래서 작품 폴더에 기록이 있으면 그것을 먼저 읽는다.
    """
    own = processed / source / "characters.json"
    path = own if own.exists() else processed / "characters.json"
    return json.loads(path.read_text(encoding="utf-8"))[source]


def _lines(facts: list[Fact], *, judged: bool) -> list[str]:
    """화자의 판단은 사실과 섞이지 않게 따로 모은다. judged=True면 화자의 판단만, False면 나머지만."""
    return [f"- {f.text}" for f in facts if (f.basis == "화자의 판단") == judged]


def _section(title: str, lines: list[str]) -> str:
    return f"[{title}]\n" + "\n".join(lines) if lines else ""


def find_character(result: ExtractionResult, name: str) -> Character:
    for character in result.characters:
        if name == character.name or name in character.aliases:
            return character
    raise KeyError(f"'{name}'이(가) 추출 결과에 없다: {[c.name for c in result.characters]}")


# 기록을 옮길 때 실제로 문장이 달라지는 곳. 안내문 하나와 기록 묶음 넷이다(겉모습, 성격, 말투 묶음은 옮겨도 그대로다).
KEEPABLE = ("note", "inner", "people", "world", "events")


def build_persona(
    title: str,
    result: ExtractionResult,
    name: str,
    listener: str,
    pack: prompts.PromptPack = prompts.KO,
    view: prompts.ViewShift | None = None,
    keep: frozenset[str] = frozenset(),
) -> str:
    """pack: 고정 문구의 언어. 인물이 답해야 하는 언어의 것을 쓴다.

    view: 주면 기록을 화자의 눈에서 인물의 눈으로 옮긴다(prompts.VIEW_SHIFTS). 주지 않으면 추출된 문장 그대로다.
    keep: view와 함께 쓴다. 여기 적은 묶음(KEEPABLE)은 옮기지 않고 추출된 문장 그대로 둔다. 진단용이다(2026-12-08).
        기록을 옮긴 뒤 또래에게 어른 말투("마름이유")로 답하는 일이 늘었는데, 옮기면서 달라진 곳은 다섯 묶음이다.
        하나씩 되돌려 가며 물어서 어느 묶음이 말투를 흔드는지 보려고 열었다.
    """
    me = find_character(result, name)
    section = pack.sections
    described = me.appearance + me.personality + me.speech_style

    # 내가 남을 어떻게 대하는지와 남이 나를 어떻게 대하는지를 모두 넣는다.
    people = [f"- {r.target}: {r.description.text}" for r in me.relationships]
    for other in result.characters:
        for r in other.relationships:
            if other is not me and r.target in (me.name, *me.aliases):
                people.append(f"- {pack.seen_by.format(name=other.name)}: {r.description.text}")

    rules = list(pack.rules)
    if me.inner_feelings:
        rules.insert(1, pack.inner_rule)

    def record(title_key: str, lines: list[str]) -> str:
        """추출 기록으로 만드는 묶음. view가 있으면 내용을 인물의 눈으로 옮긴다."""
        text = _section(section[title_key], lines)
        return _shift(text, view) if view is not None and title_key not in keep else text

    has_unnamed_narrator = me.name != "나" and any(c.name == "나" for c in result.characters)
    # 기록에서 '나'가 '그 애'로 바뀌면 "기록의 '나'는 네가 아니다"라는 안내도 그에 맞는 것으로 바꿔야 한다.
    narrator_note = pack.narrator_note if view is None or "note" in keep else view.narrator_note
    parts = [
        pack.intro.format(title=title, name=me.name),
        narrator_note if has_unnamed_narrator else "",
        record("appearance", _lines(me.appearance, judged=False)),
        record("personality", _lines(me.personality, judged=False)),
        record("speech", _lines(me.speech_style, judged=False)),
        # 원작의 대사는 옮기지 않는다. 한 글자도 바꾸지 않고 그대로 보여 준다.
        _section(section["said"], [f"- {e.quote}" for e in me.speech_examples]),
        record("inner", [f"- {f.text}" for f in me.inner_feelings]),
        record("judged", _lines(described, judged=True)),
        record("people", people),
        record("world", [f"- {f.text}" for f in result.world]),
        record("events", [f"- {e.summary}" for e in result.events]),
        pack.listener.format(listener=listener),
        _section(section["rules"], [f"{i}. {rule}" for i, rule in enumerate(rules, 1)]),
    ]
    return "\n\n".join(part for part in parts if part)


def _shift(section: str, view: prompts.ViewShift) -> str:
    """묶음 하나의 내용을 인물의 눈으로 옮긴다. 묶음의 제목 줄([사람들] 등)은 우리가 쓴 문구라 건드리지 않는다."""
    title, _, body = section.partition("\n")
    for pattern, replacement in view.replacements:
        body = re.sub(pattern, replacement, body)
    return f"{title}\n{body}" if body else title
