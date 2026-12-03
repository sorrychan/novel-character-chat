"""홈즈 12편의 청크별 추출 결과(76개)를 작품 하나의 기록으로 합쳐 characters.json에 넣는다.

실행
  uv run python scripts/merge_extraction.py --dry-run     # 무엇을 몇 번 부를지만 본다(API를 부르지 않는다)
  uv run python scripts/merge_extraction.py               # 큰 모델로 합친다

- 묶음(예: "Holmes의 성격")마다 LLM 호출 1번이다. 응답은 저장하고, 다시 실행하면 저장된 것은 건너뛴다.
- 근거 구절은 LLM이 쓰지 않는다. LLM이 고른 번호를 따라 원래 구절을 그대로 붙인다.
"""
import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from charbot.config import get_settings
from charbot.extraction.chunking import load_paragraphs
from charbot.extraction.evidence import check_evidence
from charbot.extraction.extractor import ExtractionError, parse_result
from charbot.extraction.merge import (
    Item, SourcedEvidence, build_facts, pick_quotes, request_consolidation, request_selection,
)
from charbot.extraction.prompts import PROMPT_VERSION
from charbot.extraction.schemas import ExtractionResult
from charbot.pricing import cost_usd
from charbot.providers import AnthropicProvider, LLMResponse

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data/processed/sherlock"
EXTRACTED = CORPUS / f"extraction_{PROMPT_VERSION}-focus_large"
MERGED = CORPUS / "merge_v1_large"
OUT = ROOT / "data/processed/characters.json"
BOOK = "The Adventures of Sherlock Holmes"
LANGUAGE = "English"  # 홈즈의 메인 평가가 영어라서 합친 서술은 영어로 받는다. 청크별 서술은 대부분 한국어로 나왔다.

# 인물마다 남길 서술 수. 페르소나 한 장에 들어갈 분량으로 잡은 값이고, 실험으로 정한 것은 아니다.
LIMITS = {
    "Sherlock Holmes": {"appearance": 6, "personality": 12, "speech_style": 10, "inner_feelings": 6, "speech": 15},
    "Dr. Watson": {"appearance": 3, "personality": 6, "speech_style": 5, "inner_feelings": 4, "speech": 6},
}
CATEGORY_LABEL = {"appearance": "외형", "personality": "성격", "speech_style": "말투", "inner_feelings": "속마음"}
WORLD_GUIDE = "여러 편에 걸쳐 통하는 시대, 장소, 사회 배경, 인물들의 생활만 남긴다. 한 사건에만 해당하는 사정은 버린다."
EVENT_GUIDE = "이 편에서 일어난 일 전체를 한두 문장으로 줄인다. 어떤 의뢰였고 홈즈가 무엇을 밝혀냈는지가 드러나게 한다."


def canonical(name: str) -> str:
    """'Holmes', 'Mr. Sherlock Holmes'처럼 청크마다 조금씩 다르게 적힌 이름을 하나로 모은다."""
    for full in LIMITS:
        if full.split()[-1] in name:
            return full
    return name.strip()


def collect() -> tuple[dict, dict[str, list[str]]]:
    """저장된 청크별 결과를 읽어 묶음별로 모은다. 원문 대조에 실패한 근거는 여기서 뺀다."""
    paragraphs = {p.stem: load_paragraphs(p)[1] for p in sorted(CORPUS.glob("[0-9]*.txt"))}
    data = {
        "facts": defaultdict(list),      # (인물, 범주) → [Item]
        "speech": defaultdict(list),     # 인물 → [SourcedEvidence]
        "relations": defaultdict(list),  # (인물, 상대) → [Item]
        "relation_stories": defaultdict(set),
        "aliases": defaultdict(set),
        "world": [],
        "events": defaultdict(list),     # 편 → [Item]
        "participants": defaultdict(Counter),
        "dropped_evidence": 0,
    }
    for path in sorted(EXTRACTED.glob("*.json")):
        story = path.stem.rsplit("_", 1)[0]
        result = parse_result(LLMResponse.model_validate_json(path.read_text(encoding="utf-8")).text)
        bad = {(p.quote, p.para) for p in check_evidence(result, paragraphs[story])}
        data["dropped_evidence"] += len(bad)

        def sourced(evidence) -> list[SourcedEvidence]:
            return [
                SourcedEvidence(quote=e.quote, para=e.para, source=story)
                for e in evidence if (e.quote, e.para) not in bad
            ]

        def add(bucket: list, text: str, basis: str, evidence) -> None:
            kept = sourced(evidence)
            if kept:  # 근거가 하나도 안 남은 서술은 버린다
                bucket.append(Item(text=text, basis=basis, evidence=kept))

        for c in result.characters:
            who = canonical(c.name)
            if who not in LIMITS:
                continue
            # 별칭에는 'he', 'my friend', 'we' 같은 말도 섞여 나왔다. 성이 들어간 것만 남긴다.
            data["aliases"][who] |= {a for a in [c.name, *c.aliases] if who.split()[-1] in a and a != who}
            for category in CATEGORY_LABEL:
                for fact in getattr(c, category):
                    add(data["facts"][(who, category)], fact.text, fact.basis, fact.evidence)
            data["speech"][who] += sourced(c.speech_examples)
            for rel in c.relationships:
                target = canonical(rel.target)
                add(data["relations"][(who, target)], rel.description.text, rel.description.basis, rel.description.evidence)
                data["relation_stories"][(who, target)].add(story)
        for fact in result.world:
            add(data["world"], fact.text, fact.basis, fact.evidence)
        for event in result.events:
            add(data["events"][story], event.summary, "사실", event.evidence)
            data["participants"][story].update(canonical(p) for p in event.participants)
    return data, paragraphs


def plan(data: dict) -> list[dict]:
    """LLM에 맡길 묶음 목록. 묶음 하나가 호출 하나다."""
    jobs: list[dict] = []
    for who, limits in LIMITS.items():
        short = who.split()[-1].lower()
        for category, label in CATEGORY_LABEL.items():
            items = data["facts"][(who, category)]
            if items:
                jobs.append({"key": f"{short}_{category}", "kind": "facts", "label": f"{who}의 {label}",
                             "items": items, "max": limits[category], "guide": ""})
        jobs.append({"key": f"{short}_speech", "kind": "speech", "label": who,
                     "quotes": data["speech"][who], "max": limits["speech"]})
        for (owner, target), items in sorted(data["relations"].items()):
            stories = len(data["relation_stories"][(owner, target)])
            if owner == who and stories >= 2:  # 한 편에만 나오는 의뢰인·범인과의 관계는 페르소나에 넣지 않는다
                jobs.append({"key": f"{short}_rel_{target.split()[-1].lower()}", "kind": "relation", "target": target,
                             "owner": who, "label": f"{who}와(과) {target}의 관계({who} 쪽에서 본 것)",
                             "items": items, "max": 4 if stories >= 6 else 1, "guide": ""})
    jobs.append({"key": "world", "kind": "world", "label": f"{BOOK}의 세계", "items": data["world"], "max": 12, "guide": WORLD_GUIDE})
    for story, items in sorted(data["events"].items()):
        jobs.append({"key": f"events_{story}", "kind": "events", "story": story, "label": f"{story} 편의 사건",
                     "items": items, "max": 2, "guide": EVENT_GUIDE})
    return jobs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    data, paragraphs = collect()
    jobs = plan(data)
    MERGED.mkdir(exist_ok=True)
    todo = [j for j in jobs if not (MERGED / f"{j['key']}.json").exists()]
    print(f"원문 대조에 실패해 뺀 근거 {data['dropped_evidence']}개")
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
            response = request_consolidation(provider, model, job["label"], job["items"], job["max"], LANGUAGE, job["guide"])
        (MERGED / f"{job['key']}.json").write_text(response.model_dump_json(indent=2), encoding="utf-8")
        print(f"  받음: {job['key']} (입력 {response.input_tokens} 출력 {response.output_tokens} {response.elapsed_sec}초)")

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(run, todo))

    # 저장된 응답으로 기록을 조립한다. 여기부터는 API를 부르지 않는다.
    characters = {who: {"name": who, "aliases": sorted(data["aliases"][who]), "relationships": []} for who in LIMITS}
    world: list[dict] = []
    events: list[dict] = []
    tokens_in = tokens_out = 0
    for job in jobs:
        response = LLMResponse.model_validate_json((MERGED / f"{job['key']}.json").read_text(encoding="utf-8"))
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
            who = next(w for w in LIMITS if job["key"].startswith(w.split()[-1].lower()))
            characters[who][job["key"].split("_", 1)[1]] = facts
        elif job["kind"] == "relation":
            characters[job["owner"]]["relationships"] += [{"target": job["target"], "description": f} for f in facts]
        elif job["kind"] == "world":
            world = facts
        else:
            people = [name for name, _ in data["participants"][job["story"]].most_common(5)]
            events += [{"summary": f["text"], "participants": people, "evidence": f["evidence"], "source": job["story"]} for f in facts]

    record = {
        "title": BOOK, "model": model, "prompt_version": f"{PROMPT_VERSION}-focus+merge_v1",
        "characters": list(characters.values()), "world": world, "events": events,
    }
    merged = ExtractionResult.model_validate(record)  # 페르소나를 만드는 코드가 읽을 수 있는 모양인지 확인한다
    # 합친 기록의 근거가 전부 원문에 글자 그대로 있는지 마지막으로 한 번 더 본다.
    missing = sum(
        e["quote"] not in paragraphs[e["source"]][e["para"]]
        for c in record["characters"] for k in [*CATEGORY_LABEL] for f in c.get(k, []) for e in f["evidence"]
    )
    works = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    works["sherlock"] = record
    OUT.write_text(json.dumps(works, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print()
    for c in merged.characters:
        print(f"{c.name}: 외형 {len(c.appearance)}, 성격 {len(c.personality)}, 말투 {len(c.speech_style)}, "
              f"속마음 {len(c.inner_feelings)}, 대사 {len(c.speech_examples)}, 관계 {len(c.relationships)}")
    print(f"세계관 {len(merged.world)}개, 사건 {len(merged.events)}개, 원문에 없는 근거 {missing}개")
    print(f"토큰: 입력 {tokens_in:,} 출력 {tokens_out:,} → 약 ${cost_usd('large', tokens_in, tokens_out):.2f}")
    print(f"→ {OUT.relative_to(ROOT)} 의 'sherlock'")


if __name__ == "__main__":
    main()
