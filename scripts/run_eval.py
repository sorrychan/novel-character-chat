"""점순이 평가 질문을 조건마다 돌려 답을 모은다.

실행
  uv run python scripts/run_eval.py --configs rag --limit 3              # 먼저 3개만 시험
  uv run python scripts/run_eval.py --configs rag                        # 모델 비교용: 원문 검색 구성, 두 모델
  uv run python scripts/run_eval.py --configs persona fulltext rag       # 메모리 구성 비교용

- 받은 답은 data/eval/results/jeomsun_answers.json에 쌓이고, 다시 실행하면 이미 있는 답은 건너뛴다.
- 실행 전에 호출 횟수를 보여 준다. 끝나면 조건별 토큰과 비용을 보여 준다.
"""
import argparse
import json
import logging
from collections import defaultdict
from pathlib import Path

from charbot.chat import prompts
from charbot.chat.persona import build_persona
from charbot.config import get_settings
from charbot.eval.questions import load_question_set
from charbot.eval.runner import Answer, AnswerStore, MemoryConfig, persona_key, run_eval
from charbot.extraction.chunking import RETRIEVAL_KO, load_paragraphs
from charbot.extraction.schemas import ExtractionResult
from charbot.pricing import cost_usd
from charbot.providers import AnthropicProvider
from charbot.retrieval.retriever import FullText

# SDK가 호출을 다시 시도할 때 남기는 로그("Retrying request …")가 보이게 INFO로 연다.
# 이게 안 보이면 멈춘 건지 기다리는 건지 알 수 없다.
logging.basicConfig(level=logging.INFO, format="    (%(message)s)")
logging.getLogger("httpx2").setLevel(logging.WARNING)
logging.getLogger("sentence_transformers").setLevel(logging.WARNING)

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = ROOT / "data/eval/jeomsun_questions.json"
ANSWERS = ROOT / "data/eval/results/jeomsun_answers.json"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--configs", nargs="+", choices=["persona", "fulltext", "rag"], default=["rag"])
    parser.add_argument("--models", nargs="+", choices=["small", "large"], default=["small", "large"])
    parser.add_argument("--limit", type=int, help="새로 만드는 답을 이만큼으로 제한한다")
    args = parser.parse_args()

    question_set = load_question_set(QUESTIONS)
    questions = question_set.questions + question_set.extra
    corpus = ROOT / "data/processed" / question_set.source

    settings = get_settings()
    models = {size: {"small": settings.model_small, "large": settings.model_large}[size] for size in args.models}
    work = json.loads((ROOT / "data/processed/characters.json").read_text(encoding="utf-8"))[question_set.source]
    persona = build_persona(
        work["title"], ExtractionResult.model_validate(work), question_set.character, question_set.listener
    )

    configs = []
    for name in args.configs:
        if name == "persona":
            configs.append(MemoryConfig(name=name))
        elif name == "fulltext":
            paragraphs = {p.stem: load_paragraphs(p)[1] for p in sorted(corpus.glob("[0-9]*.txt"))}
            configs.append(MemoryConfig(name=name, retriever=FullText(paragraphs), header=prompts.FULL_TEXT))
        else:
            # 임베딩 모델은 원문 검색 구성을 돌릴 때만 불러온다.
            from charbot.retrieval.embedder import EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS, LocalEmbedder
            from charbot.retrieval.retriever import build_retriever

            embedder = LocalEmbedder(EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS)
            configs.append(MemoryConfig(name=name, retriever=build_retriever(corpus, RETRIEVAL_KO, embedder)))

    store = AnswerStore(ANSWERS)
    total = len(configs) * len(models) * len(questions)
    saved = sum(
        store.find(q, c.name, size, persona_key(persona, c)) is not None
        for c in configs for size in models for q in questions
    )
    todo = total - saved if args.limit is None else min(total - saved, args.limit)
    print(f"질문 {len(questions)}개 × 구성 {[c.name for c in configs]} × 모델 {list(models)} = {total}개")
    print(f"이미 있는 답 {saved}개, 이번에 새로 만들 답 {todo}개\n")

    def show(answer: Answer, cached: bool) -> None:
        mark = "저장됨" if cached else "새로"
        print(f"[{answer.config}/{answer.model_size}/{answer.question_id}] ({mark}) {answer.reply.strip()[:60].replace(chr(10), ' ')}")

    answers = run_eval(
        questions=questions, provider=AnthropicProvider(timeout_sec=60), models=models, persona=persona,
        configs=configs, store=store, limit=args.limit, on_answer=show,
    )

    usage: dict[tuple[str, str], list[Answer]] = defaultdict(list)
    for a in answers:
        usage[(a.config, a.model_size)].append(a)
    print()
    for (config, size), group in usage.items():
        tokens_in = sum(a.input_tokens for a in group)
        tokens_out = sum(a.output_tokens for a in group)
        seconds = sum(a.elapsed_sec for a in group) / len(group)
        print(
            f"{config}/{size}: 답 {len(group)}개, 입력 {tokens_in:,} 출력 {tokens_out:,} 토큰, "
            f"약 ${cost_usd(size, tokens_in, tokens_out):.2f}, 답 하나에 평균 {seconds:.1f}초"
        )
    print(f"\n→ {ANSWERS.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
