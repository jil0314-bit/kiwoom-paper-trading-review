"""V7640 일봉 종가매수 — 2026-11-30 밤 형 지시(처음엔 3일 한정) → V7640d(12/2): 형이 그만하라고 할 때까지 매 거래일. 순수 계산(주문·파일·네트워크 없음).

형 지시: "우리 분봉 로직을 일봉 기준으로 해서 종가매수할 종목을 종목 수 제한 없이 사서 내일로 이월하고,
          종가로 5일선 지지 종목도 사서 내일 우리 분봉 로직으로 매매해줘. 내일과 모레 이틀만."
  · 11/30 종가(오늘 장 마감 기준) — 형이 지시한 시각이 장 끝난 뒤라, 엔진을 다시 켤 때(12/1 09:00 전까지) 11/30 종가로 모의 체결
  · 12/1 · 12/2 종가 — 15:00부터 일봉 검사, 15:15~15:19 매수(실제 매도1호가)
  · 종목당 1차 금액 100만원, 종목 수 제한 없음, 운용한도 무시(예수금 안에서). 급등 제외(5일 +50%·3일 +30%)는 유지
  · 산 종목은 분봉 분할매수 1차로 등록 → 다음 날부터 기존 분봉 로직(1차 +2% / 2·3차 패턴 재출현 / 평단 +0.5%)으로 매매
  · V7640d(12/2 형): 12/2 이후에도 계속(매 평일). 종가매수 종목은 1차·2차·3차 모두 하루 운용한도(5,000만) 밖

일봉 신호(둘 중 하나)
  ① 우리 분봉 로직의 일봉판 = V7628 신호(장대양봉+거래폭발 → 조정 → 거래바닥 → 바닥 신호 → 종가 5일선 위)
  ② 종가 5일선 지지·재안착 = V7639 판정(1차 상승 → 조정 → 거래감소 → 종가 ≥ 5일선, ㄴ 지지 / ㄱ 재안착)
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

KST = timezone(timedelta(hours=9))

ENABLED = True
PATTERN_LABEL = "V7640 일봉 종가매수"
NOTIONAL = 1_000_000.0
START_DAY = date(2026, 12, 1)   # V7640d (12/2 형 "따로 그만하라는 말이 없을 때까지 유지"): 이날부터 매 거래일(월~금)
CATCHUP_DAY = date(2026, 11, 30)
CATCHUP_FROM = datetime(2026, 11, 30, 15, 30, tzinfo=KST)
CATCHUP_UNTIL = datetime(2026, 12, 1, 9, 0, tzinfo=KST)
# V7643 (12/2 형): 12/2는 대시보드가 14:45에 꺼져 종가매수를 못 함 → 12/2 종가로 소급(다음에 켤 때, 12/3 09:00 전까지)
CATCHUPS = (
    (CATCHUP_DAY, CATCHUP_FROM, CATCHUP_UNTIL),
    (date(2026, 12, 2), datetime(2026, 12, 2, 15, 30, tzinfo=KST), datetime(2026, 12, 3, 9, 0, tzinfo=KST)),
)
SCAN_FROM = time(15, 0)
BUY_FROM = time(15, 15)
BUY_UNTIL = time(15, 19)


def mode(now: datetime) -> str:
    """'catchup'(11/30 종가 소급) / 'scan'·'buy'(12/1·12/2 장 마감 전) / ''(할 일 없음)."""
    now = now.astimezone(KST)
    if not ENABLED:
        return ""
    if catchup_day(now) is not None:
        return "catchup"
    if live_day(now.date()):
        if BUY_FROM <= now.time() < BUY_UNTIL:
            return "buy"
        if SCAN_FROM <= now.time() < BUY_FROM:
            return "scan"
    return ""


def catchup_day(now: datetime) -> date | None:
    now = now.astimezone(KST)
    for day, start, until in CATCHUPS:
        if start <= now < until:
            return day
    return None


def live_day(day: date) -> bool:
    """V7640d: 12/1부터 매 평일 종가매수(휴장일은 그날 일봉이 없어 신호가 안 나온다). 끄려면 ENABLED = False."""
    return day >= START_DAY and day.weekday() < 5


def target_day(now: datetime) -> str:
    """일봉 마지막 줄이 이 날짜여야 한다(소급이면 11/30)."""
    now = now.astimezone(KST)
    day = catchup_day(now) if mode(now) == "catchup" else None
    return day.strftime("%Y%m%d") if day is not None else now.strftime("%Y%m%d")


def signal(rows: list[dict], *, v7628_signal, v7639_classify) -> str | None:
    """두 신호 중 하나라도 맞으면 이유 문장, 아니면 None."""
    reasons = []
    if not liquid(rows):
        return None
    try:
        first = v7628_signal(rows)
    except Exception:
        first = None
    if first:
        reasons.append(f"분봉로직 일봉판({str(first.get('reason', ''))[:60]})")
    try:
        second = v7639_classify(rows)
    except Exception:
        second = None
    if second:
        reasons.append(f"{second['type']}·거래 {second['dry']:.0%}")
    return " + ".join(reasons) if reasons else None


MIN_VALUE_TODAY = 1e9       # V7640b: 일봉판 신호도 같은 유동성 기준(오늘 10억 · 20일 평균 20억)
MIN_VALUE_20 = 2e9
PER_GROUP = 5               # V7640b: 같은 업종은 최대 5종목(같이 빠지는 쏠림 방지) — 거래 감소가 큰 순


def liquid(rows: list[dict]) -> bool:
    if len(rows) < 21:
        return False
    today = float(rows[-1]["c"]) * float(rows[-1]["v"])
    recent = [float(r["c"]) * float(r["v"]) for r in rows[-21:-1]]
    return today >= MIN_VALUE_TODAY and sum(recent) / len(recent) >= MIN_VALUE_20


def cap_groups(signals: list[dict], group_of, per_group: int = PER_GROUP) -> list[dict]:
    """같은 업종 최대 per_group 종목. 업종을 모르면 제한 없음. 순서는 그대로."""
    seen: dict[str, int] = {}
    out = []
    for item in signals:
        group = group_of(item["symbol"])
        if group:
            if seen.get(group, 0) >= per_group:
                continue
            seen[group] = seen.get(group, 0) + 1
        out.append(item)
    return out


def hot(closes: list[float]) -> bool:
    """오늘 전까지 5일 +50% 또는 3일 +30% 급등(형 기준 제외)."""
    c = [float(x) for x in closes]
    if len(c) >= 6 and c[-6] > 0 and c[-1] / c[-6] - 1 >= 0.5:
        return True
    if len(c) >= 4 and c[-4] > 0 and c[-1] / c[-4] - 1 >= 0.3:
        return True
    return False
