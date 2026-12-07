"""평가 질문을 조건마다 돌려 답을 모은다. 작품은 jeomsun(기본) 또는 holmes.

실행
  uv run python scripts/run_eval.py --configs rag --limit 3              # 먼저 3개만 시험
  uv run python scripts/run_eval.py --configs rag                        # 모델 비교용: 원문 검색 구성, 두 모델
  uv run python scripts/run_eval.py --configs persona fulltext rag       # 메모리 구성 비교용
  uv run python scripts/run_eval.py holmes --configs rag --limit 3       # 홈즈
  uv run python scripts/run_eval.py --configs persona fulltext rag --models small --view   # 기록을 옮긴 페르소나로

- 받은 답은 data/eval/results/<작품>_answers.json에 쌓이고, 다시 실행하면 이미 있는 답은 건너뛴다.
- 실행 전에 호출 횟수를 보여 준다. 끝나면 조건별 토큰과 비용을 보여 준다.
"""
import argparse
import logging
from collections import defaultdict
from pathlib import Path

from charbot.config import get_settings
from charbot.eval.runner import Answer, AnswerStore, MemoryConfig, persona_key, run_eval
from charbot.eval.works import ROOT, WORKS
from charbot.pricing import cost_usd
from charbot.providers import AnthropicProvider
from charbot.retrieval.retriever import FullText

# SDK가 호출을 다시 시도할 때 남기는 로그("Retrying request …")가 보이게 INFO로 연다.
# 이게 안 보이면 멈춘 건지 기다리는 건지 알 수 없다.
logging.basicConfig(level=logging.INFO, format="    (%(message)s)")
logging.getLogger("httpx2").setLevel(logging.WARNING)
logging.getLogger("sentence_transformers").setLevel(logging.WARNING)



def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("work", nargs="?", choices=list(WORKS), default="jeomsun")
    parser.add_argument("--configs", nargs="+", choices=["persona", "fulltext", "rag"], default=["rag"])
    parser.add_argument("--models", nargs="+", choices=["small", "large"], default=["small", "large"])
    parser.add_argument("--view", action="store_true", help="기록을 인물의 눈으로 옮긴 페르소나(서버·CLI와 같은 것)로 받는다")
    parser.add_argument("--limit", type=int, help="새로 만드는 답을 이만큼으로 제한한다")
    args = parser.parse_args()

    work = WORKS[args.work]
    question_set = work.question_set()
    questions = question_set.questions + question_set.extra
    answers_path = work.result_path("answers.json")

    settings = get_settings()
    models = {size: {"small": settings.model_small, "large": settings.model_large}[size] for size in args.models}
    # 답 파일은 하나지만 페르소나 지문이 달라서 옮기기 전 답과 섞이지 않는다.
    persona = work.persona(args.view)

    configs = []
    for name in args.configs:
        if name == "persona":
            configs.append(MemoryConfig(name=name, header=work.pack.retrieved))
        elif name == "fulltext":
            configs.append(MemoryConfig(name=name, retriever=FullText(work.paragraphs()), header=work.pack.full_text))
        else:
            # 임베딩 모델은 원문 검색 구성을 돌릴 때만 불러온다.
            from charbot.retrieval.embedder import EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS, LocalEmbedder
            from charbot.retrieval.retriever import build_retriever

            embedder = LocalEmbedder(EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS)
            retriever = build_retriever(work.corpus(), work.chunking, embedder)
            configs.append(MemoryConfig(name=name, retriever=retriever, header=work.pack.retrieved))

    store = AnswerStore(answers_path)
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
    print(f"\n→ {answers_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
