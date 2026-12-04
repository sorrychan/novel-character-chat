"""코드 검사(chat/guard.py)를 저장된 답에 돌려 본다. API를 부르지 않는다.

실행: uv run python scripts/check_guard.py
- 재료: jeomsun_leak_probe.json(같은 질문을 되풀이해 물은 답), jeomsun_answers.json(평가 답, 고치기 전 것 포함)
- 정답: jeomsun_leak_labels.json(읽고 '샜다'고 표시한 답). 누가 표시했는지는 그 파일의 note에 있다.
"""
import json

from charbot.chat.guard import check_only_hangul
from charbot.eval.works import WORKS


def main() -> None:
    work = WORKS["jeomsun"]
    labels = json.loads(work.result_path("leak_labels.json").read_text(encoding="utf-8"))
    probe = json.loads(work.result_path("leak_probe.json").read_text(encoding="utf-8"))
    answers = json.loads(work.result_path("answers.json").read_text(encoding="utf-8"))
    leaked_answers = [tuple(sorted(a.items())) for a in labels["answers"]]

    # (이름, 답, 샜다고 표시됐나)
    items = [(f"probe #{i} {r['question_id']}", r["reply"], i in labels["leak_probe"]) for i, r in enumerate(probe, 1)]
    for a in answers:
        where = {k: a[k] for k in ("question_id", "config", "model_size", "persona_key")}
        name = f"answers {a['question_id']}/{a['config']}/{a['model_size']}/{a['persona_key']}"
        items.append((name, a["reply"], tuple(sorted(where.items())) in leaked_answers))

    caught = [(name, reason) for name, reply, leaked in items if leaked and (reason := check_only_hangul(reply))]
    missed = [name for name, reply, leaked in items if leaked and not check_only_hangul(reply)]
    wrong = [(name, reason) for name, reply, leaked in items if not leaked and (reason := check_only_hangul(reply))]
    total_leaked = sum(leaked for _, _, leaked in items)

    print(f"답 {len(items)}개 (되풀이 {len(probe)} + 평가 {len(answers)}), 그중 샜다고 표시된 답 {total_leaked}개\n")
    print(f"잡음 {len(caught)}/{total_leaked}")
    for name, reason in caught:
        print(f"  {name}: {reason}")
    print(f"놓침 {len(missed)}/{total_leaked}")
    for name in missed:
        print(f"  {name}")
    print(f"안 샌 답을 잡음 {len(wrong)}/{len(items) - total_leaked}")
    for name, reason in wrong:
        print(f"  {name}: {reason}")


if __name__ == "__main__":
    main()
