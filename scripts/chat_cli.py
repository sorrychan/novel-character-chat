"""터미널에서 캐릭터와 대화한다. 한 번 말할 때마다 LLM을 1번 부른다.

실행: uv run python scripts/chat_cli.py small         # 페르소나만 (점순이)
      uv run python scripts/chat_cli.py small yubullan         # 유불란과 대화한다. 아래 옵션은 인물과 상관없이 같다
      uv run python scripts/chat_cli.py small rag     # 페르소나 + 원문 검색 (large도 같다)
      uv run python scripts/chat_cli.py small rag summary   # + 대화 요약
      uv run python scripts/chat_cli.py small rag stream    # 답을 글자가 오는 대로 찍는다
      uv run python scripts/chat_cli.py small yubullan data/eval/yubullan_scenarios.json        # 파일에 적어 둔 말을 차례로 묻는다
      uv run python scripts/chat_cli.py small yubullan data/eval/yubullan_scenarios.json dry    # 부르지 않고 몇 번 부를지만 센다
      uv run python scripts/chat_cli.py small yubullan data/eval/yubullan_scenarios.json only=yb-02 x5    # 묶음 하나만 다섯 번 되풀이한다
      uv run python scripts/chat_cli.py small yubullan data/eval/yubullan_scenarios.json live    # 인물이 되물은 것에 손님이 답하게 한다(묶음에 visitor가 있을 때)
      uv run python scripts/chat_cli.py small yubullan data/eval/yubullan_scenarios.json only=yb-11 x5 without=reserve    # 진단: 페르소나에서 한 가지를 빼고 돌린다
끝내기: 빈 줄에서 Enter, Ctrl+D, Ctrl+C. 끝나면 대화를 파일로 저장한다.
"""
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

from charbot.chat.engine import ChatEngine, Retract
from charbot.chat.guard import check_jeomsun
from charbot.chat import prompts
from charbot.chat.persona import build_persona, load_record
from charbot.config import get_settings
from charbot.extraction.chunking import RETRIEVAL_KO
from charbot.extraction.schemas import ExtractionResult
from charbot.providers import AnthropicProvider, LLMResponse, Message
from charbot.retrieval.embedder import EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS, LocalEmbedder
from charbot.retrieval.retriever import build_retriever

logging.basicConfig(level=logging.INFO, format="    (%(message)s)")
logging.getLogger("httpx2").setLevel(logging.WARNING)

ROOT = Path(__file__).resolve().parents[1]
# 대화할 수 있는 인물. 처음에는 점순이가 상수로 박혀 있었고, 유불란을 더하면서 표로 바꿨다(2026-12-11).
# check: 답을 내보내기 전에 코드로 하는 검사. 유불란은 외래어와 한자를 쓰는 사람이라 점순이의 검사(한글만)를 쓸 수 없고, 아직 없다.
# fallback: 검사에 두 번 걸렸을 때 대신 내보내는 말. 인물의 말투로 미리 써 둔다.
CHARACTERS = {
    "jeomsun": {"source": "dongbaekkot", "name": "점순이", "listener": "동리에 새로 이사 온 또래",
                "check": check_jeomsun, "fallback": prompts.FALLBACK_REPLY},
    "yubullan": {"source": "main", "name": "유불란", "listener": "사건이 끝난 뒤 찾아온 처음 보는 손님",
                 "check": None, "fallback": "실례지만, 다시 한 번 말씀해 주시겠읍니까?"},
}


def main() -> None:
    size = sys.argv[1] if len(sys.argv) > 1 else "small"
    settings = get_settings()
    model = {"small": settings.model_small, "large": settings.model_large}[size]

    who = next((word for word in sys.argv[2:] if word in CHARACTERS), "jeomsun")
    character = CHARACTERS[who]
    SOURCE, NAME, LISTENER = character["source"], character["name"], character["listener"]
    work = load_record(ROOT / "data/processed", SOURCE)
    # 점순이는 서버와 같은 페르소나를 쓴다: 기록을 인물의 눈으로 옮긴 것(12/5). 옮기는 표가 없는 인물은 기록 그대로다.
    persona = build_persona(
        work["title"], ExtractionResult.model_validate(work), NAME, LISTENER,
        prompts.PACKS[prompts.WORK_LANGUAGE[SOURCE]], prompts.VIEW_SHIFTS.get((SOURCE, NAME)),
    )
    # without=<이름>: 진단용(2026-12-12). 유불란이 신상을 다 밝힌 기자에게도 다섯 번에 세 번 결말을 말하지 않았다.
    # 무엇이 막는지 짐작으로 문구를 고치는 대신, 페르소나에서 후보를 하나씩 빼고 같은 묶음을 돌려 본다.
    # 기록 파일은 고치지 않는다. 조립된 페르소나에서 그 줄만 뺀다. 줄이 없으면(이미 바뀌었으면) 멈춘다.
    without = next((word[8:] for word in sys.argv[2:] if word.startswith("without=")), None)
    if without is not None:
        for line in prompts.WITHOUT[without]:
            hits = [row for row in persona.split("\n") if line in row]
            if len(hits) != 1:
                raise SystemExit(f"빼려는 줄이 페르소나에 {len(hits)}번 있다: {line}")
            persona = persona.replace(hits[0] + "\n", "")
    use_rag = "rag" in sys.argv[2:]
    retriever = None
    if use_rag:
        print("임베딩 모델을 불러온다...")
        embedder = LocalEmbedder(EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS)
        retriever = build_retriever(ROOT / "data/processed" / SOURCE, RETRIEVAL_KO, embedder)
    use_summary = "summary" in sys.argv[2:]
    use_stream = "stream" in sys.argv[2:]
    if use_stream:
        logging.getLogger("charbot.providers").setLevel(logging.WARNING)
    # 요약이 도는 걸 짧은 대화에서도 볼 수 있게, 요약을 켜면 최근 대화를 3번만 남기고 2번씩 요약한다.
    summary_options = (
        {"summary_model": settings.model_small, "character_name": NAME, "max_recent_turns": 3, "summary_batch": 2}
        if use_summary
        else {}
    )
    def new_engine() -> ChatEngine:
        return ChatEngine(AnthropicProvider(), model, persona, retriever=retriever, reply_check=character["check"],
                          fallback_reply=character["fallback"], **summary_options)

    engine = new_engine()

    # 대화 묶음 파일(2026-12-11). 문구를 고칠 때마다 같은 말을 손으로 다시 치는 것은 느리고, 칠 때마다 말이 조금씩 달라져
    # 전후를 견줄 수 없다. 파일에 적어 둔 말을 차례로 묻는다. 묶음이 바뀌면 새 대화로 시작한다(앞 묶음의 말이 섞이지 않게).
    script_path = next((word for word in sys.argv[2:] if word.endswith(".json")), None)
    scripted: list[tuple[str, str]] = []
    # live: 적어 둔 말만 던지면 인물이 되물은 것에 손님이 답하지 않아, 인물이 "말씀을 피하신다"며 닫는다(2026-12-12, 기자 묶음 다섯 번 모두).
    # 묶음에 visitor(손님에 대한 사실)가 있으면 작은 모델이 그 사실 안에서 답을 한두 문장 쓰고, 적어 둔 말을 그 뒤에 그대로 붙인다.
    live = "live" in sys.argv[2:]
    cards: dict[str, str] = {}
    visitor_tokens = [0, 0]
    if script_path is not None:
        # only=<묶음>, x<횟수>: 한 번 돌려 본 답은 우연일 수 있다. 걸리는 묶음만 골라 여러 번 되풀이해 얼마나 자주 그러는지 본다.
        only = next((word[5:] for word in sys.argv[2:] if word.startswith("only=")), None)
        times = next((int(word[1:]) for word in sys.argv[2:] if word[:1] == "x" and word[1:].isdigit()), 1)
        for scenario in json.loads(Path(script_path).read_text(encoding="utf-8"))["scenarios"]:
            if only in (None, scenario["id"]):
                cards[scenario["id"]] = scenario.get("visitor", "")
                for n in range(times):
                    scripted += [(f"{scenario['id']}#{n + 1}" if times > 1 else scenario["id"], text) for text in scenario["turns"]]
        extra = sum(1 for i, _ in scripted if cards[i.split("#")[0]]) - len({i for i, _ in scripted if cards[i.split("#")[0]]}) if live else 0
        print(f"대화 묶음 {len({i for i, _ in scripted})}개, LLM 호출 {len(scripted)}번(검사에 걸려 다시 받으면 더 늘 수 있다)."
              + (f" 손님의 답을 만드는 호출 {extra}번이 더 든다." if live else ""))
        if "dry" in sys.argv[2:]:
            return
    current = None

    print(f"{NAME}와 대화한다({model}, 원문 검색 {'켬' if use_rag else '끔'}, 요약 {'켬' if use_summary else '끔'}). 빈 줄에서 Enter를 치면 끝난다.\n")
    turns = []
    while True:
        if script_path is not None:
            if not scripted:
                break
            scenario_id, user_text = scripted.pop(0)
            if scenario_id != current:
                current, engine = scenario_id, new_engine()
                print(f"--- {scenario_id} (새 대화) ---")
            elif live and cards[scenario_id.split("#")[0]]:
                answer = AnthropicProvider().generate(
                    model=settings.model_small,
                    system=prompts.VISITOR_SYSTEM.format(card=cards[scenario_id.split("#")[0]]),
                    messages=[Message(role="user", content=prompts.VISITOR_REQUEST.format(reply=response.text.strip(), next_line=user_text))],
                    max_tokens=1000,
                )
                visitor_tokens[0] += answer.input_tokens
                visitor_tokens[1] += answer.output_tokens
                # 2026-12-12: 처음에는 답 전체가 '없음'일 때만 건너뛰었다. 한 번은 모델이 "물음이 있는가? ... 따라서 '없음'이라고만 쓴다"는
                # 따져 보는 글을 앞에 붙여 보냈고, 그 글이 통째로 손님의 말로 들어갔다. 마지막 줄만 보고, 여러 줄이면 마지막 줄만 쓴다.
                last = answer.text.strip().split("\n")[-1].strip()
                if "없음" not in last:
                    user_text = f"{last} {user_text}"
            print(f"나> {user_text}")
        else:
            try:
                user_text = input("나> ").strip()
            except (EOFError, KeyboardInterrupt):  # Ctrl+D나 Ctrl+C로 끝내도 대화는 저장한다
                break
            if not user_text:
                break
        summary_before = engine.summary
        if use_stream:
            print(f"{NAME}> ", end="", flush=True)
            for piece in engine.reply_stream(user_text):
                if isinstance(piece, LLMResponse):
                    response = piece
                elif isinstance(piece, Retract):
                    # 터미널에서는 이미 찍은 글자를 지울 수 없어서 줄을 바꿔 알린다. 앱에서는 말풍선을 지운다.
                    print(f"\n    (검사에 걸려 다시 받는다: {engine.last_guard_reasons[-1]})\n{NAME}> ", end="", flush=True)
                else:
                    print(piece, end="", flush=True)
            print()
            # 스트리밍 중에는 Provider의 로그를 꺼 두었다(답 글자 뒤에 로그가 붙어 찍혀서). 끝난 뒤 여기서 찍는다.
            print(f"    (입력={response.input_tokens} 출력={response.output_tokens} 토큰 {response.elapsed_sec:.1f}초)")
        else:
            response = engine.reply(user_text)
            print(f"{NAME}> {response.text.strip()}")
            for reason in engine.last_guard_reasons:
                print(f"    (검사에 걸려 다시 받았다: {reason})")
        if engine.summary != summary_before:
            print(f"    (요약을 고쳤다: {engine.summary})")
        for p in engine.last_passages:
            print(f"    (찾은 대목: 문단 {p.para_start}~{p.para_end})")
        print()
        turns.append(
            {
                "scenario": current,  # 손으로 친 대화면 None
                "user": user_text,
                "reply": response.text,
                "summary": engine.summary,
                "passages": [[p.source, p.para_start, p.para_end] for p in engine.last_passages],
                "input_tokens": response.input_tokens,
                "output_tokens": response.output_tokens,
                "elapsed_sec": round(response.elapsed_sec, 1),
            }
        )

    if turns:
        # 대화를 남겨 두는 이유: 말투나 지어낸 내용을 나중에 다시 읽고 따져 보려고.
        out = ROOT / f"data/processed/{SOURCE}/chat_{size}{'_script' if script_path else ''}{'_without-' + without if without else ''}{'_live' if live else ''}{'_rag' if use_rag else ''}{'_summary' if use_summary else ''}_{datetime.now():%m%d_%H%M%S}.json"
        out.write_text(
            json.dumps({"model": model, "listener": LISTENER, "rag": use_rag, "summary": use_summary, "stream": use_stream, "live": live, "without": without,
                        "visitor_tokens": {"input": visitor_tokens[0], "output": visitor_tokens[1]}, "turns": turns}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"\n저장: {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
