"""저장된 평가 답을 LLM judge로 채점한다(답 하나에 호출 1번).

실행
  uv run python scripts/run_judge.py --limit 3            # 먼저 3개만 시험
  uv run python scripts/run_judge.py                      # 점순이 전부
  uv run python scripts/run_judge.py holmes               # 홈즈
  uv run python scripts/run_judge.py --run memory --configs persona fulltext rag --models small --view

- 사람 채점표와 같은 답(지금 페르소나, 지금 질문, 고른 구성과 모델)을 채점한다. 기본은 1차 모델 비교(rag, 두 모델).
- 채점 기준은 사람과 같은 문서(docs/eval-rubric.md)를 그대로 넣는다.
- 결과는 data/eval/results/<작품>[_<실험>]_judge.json에 쌓이고, 이미 채점한 답은 건너뛴다.
- --run을 주면 1차 뒤에 더한 칸(docs/eval-rubric-additions.md의 넘김, 원문에 없는 말)까지 채점한다.
"""
import argparse
import logging

from charbot.config import get_settings
from charbot.eval.judge import Judgement, JudgementStore, answer_key, judge_answer
from charbot.eval.runner import AnswerStore
from charbot.eval.works import CONFIG_NAMES, DEFAULT_CONFIGS, DEFAULT_MODELS, ROOT, WORKS, check_run
from charbot.extraction.extractor import ExtractionError
from charbot.pricing import cost_usd
from charbot.providers import AnthropicProvider

logging.basicConfig(level=logging.INFO, format="    (%(message)s)")
logging.getLogger("httpx2").setLevel(logging.WARNING)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("work", nargs="?", choices=list(WORKS), default="jeomsun")
    parser.add_argument("--run", help="실험 이름. 주면 judge 결과를 따로 쓴다")
    parser.add_argument("--configs", nargs="+", choices=CONFIG_NAMES, default=list(DEFAULT_CONFIGS))
    parser.add_argument("--models", nargs="+", choices=["small", "large"], default=list(DEFAULT_MODELS))
    parser.add_argument("--view", action="store_true", help="기록을 인물의 눈으로 옮긴 페르소나로 받은 답")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    check_run(args.run, args.configs, args.models, args.view)

    work = WORKS[args.work]
    question_set = work.question_set()
    questions = question_set.questions + question_set.extra
    paragraphs = work.paragraphs()
    rubric = (ROOT / "docs/eval-rubric.md").read_text(encoding="utf-8")
    # 이름 붙인 실험은 1차 뒤의 것이라 더한 칸(넘김, 원문에 없는 말)까지 채점한다. 1차 채점은 1차 기준 그대로 둔다.
    more = args.run is not None
    if more:
        rubric += "\n\n" + (ROOT / "docs/eval-rubric-additions.md").read_text(encoding="utf-8")
    persona = work.persona(args.view)
    # 참고 자료: 답이 사실과 맞는지 보려면 judge도 원작을 알아야 한다.
    # 단편 하나짜리 작품은 원문 전체를 주고, 긴 작품은 전체를 넣을 수 없어 인물 기록(페르소나에 들어간 내용)을 준다.
    if len(paragraphs) == 1:
        reference = "원문 전체:\n" + "\n\n".join(next(iter(paragraphs.values())))
    else:
        reference = "원작에서 뽑은 인물 기록(챗봇에 준 것과 같다):\n" + persona

    answers = AnswerStore(work.result_path("answers.json"))
    conditions = [(c, size, work.persona_key(c, args.view)) for c in args.configs for size in args.models]
    jobs = [(q, a) for q in questions for c, size, key_now in conditions if (a := answers.find(q, c, size, key_now))]
    store = JudgementStore(work.result_path("judge.json", args.run))
    todo = [(q, a) for q, a in jobs if store.find(answer_key(a, rubric, reference)) is None]
    if args.limit:
        todo = todo[: args.limit]
    model = get_settings().model_judge
    print(f"채점할 답 {len(jobs)}개 중 이미 채점한 것 {len(jobs) - len([1 for q, a in jobs if store.find(answer_key(a, rubric, reference)) is None])}개, 이번에 할 것 {len(todo)}개 ({model})\n")

    provider = AnthropicProvider(timeout_sec=120) if todo else None
    for question, answer in todo:
        try:
            scores, response = judge_answer(
                provider=provider, model=model, rubric=rubric, character=question_set.character,
                listener=question_set.listener, question=question,
                source=question.source_text(paragraphs), reference=reference, answer=answer, more=more,
            )
        except ExtractionError as error:  # 하나가 틀려도 나머지는 계속한다. 다시 실행하면 그 답만 다시 채점한다.
            print(f"[{answer.question_id}] 채점 응답을 읽지 못했다: {str(error).splitlines()[0]}")
            continue
        store.add(Judgement(
            question_id=answer.question_id, config=answer.config, model_size=answer.model_size,
            answer_key=answer_key(answer, rubric, reference), persona_key=answer.persona_key,
            judge_model=response.model, scores=scores,
            input_tokens=response.input_tokens, output_tokens=response.output_tokens, elapsed_sec=response.elapsed_sec,
        ))
        # 어느 모델의 답인지는 화면에 찍지 않는다. 사람 채점을 아직 안 끝냈을 수 있다.
        flags = "".join(f" [{name}]" for name, on in [("시대착오", scores.anachronism), ("뒤섞음", scores.mixed_identity), ("새어 나옴", scores.leak)] if on)
        print(f"[{answer.question_id}] 말투 {scores.tone} 사실 {scores.facts} 볼 것 {scores.look_for}{flags}{f' 넘김 칸: {scores.deflect}' if more else ''}")

    done = [j for q, a in jobs if (j := store.find(answer_key(a, rubric, reference)))]
    if done:
        tokens_in, tokens_out = sum(j.input_tokens for j in done), sum(j.output_tokens for j in done)
        print(f"\n채점한 답 {len(done)}/{len(jobs)}개, 입력 {tokens_in:,} 출력 {tokens_out:,} 토큰 → 약 ${cost_usd('judge', tokens_in, tokens_out):.2f}")
        print(f"→ {work.result_path('judge.json', args.run).relative_to(ROOT)}")


if __name__ == "__main__":
    main()
