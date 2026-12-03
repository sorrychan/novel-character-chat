"""characters.json으로 만든 페르소나(시스템 프롬프트)를 그대로 출력한다. API를 부르지 않는다.

실행: uv run python scripts/show_persona.py dongbaekkot 점순이 "동리에 새로 이사 온 또래"
"""
import json
import sys
from pathlib import Path

from charbot.chat.persona import build_persona
from charbot.extraction.schemas import ExtractionResult

ROOT = Path(__file__).resolve().parents[1]

source, name, listener = sys.argv[1:4]
work = json.loads((ROOT / "data/processed/characters.json").read_text(encoding="utf-8"))[source]
print(build_persona(work["title"], ExtractionResult.model_validate(work), name, listener))
