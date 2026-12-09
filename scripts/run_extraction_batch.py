"""긴 작품을 청크로 나눠 추출한다(청크 하나에 LLM 호출 1번. 홈즈 12편은 76번, 「마인」은 133번).

실행 순서
  uv run python scripts/run_extraction_batch.py large --limit 3    # 먼저 3개만 시험
  uv run python scripts/run_extraction_batch.py large              # 나머지 전부
  uv run python scripts/run_extraction_batch.py large --work main --dry-run                    # 「마인」: 청크 수만 본다
  uv run python scripts/run_extraction_batch.py large --work main --chapter 08 --limit 3       # 「마인」: 유불란이 처음 나오는 장으로 시험

- 청크마다 응답을 파일로 저장한다. 다시 실행하면 저장된 청크는 건너뛰므로 중간에 끊겨도 이어서 할 수 있다.
- 여러 개를 동시에 보낸다(기본 4개). 하나씩 보내면 한 시간 넘게 걸린다.
- 끝나면 지금까지 든 토큰과 비용, 남은 청크의 예상 비용을 보여 준다.
"""
import argparse
import json
import logging
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from charbot.config import get_settings
from charbot.extraction.chunking import EXTRACT, EXTRACT_KO, Chunk, chunk_paragraphs, load_paragraphs
from charbot.extraction.evidence import check_evidence, iter_evidence
from charbot.extraction.extractor import ExtractionError, parse_result, request_extraction
from charbot.extraction.prompts import FOCUS_NOTES, PROMPT_VERSION
from charbot.providers import AnthropicProvider, LLMResponse

logging.basicConfig(level=logging.WARNING, format="%(message)s")

ROOT = Path(__file__).resolve().parents[1]
# 작품마다 다른 것을 한곳에 모은다. 처음에는 홈즈 것이 상수로 박혀 있었고, 「마인」을 더하면서 표로 바꿨다(2026-12-09).
WORKS = {
    "sherlock": {
        "book": "The Adventures of Sherlock Holmes",
        # 평가 대상은 홈즈이고 왓슨은 화자다. 의뢰인과 범인까지 편마다 다 뽑으면 출력이 몇 배로 늘어서 이 둘만 뽑는다.
        "focus": ["Sherlock Holmes", "Dr. Watson"],
        "chunking": EXTRACT,
        "main_name": "Holmes",   # 이 이름이 든 인물이 나온 청크 수를 센다
        "korean_source": False,
    },
    "main": {
        "book": "마인",
        # 평가 대상은 유불란이다. 화자가 따로 없는 3인칭 소설이라 화자는 뽑지 않는다.
        # 이선배와 김수일은 유불란이 앞부분에서 쓰는 다른 이름이다(prompts.FOCUS_NOTES의 설명).
        "focus": ["유불란", "이선배", "김수일"],
        "chunking": EXTRACT_KO,
        "main_name": "유불란",
        "korean_source": True,
    },
}
MAX_TOKENS = 20000
# 달러 / 100만 토큰. https://platform.claude.com/docs/en/about-claude/models/overview (2026-12-03 확인)
PRICE = {"small": (0.10, 0.50), "large": (2.0, 10.0)}


def cost(size: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICE[size]
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("size", choices=["small", "large"])
    parser.add_argument("--work", choices=list(WORKS), default="sherlock")
    parser.add_argument("--limit", type=int, help="아직 안 한 청크 중 앞에서부터 이만큼만 한다")
    parser.add_argument("--chapter", help="파일 이름이 이 글자로 시작하는 장만 이번에 한다(예: 08). 시험 실행을 인물이 많이 나오는 장으로 하려고")
    parser.add_argument("--dry-run", action="store_true", help="청크 수와 크기만 보여 주고 끝낸다(API를 부르지 않는다)")
    parser.add_argument("--workers", type=int, default=4, help="동시에 보낼 호출 수")
    parser.add_argument("--retry-invalid", action="store_true", help="검증에 실패한 응답을 따로 치워 두고 그 청크만 다시 한다")
    args = parser.parse_args()

    settings = get_settings()
    model = {"small": settings.model_small, "large": settings.model_large}[args.size]
    work = WORKS[args.work]
    corpus = ROOT / "data/processed" / args.work
    focus_note = FOCUS_NOTES.get(args.work, "")
    out_dir = corpus / f"extraction_{PROMPT_VERSION}-focus_{args.size}"
    out_dir.mkdir(exist_ok=True)

    jobs: list[tuple[str, Chunk, list[str], Path]] = []
    for path in sorted(corpus.glob("[0-9]*.txt")):
        title, paragraphs = load_paragraphs(path)
        for chunk in chunk_paragraphs(path.stem, paragraphs, **work["chunking"]):
            jobs.append((title, chunk, paragraphs, out_dir / f"{chunk.source}_{chunk.index:02d}.json"))

    if args.retry_invalid:
        # 검증에 실패한 응답은 지우지 않고 이름을 바꿔 남긴다. 어떤 식으로 틀렸는지가 기록이기 때문이다.
        for _, _, _, saved in jobs:
            if saved.exists():
                try:
                    parse_result(LLMResponse.model_validate_json(saved.read_text(encoding="utf-8")).text)
                except ExtractionError:
                    saved.rename(saved.with_suffix(".invalid"))
                    print(f"  다시 할 청크: {saved.name}")

    todo = [job for job in jobs if not job[3].exists()]
    if args.chapter:
        todo = [job for job in todo if job[1].source.startswith(args.chapter)]
    if args.limit:
        todo = todo[: args.limit]
    print(f"청크 {len(jobs)}개 중 저장된 것 {len(jobs) - len([j for j in jobs if not j[3].exists()])}개, 이번에 할 것 {len(todo)}개 ({model})")

    if args.dry_run:
        words = [chunk.word_count for _, chunk, _, _ in jobs]
        mentioned = sum(any(name in chunk.text for name in work["focus"]) for _, chunk, _, _ in jobs)
        print(f"청크 크기(어절 또는 단어): 가장 작은 것 {min(words)}, 가장 큰 것 {max(words)}, 모두 {sum(words):,}")
        print(f"뽑을 인물의 이름이 글자 그대로 나오는 청크: {mentioned}개")
        return

    provider = AnthropicProvider() if todo else None

    def run(job: tuple[str, Chunk, list[str], Path]) -> str:
        title, chunk, _, saved = job
        response = request_extraction(
            provider, model, f"{work['book']} - {title}", chunk, MAX_TOKENS, work["focus"], focus_note
        )
        saved.write_text(response.model_dump_json(indent=2), encoding="utf-8")
        return f"{chunk.source}#{chunk.index} 입력 {response.input_tokens} 출력 {response.output_tokens} {response.elapsed_sec}초"

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run, job): job for job in todo}
        for done, future in enumerate(as_completed(futures), 1):
            _, chunk, _, _ = futures[future]
            try:
                print(f"  [{done}/{len(todo)}] {future.result()}")
            except Exception as error:  # 하나가 실패해도 나머지는 계속한다. 실패한 청크는 저장되지 않아 다음 실행 때 다시 한다.
                print(f"  [{done}/{len(todo)}] {chunk.source}#{chunk.index} 실패: {type(error).__name__}: {error}")

    # 저장된 응답을 모두 읽어 검증하고 근거를 원문과 대조한다(이 단계는 API를 부르지 않는다).
    total_in = total_out = evidence_total = evidence_bad = parse_failed = holmes_chunks = 0
    described = described_in_korean = 0
    names: Counter[str] = Counter()  # 모델이 인물 이름을 어떻게 적었는지. 뽑으라고 한 이름과 다르게 적은 것을 보려고 센다
    saved_jobs = [job for job in jobs if job[3].exists()]
    for _, chunk, paragraphs, saved in saved_jobs:
        response = LLMResponse.model_validate_json(saved.read_text(encoding="utf-8"))
        total_in += response.input_tokens
        total_out += response.output_tokens
        try:
            result = parse_result(response.text)
        except ExtractionError as error:
            parse_failed += 1
            print(f"  검증 실패 {saved.name}: {str(error).splitlines()[0]}")
            continue
        holmes_chunks += any(work["main_name"] in c.name for c in result.characters)
        names.update(c.name for c in result.characters)
        # 영어 원문인데 서술이 한국어로 나온 것을 센다. 시험 실행 3개 중 하나만 읽고 "전부 영어"라고 판단했다가
        # 전체의 86%가 한국어로 나온 것을 놓친 적이 있어서(12/3), 눈으로 보지 않고 세게 했다.
        texts = [e.summary for e in result.events] + [w.text for w in result.world]
        for c in result.characters:
            texts += [f.text for f in c.appearance + c.personality + c.speech_style + c.inner_feelings]
            texts += [r.description.text for r in c.relationships]
        described += len(texts)
        described_in_korean += sum(bool(re.search("[가-힣]", t)) for t in texts)
        evidence_total += sum(1 for _ in iter_evidence(result))
        for problem in check_evidence(result, paragraphs):
            evidence_bad += 1
            print(f"  [{problem.kind}] {saved.name} para={problem.para} 실제={problem.found_in} | {problem.quote[:70]}")

    n = len(saved_jobs)
    if n:
        spent = cost(args.size, total_in, total_out)
        remaining = len(jobs) - n
        print(f"\n저장된 청크 {n}/{len(jobs)}개, 검증 실패 {parse_failed}개, {work['main_name']}가 나온 청크 {holmes_chunks}개")
        print(f"인물 이름: {dict(names)}")
        print(f"근거 {evidence_total}개 중 원문 대조 실패 {evidence_bad}개")
        if not work["korean_source"]:  # 원문이 한국어면 서술이 한국어인 것이 맞아서 셀 까닭이 없다
            print(f"서술 {described}개 중 한국어로 쓰인 것 {described_in_korean}개")
        print(f"토큰: 입력 {total_in:,} 출력 {total_out:,} → 약 ${spent:.2f}")
        if remaining:
            print(f"남은 {remaining}개 예상: 약 ${spent / n * remaining:.2f} (지금까지의 청크당 평균으로 계산)")


if __name__ == "__main__":
    main()
