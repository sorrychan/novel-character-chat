"""FastAPI 서버. 대화 엔드포인트와, 그것을 써 보는 채팅 화면 하나가 있다.

실행: uv run uvicorn charbot.api.main:app --reload
확인: http://127.0.0.1:8000/ 에서 대화해 볼 수 있다. http://127.0.0.1:8000/docs 에서는 요청을 직접 보내 볼 수 있다.
"""
import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from charbot.chat.engine import ChatEngine, PassageSearch, Retract
from charbot.chat.guard import check_jeomsun
from charbot.providers import LLMResponse, Provider
from charbot.storage.chat_store import ChatStore, Conversation

ROOT = Path(__file__).resolve().parents[3]
SOURCE, NAME, LISTENER = "dongbaekkot", "점순이", "동리에 새로 이사 온 또래"
CHAT_PAGE = Path(__file__).with_name("chat.html")


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    conversation_id: int | None = None  # 없으면 새 대화를 시작한다
    # 아래 둘은 새 대화를 시작할 때만 쓰인다. 이어 가는 대화는 처음 정한 값을 따른다.
    model: Literal["small", "large"] = "small"
    rag: bool = False


class ChatReply(BaseModel):
    conversation_id: int
    reply: str
    input_tokens: int
    output_tokens: int
    elapsed_sec: float


def _real_dependencies() -> dict:
    """실제로 쓰는 부품을 만든다. 서버가 뜰 때가 아니라 첫 요청 때 불린다.

    이 안에서 import하는 이유: 키(.env)와 임베딩 모델이 없어도 이 모듈을 import할 수 있어야
    가짜 부품을 넣은 테스트가 돈다.
    """
    from charbot.chat import prompts
    from charbot.chat.persona import build_persona
    from charbot.config import get_settings
    from charbot.extraction.chunking import RETRIEVAL_KO
    from charbot.extraction.schemas import ExtractionResult
    from charbot.providers import AnthropicProvider
    from charbot.retrieval.embedder import EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS, LocalEmbedder
    from charbot.retrieval.retriever import build_retriever
    from charbot.storage.db import make_engine

    settings = get_settings()
    work = json.loads((ROOT / "data/processed/characters.json").read_text(encoding="utf-8"))[SOURCE]

    def make_retriever() -> PassageSearch:
        embedder = LocalEmbedder(EMBEDDING_MODEL, EMBEDDING_QUERY_KWARGS)
        return build_retriever(ROOT / "data/processed" / SOURCE, RETRIEVAL_KO, embedder)

    return {
        "provider": AnthropicProvider(),
        # 대화 기록은 PostgreSQL에 둔다(2026-12-14). 먼저 `docker compose up -d --wait`와 `uv run alembic upgrade head`.
        "store": ChatStore(make_engine()),
        # 기록을 인물의 눈으로 옮긴 페르소나를 쓴다(12/5). 평가 실행기(eval/works.py)는 옮기지 않은 페르소나 그대로다.
        # 이미 채점한 답과 같은 조건으로 남겨 두려는 것이라, 화면의 점순이와 평가표의 점순이는 이만큼 다르다.
        "persona": build_persona(
            work["title"], ExtractionResult.model_validate(work), NAME, LISTENER,
            view=prompts.VIEW_SHIFTS[(SOURCE, NAME)],
        ),
        "models": {"small": settings.model_small, "large": settings.model_large},
        "make_retriever": make_retriever,
    }


def create_app(dependencies: Callable[[], dict] = _real_dependencies) -> FastAPI:
    """앱을 만든다. 테스트에서는 가짜 부품을 돌려주는 함수를 넣는다."""
    app = FastAPI(title="charbot")
    deps: dict = {}
    engines: dict[int, ChatEngine] = {}  # 대화 번호 → 엔진. 혼자 쓰는 서버라 메모리에 둔다.

    def get(name: str):
        if not deps:
            deps.update(dependencies())
        return deps[name]

    def retriever() -> PassageSearch:
        # 임베딩 모델은 불러오는 데 몇 초 걸려서, 검색을 쓰는 대화가 처음 올 때 한 번만 만든다.
        if "retriever" not in deps:
            deps["retriever"] = get("make_retriever")()
        return deps["retriever"]

    def engine_for(request: ChatRequest) -> tuple[Conversation, ChatEngine]:
        store: ChatStore = get("store")
        if request.conversation_id is None:
            conversation = store.create_conversation(request.model, request.rag)
        else:
            conversation = store.get_conversation(request.conversation_id)
            if conversation is None:
                raise HTTPException(status_code=404, detail="없는 대화 번호다")
        if conversation.id not in engines:
            engine = ChatEngine(
                get("provider"),
                get("models")[conversation.model],
                get("persona"),
                retriever=retriever() if conversation.rag else None,
                # 이 서버는 점순이만 상대한다. 서양 글자가 든 답과, 제 집을 "점순네"라고 남의 집처럼 부른 답은 내보내지 않는다.
                reply_check=check_jeomsun,
            )
            # 서버를 껐다 켠 뒤에도 대화를 이어 가도록 저장된 기록을 엔진에 되돌려 넣는다.
            engine.history = store.messages(conversation.id)
            engines[conversation.id] = engine
        return conversation, engines[conversation.id]

    @app.get("/", response_class=HTMLResponse)
    def chat_page() -> str:
        # 내 컴퓨터에서 띄워 써 보는 화면이다. 인증이 없으니 이 서버를 그대로 인터넷에 내놓으면 안 된다.
        # 요청마다 파일을 읽는다. 화면을 고치고 새로 고침만 하면 보이게 하려는 것이다(혼자 쓰는 서버라 느려질 일이 없다).
        return CHAT_PAGE.read_text(encoding="utf-8")

    # 채팅 화면이 쓰는 글꼴 파일을 내준다. 밖(CDN)에서 받아 오지 않으려고 저장소에 같이 둔다.
    app.mount("/static", StaticFiles(directory=CHAT_PAGE.with_name("static")), name="static")

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/chat")
    def chat(request: ChatRequest) -> ChatReply:
        conversation, engine = engine_for(request)
        response = engine.reply(request.message)
        get("store").add_turn(conversation.id, request.message, response, engine.last_discarded)
        return ChatReply(
            conversation_id=conversation.id,
            reply=response.text,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            elapsed_sec=response.elapsed_sec,
        )

    @app.post("/chat/stream")
    def chat_stream(request: ChatRequest) -> StreamingResponse:
        """답을 SSE(Server-Sent Events)로 흘려보낸다.

        이벤트는 네 가지다. start(대화 번호) → text(글자 조각)가 여러 번 → done(토큰 수와 시간).
        답이 검사에 걸리면 중간에 retract가 온다. 화면은 그때까지 받은 text를 지우고 "입력 중"으로 바꾼다.
        retract 뒤에는 새 답의 text가 처음부터 다시 온다. done의 토큰 수에는 버린 답의 몫이 들어 있지 않다.
        """
        conversation, engine = engine_for(request)

        def events() -> Iterator[str]:
            yield _sse({"type": "start", "conversation_id": conversation.id})
            for piece in engine.reply_stream(request.message):
                if isinstance(piece, LLMResponse):
                    get("store").add_turn(conversation.id, request.message, piece, engine.last_discarded)
                    yield _sse(
                        {
                            "type": "done",
                            "input_tokens": piece.input_tokens,
                            "output_tokens": piece.output_tokens,
                            "elapsed_sec": piece.elapsed_sec,
                        }
                    )
                elif isinstance(piece, Retract):
                    yield _sse({"type": "retract"})
                else:
                    yield _sse({"type": "text", "text": piece})

        return StreamingResponse(events(), media_type="text/event-stream")

    return app


def _sse(data: dict) -> str:
    # SSE는 "data: 내용" 한 줄과 빈 줄 하나가 이벤트 하나다. 내용은 JSON으로 통일한다.
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


app = create_app()
