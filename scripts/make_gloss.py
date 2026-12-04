"""영어 작품의 답과 원문 근거를 한국어로 풀이해 둔다. 채점표에 붙일 보조 자료다.

실행: uv run python scripts/make_gloss.py holmes --limit 3      # 먼저 3개만 받아 읽어 본다
      uv run python scripts/make_gloss.py holmes                # 전부
      uv run python scripts/make_gloss.py holmes --model large  # 작은 모델의 풀이가 못 미더울 때
- 풀이는 data/eval/results/<작품>_gloss.json에 쌓인다. 이미 풀이한 글은 다시 부르지 않는다.
- 그 뒤에 scripts/make_scoring_sheet.py <작품> 을 돌리면 풀이가 채점표에 들어간다.
"""
import argparse
import logging

from charbot.config import get_settings
from charbot.eval.gloss import GlossStore, gloss
from charbot.eval.runner import AnswerStore, MemoryConfig, persona_key
from charbot.eval.sheet import NO_SOURCE
from charbot.eval.works import ROOT, WORKS
from charbot.pricing import cost_usd
from charbot.providers import AnthropicProvider

logging.basicConfig(level=logging.WARNING)
CONFIG = "rag"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("work", choices=[k for k, w in WORKS.items() if w.language != "ko"])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--model", choices=["small", "large"], default="small")
    args = parser.parse_args()

    work = WORKS[args.work]
    question_set = work.question_set()
    questions = question_set.questions + question_set.extra
    paragraphs = work.paragraphs()
    key_now = persona_key(work.persona(), MemoryConfig(name=CONFIG, header=work.pack.retrieved))
    answers = AnswerStore(work.result_path("answers.json"))

    # 풀이할 글: 채점표에 들어갈 답(지금 페르소나로 받은 것)과 질문마다의 원문 근거. 같은 글은 한 번만.
    texts: list[tuple[str, str]] = []
    for q in questions:
        for size in ("small", "large"):
            if (a := answers.find(q, CONFIG, size, key_now)) is not None:
                texts.append((f"답 {q.id}", a.reply.strip()))
        source = q.source_text(paragraphs)
        if source != NO_SOURCE:
            texts.append((f"근거 {q.id}", source))
    texts = list({text: (name, text) for name, text in texts}.values())

    store = GlossStore(work.result_path("gloss.json"))
    todo = [(name, text) for name, text in texts if store.find(text) is None][: args.limit]
    settings = get_settings()
    model = {"small": settings.model_small, "large": settings.model_large}[args.model]
    print(f"풀이할 글 {len(texts)}개, 이미 풀이한 글 {len(texts) - len([1 for _, t in texts if store.find(t) is None])}개, 이번에 부를 호출 {len(todo)}번 ({model})\n")

    provider = AnthropicProvider(timeout_sec=120) if todo else None
    tokens_in = tokens_out = 0
    for name, text in todo:
        response = gloss(provider, model, text)
        store.add(text, response)
        tokens_in, tokens_out = tokens_in + response.input_tokens, tokens_out + response.output_tokens
        cut = " (max_tokens에 걸려 잘렸다!)" if response.stop_reason == "max_tokens" else ""
        print(f"[{name}]{cut}\n  영어: {text[:120].replace(chr(10), ' ')}...\n  풀이: {response.text.strip()[:160].replace(chr(10), ' ')}...\n")
    if todo:
        print(f"입력 {tokens_in:,} 출력 {tokens_out:,} 토큰 → 약 ${cost_usd(args.model, tokens_in, tokens_out):.3f}")
    print(f"풀이 전체: {work.result_path('gloss.json').relative_to(ROOT)}")


if __name__ == "__main__":
    main()
