"""청크 하나를 LLM에 보내 추출 결과를 받는다."""
from pydantic import ValidationError

from charbot.extraction.chunking import Chunk
from charbot.extraction.prompts import SYSTEM, build_user_prompt
from charbot.extraction.schemas import ExtractionResult
from charbot.providers import LLMResponse, Message, Provider


class ExtractionError(Exception):
    """LLM 응답을 추출 결과로 쓸 수 없을 때. 원인을 볼 수 있게 원본 응답을 함께 들고 있다."""

    def __init__(self, reason: str, raw: str) -> None:
        super().__init__(reason)
        self.raw = raw


def number_paragraphs(chunk: Chunk) -> str:
    """문단마다 [번호]를 붙인다. LLM이 근거의 문단 번호를 세지 않고 읽어서 적게 하려고."""
    paragraphs = chunk.text.split("\n\n")
    return "\n\n".join(f"[{chunk.para_start + i}] {p}" for i, p in enumerate(paragraphs))


def parse_result(raw: str) -> ExtractionResult:
    """응답 텍스트를 검증된 추출 결과로 바꾼다. 실패하면 삼키지 않고 원본과 함께 올린다."""
    # JSON만 달라고 해도 앞뒤에 ```json 같은 표시나 한마디가 붙을 때가 있어서
    # 첫 '{'부터 마지막 '}'까지만 잘라 본다. 내용은 건드리지 않는다.
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        raise ExtractionError("응답에 JSON 객체가 없다", raw)
    try:
        return ExtractionResult.model_validate_json(raw[start : end + 1])
    except ValidationError as error:
        raise ExtractionError(f"스키마 검증 실패:\n{error}", raw) from error


def request_extraction(
    provider: Provider,
    model: str,
    title: str,
    chunk: Chunk,
    max_tokens: int,
    focus: list[str] | None = None,
    focus_note: str = "",
) -> LLMResponse:
    """LLM 호출만 한다. 파싱과 나눠 둔 이유: 응답을 저장해 두면 파싱을 고쳐도 다시 부를 필요가 없다."""
    return provider.generate(
        model=model,
        system=SYSTEM,
        messages=[Message(role="user", content=build_user_prompt(title, number_paragraphs(chunk), focus, focus_note))],
        max_tokens=max_tokens,
    )
