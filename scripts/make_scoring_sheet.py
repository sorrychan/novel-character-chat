"""사람 채점용 표(CSV)를 만든다. API를 부르지 않는다.

실행: uv run python scripts/make_scoring_sheet.py            # 점순이, 1차 모델 비교(rag, 두 모델)
      uv run python scripts/make_scoring_sheet.py holmes     # 홈즈
      uv run python scripts/make_scoring_sheet.py --run memory --configs persona fulltext rag --models small --view
- 표: data/eval/results/<작품>[_<실험>]_scoring_sheet.csv  (Numbers나 엑셀로 열어 점수를 적고 CSV로 저장한다)
- 열쇠: data/eval/results/<작품>[_<실험>]_scoring_key.json  (행 번호가 어느 답인지. 채점이 끝날 때까지 열어 보지 않는다)
- --run을 주면 1차 뒤에 더한 칸(docs/eval-rubric-additions.md의 넘김, 원문에 없는 말)이 표에 더 들어간다.
- 표나 열쇠가 이미 있으면 덮어쓰지 않는다. 적어 둔 점수, 또는 채점한 표를 답과 잇는 열쇠가 지워지지 않게 하려는 것이다.
"""
import argparse
import csv
import json

from charbot.eval.runner import AnswerStore
from charbot.eval.gloss import GlossStore
from charbot.eval.sheet import build_sheet, header
from charbot.eval.works import CONFIG_NAMES, DEFAULT_CONFIGS, DEFAULT_MODELS, ROOT, WORKS, check_run


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("work", nargs="?", choices=list(WORKS), default="jeomsun")
    parser.add_argument("--run", help="실험 이름. 주면 채점표와 열쇠를 따로 쓴다")
    parser.add_argument("--configs", nargs="+", choices=CONFIG_NAMES, default=list(DEFAULT_CONFIGS))
    parser.add_argument("--models", nargs="+", choices=["small", "large"], default=list(DEFAULT_MODELS))
    parser.add_argument("--view", action="store_true", help="기록을 인물의 눈으로 옮긴 페르소나로 받은 답")
    parser.add_argument("--persona-key", help="이 지문의 페르소나로 받아 둔 답으로 표를 만든다. 새 칸을 예전 답에 시험 삼아 표시해 볼 때 쓴다(--run과 함께)")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    check_run(args.run, args.configs, args.models, args.view)
    if args.persona_key and not args.run:
        parser.error("--persona-key는 --run과 함께 쓴다(1차 채점표는 지금 페르소나의 답으로만 만든다)")

    work = WORKS[args.work]
    SHEET, KEY = work.result_path("scoring_sheet.csv", args.run), work.result_path("scoring_key.json", args.run)
    # 사람 채점본은 이름을 _human으로 바꿔 두므로 표만 보면 이미 채점한 것을 놓친다. 열쇠도 본다.
    existing = [p.name for p in (SHEET, KEY) if p.exists()]
    if existing and not args.force:
        raise SystemExit(f"{', '.join(existing)}이(가) 이미 있다. 새로 만들려면 --force를 붙인다(적어 둔 점수, 채점한 표를 답과 잇는 열쇠가 지워진다).")

    question_set = work.question_set()
    questions = question_set.questions + question_set.extra

    # 지금 페르소나와 지금 질문 문장으로 받은 답만 쓴다. 고치기 전에 받은 답은 파일에 남아 있지만 채점하지 않는다.
    store = AnswerStore(work.result_path("answers.json"))
    conditions = [(c, size, args.persona_key or work.persona_key(c, args.view)) for c in args.configs for size in args.models]
    answers = [a for q in questions for c, size, key_now in conditions if (a := store.find(q, c, size, key_now))]
    missing = [q.id for q in questions if sum(a.question_id == q.id for a in answers) < len(conditions)]
    if missing:
        run_eval = f"uv run python scripts/run_eval.py {work.key} --configs {' '.join(args.configs)} --models {' '.join(args.models)}" + (" --view" if args.view else "")
        raise SystemExit(f"답이 없는 질문이 있다: {missing}\n먼저 {run_eval} 를 돌린다.")

    # 영어 작품은 한국어 풀이를 붙인다. 풀이가 하나라도 빠져 있으면 표를 만들지 않는다(어떤 답은 풀이가 있고 어떤 답은 없으면 채점이 고르지 않게 된다).
    gloss = None
    if work.language != "ko":
        store_gloss = GlossStore(work.result_path("gloss.json"))

        def gloss(text: str) -> str:
            found = store_gloss.find(text)
            if found is None:
                raise SystemExit(f"풀이가 없는 글이 있다. 먼저 uv run python scripts/make_gloss.py {work.key} 를 돌린다.\n  {text[:80]}...")
            return found

    more = args.run is not None  # 이름 붙인 실험은 1차 뒤의 것이라 더한 칸까지 채점한다
    rows, key = build_sheet(questions, answers, work.paragraphs(), gloss=gloss, more=more)
    # utf-8-sig: 엑셀이 한글을 깨뜨리지 않게 파일 맨 앞에 표시를 붙인다.
    with SHEET.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header(with_gloss=gloss is not None, more=more))
        writer.writerows(rows)
    KEY.write_text(json.dumps(key, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"채점할 답 {len(rows)}개 → {SHEET.relative_to(ROOT)}")
    print("채점 기준은 docs/eval-rubric.md" + ("와 docs/eval-rubric-additions.md" if more else "") + "에 있다.")


if __name__ == "__main__":
    main()
