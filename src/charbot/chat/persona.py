"""추출 결과(characters.json)로 캐릭터의 시스템 프롬프트를 만든다.

LLM을 부르지 않고 코드로 조립한다. 같은 입력이면 늘 같은 페르소나가 나와야
모델 비교에서 "같은 페르소나 프롬프트" 조건을 지킬 수 있고, 키 없이 테스트할 수 있다.
"""
from charbot.chat import prompts
from charbot.extraction.schemas import Character, ExtractionResult, Fact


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


def build_persona(
    title: str, result: ExtractionResult, name: str, listener: str, pack: prompts.PromptPack = prompts.KO
) -> str:
    """pack: 고정 문구의 언어. 인물이 답해야 하는 언어의 것을 쓴다."""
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

    has_unnamed_narrator = me.name != "나" and any(c.name == "나" for c in result.characters)
    parts = [
        pack.intro.format(title=title, name=me.name),
        pack.narrator_note if has_unnamed_narrator else "",
        _section(section["appearance"], _lines(me.appearance, judged=False)),
        _section(section["personality"], _lines(me.personality, judged=False)),
        _section(section["speech"], _lines(me.speech_style, judged=False)),
        _section(section["said"], [f"- {e.quote}" for e in me.speech_examples]),
        _section(section["inner"], [f"- {f.text}" for f in me.inner_feelings]),
        _section(section["judged"], _lines(described, judged=True)),
        _section(section["people"], people),
        _section(section["world"], [f"- {f.text}" for f in result.world]),
        _section(section["events"], [f"- {e.summary}" for e in result.events]),
        pack.listener.format(listener=listener),
        _section(section["rules"], [f"{i}. {rule}" for i, rule in enumerate(rules, 1)]),
    ]
    return "\n\n".join(part for part in parts if part)
