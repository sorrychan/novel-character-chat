"""「동백꽃」에서 인물·세계관·사건을 추출한다(LLM 호출 1번).

실행: uv run python scripts/run_extraction.py small     # 또는 large
- 응답 원본을 data/processed/dongbaekkot/에 저장하고, 다시 실행하면 저장한 응답을 쓴다(API를 다시 부르지 않는다).
- 저장 파일 이름에 프롬프트 버전이 들어간다. 프롬프트를 고치고 버전을 올리면 새로 부른다.
"""
import json
import logging
import sys
from pathlib import Path

from charbot.config import get_settings
from charbot.extraction.chunking import Chunk, load_paragraphs
from charbot.extraction.evidence import check_evidence, iter_evidence
from charbot.extraction.extractor import ExtractionError, parse_result, request_extraction
from charbot.extraction.prompts import PROMPT_VERSION
from charbot.providers import AnthropicProvider, LLMResponse

logging.basicConfig(level=logging.INFO, format="%(message)s")
logging.getLogger("httpx2").setLevel(logging.WARNING)

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "dongbaekkot"
TEXT = ROOT / "data/processed/dongbaekkot/01_dongbaekkot.txt"
OUT = ROOT / "data/processed/characters.json"
# 생각하는 데 쓰는 토큰도 출력에 포함되므로 넉넉히 잡는다. 잘리면 Provider가 경고를 남긴다.
# 상한이 있다: SDK는 max_tokens가 21,333을 넘으면 응답이 10분을 넘길 수 있다고 보고
# 스트리밍이 아닌 호출을 보내기 전에 막는다(anthropic 2.16.0, 3600초 × max_tokens / 128,000 > 600초).
MAX_TOKENS = 20000


def main() -> None:
    size = sys.argv[1] if len(sys.argv) > 1 else "small"
    settings = get_settings()
    model = {"small": settings.model_small, "large": settings.model_large}[size]

    title, paragraphs = load_paragraphs(TEXT)
    # 단편 하나가 한 번의 호출에 다 들어가므로 자르지 않고 통째로 넣는다.
    chunk = Chunk(
        source=SOURCE, index=0, para_start=0, para_end=len(paragraphs) - 1,
        text="\n\n".join(paragraphs),
    )

    saved = TEXT.parent / f"extraction_response_{PROMPT_VERSION}_{size}.json"
    if saved.exists():
        print(f"저장된 응답을 쓴다: {saved.relative_to(ROOT)}")
        response = LLMResponse.model_validate_json(saved.read_text(encoding="utf-8"))
    else:
        response = request_extraction(AnthropicProvider(), model, title, chunk, MAX_TOKENS)
        saved.write_text(response.model_dump_json(indent=2), encoding="utf-8")

    try:
        result = parse_result(response.text)
    except ExtractionError as error:
        print(f"추출 실패: {error}\n원본 응답은 {saved.relative_to(ROOT)}에 있다")
        raise SystemExit(1)

    total = sum(1 for _ in iter_evidence(result))
    problems = check_evidence(result, paragraphs)
    print(f"\n인물 {len(result.characters)}명: {[c.name for c in result.characters]}")
    print(f"세계관 {len(result.world)}개, 사건 {len(result.events)}개")
    print(f"근거 {total}개 중 문제 {len(problems)}개")
    for p in problems:
        print(f"  [{p.kind}] {p.where}\n    para={p.para} 실제={p.found_in} quote={p.quote}")

    # 근거에 문제가 있어도 결과는 그대로 저장한다. 걸러낼지 고칠지는 문제를 본 뒤에 정한다.
    works = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    works[SOURCE] = {
        "title": title, "model": response.model, "prompt_version": PROMPT_VERSION,
        **result.model_dump(),
    }
    OUT.write_text(json.dumps(works, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"→ {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
