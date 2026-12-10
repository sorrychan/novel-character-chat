"""청크별 추출 결과를 작품 하나의 기록으로 합친다(홈즈 12편은 76개, 「마인」은 133개).

실행
  uv run python scripts/merge_extraction.py --dry-run                 # 무엇을 몇 번 부를지만 본다(API를 부르지 않는다)
  uv run python scripts/merge_extraction.py                           # 홈즈를 큰 모델로 합친다
  uv run python scripts/merge_extraction.py --work main --dry-run     # 「마인」

- 묶음(예: "Holmes의 성격")마다 LLM 호출 1번이다. 응답은 저장하고, 다시 실행하면 저장된 것은 건너뛴다.
- 근거 구절은 LLM이 쓰지 않는다. LLM이 고른 번호를 따라 원래 구절을 그대로 붙인다.

「마인」을 더하면서 달라진 것(2026-12-10)
- 같은 사람이 여러 이름으로 나온다(유불란이 이선배, 김수일로. 주은몽이 은몽, 공작부인으로).
  어느 이름이 누구인지는 data/annotations/main_aliases.tsv에 원문 문단과 함께 적고, 그 문단에 두 이름이 실제로 있을 때만 묶는다.
  추출할 때 모델에게 알려 주지 않은 까닭은 prompts.FOCUS_NOTES에 적었다.
- 표기만 다른 인용은 버리지 않고 원문 글자로 되돌린다(evidence.locate_quote).
- 기록을 저장소에 올리는 characters.json이 아니라 data/processed/main 아래에 쓴다. 기록에는 원문 구절이 수백 개 들어가고,
  이 작품의 원문은 저장소에 올리지 않기로 했기 때문이다.
"""
import argparse
import csv
import json
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from charbot.config import get_settings
from charbot.extraction.chunking import load_paragraphs
from charbot.extraction.evidence import check_evidence, locate_quote
from charbot.extraction.extractor import ExtractionError, parse_result
from charbot.extraction.merge import (
    Item, SourcedEvidence, build_facts, pick_quotes, request_consolidation, request_selection,
)
from charbot.extraction.prompts import MERGE_GUIDES, PROMPT_VERSION
from charbot.extraction.schemas import ExtractionResult
from charbot.pricing import cost_usd
from charbot.providers import AnthropicProvider, LLMResponse

ROOT = Path(__file__).resolve().parents[1]
PROCESSED = ROOT / "data/processed"
CATEGORY_LABEL = {"appearance": "외형", "personality": "성격", "speech_style": "말투", "inner_feelings": "속마음"}

# 작품마다 다른 것. limits는 인물마다 남길 서술 수이고, 페르소나 한 장에 들어갈 분량으로 잡은 값이다(실험으로 정한 것은 아니다).
WORKS = {
    "sherlock": {
        "book": "The Adventures of Sherlock Holmes",
        "language": "English",  # 홈즈의 메인 평가가 영어라서 합친 서술은 영어로 받는다. 청크별 서술은 대부분 한국어로 나왔다.
        "unit": "편",
        "limits": {
            "Sherlock Holmes": {"appearance": 6, "personality": 12, "speech_style": 10, "inner_feelings": 6, "speech": 15},
            "Dr. Watson": {"appearance": 3, "personality": 6, "speech_style": 5, "inner_feelings": 4, "speech": 6},
        },
        "aliases": None,
        "out": PROCESSED / "characters.json",
    },
    "main": {
        "book": "마인",
        "language": "한국어",
        "unit": "장",
        "limits": {"유불란": {"appearance": 6, "personality": 12, "speech_style": 10, "inner_feelings": 6, "speech": 15}},
        "aliases": ROOT / "data/annotations/main_aliases.tsv",
        "out": PROCESSED / "main/characters.json",
    },
}


def squeeze(text: str) -> str:
    """「마인」 원문은 낱말 중간이 띄어진 곳이 많아 이름도 '임 경부', '유불 란'으로 갈라져 나온다. 공백을 빼고 견준다."""
    return "".join(text.split())


def load_aliases(path: Path, paragraphs: dict[str, list[str]]) -> dict[str, str]:
    """다른 이름 → 대표 이름. 표에 적힌 문단에 두 이름이 다 있지 않으면 멈춘다(근거 없이 사람을 묶지 않는다)."""
    aliases: dict[str, str] = {}
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            paragraph = squeeze(paragraphs[row["source"]][int(row["para"])])
            if row["alias"] not in paragraph or row["name"] not in paragraph:
                raise SystemExit(f"{path.name}: {row['source']} {row['para']}문단에 {row['alias']!r}와 {row['name']!r}가 같이 있지 않다")
            aliases[row["alias"]] = row["name"]
    return aliases


def collect(work: dict, corpus: Path, extracted: Path) -> tuple[dict, dict[str, list[str]]]:
    """저장된 청크별 결과를 읽어 묶음별로 모은다. 원문 대조에 실패한 근거는 여기서 뺀다."""
    limits = work["limits"]
    paragraphs = {p.stem: load_paragraphs(p)[1] for p in sorted(corpus.glob("[0-9]*.txt"))}
    aliases = load_aliases(work["aliases"], paragraphs) if work["aliases"] else None

    def canonical(name: str) -> str:
        if aliases is not None:
            return aliases.get(squeeze(name), squeeze(name))
        # 'Holmes', 'Mr. Sherlock Holmes'처럼 청크마다 조금씩 다르게 적힌 이름을 하나로 모은다.
        for full in limits:
            if full.split()[-1] in name:
                return full
        return name.strip()

    data = {
        "facts": defaultdict(list),      # (인물, 범주) → [Item]
        "speech": defaultdict(list),     # 인물 → [SourcedEvidence]
        "relations": defaultdict(list),  # (인물, 상대) → [Item]
        "relation_stories": defaultdict(set),
        "aliases": defaultdict(set),
        "world": [],
        "events": defaultdict(list),     # 편(장) → [Item]
        "participants": defaultdict(Counter),
        "dropped_evidence": 0,
        "respelled_evidence": 0,
        "unreadable": [],
    }
    for path in sorted(extracted.glob("*.json")):
        story = path.stem.rsplit("_", 1)[0]
        try:
            result = parse_result(LLMResponse.model_validate_json(path.read_text(encoding="utf-8")).text)
        except ExtractionError:
            data["unreadable"].append(path.name)  # 검증에 실패한 청크는 고쳐 읽지 않고 빼고, 뺐다는 것을 보여 준다
            continue
        bad = {(p.quote, p.para) for p in check_evidence(result, paragraphs[story])}
        if aliases is None:
            data["dropped_evidence"] += len(bad)

        def sourced(evidence) -> list[SourcedEvidence]:
            kept: list[SourcedEvidence] = []
            for e in evidence:
                quote: str | None = e.quote
                if aliases is None:
                    # 홈즈: 처음 만든 방식 그대로 둔다. 바꾸면 서술 번호가 밀려 저장해 둔 병합 응답과 어긋난다.
                    quote = None if (e.quote, e.para) in bad else e.quote
                else:
                    quote = locate_quote(e.quote, paragraphs[story][e.para]) if e.para < len(paragraphs[story]) else None
                    data["respelled_evidence"] += quote is not None and quote != e.quote
                if quote is None:
                    data["dropped_evidence"] += aliases is not None  # 홈즈는 아래에서 청크마다 센다(예전과 같은 숫자가 나오게)
                else:
                    kept.append(SourcedEvidence(quote=quote, para=e.para, source=story))
            return kept

        def add(bucket: list, text: str, basis: str, evidence) -> None:
            kept = sourced(evidence)
            if kept:  # 근거가 하나도 안 남은 서술은 버린다
                bucket.append(Item(text=text, basis=basis, evidence=kept))

        for c in result.characters:
            who = canonical(c.name)
            if who not in limits:
                continue
            # 다른 이름으로 나올 때의 서술에는 꼬리표를 단다. 변장했을 때의 말과 행동이 평소 것과 섞이지 않게 한다.
            other_name = aliases is not None and squeeze(c.name) != who
            tag = f"[{squeeze(c.name)}라는 이름으로 나올 때] " if other_name else ""
            if aliases is None:
                # 별칭에는 'he', 'my friend', 'we' 같은 말도 섞여 나왔다. 성이 들어간 것만 남긴다.
                data["aliases"][who] |= {a for a in [c.name, *c.aliases] if who.split()[-1] in a and a != who}
            elif other_name:
                data["aliases"][who].add(squeeze(c.name))
            else:
                # '산보객' 같은 한 번짜리 묘사가 섞여 나와서, 성으로 시작하는 것만 남긴다.
                data["aliases"][who] |= {squeeze(a) for a in c.aliases if squeeze(a).startswith(who[0]) and squeeze(a) != who}
            for category in CATEGORY_LABEL:
                for fact in getattr(c, category):
                    add(data["facts"][(who, category)], tag + fact.text, fact.basis, fact.evidence)
            if not other_name:  # 대사 예시는 말투의 본보기라서, 변장했을 때 한 말은 넣지 않는다
                data["speech"][who] += sourced(c.speech_examples)
            for rel in c.relationships:
                target = canonical(rel.target)
                if target == who:
                    continue  # '이선배와 김수일의 관계'처럼 자기 자신과의 관계로 뽑힌 것
                add(data["relations"][(who, target)], tag + rel.description.text, rel.description.basis, rel.description.evidence)
                data["relation_stories"][(who, target)].add(story)
        for fact in result.world:
            add(data["world"], fact.text, fact.basis, fact.evidence)
        for event in result.events:
            add(data["events"][story], event.summary, "사실", event.evidence)
            data["participants"][story].update(canonical(p) for p in event.participants)
    return data, paragraphs


def plan(data: dict, work: dict, guides: dict[str, str]) -> list[dict]:
    """LLM에 맡길 묶음 목록. 묶음 하나가 호출 하나다."""
    jobs: list[dict] = []
    unit = work["unit"]
    for who, limits in work["limits"].items():
        short = who.split()[-1].lower()
        for category, label in CATEGORY_LABEL.items():
            items = data["facts"][(who, category)]
            if items:
                jobs.append({"key": f"{short}_{category}", "kind": "facts", "label": f"{who}의 {label}",
                             "items": items, "max": limits[category], "guide": guides["facts"]})
        jobs.append({"key": f"{short}_speech", "kind": "speech", "label": who,
                     "quotes": data["speech"][who], "max": limits["speech"]})
        for (owner, target), items in sorted(data["relations"].items()):
            stories = len(data["relation_stories"][(owner, target)])
            if owner == who and stories >= 2:  # 한 편에만 나오는 의뢰인·범인과의 관계는 페르소나에 넣지 않는다
                jobs.append({"key": f"{short}_rel_{target.split()[-1].lower()}", "kind": "relation", "target": target,
                             "owner": who, "label": f"{who}와(과) {target}의 관계({who} 쪽에서 본 것)",
                             "items": items, "max": 4 if stories >= 6 else 1, "guide": guides["facts"]})
    jobs.append({"key": "world", "kind": "world", "label": f"{work['book']}의 세계", "items": data["world"], "max": 12, "guide": guides["world"]})
    for story, items in sorted(data["events"].items()):
        jobs.append({"key": f"events_{story}", "kind": "events", "story": story, "label": f"{story} {unit}의 사건",
                     "items": items, "max": 2, "guide": guides["events"]})
    return jobs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--work", choices=list(WORKS), default="sherlock")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    work = WORKS[args.work]
    corpus = PROCESSED / args.work
    merged_dir = corpus / "merge_v1_large"
    data, paragraphs = collect(work, corpus, corpus / f"extraction_{PROMPT_VERSION}-focus_large")
    jobs = plan(data, work, MERGE_GUIDES[args.work])
    merged_dir.mkdir(exist_ok=True)
    todo = [j for j in jobs if not (merged_dir / f"{j['key']}.json").exists()]
    print(f"원문 대조에 실패해 뺀 근거 {data['dropped_evidence']}개, 표기만 달라 원문 글자로 되돌린 근거 {data['respelled_evidence']}개")
    if data["unreadable"]:
        print(f"검증에 실패해 뺀 청크: {', '.join(data['unreadable'])}")
    print(f"묶음 {len(jobs)}개 중 저장된 것 {len(jobs) - len(todo)}개, 이번에 부를 것 {len(todo)}개")
    for j in jobs:
        size = len(j.get("items") or j.get("quotes"))
        print(f"  {j['key']}: {size}개 → {j['max']}개 이하")
    if args.dry_run:
        return

    model = get_settings().model_large
    provider = AnthropicProvider() if todo else None

    def run(job: dict) -> None:
        if job["kind"] == "speech":
            response = request_selection(provider, model, job["label"], job["quotes"], job["max"])
        else:
            response = request_consolidation(provider, model, job["label"], job["items"], job["max"], work["language"], job["guide"])
        (merged_dir / f"{job['key']}.json").write_text(response.model_dump_json(indent=2), encoding="utf-8")
        print(f"  받음: {job['key']} (입력 {response.input_tokens} 출력 {response.output_tokens} {response.elapsed_sec}초)")

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(run, todo))

    # 저장된 응답으로 기록을 조립한다. 여기부터는 API를 부르지 않는다.
    names = list(work["limits"])
    characters = {who: {"name": who, "aliases": sorted(data["aliases"][who]), "relationships": []} for who in names}
    world: list[dict] = []
    events: list[dict] = []
    tokens_in = tokens_out = 0
    for job in jobs:
        response = LLMResponse.model_validate_json((merged_dir / f"{job['key']}.json").read_text(encoding="utf-8"))
        tokens_in += response.input_tokens
        tokens_out += response.output_tokens
        try:
            if job["kind"] == "speech":
                characters[job["label"]]["speech_examples"] = pick_quotes(response.text, job["quotes"])
                continue
            facts, notes = build_facts(response.text, job["items"])
        except ExtractionError as error:
            print(f"  검증 실패 {job['key']}: {str(error).splitlines()[0]} (이 파일을 지우고 다시 실행하면 그 묶음만 다시 한다)")
            continue
        for note in notes:
            print(f"  [{job['key']}] {note}")
        if job["kind"] == "facts":
            who = next(w for w in names if job["key"].startswith(w.split()[-1].lower()))
            characters[who][job["key"].split("_", 1)[1]] = facts
        elif job["kind"] == "relation":
            characters[job["owner"]]["relationships"] += [{"target": job["target"], "description": f} for f in facts]
        elif job["kind"] == "world":
            world = facts
        else:
            people = [name for name, _ in data["participants"][job["story"]].most_common(5)]
            events += [{"summary": f["text"], "participants": people, "evidence": f["evidence"], "source": job["story"]} for f in facts]

    record = {
        "title": work["book"], "model": model, "prompt_version": f"{PROMPT_VERSION}-focus+merge_v1",
        "characters": list(characters.values()), "world": world, "events": events,
    }
    merged = ExtractionResult.model_validate(record)  # 페르소나를 만드는 코드가 읽을 수 있는 모양인지 확인한다
    # 합친 기록의 근거가 전부 원문에 글자 그대로 있는지 마지막으로 한 번 더 본다.
    missing = sum(
        e["quote"] not in paragraphs[e["source"]][e["para"]]
        for c in record["characters"] for k in [*CATEGORY_LABEL] for f in c.get(k, []) for e in f["evidence"]
    )
    out = work["out"]
    works = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
    works[args.work] = record
    out.write_text(json.dumps(works, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print()
    for c in merged.characters:
        print(f"{c.name}: 외형 {len(c.appearance)}, 성격 {len(c.personality)}, 말투 {len(c.speech_style)}, "
              f"속마음 {len(c.inner_feelings)}, 대사 {len(c.speech_examples)}, 관계 {len(c.relationships)}")
    print(f"세계관 {len(merged.world)}개, 사건 {len(merged.events)}개, 원문에 없는 근거 {missing}개")
    print(f"토큰: 입력 {tokens_in:,} 출력 {tokens_out:,} → 약 ${cost_usd('large', tokens_in, tokens_out):.2f}")
    print(f"→ {out.relative_to(ROOT)} 의 '{args.work}'")


if __name__ == "__main__":
    main()
