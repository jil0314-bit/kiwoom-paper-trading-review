"""V7646 부실·실적부진 기업 규칙 (2단계) — 2026-12-10 형 지시. 순수 계산(주문·파일·네트워크 없음).

1단계 'hard' — 아예 안 산다(상장유지 위험)
  · 거래소 지정: 관리종목·거래정지·정리매매·투자주의환기종목·불성실공시 (키움 ka10099 종목상태·감리구분)
  · 자본잠식 50% 이상(유보율 -50% 미만, 코스닥 관리종목 기준)
  · 연매출 30억 미만(최근 4분기 합, 없으면 최근 연간 — 코스닥 관리종목 기준)
2단계 'first_only' — 1차(100만)만 사고 2·3차 추가매수는 안 한다(실적 부진)
  · 최근 3년 연속 영업적자
  · 올해 예상 영업이익(컨센서스, 없으면 최근 4분기 합)이 작년 영업이익의 절반 미만(작년 흑자일 때)
  · 분기 매출 평균 30억 미만(최근 4분기, 2분기 이상 자료)
  · 부채비율 200% 초과이면서 최근 4분기 영업적자
자료가 없으면(신규상장·ETF·조회 실패) 막지 않는다. 금액 단위는 억원.

재현(11/26~12/10 매매 207종목·255건): 해당 종목 손익 -209만 → 2단계안이면 +26만, 매매 건수는 그대로.
"""
from __future__ import annotations

from typing import Any

SOURCE = "https://m.stock.naver.com/api/stock/{code}/finance/{kind}"   # kind = annual | quarter
HARD, FIRST_ONLY = "hard", "first_only"

FLAG_TOKENS = ("관리종목", "거래정지", "정리매매", "투자주의환기", "불성실공시")
IMPAIR_RESERVE = -50.0      # 유보율 -50% 미만 = 자본잠식 50% 이상
MIN_YEAR_SALES = 30.0       # 연매출 30억
MIN_QUARTER_SALES = 30.0    # 분기 매출 평균 30억
LOSS_YEARS = 3
PROFIT_HALF = 0.5
DEBT_RATIO = 200.0


def _number(text: Any) -> float | None:
    try:
        value = str(text).replace(",", "").strip()
        return None if value in {"", "-", "N/A", "None"} else float(value)
    except (TypeError, ValueError):
        return None


def _table(payload: dict[str, Any]) -> tuple[list[str], list[str], dict[str, dict[str, float]]]:
    info = (payload or {}).get("financeInfo") or {}
    titles = list(info.get("trTitleList") or [])
    actual = sorted(str(t["key"]) for t in titles if t.get("key") and str(t.get("isConsensus", "N")) != "Y")
    consensus = sorted(str(t["key"]) for t in titles if t.get("key") and str(t.get("isConsensus", "N")) == "Y")
    rows: dict[str, dict[str, float]] = {}
    for row in info.get("rowList") or []:
        values = {}
        for key, cell in (row.get("columns") or {}).items():
            number = _number((cell or {}).get("value"))
            if number is not None:
                values[str(key)] = number
        rows[str(row.get("title", "")).strip()] = values
    return actual, consensus, rows


def extract(annual: dict[str, Any] | None, quarter: dict[str, Any] | None) -> dict[str, Any]:
    """네이버 연간·분기 실적 응답 → 판정에 쓰는 숫자만(저장용, JSON으로 그대로 저장 가능)."""
    a_keys, a_cons, a_rows = _table(annual or {})
    q_keys, _q_cons, q_rows = _table(quarter or {})
    series = lambda rows, title, keys: [[k, rows.get(title, {})[k]] for k in keys if k in rows.get(title, {})]
    last_q = q_keys[-4:]
    latest = lambda title: next((q_rows.get(title, {})[k] for k in reversed(q_keys) if k in q_rows.get(title, {})), None)
    consensus = next((a_rows.get("영업이익", {})[k] for k in a_cons if k in a_rows.get("영업이익", {})), None)
    return {
        "annual_op": series(a_rows, "영업이익", a_keys),
        "annual_sales": series(a_rows, "매출액", a_keys),
        "consensus_op": consensus,
        "quarter_op": series(q_rows, "영업이익", last_q),
        "quarter_sales": series(q_rows, "매출액", last_q),
        "debt_ratio": latest("부채비율"),
        "reserve_ratio": latest("유보율"),
    }


def flag_text(row: dict[str, Any]) -> str:
    """ka10099 한 줄 → 상장유지 위험 표시(없으면 빈 글자)."""
    text = "|".join(str(row.get(k, "") or "") for k in ("state", "auditInfo"))
    if str(row.get("orderWarning", "")).strip() == "2":
        text += "|정리매매"
    found = [token for token in FLAG_TOKENS if token in text]
    return "·".join(dict.fromkeys(found))


def _year(key: str) -> str:
    return str(key)[:4]


def classify(fin: dict[str, Any] | None, flags: str = "") -> tuple[str, str]:
    """(단계, 사유). 단계는 'hard'(아예 제외) · 'first_only'(1차만) · ''(제한 없음)."""
    if flags:
        return HARD, f"거래소 지정 {flags}"
    fin = fin or {}
    reserve = fin.get("reserve_ratio")
    if reserve is not None and reserve < IMPAIR_RESERVE:
        return HARD, f"자본잠식 50% 이상(유보율 {reserve:,.0f}%)"
    q_sales = [v for _k, v in fin.get("quarter_sales") or []]
    a_sales = fin.get("annual_sales") or []
    year_sales = sum(q_sales) if len(q_sales) == 4 else (a_sales[-1][1] if a_sales else None)
    if year_sales is not None and year_sales < MIN_YEAR_SALES:
        return HARD, f"연매출 {year_sales:,.0f}억 < 30억"

    op = fin.get("annual_op") or []
    recent = op[-LOSS_YEARS:]
    if len(recent) == LOSS_YEARS and all(v < 0 for _k, v in recent):
        return FIRST_ONLY, "3년 연속 영업적자(" + "→".join(f"{_year(k)} {v:,.0f}억" for k, v in recent) + ")"
    q_op = [v for _k, v in fin.get("quarter_op") or []]
    ttm = sum(q_op) if len(q_op) == 4 else None
    if op and op[-1][1] > 0:
        now = fin.get("consensus_op")
        label = "올해 예상"
        if now is None:
            now, label = ttm, "최근 4분기"
        if now is not None and now < op[-1][1] * PROFIT_HALF:
            return FIRST_ONLY, f"영업이익 반토막({_year(op[-1][0])} {op[-1][1]:,.0f}억 → {label} {now:,.0f}억)"
    if len(q_sales) >= 2 and sum(q_sales) / len(q_sales) < MIN_QUARTER_SALES:
        return FIRST_ONLY, f"분기 매출 평균 {sum(q_sales) / len(q_sales):,.0f}억 < 30억"
    debt = fin.get("debt_ratio")
    if debt is not None and debt > DEBT_RATIO and ttm is not None and ttm < 0:
        return FIRST_ONLY, f"부채비율 {debt:,.0f}% + 최근 4분기 영업적자 {ttm:,.0f}억"
    return "", ""
