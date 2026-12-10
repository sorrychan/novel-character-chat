"""「마인」 원문을 장마다 파일 하나, 문단 하나가 한 블록인 형태로 정리한다.

받은 원문(공유마당)은 두 편으로 나뉘어 있고, 한 편 안에 장이 여럿 들어 있다. 줄 하나가 문단 하나다.
「동백꽃」과 달리 화면 폭에서 잘린 줄이 없어서 줄을 잇는 판단은 필요 없다(2026-12-09에 첫 편으로 확인:
1,343줄 중 문장 부호 없이 끝나는 132줄은 모두 "…하면서"처럼 다음 줄의 대사로 넘어가는 지문이었다).

여기서 하는 일은 셋뿐이다. 장 제목에서 파일을 가르고, 편 끝의 "<계속>", "<끝>" 표시를 빼고, 줄 앞뒤의 공백을 뗀다.
낱말 중간이 띄어진 곳("이 선배", "유 불란")은 디지털로 옮길 때 생긴 것으로 보이지만 고치지 않는다.
어디가 잘못 띄어진 것인지 원문만 보고는 다 가릴 수 없고, 원문을 손대지 않는 것이 규칙이다.
원문 파일(data/raw/main)은 저장소에 올리지 않고, 고치지도 않는다.

장 제목은 정규식으로 찾지 않고 data/annotations/main_chapters.tsv에 적어 둔 것을 따른다(2026-12-09).
처음에는 "한자로 시작하고 꺾쇠로 끝나는 짧은 줄"을 정규식으로 잡았는데 두 번 틀렸다.
- 첫 편: 여덟 장 중 둘을 놓쳤다. 음이 둘인 한자(복수귀의 "복", 유불란의 "유")는 호환용 구역(U+F900~)에 들어 있어 보통 한자 구역만 봐서는 안 잡힌다.
- 둘째 편: 제목이 따로 선 줄이 아니라 본문 첫 문장 앞에 붙어 있고("第一次[제일차]의 慘劇[ 참극] 무대는 다시…"),
  한글로 시작하는 제목("새로운 展望[ 전망]")과 줄 중간에 든 제목("… 피 ─ 터 呉相相[ 오상억] 의 歸京[ 귀 경] 『 황 세민이…")도 있다.
  신문 기사 안의 작은 제목("(謎一不可能事〓解答[…])")처럼 모양은 같지만 장 제목이 아닌 것도 있다.
그래서 「동백꽃」의 줄 잇기처럼, 어느 것이 장 제목인지는 사람이 읽을 수 있는 표에 적고 스크립트는 그대로 따르게 했다.
표의 제목이 원문에 차례대로 다 있지 않으면 멈춘다.

표를 만들 때도 두 번 더 틀렸고, 추출과 병합을 다 돌린 뒤에야 알았다(2026-12-10).
- 장 제목 일곱을 놓쳐 서른 장을 스물넷으로 갈랐다. 읽기를 꺾쇠가 아니라 둥근 괄호에 넣은 제목("大空(대공)의 惡魔( 악마)"),
  한자로 시작하지 않는 제목("「로미오」와 「 쥴리엣 」", "제사차[第四次]의 참극"), 줄 가운데에 든 제목("罪惡( 죄악) 의 실마리")이었다.
  위키문헌 「마인」의 차례(29장)와 맞춰 보고 찾았다. 위키문헌에는 "魔術師" 장이 따로 없고 둘째 장에 들어 있다. 우리는 받은 파일을 따른다.
- 둘째 편에 다른 작품의 글이 끼어 있다. "새로운 幻影[ 환영]"이라는 제목과 그 뒤 134문단은 「마인」이 아니라
  같은 작가의 「백조의 곡」의 한 장이다(위키문헌 「백조의 곡」의 같은 제목 장과 앞부분이 일치한다). 병합된 사건 목록에
  처음 보는 인물(영훈, 은주)이 나와서 알았다. 표의 work 칸에 어느 작품인지 적고, 「마인」이 아닌 대목은 파일로 쓰지 않는다.
  끼어든 자리에서 「마인」의 글이 빠졌는지는 알 수 없다. 위키문헌 「마인」도 같은 글이 같은 자리에 끼어 있어 견줄 판이 없다.

실행: uv run python scripts/clean_main.py
"""
import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw/main"
CHAPTERS = ROOT / "data/annotations/main_chapters.tsv"
OUT = ROOT / "data/processed/main"

# 편이 끝나는 자리의 표시. 본문이 아니다. 따로 선 줄일 때도 있고 마지막 문단 끝에 붙어 있을 때도 있다.
END_MARKS = ("<계속>", "<끝>")


def split_file(name: str, text: str, headings: list[tuple[str, str]]) -> tuple[list[tuple[str, list[str]]], int]:
    """편 하나를 (제목, 문단들)의 목록으로 가른다. 뺀 표시의 수도 돌려준다.

    headings: (제목, 어디에 있는지)를 원문에 나오는 차례대로. 어디는 "줄 처음"이거나 "줄 가운데"다.
    줄 처음에 있는 것만 제목으로 치는 것이 기본이다. 본문이 장 제목과 같은 말을 먼저 꺼내는 곳이 있어서다
    ("…(葬送行進曲[장송행진곡])」를 쳐야한다"가 그 장보다 앞에 나온다. 처음에 줄 어디에 있든 제목으로 쳤다가
    넷째 장과 다섯째 장의 경계가 열일곱 문단 앞으로 당겨졌다).
    """
    chapters: list[tuple[str, list[str]]] = []
    waiting = list(headings)
    dropped = 0
    for line in (raw.strip() for raw in text.replace("\r\n", "\n").split("\n")):
        for mark in END_MARKS:
            if line.endswith(mark):
                line, dropped = line[: -len(mark)].strip(), dropped + 1
        heading, where = waiting[0] if waiting else ("", "")
        if heading and (line.startswith(heading) or (where == "줄 가운데" and heading in line)):
            # 제목 앞에 글이 있으면 앞 장의 마지막 문단이고, 뒤에 글이 있으면 새 장의 첫 문단이다.
            before, after = (part.strip() for part in line.split(heading, 1))
            if before:
                if not chapters:
                    raise SystemExit(f"{name}: 첫 장 제목 앞에 글이 있다: {before[:40]!r}")
                chapters[-1][1].append(before)
            chapters.append((waiting.pop(0)[0], [after] if after else []))
        elif line:
            if not chapters:
                raise SystemExit(f"{name}: 첫 줄이 장 제목이 아니다: {line[:40]!r}")
            chapters[-1][1].append(line)
    if waiting:
        raise SystemExit(f"{name}: 표의 제목을 원문에서 차례대로 찾지 못했다: {waiting[0][0]!r}")
    return chapters, dropped


def main() -> None:
    with CHAPTERS.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))

    chapters: list[tuple[str, list[str]]] = []  # 편이 바뀌어도 장 번호는 이어진다
    for raw in sorted(RAW.glob("main_*.txt")):
        text = raw.read_text(encoding="utf-8-sig")
        headings = [(row["heading"], row["where"]) for row in rows if row["file"] == raw.name]
        found, dropped = split_file(raw.name, text, headings)
        # 공백과 뺀 표시 말고는 한 글자도 바뀌지 않았는지 확인한다.
        squeeze = lambda t: re.sub(r"\s+", "", t)
        before = squeeze(text)
        for mark in END_MARKS:
            before = before.replace(mark, "")
        if before != squeeze("".join(h + "".join(ps) for h, ps in found)):
            raise SystemExit(f"{raw.name}: 정리 전후의 글자가 다르다")
        print(f"{raw.name}: 장 {len(found)}개, 뺀 표시 {dropped}개")
        chapters += found

    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("[0-9]*.txt"):
        old.unlink()  # 장을 더 찾아 다시 돌릴 때 장 번호가 밀려 옛 파일이 남는 일이 없게 한다
    number = total = count = 0
    for (heading, paragraphs), row in zip(chapters, rows, strict=True):
        if not paragraphs:
            raise SystemExit(f"{heading}: 본문이 없는 장이다(제목을 잘못 짚었을 수 있다)")
        size = sum(map(len, paragraphs))
        if row["work"] != "마인":
            # 다른 작품의 글이 끼어든 대목이다. 파일로 쓰지 않아서 추출에도 검색에도 들어가지 않는다.
            print(f"  (뺌) {row['name']}: 「{row['work']}」의 글이다. 문단 {len(paragraphs)}개, {size:,}자")
            continue
        number, total, count = number + 1, total + size, count + len(paragraphs)
        # 파일 이름에 쓸 한글 제목은 표에 적었다. 제목에서 자동으로 만들면 "의 오변호사의추리"처럼 어긋나는 것이 있다.
        path = OUT / f"{number:02d}_{row['name'].replace(' ', '_')}.txt"
        path.write_text("\n\n".join([heading, *paragraphs]) + "\n", encoding="utf-8")
        print(f"  {path.name}: 문단 {len(paragraphs)}개, {size:,}자")
    print(f"장 {number}개, 문단 {count}개, {total:,}자 → {OUT.relative_to(ROOT)}")

if __name__ == "__main__":
    main()
