"""진단: 답에 캐릭터 밖의 글("Ask:", 영어 혼잣말)이 얼마나 자주 섞이는지, 모델이 생각을 했을 때와 안 했을 때 중 어느 쪽에서 나오는지 본다.

같은 질문을 같은 조건(페르소나 + 원문 검색, 평가 때와 같음)으로 여러 번 묻고, 답마다 블록 종류와 생각 토큰을 적는다.
고치는 코드가 아니다. 결과는 data/eval/results/<작품>_leak_probe.json에 쌓인다(다시 돌리면 뒤에 이어 붙는다).

실행: uv run python scripts/diagnose_leak.py --times 3                    # 먼저 3번만
      uv run python scripts/diagnose_leak.py --times 20                   # 울타리 질문(js-08), 작은 모델
      uv run python scripts/diagnose_leak.py --questions js-08 js-20 js-02 --times 40     # 여러 질문
      uv run python scripts/diagnose_leak.py --times 150 --rule rule2                     # 시험 중인 규칙을 붙여서
      uv run python scripts/diagnose_leak.py --questions js-17 js-02 --times 30 --watch 점순네   # 답에 든 낱말 세기
      uv run python scripts/diagnose_leak.py --questions js-17 js-02 --times 3 --watch 점순네 --effort high   # 생각을 더 하게 해서
      uv run python scripts/diagnose_leak.py --questions js-17 js-02 --times 3 --watch 점순네 마름네 --view   # 기록을 인물의 눈으로 옮겨서
      uv run python scripts/diagnose_leak.py --questions js-02 --times 3 --watch 점순네 --view --passage-note   # 대목 머리말에 한 문장을 더 붙여서
      uv run python scripts/diagnose_leak.py --questions js-02 --times 30 --watch 점순네 --view --no-retrieval   # 검색을 끄고(진단)
      uv run python scripts/diagnose_leak.py --questions js-02 --times 3 --watch 점순네 --view --no-retrieval --no-thinking   # 검색도 생각도 끄고(진단)
비용: 작은 모델로 호출 하나에 입력 약 5천 토큰. 20번이면 $0.02 안팎(pricing.py 기준 어림).
"""
import argparse
import json
import logging
import re

from charbot.chat import prompts
from charbot.chat.engine import ChatEngine
from charbot.chat.persona import KEEPABLE
from charbot.chat.guard import foreign_words
from charbot.eval.runner import MemoryConfig, persona_key
from charbot.config import get_settings
from charbot.eval.works import ROOT, WORKS
from charbot.pricing import cost_usd
from charbot.providers import AnthropicProvider
from charbot.retrieval.embedder import EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS, LocalEmbedder
from charbot.retrieval.retriever import build_retriever

logging.basicConfig(level=logging.INFO, format="    (%(message)s)")
logging.getLogger("httpx2").setLevel(logging.WARNING)
logging.getLogger("sentence_transformers").setLevel(logging.WARNING)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--questions", nargs="+", default=["js-08"], help="질문 번호. 여러 개를 주면 차례로 묻는다(임베딩 모델을 한 번만 불러오려고)")
    parser.add_argument("--times", type=int, default=3)
    parser.add_argument("--model", choices=["small", "large"], default="small")
    parser.add_argument("--watch", nargs="*", default=[], help="답에 이 낱말이 든 횟수를 따로 센다. 예: --watch 점순네")
    parser.add_argument("--rule", choices=list(prompts.TRIAL_RULES), help="시험 중인 규칙(prompts.TRIAL_RULES)을 페르소나 끝에 붙여서 묻는다")
    parser.add_argument("--view", action="store_true", help="기록을 인물의 눈으로 옮긴 페르소나로 묻는다(prompts.VIEW_SHIFTS). 시험 중")
    parser.add_argument("--passage-note", action="store_true", help="--view와 함께 쓴다. 원작 대목 머리말에 한 문장(ViewShift.passage_note)을 덧붙인다. 시험 중")
    parser.add_argument("--no-retrieval", action="store_true", help="원작 검색 없이 페르소나만으로 묻는다. 답에 나온 낱말이 대목에서 온 것인지 가리려고")
    parser.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"], help="모델이 답하기 전에 얼마나 생각할지(output_config.effort). 주지 않으면 모델에 맡긴다(지금까지의 조건)")
    parser.add_argument("--keep", nargs="+", default=[], choices=KEEPABLE, help="--view와 함께 쓴다. 이 묶음은 옮기지 않고 그대로 둔다. 어느 묶음이 말투를 흔드는지 보려고(진단)")
    parser.add_argument("--no-thinking", action="store_true", help="모델이 답하기 전에 생각하지 못하게 끈다. 생각을 안 한 답만 모아 보려고(진단)")
    # effort max로 물었더니 생각에 2000 토큰을 다 쓰고 답이 비어 왔다(30번 모두, 2026-12-08). 생각을 많이 시키는 조건에서는 늘려서 묻는다.
    parser.add_argument("--max-tokens", type=int, default=2000, help="답 하나의 출력 한도(생각 포함). 기본은 평가 때와 같은 2000")
    args = parser.parse_args()
    if args.keep and not args.view:
        parser.error("--keep은 --view와 함께 쓴다(옮긴 것 중 일부를 되돌리는 옵션이다)")
    if args.no_thinking and args.effort in ("xhigh", "max"):
        parser.error("--no-thinking은 effort가 high 이하일 때만 API가 받는다")

    work = WORKS["jeomsun"]
    question_set = work.question_set()
    by_id = {q.id: q for q in question_set.questions + question_set.extra}
    questions = [by_id[i] for i in args.questions]
    settings = get_settings()
    model = {"small": settings.model_small, "large": settings.model_large}[args.model]
    retriever = None if args.no_retrieval else build_retriever(work.corpus(), work.chunking, LocalEmbedder(EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS))
    provider = AnthropicProvider(timeout_sec=60)
    persona = work.persona(shift_view=args.view, keep=frozenset(args.keep))
    if args.rule:
        # 페르소나는 번호 붙은 규칙 목록으로 끝난다. 그 다음 번호로 한 줄을 붙인다.
        last_number = int(re.findall(r"^(\d+)\. ", persona, flags=re.M)[-1])
        persona += f"\n{last_number + 1}. {prompts.TRIAL_RULES[args.rule]}"
    # 기록에 남는 조건 이름. 예: base, family, view, view+note, view+noret, effort-high
    args.variant = "+".join(filter(None, [
        args.rule, args.view and "view", *(f"keep-{k}" for k in args.keep), args.passage_note and "note", args.no_retrieval and "noret",
        args.effort and f"effort-{args.effort}", args.no_thinking and "nothink",
        args.max_tokens != 2000 and f"max{args.max_tokens}",
    ])) or "base"
    # 원작 대목 앞에 붙는 머리말. 평가 때와 같은 문구가 기본이고, --passage-note를 주면 한 문장이 더 붙는다.
    header = work.pack.retrieved
    if args.passage_note:
        if not args.view:
            parser.error("--passage-note는 --view와 함께 쓴다(기록을 옮긴 상태에서 재려는 것이다)")
        qs = work.question_set()
        header = prompts.VIEW_SHIFTS[(qs.source, qs.character)].with_passage_note(header)

    path = work.result_path("leak_probe.json")
    records = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    print(f"질문 {len(questions)}개 × {args.times}번 = {len(questions) * args.times}번 호출, 모델 {args.model}, 조건 {args.variant}\n")

    for question in questions:
        ask(question, args, engine_parts=(provider, model, persona, retriever, header), records=records, path=path)

    tokens_in = sum(r["input_tokens"] for r in records if r["model_size"] == args.model)
    tokens_out = sum(r["output_tokens"] for r in records if r["model_size"] == args.model)
    print(f"\n파일 전체({args.model}): 입력 {tokens_in:,} 출력 {tokens_out:,} 토큰 → 약 ${cost_usd(args.model, tokens_in, tokens_out):.3f}")
    print(f"답 전체: {path.relative_to(ROOT)}")


def ask(question, args, engine_parts, records: list[dict], path) -> None:
    provider, model, persona, retriever, header = engine_parts
    print(f"질문 {question.id}: {question.question}")
    for i in range(args.times):
        # 물을 때마다 새 대화다. 평가 실행기와 같은 조건.
        engine = ChatEngine(provider, model, persona, retriever=retriever, retrieved_header=header, effort=args.effort, no_thinking=args.no_thinking, max_tokens=args.max_tokens)
        response = engine.reply(question.question)
        latin = foreign_words(response.text)
        records.append({
            "question_id": question.id, "model_size": args.model, "model": response.model, "variant": args.variant,
            # 12/4 16시 무렵 RULES에 한 줄이 늘었다. 그 앞뒤의 base를 가르려면 페르소나 지문을 봐야 한다(없는 기록은 그 전 것이다).
            "persona_key": persona_key(persona, MemoryConfig(name="rag", header=header)),
            "block_types": response.block_types, "thinking_tokens": response.thinking_tokens,
            "input_tokens": response.input_tokens, "output_tokens": response.output_tokens, "elapsed_sec": response.elapsed_sec,
            "latin": latin, "reply": response.text,
            # --watch로 준 낱말이 이번에 찾은 대목에 몇 번 들었는지. 답의 낱말이 대목에서 왔는지 따질 때 본다(12/5부터 남긴다).
            "watch_in_passages": {w: sum(p.text.count(w) for p in engine.last_passages) for w in args.watch},
            # 이번 답의 프롬프트에 들어간 원문 대목(파일, 첫 문단, 끝 문단). 2026-12-07부터 남긴다.
            # 그 전에는 --watch 낱말의 개수만 남겨서, 답의 낱말이 대목에서 왔는지 나중에 확인할 길이 없었다.
            # 글은 남기지 않는다. data/processed의 문단 번호로 다시 읽을 수 있고, 답마다 넣으면 기록이 수십 배로 커진다.
            # 검색을 끈 조건(--no-retrieval)에서는 빈 목록이다.
            "passages": [[p.source, p.para_start, p.para_end] for p in engine.last_passages],
        })
        path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        mark = f"한글이 아닌 낱말 {latin[:5]}" if latin else "-"
        if not response.text:
            mark = f"답이 비었다({response.stop_reason})"
        spans = " ".join(f"{p.para_start}~{p.para_end}" for p in engine.last_passages) or "없음"
        print(f"[{i + 1}/{args.times}] 블록 {'+'.join(response.block_types)} 생각 {response.thinking_tokens} 토큰 | 대목 {spans} | {mark}")

    # 규칙을 넣기 전에 받은 기록에는 variant가 없다. 그것들은 base다.
    mine = [
        r for r in records
        if r["question_id"] == question.id and r["model_size"] == args.model and r.get("variant", "base") == args.variant
    ]
    print(f"{question.id}/{args.model}/{args.variant} 지금까지 {len(mine)}번 (이전 실행 포함)")
    for name, group in (("생각함", [r for r in mine if r["thinking_tokens"] > 0]), ("생각 안 함", [r for r in mine if r["thinking_tokens"] == 0])):
        print(f"  {name}: {len(group)}번 중 한글이 아닌 낱말이 든 답 {sum(bool(r['latin']) for r in group)}번")
    for word in args.watch:
        print(f"  '{word}'가 든 답: {len(mine)}번 중 {sum(word in r['reply'] for r in mine)}번")
    print()


if __name__ == "__main__":
    main()
