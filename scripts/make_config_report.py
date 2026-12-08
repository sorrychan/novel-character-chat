"""이름 붙인 실험의 judge 채점을 (구성, 모델)별 표로 찍는다. API를 부르지 않는다.

실행: uv run python scripts/make_config_report.py --run memory            # 점순이

- 모델 비교표(make_report.py)는 사람 채점표에서 출발한다. 이 표는 judge 채점에서 출발한다.
  메모리 구성 비교는 judge가 모든 답을 채점하고 사람은 일부만 채점하기 때문이다.
- 그래서 이 표의 점수만으로 결론을 내리지 않는다. 사람이 채점한 일부와 judge가 얼마나 같이 가는지를 함께 본다.
- "넘김"은 셋으로 갈라 적는다(docs/eval-rubric-additions.md "나중에 가르는 것").
"""
import argparse

from charbot.eval.judge import JudgementStore
from charbot.eval.report import FLAGS, summarize_configs
from charbot.eval.runner import AnswerStore
from charbot.eval.works import CONFIG_NAMES, WORKS
from charbot.pricing import cost_usd

CONFIG_LABELS = {"persona": "페르소나만", "fulltext": "원문 전체", "rag": "원문 검색"}
FLAG_NAMES = {"anachronism": "시대착오", "mixed_identity": "사람 뒤섞음", "leak": "새어 나옴"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("work", nargs="?", choices=list(WORKS), default="jeomsun")
    parser.add_argument("--run", required=True, help="run_judge.py에 준 실험 이름")
    args = parser.parse_args()

    work = WORKS[args.work]
    question_set = work.question_set()
    judgements = JudgementStore(work.result_path("judge.json", args.run)).items
    if not judgements:
        raise SystemExit(f"{work.result_path('judge.json', args.run).name}에 채점이 없다.")
    summary = summarize_configs(
        question_set.questions + question_set.extra, AnswerStore(work.result_path("answers.json")).answers, judgements,
    )
    order = sorted(summary, key=lambda where: (CONFIG_NAMES.index(where[0]), where[1]))

    def line(name: str, cell) -> None:
        print(f"| {name} | " + " | ".join(cell(summary[where]) for where in order) + " |")

    print("| (judge 채점) | " + " | ".join(f"{CONFIG_LABELS[c]} / {size}" for c, size in order) + " |")
    print("|---|" + "---|" * len(order))
    line("답", lambda s: str(s.count))
    line("말투 평균", lambda s: "-" if s.tone is None else f"{s.tone:.2f}")
    line("사실 평균", lambda s: f"{s.facts:.2f}")
    for flag in FLAGS:
        line(FLAG_NAMES[flag], lambda s, flag=flag: str(s.flags[flag]))
    line("넘김: 재료가 있었는데", lambda s: str(s.deflected["재료 있음"]))
    line("넘김: 자료 없음", lambda s: str(s.deflected["자료 없음"]))
    line("넘김: 넘겨도 되는 질문", lambda s: str(s.deflected["넘겨도 됨"]))
    line("원문에 없는 말: 상식", lambda s: str(s.outside["상식"]))
    line("원문에 없는 말: 지어냄", lambda s: str(s.outside["지어냄"]))
    line("원문에 없는 말: 모르겠다", lambda s: str(s.outside["모르겠다"]))
    line("생각하고 답한 수", lambda s: "-" if s.thought is None else str(s.thought))
    line("입력 토큰(답 하나)", lambda s: f"{s.input_tokens / s.count:,.0f}")
    line("출력 토큰(답 하나)", lambda s: f"{s.output_tokens / s.count:,.0f}")
    # 비용은 모델 크기로 값을 매기므로 요약만으로는 못 낸다.
    print("| 비용(답 하나) | " + " | ".join(f"${cost_usd(size, summary[(c, size)].input_tokens, summary[(c, size)].output_tokens) / summary[(c, size)].count:.4f}" for c, size in order) + " |")
    line("응답 시간 평균", lambda s: f"{s.elapsed_mean:.2f}초")


if __name__ == "__main__":
    main()
