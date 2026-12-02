"""「동백꽃」 원문을 문단 하나가 한 줄인 형태로 정리한다.

받은 원문은 화면 폭에 맞춰 줄이 잘려 있고, 단어 중간에서도 끊긴다.
끊긴 자리를 붙여야 하는지 띄어야 하는지는 파일만 봐서는 알 수 없어서,
자리마다 내린 판단을 data/annotations/dongbaekkot_joins.tsv에 적어 두고 여기서는 그대로 따른다.
원문 파일(data/raw)은 고치지 않는다.

실행: uv run python scripts/clean_dongbaekkot.py
"""
import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/dongbaekkot.txt"
JOINS = ROOT / "data/annotations/dongbaekkot_joins.tsv"
OUT = ROOT / "data/processed/dongbaekkot/01_dongbaekkot.txt"
# 이은 자리를 앞뒤 문맥과 함께 보여 주는 검토용 파일. 붙임/띄움은 뜻이 통하는지로 확인해야 해서 만든다.
REVIEW = ROOT / "data/processed/dongbaekkot/joins_review.txt"

# 이 폭 이상이면 "화면 끝에서 잘린 줄", 그보다 짧으면 "문단이 끝난 줄"로 본다.
# 원문에서 잘린 줄의 폭은 81~88, 문단 끝 줄은 79 이하였다(2026-12-02 확인).
WRAP_WIDTH = 80


def display_width(line: str) -> int:
    """한글은 2칸, 영문·숫자·공백·문장부호는 1칸으로 센 화면 폭."""
    return sum(2 if ord(ch) > 0x1100 else 1 for ch in line)


def is_wrapped(line: str) -> bool:
    # 끝에 공백이 남은 줄은 폭이 넓어도 문단 끝이었다(대사 앞뒤 줄에서 확인).
    return line == line.rstrip() and display_width(line) >= WRAP_WIDTH


def main() -> None:
    lines = RAW.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n")
    title, body = lines[0], lines[1:]
    # 끝의 빈 줄과 출전 표기는 본문이 아니다.
    while body and (not body[-1].strip() or body[-1].startswith("출전:")):
        body.pop()

    with JOINS.open(encoding="utf-8", newline="") as f:
        joins = {int(row["line"]): row for row in csv.DictReader(f, delimiter="\t")}

    paragraphs: list[str] = []
    current = ""
    joined_at: list[tuple[dict, int, int]] = []  # (tsv 행, 문단 번호, 문단 안에서 이은 위치)
    for offset, line in enumerate(body):
        line_no = offset + 2  # 원문 파일의 줄 번호(제목이 1번 줄)
        is_last = offset == len(body) - 1
        current += line.rstrip()
        if is_last or not is_wrapped(line):
            paragraphs.append(current)
            current = ""
            continue

        row = joins.get(line_no)
        if row is None:
            raise SystemExit(f"{line_no}번 줄: 잇는 방법이 tsv에 없다")
        # 원문이나 tsv가 바뀌어 서로 다른 자리를 가리키게 되면 조용히 틀리지 않고 멈춘다.
        left, right = line.split()[-1], body[offset + 1].split()[0]
        if (row["left"], row["right"]) != (left, right):
            raise SystemExit(f"{line_no}번 줄: tsv({row['left']}|{row['right']})와 원문({left}|{right})이 다르다")
        joined_at.append((row, len(paragraphs), len(current)))
        if row["decision"] == "띄움":
            current += " "
        elif row["decision"] != "붙임":
            raise SystemExit(f"{line_no}번 줄: decision은 '붙임' 또는 '띄움'이어야 한다")

    # 공백 말고는 한 글자도 바뀌지 않았는지 확인한다.
    squeeze = lambda text: re.sub(r"\s+", "", text)
    if squeeze("".join(body)) != squeeze("".join(paragraphs)):
        raise SystemExit("정리 전후의 글자가 다르다")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n\n".join([title, *paragraphs]) + "\n", encoding="utf-8")
    review = [
        f"{row['line']}\t{row['decision']}\t{row['basis']}\t…{paragraphs[p][max(0, pos - 20):pos + 20]}…"
        for row, p, pos in joined_at
    ]
    REVIEW.write_text("\n".join(review) + "\n", encoding="utf-8")
    print(f"문단 {len(paragraphs)}개, 이은 자리 {len(joins)}곳 → {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
