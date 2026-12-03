"""모델 가격. 일괄 실행 전에 비용을 어림하고, 결과표에 비용을 적는 데 쓴다.

출처: https://platform.claude.com/docs/en/about-claude/models/overview (2026-12-03 확인)
작은 모델(Haiku 5.5)은 문서에 "From $0.10 / $0.50"로 적혀 있다. 입력이 아주 길면 더 비싼 구간이 있다는 뜻이라,
여기 값으로 계산한 작은 모델 비용은 아래쪽 어림이다.
"""

# 달러 / 100만 토큰 (입력, 출력)
PRICE_PER_MTOK = {"small": (0.10, 0.50), "large": (2.0, 10.0), "judge": (4.0, 20.0)}


def cost_usd(size: str, input_tokens: int, output_tokens: int) -> float:
    price_in, price_out = PRICE_PER_MTOK[size]
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000
