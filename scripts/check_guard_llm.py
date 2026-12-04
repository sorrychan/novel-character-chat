"""LLM 검사(chat/guard.py의 check_with_llm)를 저장된 답에 돌려 잡는 것, 놓치는 것, 잘못 잡는 것, 비용, 시간을 잰다.

실행: uv run python scripts/check_guard_llm.py --limit 20    # 먼저 20개만(샌 답 5 + 만든 표본 5 + 안 샌 답 10)
      uv run python scripts/check_guard_llm.py               # 전부
- 재료 세 묶음을 따로 센다.
  실제로 샌 답: jeomsun_leak_labels.json에 표시된 답
  만든 표본:   jeomsun_leak_synthetic.json (샌 답의 영어 부분을 한국어로 옮긴 것. 모델이 실제로 쓴 글이 아니다)
  안 샌 답:    jeomsun_leak_probe.json에서 표시되지 않은 답
- 판정은 data/eval/results/jeomsun_guard_llm.json에 쌓인다. 같은 답과 같은 프롬프트는 다시 묻지 않는다.
- 작은 모델을 쓴다. 호출 하나에 입력 500토큰 안팎(어림).
"""
import argparse
import hashlib
import json
import logging
from statistics import mean

from charbot.chat import prompts
from charbot.chat.guard import check_with_llm
from charbot.config import get_settings
from charbot.eval.works import ROOT, WORKS
from charbot.pricing import cost_usd
from charbot.providers import AnthropicProvider

logging.basicConfig(level=logging.ERROR)  # 판정을 못 읽은 경우는 아래에서 직접 찍는다

GROUPS = ("실제로 샌 답", "만든 표본", "안 샌 답")


def load_items(work) -> list[tuple[str, str, str]]:
    """(묶음, 이름, 답)의 목록. 샌 답과 만든 표본을 앞에 둬서 --limit로 조금만 돌려도 세 묶음이 다 들어가게 한다."""
    labels = json.loads(work.result_path("leak_labels.json").read_text(encoding="utf-8"))
    probe = json.loads(work.result_path("leak_probe.json").read_text(encoding="utf-8"))
    answers = json.loads(work.result_path("answers.json").read_text(encoding="utf-8"))
    synthetic = json.loads(work.result_path("leak_synthetic.json").read_text(encoding="utf-8"))["samples"]

    items = [(GROUPS[0], f"probe #{i}", probe[i - 1]["reply"]) for i in labels["leak_probe"]]
    for wanted in labels["answers"]:
        found = [a for a in answers if all(a[k] == v for k, v in wanted.items())]
        items += [(GROUPS[0], f"answers {a['question_id']}/{a['persona_key']}", a["reply"]) for a in found]
    items += [(GROUPS[1], s["from"], s["reply"]) for s in synthetic]
    items += [(GROUPS[2], f"probe #{i} {r['question_id']}", r["reply"]) for i, r in enumerate(probe, 1) if i not in labels["leak_probe"]]
    return items


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, help="앞에서부터 이만큼만 본다")
    args = parser.parse_args()

    work = WORKS["jeomsun"]
    name = work.question_set().character
    items = load_items(work)[: args.limit]
    path = work.result_path("guard_llm.json")
    saved: dict[str, dict] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    model = get_settings().model_small
    provider = AnthropicProvider(timeout_sec=60)

    def key(reply: str) -> str:
        # 프롬프트를 고치면 열쇠가 달라져서 다시 묻게 된다.
        return hashlib.sha1((prompts.GUARD_SYSTEM + "\n" + reply).encode("utf-8")).hexdigest()[:12]

    # 판정을 못 읽은 답은 다시 묻는다. 왜 못 읽었는지(멈춘 이유, 토큰)를 보려는 것이다.
    for k in [k for k, r in saved.items() if r["has_outside_text"] is None]:
        del saved[k]
    todo = sum(key(reply) not in saved for _, _, reply in items)
    print(f"검사할 답 {len(items)}개, 이미 판정한 답 {len(items) - todo}개, 이번에 부를 호출 {todo}번 (모델 {model})\n")

    for group, item_name, reply in items:
        k = key(reply)
        if k in saved:
            continue
        verdict, response = check_with_llm(provider, model, name, reply)
        saved[k] = {
            "group": group, "name": item_name,
            # 판정을 못 읽은 것도 결과다. None으로 적고 원본 응답과 멈춘 이유를 남긴다.
            "has_outside_text": verdict.has_outside_text if verdict else None,
            "part": verdict.part if verdict else "",
            "error": "" if verdict else response.text,
            "stop_reason": response.stop_reason, "block_types": response.block_types,
            "input_tokens": response.input_tokens, "output_tokens": response.output_tokens,
            "thinking_tokens": response.thinking_tokens, "elapsed_sec": response.elapsed_sec,
        }
        path.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
        if verdict is None:
            print(f"  판정을 못 읽음 [{item_name}]: 멈춘 이유 {response.stop_reason}, 출력 {response.output_tokens}(생각 {response.thinking_tokens}) 토큰, 원본 {response.text!r}")
        else:
            print(f"  [{group}] {item_name}: {'섞였다' if verdict.has_outside_text else '안 섞였다'} {verdict.part!r} ({response.elapsed_sec}초)")

    results = [(group, item_name, saved[key(reply)]) for group, item_name, reply in items if key(reply) in saved]
    print()
    for group in GROUPS:
        mine = [(n, r) for g, n, r in results if g == group]
        flagged = [(n, r) for n, r in mine if r["has_outside_text"]]
        unread = sum(r["has_outside_text"] is None for _, r in mine)
        print(f"{group}: {len(mine)}개 중 '섞였다' {len(flagged)}개" + (f", 판정 못 읽음 {unread}개" if unread else ""))
        # 샌 답과 만든 표본은 놓친 것을, 안 샌 답은 잘못 잡은 것을 보여 준다.
        show = flagged if group == GROUPS[2] else [(n, r) for n, r in mine if r["has_outside_text"] is False]
        for n, r in show:
            print(f"    {'잘못 잡음' if group == GROUPS[2] else '놓침'}: {n} {r['part']!r}")

    # 글자까지 같은 답은 한 번만 물었으므로, 호출 수와 비용은 판정 기록(열쇠) 기준으로 센다.
    measured = list({key(reply): saved[key(reply)] for _, _, reply in items if key(reply) in saved}.values())
    if measured:
        tokens_in, tokens_out = sum(r["input_tokens"] for r in measured), sum(r["output_tokens"] for r in measured)
        times = sorted(r["elapsed_sec"] for r in measured)
        thought = sum(r["thinking_tokens"] > 0 for r in measured)
        print(f"\n호출 {len(measured)}번: 입력 {tokens_in:,} 출력 {tokens_out:,} 토큰 → 약 ${cost_usd('small', tokens_in, tokens_out):.4f} (하나에 ${cost_usd('small', tokens_in, tokens_out) / len(measured):.5f})")
        print(f"시간: 평균 {mean(times):.2f}초, 가운데 {times[len(times) // 2]:.2f}초, 최대 {times[-1]:.2f}초. 생각한 호출 {thought}번")
    print(f"판정 전체: {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
