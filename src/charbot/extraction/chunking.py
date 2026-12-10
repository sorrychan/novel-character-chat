"""문단으로 정리된 텍스트를 청크로 묶는다.

문장 중간에서 끊기면 LLM이 앞뒤 맥락을 잃으므로 문단 경계에서만 자른다.
"""
from pathlib import Path

from pydantic import BaseModel

# 용도별 기본 설정. 영어 원문 기준 단어 수다(한국어는 어절당 토큰이 더 많아 따로 잡아야 한다).
# 추출용은 장면 전체를 봐야 성격·관계가 드러나므로 크게,
# 검색용은 질문과 관련된 구절만 집어 와야 하므로 작게 잡는다.
EXTRACT = {"target_words": 1500, "overlap_paras": 0}
# 한국어 추출용(2026-12-09, 「마인」). 「마인」은 어절 하나가 4.6토큰쯤이라 600어절이 원문 약 2,750토큰이다.
# 홈즈의 1,500단어(약 2,000토큰)보다 조금 크게 잡았다. 청크가 작을수록 호출마다 붙는 스키마와 사건 3개가 되풀이돼 비용이 는다
# (450어절이면 175개, 600어절이면 133개. 장을 서른으로 다시 가른 뒤로는 134개). 근거 있는 값은 아니고 시험 실행 3개의 출력 크기를 보고 다시 정한다.
EXTRACT_KO = {"target_words": 600, "overlap_paras": 0}
RETRIEVAL = {"target_words": 250, "overlap_paras": 1}
# 한국어 검색용. 250어절로 자르면 「동백꽃」 전체(1,802어절)가 7조각뿐이라 임시로 100어절을 쓴다(30조각).
# 근거 있는 값이 아니다. 청크 크기 실험에서 다시 정한다.
RETRIEVAL_KO = {"target_words": 100, "overlap_paras": 1}


class Chunk(BaseModel):
    """청크 하나. 문단 번호를 남기는 이유는 추출 근거를 원문에서 다시 찾기 위해서다."""

    source: str      # 어느 파일에서 왔는지 (예: "01_scandal_in_bohemia")
    index: int       # 그 파일 안에서 몇 번째 청크인지 (0부터)
    para_start: int  # 첫 문단 번호 (0부터)
    para_end: int    # 마지막 문단 번호 (포함)
    text: str

    @property
    def word_count(self) -> int:
        return len(self.text.split())


def load_paragraphs(path: str | Path) -> tuple[str, list[str]]:
    """processed 파일을 읽어 (제목, 문단 목록)으로 돌려준다. 첫 블록이 제목이다."""
    blocks = [b.strip() for b in Path(path).read_text(encoding="utf-8").split("\n\n")]
    title, *paragraphs = [b for b in blocks if b]
    return title, paragraphs


def chunk_paragraphs(
    source: str,
    paragraphs: list[str],
    target_words: int,
    overlap_paras: int = 0,
) -> list[Chunk]:
    """문단을 순서대로 담다가 target_words를 넘기 직전에 끊는다."""
    chunks: list[Chunk] = []
    start = 0
    fresh = 0  # 아직 어느 청크에도 담기지 않은 첫 문단
    while start < len(paragraphs):
        end = start
        words = 0
        while end < len(paragraphs):
            n = len(paragraphs[end].split())
            # 새 문단을 하나는 담은 뒤에만 끊는다. 안 그러면 겹침 문단만 든 중복 청크가 생긴다.
            if end > fresh and words + n > target_words:
                break
            words += n
            end += 1
        chunks.append(
            Chunk(
                source=source,
                index=len(chunks),
                para_start=start,
                para_end=end - 1,
                text="\n\n".join(paragraphs[start:end]),
            )
        )
        if end >= len(paragraphs):
            break
        fresh = end
        # 겹침만큼 뒤로 물러나서 시작하되, 제자리에 맴돌지 않게 최소 한 문단은 전진한다.
        start = max(end - overlap_paras, start + 1)
    return chunks
