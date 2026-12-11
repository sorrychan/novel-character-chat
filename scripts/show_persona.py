"""characters.json으로 만든 페르소나(시스템 프롬프트)를 그대로 출력한다. API를 부르지 않는다.

실행: uv run python scripts/show_persona.py dongbaekkot 점순이 "동리에 새로 이사 온 또래"
      uv run python scripts/show_persona.py dongbaekkot 점순이 "동리에 새로 이사 온 또래" view    # 기록을 인물의 눈으로 옮겨서(시험 중)
      uv run python scripts/show_persona.py main 유불란 "사건이 끝난 뒤 찾아온 처음 보는 손님"
      uv run python scripts/show_persona.py sherlock "Sherlock Holmes" "a visitor to Baker Street who is curious to learn what manner of man Sherlock Holmes is"
"""
import sys
from pathlib import Path

from charbot.chat import prompts
from charbot.chat.persona import build_persona, load_record
from charbot.extraction.schemas import ExtractionResult

ROOT = Path(__file__).resolve().parents[1]

source, name, listener = sys.argv[1:4]
work = load_record(ROOT / "data/processed", source)
pack = prompts.PACKS[prompts.WORK_LANGUAGE[source]]
view = prompts.VIEW_SHIFTS[(source, name)] if sys.argv[4:] == ["view"] else None
print(build_persona(work["title"], ExtractionResult.model_validate(work), name, listener, pack, view))
