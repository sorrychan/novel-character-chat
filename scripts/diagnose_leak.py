"""진단: 답에 캐릭터 밖의 글("Ask:", 영어 혼잣말)이 얼마나 자주 섞이는지, 모델이 생각을 했을 때와 안 했을 때 중 어느 쪽에서 나오는지 본다.

같은 질문을 같은 조건(페르소나 + 원문 검색, 평가 때와 같음)으로 여러 번 묻고, 답마다 블록 종류와 생각 토큰을 적는다.
고치는 코드가 아니다. 결과는 data/eval/results/<작품>_leak_probe.json에 쌓인다(다시 돌리면 뒤에 이어 붙는다).

실행: uv run python scripts/diagnose_leak.py --times 3                    # 먼저 3번만
      uv run python scripts/diagnose_leak.py --times 20                   # 울타리 질문(js-08), 작은 모델
      uv run python scripts/diagnose_leak.py --questions js-08 js-20 js-02 --times 40     # 여러 질문
      uv run python scripts/diagnose_leak.py --times 150 --rule rule2                     # 시험 중인 규칙을 붙여서
      uv run python scripts/diagnose_leak.py --questions js-17 js-02 --times 30 --watch 점순네   # 답에 든 낱말 세기
비용: 작은 모델로 호출 하나에 입력 약 5천 토큰. 20번이면 $0.02 안팎(pricing.py 기준 어림).
"""
import argparse
import json
import logging
import re

from charbot.chat import prompts
from charbot.chat.engine import ChatEngine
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
    args = parser.parse_args()

    work = WORKS["jeomsun"]
    question_set = work.question_set()
    by_id = {q.id: q for q in question_set.questions + question_set.extra}
    questions = [by_id[i] for i in args.questions]
    settings = get_settings()
    model = {"small": settings.model_small, "large": settings.model_large}[args.model]
    retriever = build_retriever(work.corpus(), work.chunking, LocalEmbedder(EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS))
    provider = AnthropicProvider(timeout_sec=60)
    persona = work.persona()
    if args.rule:
        # 페르소나는 번호 붙은 규칙 목록으로 끝난다. 그 다음 번호로 한 줄을 붙인다.
        last_number = int(re.findall(r"^(\d+)\. ", persona, flags=re.M)[-1])
        persona += f"\n{last_number + 1}. {prompts.TRIAL_RULES[args.rule]}"
    args.variant = args.rule or "base"

    path = work.result_path("leak_probe.json")
    records = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    print(f"질문 {len(questions)}개 × {args.times}번 = {len(questions) * args.times}번 호출, 모델 {args.model}, 조건 {args.variant}\n")

    for question in questions:
        ask(question, args, engine_parts=(provider, model, persona, retriever, work), records=records, path=path)

    tokens_in = sum(r["input_tokens"] for r in records if r["model_size"] == args.model)
    tokens_out = sum(r["output_tokens"] for r in records if r["model_size"] == args.model)
    print(f"\n파일 전체({args.model}): 입력 {tokens_in:,} 출력 {tokens_out:,} 토큰 → 약 ${cost_usd(args.model, tokens_in, tokens_out):.3f}")
    print(f"답 전체: {path.relative_to(ROOT)}")


def ask(question, args, engine_parts, records: list[dict], path) -> None:
    provider, model, persona, retriever, work = engine_parts
    print(f"질문 {question.id}: {question.question}")
    for i in range(args.times):
        # 물을 때마다 새 대화다. 평가 실행기와 같은 조건.
        engine = ChatEngine(provider, model, persona, retriever=retriever, retrieved_header=work.pack.retrieved)
        response = engine.reply(question.question)
        latin = foreign_words(response.text)
        records.append({
            "question_id": question.id, "model_size": args.model, "model": response.model, "variant": args.variant,
            # 12/4 16시 무렵 RULES에 한 줄이 늘었다. 그 앞뒤의 base를 가르려면 페르소나 지문을 봐야 한다(없는 기록은 그 전 것이다).
            "persona_key": persona_key(persona, MemoryConfig(name="rag", header=work.pack.retrieved)),
            "block_types": response.block_types, "thinking_tokens": response.thinking_tokens,
            "input_tokens": response.input_tokens, "output_tokens": response.output_tokens, "elapsed_sec": response.elapsed_sec,
            "latin": latin, "reply": response.text,
        })
        path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        mark = f"한글이 아닌 낱말 {latin[:5]}" if latin else "-"
        print(f"[{i + 1}/{args.times}] 블록 {'+'.join(response.block_types)} 생각 {response.thinking_tokens} 토큰 | {mark}")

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
