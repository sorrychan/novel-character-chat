"""채점 결과를 모아 모델 비교표를 찍는다. API를 부르지 않는다.

실행: uv run python scripts/make_report.py            # 점순이
      uv run python scripts/make_report.py holmes     # 홈즈
      uv run python scripts/make_report.py --run memory   # 실험 이름을 붙여 따로 채점한 것
"""
import argparse

from charbot.eval.judge import JudgementStore
from charbot.eval.report import (
    FLAGS, join_scores, load_key, read_excluded, read_human_sheet,
    summarize_agreement, summarize_cost, summarize_flag_agreement, summarize_quality,
)
from charbot.eval.runner import AnswerStore
from charbot.eval.works import WORKS
from charbot.pricing import cost_usd

FLAG_NAMES = {"anachronism": "시대착오", "mixed_identity": "사람 뒤섞음", "leak": "새어 나옴"}
SIZE_NAMES = {"large": "큰 모델", "small": "작은 모델"}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("work", nargs="?", choices=list(WORKS), default="jeomsun")
    parser.add_argument("--run", help="실험 이름. make_scoring_sheet.py, run_judge.py에 준 것과 같아야 한다")
    args = parser.parse_args()
    work = WORKS[args.work]
    excluded = read_excluded(work.result_path("scoring_excluded.json", args.run))
    key = load_key(work.result_path("scoring_key.json", args.run))
    # 이 표는 모델 크기별로만 묶는다. 구성이 여럿이면 서로 다른 구성의 답이 한 평균에 섞이므로 멈춘다.
    configs = sorted({k["config"] for k in key.values()})
    if len(configs) > 1:
        raise SystemExit(f"구성이 여럿이다({configs}). 이 표는 모델 크기별로만 묶어서 구성끼리 섞인다. 구성별 표는 아직 없다.")
    rows = join_scores(
        read_human_sheet(work.result_path("scoring_sheet_human.csv", args.run), excluded),
        key,
        AnswerStore(work.result_path("answers.json")).answers,
        JudgementStore(work.result_path("judge.json", args.run)).items,
    )
    summary = summarize_quality(rows)
    sizes = [s for s in ("large", "small") if s in summary]

    print("| (사람 / judge) | " + " | ".join(f"{SIZE_NAMES[s]} (답 {summary[s].count}개)" for s in sizes) + " |")
    print("|---|" + "---|" * len(sizes))
    print("| 말투 평균 | " + " | ".join(f"{summary[s].tone_human:.2f} / {summary[s].tone_judge:.2f} (답 {summary[s].tone_count}개)" for s in sizes) + " |")
    print("| 사실 평균 | " + " | ".join(f"{summary[s].facts_human:.2f} / {summary[s].facts_judge:.2f} (답 {summary[s].facts_count}개)" for s in sizes) + " |")
    for flag in FLAGS:
        print(f"| {FLAG_NAMES[flag]} | " + " | ".join(f"{summary[s].flags_human[flag]} / {summary[s].flags_judge[flag]}" for s in sizes) + " |")

    if excluded:
        print(f"\n사람 채점에서 뺀 칸({work.result_path('scoring_excluded.json', args.run).name}): " + ", ".join(f"{row} {'·'.join(fields)}" for row, fields in excluded.items()))
    print("\n사람과 judge의 일치도 (전체 답)")
    print("| 항목 | 같이 채점한 답 | 점수 같음 | 1점 이내 | judge - 사람 | 2점 이상 갈린 행 |")
    print("|---|---|---|---|---|---|")
    for item, name in (("tone", "말투"), ("facts", "사실")):
        a = summarize_agreement(rows)[item]
        print(f"| {name} | {a.count} | {a.exact} | {a.within_one} | {a.judge_minus_human:+.2f} | {', '.join(a.far_rows) or '없음'} |")
    print("\n| 표시 칸 | 사람이 표시 | 그중 judge도 표시 | judge만 표시 |")
    print("|---|---|---|---|")
    for flag, f in summarize_flag_agreement(rows).items():
        print(f"| {FLAG_NAMES[flag]} | {f.human} | {f.both} | {f.judge_only} |")

    cost = summarize_cost(rows, cost_usd)
    print("\n토큰, 비용, 응답 시간")
    print("| | " + " | ".join(SIZE_NAMES[s] for s in sizes) + " |")
    print("|---|" + "---|" * len(sizes))
    print("| 입력 토큰 | " + " | ".join(f"{cost[s].input_tokens:,}" for s in sizes) + " |")
    print("| 출력 토큰 | " + " | ".join(f"{cost[s].output_tokens:,}" for s in sizes) + " |")
    print("| 답의 글자 수 | " + " | ".join(f"{cost[s].reply_chars:,}" for s in sizes) + " |")
    print("| 비용(답 하나) | " + " | ".join(f"${cost[s].cost_usd / cost[s].count:.4f}" for s in sizes) + " |")
    print("| 비용(전체) | " + " | ".join(f"${cost[s].cost_usd:.3f}" for s in sizes) + " |")
    print("| 응답 시간 평균(최대) | " + " | ".join(f"{cost[s].elapsed_mean:.2f}초 ({cost[s].elapsed_max:.2f}초)" for s in sizes) + " |")


if __name__ == "__main__":
    main()
