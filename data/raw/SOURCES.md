# 원문 출처

`data/raw/`의 파일만 원문으로 쓴다. 파일을 추가할 때마다 한 줄씩 적는다.

| 파일 | 작품 | 작가 | 작가 사망 연도 | 출처 URL | 받은 날짜 | 비고 |
|---|---|---|---|---|---|---|
| `sherlock_adventures_pg1661.txt` | The Adventures of Sherlock Holmes (단편 12편) | Arthur Conan Doyle | 1930 | https://www.gutenberg.org/ebooks/1661 | 2026-12-01 | Project Gutenberg 머리말·꼬리말을 뺀 본문. UTF-8(BOM), CRLF 줄바꿈 |
| `dongbaekkot.txt` | 동백꽃 | 김유정 | 1937 | https://gongu.copyright.or.kr/gongu/wrt/wrt/view.do?wrtSn=9000397&menuNo=200026 | 2026-12-01 | 한국저작권위원회 공유마당 만료저작물(자유이용 만료). 출전 『조광』 7호(1936.5). 첫 줄 제목과 끝 줄 출전 표기는 본문이 아님. 단어 중간 줄바꿈, CRLF 줄바꿈 |
| `main/main_01.txt` (저장소에 올리지 않는다) | 마인 (1) | 김내성 | 1957 | https://gongu.copyright.or.kr/gongu/wrt/wrt/view.do?wrtSn=9032174&menuNo=200026 | 2026-12-09 | 한국저작권위원회 공유마당 만료저작물(자유이용 만료). 두 편으로 나뉜 것 중 첫 편이고 "<계속>"으로 끝난다(장 8개). 원문 파일은 `.gitignore`에 넣었다: 한국에서는 보호기간이 끝났지만 미국에서는 발표(1939) 후 95년까지 보호될 수 있다. 받는 방법: 위 주소에서 본문을 텍스트로 내려받아 `data/raw/main/main_01.txt`로 둔다. UTF-8(BOM), CRLF 줄바꿈 |
| `main/main_02.txt` (저장소에 올리지 않는다) | 마인 (2) | 김내성 | 1957 | https://gongu.copyright.or.kr/gongu/wrt/wrt/view.do?wrtSn=9032175&menuNo=200019 | 2026-12-09 | 위와 같은 공유마당 판의 둘째 편이고 "<끝>"으로 끝난다(장 16개). 장 제목이 본문 첫 문장 앞에 붙어 있어서, 어느 것이 장 제목인지는 `data/annotations/main_chapters.tsv`에 적었다. UTF-8, CRLF 줄바꿈 |
