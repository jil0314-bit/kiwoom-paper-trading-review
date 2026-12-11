"""V7650 나스닥 선물·장중 수급 기록 규칙 (2026-12-11 형 지시). 주문·파일·네트워크 없음(계산만).

형 지시: "나스닥 시세는 장중에도 아주 중요한 포인트 자료이니 받아와야 해" / "장중 외국인 수급 10분마다 저장, 그렇게 해"

1) 나스닥100 미니 선물(NQ=F, 야후 5분봉)
   - 전일대비: CME 전일 정산가 대비(야후 previousClose)
   - 밤사이: 한국 전 거래일 15:30 → 오늘 08:55 (우리 종가매수가 밤새 겪는 변화)
   - 장중: 오늘 09:00 → 지금
   재현(2024-12~2026-12, 종가매수 27,832건): 매수한 날 밤 NQ -1.5% 이하 → 다음날 하루 평균 -78만(42일),
   밤사이 상승 → +21만. 한국 장중 NQ -1.5% 이하 날의 종가매수는 오히려 가장 좋았음(+91만/일) → 장중 하락으로 종가매수를 막지 않는다.
   → 밤사이 -1.5% 이하인 날은 종가매수 종목의 추가매수(2차)를 그날 하루 멈춘다(목표가 매도는 그대로).
2) 장중 수급(10분마다 기록만, 판정에는 아직 안 씀 — 2~3주 쌓아 장중 기준값을 정한다)
   - 키움 ka10051 종합 줄: 코스피·코스닥 외국인/기관/개인 순매수(억원)
   - 네이버 지수별 투자자(코스피·코스닥·선물): 장중에 갱신되는지는 UNKNOWN → 함께 기록해 확인
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

KST = timezone(timedelta(hours=9))

ENABLED = True
NQ_URL = "https://query1.finance.yahoo.com/v8/finance/chart/NQ=F?range=5d&interval=5m"
NAVER_TREND_URL = "https://m.stock.naver.com/api/index/{market}/trend?bizdate={day}"
NAVER_BASIC_URL = "https://m.stock.naver.com/api/index/{market}/basic"
NQ_SECONDS = 60.0            # 나스닥 선물 조회 간격
FLOW_SECONDS = 600.0         # 장중 수급 기록 간격(10분)
NQ_STALE_SECONDS = 1800.0    # 마지막 시세가 30분 넘게 묵으면 판정에 안 씀
NIGHT_PAUSE = -0.015         # 밤사이 NQ -1.5% 이하 → 종가매수 종목 그날 추가매수 멈춤
KR_CLOSE = time(15, 30)
NIGHT_END = time(8, 55)
KR_OPEN = time(9, 0)
FLOW_START = time(8, 55)
FLOW_END = time(15, 45)


def _num(text) -> float | None:
    raw = str(text if text is not None else "").replace(",", "").replace("+", "").strip()
    if raw.startswith("--"):
        raw = raw[1:]
    try:
        return float(raw)
    except ValueError:
        return None


def prev_weekday(day):
    day = day - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def _price_at_or_before(points, moment: datetime) -> float | None:
    best = None
    for stamp, price in points:
        if stamp <= moment:
            best = price
        else:
            break
    return best


def nq_summary(chart: dict, now: datetime) -> dict | None:
    """야후 chart 응답 → 나스닥 선물 요약. 자료가 모자라면 None."""
    try:
        result = chart["chart"]["result"][0]
        meta = result.get("meta", {})
        stamps = result.get("timestamp") or []
        closes = result["indicators"]["quote"][0].get("close") or []
    except (KeyError, IndexError, TypeError):
        return None
    points = sorted((datetime.fromtimestamp(int(t), KST), float(c))
                    for t, c in zip(stamps, closes) if c is not None and float(c) > 0)
    if not points:
        return None
    now = now.astimezone(KST)
    price = float(meta.get("regularMarketPrice") or points[-1][1])
    last_at = points[-1][0]
    prev_settle = _num(meta.get("previousClose"))
    today = now.date()
    night_end = datetime.combine(today, NIGHT_END, KST)
    night_from = datetime.combine(prev_weekday(today), KR_CLOSE, KST)
    base = _price_at_or_before(points, night_from)
    end = _price_at_or_before(points, min(now, night_end))
    open_px = _price_at_or_before(points, datetime.combine(today, KR_OPEN, KST))
    night = (end / base - 1.0) if base and end and now >= night_end else None
    session = (price / open_px - 1.0) if open_px and now.time() >= KR_OPEN and today.weekday() < 5 else None
    return {
        "price": price,
        "last_at": last_at.isoformat(),
        "day_change": (price / prev_settle - 1.0) if prev_settle else None,
        "night": night,
        "night_window": f"{night_from:%m/%d %H:%M}→{night_end:%m/%d %H:%M}",
        "session": session,
        "measured_at": now.isoformat(),
    }


def night_pause(summary: dict | None, now: datetime) -> str:
    """오늘 밤사이 NQ가 -1.5% 이하였으면 사유 문자열, 아니면 ''. 자료 없거나 묵으면 ''(멈추지 않음)."""
    if not ENABLED or not summary or summary.get("night") is None:
        return ""
    try:
        measured = datetime.fromisoformat(str(summary["measured_at"]))
    except (KeyError, ValueError):
        return ""
    now = now.astimezone(KST)
    if measured.astimezone(KST).date() != now.date() or (now - measured).total_seconds() > NQ_STALE_SECONDS:
        return ""
    night = float(summary["night"])
    if night <= NIGHT_PAUSE:
        return f"밤사이 나스닥선물 {night:+.2%}({summary.get('night_window', '')})"
    return ""


def nq_text(summary: dict | None) -> str:
    """합계칸 글자(짧게): 26,051 +0.14% 밤-3.1% 장중-0.4%"""
    if not summary:
        return "자료 없음"
    parts = [f"{summary['price']:,.0f}"]
    if summary.get("day_change") is not None:
        parts.append(f"{summary['day_change']:+.2%}")
    if summary.get("night") is not None:
        parts.append(f"밤{summary['night']:+.1%}")
    if summary.get("session") is not None:
        parts.append(f"장중{summary['session']:+.1%}")
    return " ".join(parts)


FLOW_KEYS = {"foreign": "frgnr_netprps", "institution": "orgn_netprps", "individual": "ind_netprps"}


def kiwoom_total(rows) -> dict | None:
    """ka10051 응답 목록에서 종합 줄(001/101) → 외국인·기관·개인 순매수(억원)·지수 등락률."""
    row = next((r for r in rows or [] if str(r.get("inds_cd", "")).split("_")[0] in {"001", "101"}
                or "종합" in str(r.get("inds_nm", ""))), None)
    if row is None:
        return None
    out = {name: _num(row.get(key)) for name, key in FLOW_KEYS.items()}
    if out["foreign"] is None:
        return None
    out["index_rate_raw"] = str(row.get("flu_rt", ""))   # 형식("352"/"3.52")이 문서와 실제가 다를 수 있어 원문 그대로(UNKNOWN)
    out["index_raw"] = str(row.get("cur_prc", ""))
    return out


def naver_trend(data: dict) -> dict | None:
    if not isinstance(data, dict):
        return None
    out = {"day": str(data.get("bizdate", "")), "individual": _num(data.get("personalValue")),
           "foreign": _num(data.get("foreignValue")), "institution": _num(data.get("institutionalValue"))}
    return out if out["foreign"] is not None else None


def flow_window(now: datetime) -> bool:
    now = now.astimezone(KST)
    return now.weekday() < 5 and FLOW_START <= now.time() <= FLOW_END
