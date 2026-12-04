"""사람 채점, judge 채점, 답의 기록(토큰·시간)을 답 하나마다 한 줄로 맞춰 놓고 모델별로 요약한다.

세 파일은 서로 다른 열쇠로 적혀 있다. 사람 채점표는 행 번호(r01...)만 알고(모델을 가렸으니까),
judge 결과와 답 파일은 (질문, 구성, 모델)로 적혀 있다. 이 둘을 잇는 것이 scoring_key.json이다.
"""
import csv
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from charbot.eval.judge import Judgement, Scores
from charbot.eval.runner import Answer


@dataclass(frozen=True)
class HumanScores:
    # None은 "사람이 이 칸을 채점하지 않았다"는 뜻이다. 평균과 일치도에서 그 답의 그 칸은 양쪽(사람, judge) 모두 뺀다.
    # - 말투: 연기를 멈추는 게 정답인 질문(AI인지 묻기)은 채점표에 '-'로 적혀 있다.
    # - 나머지: 채점자가 "이 칸은 잘못 적었다"고 한 칸. 채점표는 고치지 않고 따로 적어 둔 목록(read_excluded)으로 뺀다.
    tone: int | None
    facts: int | None
    anachronism: bool | None
    mixed_identity: bool | None
    leak: bool | None
    # 사람 채점표의 "볼 것" 열은 읽지 않는다. 낱말 "피함"이 두 가지로 읽혀 일관되게 채점되지 않았다(docs/experiments.md).


@dataclass(frozen=True)
class ScoredAnswer:
    row_id: str
    answer: Answer
    human: HumanScores
    judge: Scores


def read_excluded(path: str | Path) -> dict[str, list[str]]:
    """행 번호 → 사람 채점에서 뺄 칸 이름들. 파일이 없으면 빼는 것이 없다.

    채점자가 실수라고 한 칸을 채점표에서 고치거나 judge 점수로 덮어쓰지 않는 이유:
    judge 점수를 사람 칸에 옮겨 적으면 그 칸은 "사람과 judge가 일치했다"로 세어진다. 실제로는 사람 점수가 없는 것이다.
    """
    path = Path(path)
    if not path.exists():
        return {}
    return {row: item["fields"] for row, item in json.loads(path.read_text(encoding="utf-8"))["rows"].items()}


def read_human_sheet(path: str | Path, excluded: dict[str, list[str]] | None = None) -> dict[str, HumanScores]:
    """행 번호 → 사람 점수. 빈칸이나 범위 밖 점수는 넘어가지 않고 어느 행인지 알려 준다."""
    excluded = excluded or {}
    unknown = set(excluded) - {row["행"] for row in csv.DictReader(Path(path).open(encoding="utf-8-sig", newline=""))}
    if unknown:
        raise ValueError(f"빼라고 적힌 행이 채점표에 없다: {sorted(unknown)}")
    scores: dict[str, HumanScores] = {}
    # utf-8-sig: 표를 만들 때 엑셀용 표시(BOM)를 붙였다. 표시가 없는 파일도 이 설정으로 읽힌다.
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            row_id = row["행"]
            try:
                tone = None if row["말투(1-5)"].strip() == "-" else _score(row["말투(1-5)"])
                facts = _score(row["사실(1-5)"])
            except ValueError as error:
                raise ValueError(f"{Path(path).name} {row_id}: {error}") from error
            values = {
                "tone": tone, "facts": facts,
                "anachronism": _flag(row["시대착오"]), "mixed_identity": _flag(row["사람 뒤섞음"]), "leak": _flag(row["새어 나옴"]),
            }
            for field in excluded.get(row_id, []):
                if field not in values:
                    raise ValueError(f"{row_id}: 뺄 칸 이름이 틀렸다: {field}")
                values[field] = None
            scores[row_id] = HumanScores(**values)
    return scores


def _score(cell: str) -> int:
    value = int(cell.strip())  # 빈칸이면 여기서 ValueError
    if not 1 <= value <= 5:
        raise ValueError(f"점수가 1~5 밖이다: {value}")
    return value


def _flag(cell: str) -> bool:
    return cell.strip() != ""


def join_scores(
    human: dict[str, HumanScores], key: dict[str, dict], answers: list[Answer], judgements: list[Judgement],
) -> list[ScoredAnswer]:
    """행마다 답과 judge 채점을 찾아 붙인다. 정확히 하나씩 찾지 못하면 멈춘다.

    답 파일에는 페르소나를 고치기 전의 답도 남아 있어서 persona_key까지 맞춰야 채점한 그 답이 나온다.
    """
    rows: list[ScoredAnswer] = []
    for row_id, scores in human.items():
        k = key[row_id]
        where = (k["question_id"], k["config"], k["model_size"])
        found_answers = [a for a in answers if (a.question_id, a.config, a.model_size) == where and a.persona_key == k["persona_key"]]
        found_judgements = [j for j in judgements if (j.question_id, j.config, j.model_size) == where]
        if len(found_answers) != 1 or len(found_judgements) != 1:
            raise ValueError(f"{row_id} {where}: 답 {len(found_answers)}개, judge 채점 {len(found_judgements)}개를 찾았다(하나씩이어야 한다)")
        rows.append(ScoredAnswer(row_id=row_id, answer=found_answers[0], human=scores, judge=found_judgements[0].scores))
    return rows


@dataclass(frozen=True)
class QualitySummary:
    count: int
    tone_count: int        # 사람이 말투를 채점한 답의 수
    facts_count: int       # 사람이 사실을 채점한 답의 수
    tone_human: float
    tone_judge: float
    facts_human: float
    facts_judge: float
    flags_human: dict[str, int]
    flags_judge: dict[str, int]


FLAGS = ("anachronism", "mixed_identity", "leak")


def summarize_quality(rows: list[ScoredAnswer]) -> dict[str, QualitySummary]:
    """모델 크기 → 품질 요약. 말투 평균은 사람이 말투를 채점한 답만으로 낸다(judge 쪽도 같은 답만 센다. 같은 답끼리 견줘야 하니까)."""
    summary: dict[str, QualitySummary] = {}
    for size in sorted({r.answer.model_size for r in rows}):
        group = [r for r in rows if r.answer.model_size == size]
        toned = [r for r in group if r.human.tone is not None]
        facted = [r for r in group if r.human.facts is not None]
        summary[size] = QualitySummary(
            count=len(group),
            tone_count=len(toned),
            facts_count=len(facted),
            tone_human=mean(r.human.tone for r in toned),
            tone_judge=mean(r.judge.tone for r in toned),
            facts_human=mean(r.human.facts for r in facted),
            facts_judge=mean(r.judge.facts for r in facted),
            # 표시 칸도 사람이 채점한 답만 센다. 사람 칸이 None인 답은 judge 쪽에서도 세지 않는다.
            flags_human={f: sum(getattr(r.human, f) is True for r in group) for f in FLAGS},
            flags_judge={f: sum(getattr(r.judge, f) for r in group if getattr(r.human, f) is not None) for f in FLAGS},
        )
    return summary


def load_key(path: str | Path) -> dict[str, dict]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Agreement:
    """한 항목(말투 또는 사실)에서 사람과 judge가 얼마나 같이 갔는지."""

    count: int             # 둘 다 점수를 준 답의 수
    exact: int             # 점수가 같은 답
    within_one: int        # 1점 이내(같은 것 포함)
    judge_minus_human: float  # judge 평균 - 사람 평균. 음수면 judge가 더 짜다.
    far_rows: list[str]    # 2점 이상 갈린 행 번호. 이유를 나란히 읽어 볼 답들이다.


def summarize_agreement(rows: list[ScoredAnswer]) -> dict[str, Agreement]:
    """항목 이름(tone, facts) → 일치도. 모델을 나누지 않고 전체 답으로 낸다(judge가 믿을 만한지는 모델과 상관없는 질문이라)."""
    result: dict[str, Agreement] = {}
    for item in ("tone", "facts"):
        pairs = [(r.row_id, getattr(r.human, item), getattr(r.judge, item)) for r in rows if getattr(r.human, item) is not None]
        result[item] = Agreement(
            count=len(pairs),
            exact=sum(h == j for _, h, j in pairs),
            within_one=sum(abs(h - j) <= 1 for _, h, j in pairs),
            judge_minus_human=mean(j - h for _, h, j in pairs),
            far_rows=[row_id for row_id, h, j in pairs if abs(h - j) >= 2],
        )
    return result


@dataclass(frozen=True)
class FlagAgreement:
    human: int        # 사람이 표시한 답
    both: int         # 그중 judge도 표시한 답
    judge_only: int   # judge만 표시한 답


def summarize_flag_agreement(rows: list[ScoredAnswer]) -> dict[str, FlagAgreement]:
    return {
        flag: FlagAgreement(
            human=sum(getattr(r.human, flag) is True for r in rows),
            both=sum(getattr(r.human, flag) is True and getattr(r.judge, flag) for r in rows),
            judge_only=sum(getattr(r.judge, flag) and getattr(r.human, flag) is False for r in rows),
        )
        for flag in FLAGS
    }


@dataclass(frozen=True)
class CostSummary:
    count: int
    input_tokens: int
    output_tokens: int     # 답에 보이지 않는 토큰(모델이 답하기 전에 생각한 분량)도 들어 있다. 요금은 이 숫자로 매겨진다.
    reply_chars: int       # 실제로 화면에 나온 답의 글자 수. 출력 토큰과 나란히 보려고 둔다.
    cost_usd: float
    elapsed_mean: float
    elapsed_max: float


def summarize_cost(rows: list[ScoredAnswer], cost_usd: Callable[[str, int, int], float]) -> dict[str, CostSummary]:
    """모델 크기 → 토큰, 비용, 응답 시간. 가격표는 밖에서 받는다(가격이 바뀌어도 이 모듈은 그대로 두려고)."""
    summary: dict[str, CostSummary] = {}
    for size in sorted({r.answer.model_size for r in rows}):
        answers = [r.answer for r in rows if r.answer.model_size == size]
        tokens_in, tokens_out = sum(a.input_tokens for a in answers), sum(a.output_tokens for a in answers)
        summary[size] = CostSummary(
            count=len(answers),
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            reply_chars=sum(len(a.reply) for a in answers),
            cost_usd=cost_usd(size, tokens_in, tokens_out),
            elapsed_mean=mean(a.elapsed_sec for a in answers),
            elapsed_max=max(a.elapsed_sec for a in answers),
        )
    return summary
