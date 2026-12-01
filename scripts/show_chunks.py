"""청크가 어떻게 나뉘는지 편별로 요약해서 보여준다.

사용: uv run python scripts/show_chunks.py data/processed/sherlock
"""
import sys
from pathlib import Path

from charbot.extraction.chunking import EXTRACT, RETRIEVAL, chunk_paragraphs, load_paragraphs

for path in sorted(Path(sys.argv[1]).glob("*.txt")):
    _, paragraphs = load_paragraphs(path)
    print(f"== {path.stem} (문단 {len(paragraphs)}개)")
    for name, cfg in (("추출용", EXTRACT), ("검색용", RETRIEVAL)):
        chunks = chunk_paragraphs(path.stem, paragraphs, **cfg)
        sizes = [c.word_count for c in chunks]
        print(f"  {name}: {len(chunks)}개, 단어 최소 {min(sizes)} / 평균 {sum(sizes) // len(sizes)} / 최대 {max(sizes)}")
