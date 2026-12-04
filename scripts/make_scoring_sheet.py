"""사람 채점용 표(CSV)를 만든다. API를 부르지 않는다.

실행: uv run python scripts/make_scoring_sheet.py            # 점순이
      uv run python scripts/make_scoring_sheet.py holmes     # 홈즈
- 표: data/eval/results/<작품>_scoring_sheet.csv  (Numbers나 엑셀로 열어 점수를 적고 CSV로 저장한다)
- 열쇠: data/eval/results/<작품>_scoring_key.json  (행 번호가 어느 모델의 답인지. 채점이 끝날 때까지 열어 보지 않는다)
- 이미 표가 있으면 덮어쓰지 않는다. 적어 둔 점수가 지워지지 않게 하려는 것이다.
"""
import csv
import json
import sys

from charbot.eval.runner import AnswerStore, MemoryConfig, persona_key
from charbot.eval.gloss import GlossStore
from charbot.eval.sheet import build_sheet, header
from charbot.eval.works import ROOT, WORKS

CONFIG = "rag"  # 모델 비교표에 쓰는 구성


def main() -> None:
    names = [a for a in sys.argv[1:] if not a.startswith("--")]
    work = WORKS[names[0] if names else "jeomsun"]
    SHEET, KEY = work.result_path("scoring_sheet.csv"), work.result_path("scoring_key.json")
    if SHEET.exists() and "--force" not in sys.argv:
        raise SystemExit(f"{SHEET.name}이(가) 이미 있다. 새로 만들려면 --force를 붙인다(적어 둔 점수는 지워진다).")

    question_set = work.question_set()
    questions = question_set.questions + question_set.extra
    key_now = persona_key(work.persona(), MemoryConfig(name=CONFIG, header=work.pack.retrieved))

    # 지금 페르소나와 지금 질문 문장으로 받은 답만 쓴다. 고치기 전에 받은 답은 파일에 남아 있지만 채점하지 않는다.
    store = AnswerStore(work.result_path("answers.json"))
    answers = [a for q in questions for size in ("small", "large") if (a := store.find(q, CONFIG, size, key_now))]
    missing = [q.id for q in questions if sum(a.question_id == q.id for a in answers) < 2]
    if missing:
        raise SystemExit(f"답이 없는 질문이 있다: {missing}\n먼저 uv run python scripts/run_eval.py {work.key} --configs rag 를 돌린다.")

    # 영어 작품은 한국어 풀이를 붙인다. 풀이가 하나라도 빠져 있으면 표를 만들지 않는다(어떤 답은 풀이가 있고 어떤 답은 없으면 채점이 고르지 않게 된다).
    gloss = None
    if work.language != "ko":
        store_gloss = GlossStore(work.result_path("gloss.json"))

        def gloss(text: str) -> str:
            found = store_gloss.find(text)
            if found is None:
                raise SystemExit(f"풀이가 없는 글이 있다. 먼저 uv run python scripts/make_gloss.py {work.key} 를 돌린다.\n  {text[:80]}...")
            return found

    rows, key = build_sheet(questions, answers, work.paragraphs(), gloss=gloss)
    # utf-8-sig: 엑셀이 한글을 깨뜨리지 않게 파일 맨 앞에 표시를 붙인다.
    with SHEET.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header(with_gloss=gloss is not None))
        writer.writerows(rows)
    KEY.write_text(json.dumps(key, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"채점할 답 {len(rows)}개 → {SHEET.relative_to(ROOT)}")
    print("채점 기준은 docs/eval-rubric.md에 있다.")


if __name__ == "__main__":
    main()
