"""Gutenberg #1661 원문을 단편 12편의 편별 파일로 나눈다."""
import re
import sys
from pathlib import Path

# 본문 제목: 줄 맨 앞 로마 숫자 + 전부 대문자 (목차는 들여쓰기·소문자라 걸리지 않음)
HEADING = re.compile(r"^([IVX]+)\. ([A-Z][A-Z’'\- ]+)$")

# 파일 이름을 제목에서 자동으로 만들지 않고 적어 둔다. 12편뿐이고, 이름이 눈에 보여야 찾기 쉽다.
WANTED = {
    "I": "01_scandal_in_bohemia",
    "II": "02_red_headed_league",
    "III": "03_case_of_identity",
    "IV": "04_boscombe_valley_mystery",
    "V": "05_five_orange_pips",
    "VI": "06_man_with_the_twisted_lip",
    "VII": "07_blue_carbuncle",
    "VIII": "08_speckled_band",
    "IX": "09_engineers_thumb",
    "X": "10_noble_bachelor",
    "XI": "11_beryl_coronet",
    "XII": "12_copper_beeches",
}


def main(src: str, out_dir: str) -> None:
    lines = Path(src).read_text(encoding="utf-8-sig").splitlines()
    heads = [
        (i, m.group(1), m.group(2))
        for i, line in enumerate(lines)
        if (m := HEADING.match(line))
    ]
    if len(heads) != 12:
        sys.exit(f"제목을 12개 찾아야 하는데 {len(heads)}개 찾음: {heads}")

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    for n, (start, roman, title) in enumerate(heads):
        if roman not in WANTED:
            continue
        end = heads[n + 1][0] if n + 1 < len(heads) else len(lines)
        body = "\n".join(lines[start + 1 : end])
        # 70자 강제 줄바꿈을 풀어 문단 하나를 한 줄로 만든다
        paragraphs = [" ".join(p.split()) for p in re.split(r"\n\s*\n", body)]
        paragraphs = [p for p in paragraphs if p]
        path = out / f"{WANTED[roman]}.txt"
        path.write_text(title + "\n\n" + "\n\n".join(paragraphs) + "\n", encoding="utf-8")
        print(f"{path}  문단 {len(paragraphs)}개, 단어 {sum(len(p.split()) for p in paragraphs)}개")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])