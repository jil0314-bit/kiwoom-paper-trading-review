"""V7639 일봉 관찰 — 2026-11-30 형 지시. 순수 계산(주문·네트워크 없음, 파일은 읽기만).

형 지시
  · 분봉 관찰은 그대로 두고, 일봉 기준 관찰 종목을 매일 따로 띄운다. 종목 수 제한 없음.
  · 핫테마에서만: 수집기 테마 순위(키움 테마)와 상승률 상위 업종 둘 다 쓴다.
  · 매수 관점 시작: 몇 %가 아니라 '4위 안에서 형성되던 테마·업종이 4위 밖으로 밀려날 때'.
  · 5일선 위 종목만 — ㄱ 조정 때 5일선을 깼다가 다시 올라선 종목, ㄴ 조정 중에도 5일선을 안 깨고 버티는 종목, 둘 다.

판정(일봉)
  1차 상승: 최근 2~7거래일 안 고점, 고점 직전 5일 저점 대비 +10% 이상, 상승 구간 최대 거래량이 직전 20일 중앙값의 2배 이상
  조정: 오늘 종가가 고점의 97% 이하
  거래 감소: 오늘 거래량이 상승 구간 최대 거래량의 50% 이하
  5일선: 오늘 종가 ≥ 5일선. 고점 뒤 5일선 아래 종가가 있었으면 ㄱ, 없으면 ㄴ

재현(2026-11-30, 수집기 상승률 상위 100 × 9/29~11/25, 업종 순위로 대신, 다음날 +2% 도달률 · 비용 0.23%):
  거래감소+5일선 위 전체 2,229건 57% · 업종 4위 안→밖(형 기준) 662건 59% · 아직 4위 안 60% · 4위 안 적 없음 52%
  형 기준 ㄴ 5일선 지지 468건 62% · ㄱ 재안착 194건 54%
  폭락장(9/29~11/10) 58% · 반등장(11/11~11/25) 76%
  → 다음날 +2%만 노리고 못 가면 종가에 파는 방식은 건당 평균 -0.6%(폭락장 영향). 관찰 후보로 쓰고, 매수는 분봉 로직으로.
"""
from __future__ import annotations

import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median

TOP = 4                 # 4위 안
LOOKBACK = 3            # 직전 몇 거래일(파일) 안에 4위 안이었는지
LEADER_DAYS = 5         # 업종 구성 종목: 최근 5거래일 상승률 상위 100에 든 종목

PEAK_FROM, PEAK_TO = 2, 7          # 고점은 2~7거래일 전 (오늘 = 0)
RISE_MIN = 0.10
RISE_VOLUME = 2.0
PULLBACK_KEEP = 0.97
DRY_RATIO = 0.50
MIN_ROWS = 27
# V7640b (2026-12-01 형 지시 "거래 자체가 너무 없는 것 빼고 엄격하게") — 재현 1,171건 근거:
#   당일 거래대금 10억 미만 다음날+2% 52% / 30억 이상 60~65% · 거래(상승대비) 10% 미만 44% / 10~50% 58~62%
#   조정 -25% 넘게 빠진 종목 54% / -15~-25% 61% → 아래 네 가지를 함께 건다(하루 평균 30.8건 → 12.2건, 61%)
DRY_MIN = 0.10              # 거래가 상승 때의 10% 미만이면 '거래 자체가 없음'
MAX_PULLBACK = 0.25         # 고점 대비 -25% 넘게 빠지면 제외
MIN_VALUE_TODAY = 1e9       # 오늘 거래대금 10억 이상
MIN_VALUE_20 = 2e9          # 20일 평균 거래대금 20억 이상

CODE = re.compile(r"[0-9][0-9A-Z]{5}")
DAY_FILE = re.compile(r"(\d{4}-\d{2}-\d{2})\.json$")


# ------------------------------------------------------------------ 수집기 자료 읽기
def theme_days(collector_data: Path) -> dict[str, dict]:
    """{'YYYYMMDD': {'ranks': {테마: 순위}, 'members': {테마: [코드]}}} — 키움 테마 상위 10(수집기 themes/)."""
    out: dict[str, dict] = {}
    folder = Path(collector_data) / "themes"
    if not folder.is_dir():
        return out
    for path in sorted(folder.iterdir()):
        match = DAY_FILE.search(path.name)
        if not match:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        ranks, members = {}, {}
        for index, theme in enumerate(data.get("themes") or [], 1):
            name = str(theme.get("name") or "").strip()
            if not name:
                continue
            ranks[name] = index
            codes = [str(c).upper() for c in (theme.get("member_codes") or [])]
            codes += [str(x.get("code", "")).upper() for x in (theme.get("leaders") or []) if isinstance(x, dict)]
            members[name] = [c for c in dict.fromkeys(codes) if CODE.fullmatch(c)]
        out[match.group(1).replace("-", "")] = {"ranks": ranks, "members": members}
    return out


def ranking_days(collector_data: Path) -> dict[str, list[tuple[str, str, float]]]:
    """{'YYYYMMDD': [(코드, 이름, 등락률)]} — 수집기 날짜 폴더의 최신 상승률 상위 100(ranking.csv)."""
    out: dict[str, list[tuple[str, str, float]]] = {}
    root = Path(collector_data)
    if not root.is_dir():
        return out
    for day_dir in sorted(root.iterdir()):
        if not (day_dir.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day_dir.name)):
            continue
        path = None
        try:
            folder = json.loads((day_dir / "latest.json").read_text(encoding="utf-8"))["folder"]
            path = day_dir / str(folder) / "ranking.csv"
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if path is None or not path.is_file():
            found = sorted(day_dir.glob("*/ranking.csv"), key=lambda p: p.stat().st_mtime)
            path = found[-1] if found else None
        if path is None:
            continue
        try:
            rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
        except (OSError, ValueError):
            continue
        items = []
        for row in rows:
            code = str(row.get("code", "")).strip().upper()
            try:
                rate = float(row.get("rate") or 0)
            except ValueError:
                rate = 0.0
            if CODE.fullmatch(code):
                items.append((code, str(row.get("name", "")).strip(), rate))
        out[day_dir.name.replace("-", "")] = items
    return out


def sector_map(collector_data: Path) -> dict[str, str]:
    try:
        items = json.loads((Path(collector_data) / "stock_sectors.json").read_text(encoding="utf-8")).get("items") or {}
    except (OSError, ValueError, AttributeError):
        return {}
    out = {}
    for code, item in items.items():
        labels = item.get("labels") if isinstance(item, dict) else None
        if labels:
            out[str(code).upper()] = str(labels[0])
    return out


def sector_days(rankings: dict[str, list], sectors: dict[str, str]) -> dict[str, dict]:
    """상승률 상위 100에 든 종목 수로 업종 순위(같으면 평균 등락률 높은 순)."""
    out: dict[str, dict] = {}
    for day, items in rankings.items():
        count, rates, members = Counter(), defaultdict(list), defaultdict(list)
        for code, _name, rate in items:
            sector = sectors.get(code)
            if not sector:
                continue
            count[sector] += 1
            rates[sector].append(rate)
            members[sector].append(code)
        order = sorted(count, key=lambda s: (-count[s], -mean(rates[s])))
        out[day] = {"ranks": {s: i for i, s in enumerate(order, 1)}, "members": dict(members)}
    return out


# ------------------------------------------------------------------ 4위 안 → 밖
def cooling(days: dict[str, dict], asof: str, *, top: int = TOP, lookback: int = LOOKBACK) -> list[dict]:
    """asof(포함) 이전 마지막 날 순위가 top 밖이고, 그 전 lookback일 안에 top 안이었던 그룹."""
    known = sorted(d for d in days if d <= asof)
    if len(known) < 2:
        return []
    last = known[-1]
    before = known[-1 - lookback:-1]
    found = []
    names = set()
    for d in before:
        names.update(name for name, rank in days[d]["ranks"].items() if rank <= top)
    for name in sorted(names):
        best = min(days[d]["ranks"].get(name, 99) for d in before)
        now = days[last]["ranks"].get(name, 99)
        if best <= top < now:
            members = set(days[last].get("members", {}).get(name, []))
            for d in before:
                members.update(days[d].get("members", {}).get(name, []))
            found.append({"name": name, "best": best, "now": now, "day": last, "members": sorted(members)})
    return found


def candidates(collector_data: Path, asof: str) -> dict[str, list[str]]:
    """{코드: ['테마 반도체_생산 2위→6위', '업종 반도체 1위→5위', ...]}"""
    out: dict[str, list[str]] = defaultdict(list)
    for item in cooling(theme_days(collector_data), asof):
        label = f"테마 {item['name']} {item['best']}위→{_rank_text(item['now'])}"
        for code in item["members"]:
            out[code].append(label)
    rankings = ranking_days(collector_data)
    sectors = sector_map(collector_data)
    by_sector = sector_days(rankings, sectors)
    recent = sorted(d for d in rankings if d <= asof)[-LEADER_DAYS:]
    leaders = {code for d in recent for code, _n, _r in rankings[d]}
    for item in cooling(by_sector, asof):
        label = f"업종 {item['name']} {item['best']}위→{_rank_text(item['now'])}"
        for code in item["members"]:
            if code in leaders:
                out[code].append(label)
    return dict(out)


def _rank_text(rank: int) -> str:
    return "순위밖" if rank >= 99 else f"{rank}위"


# ------------------------------------------------------------------ 일봉 판정
def _ma(values: list[float], end: int, n: int = 5) -> float | None:
    if end + 1 < n:
        return None
    return mean(values[end + 1 - n:end + 1])


def classify(rows: list[dict]) -> dict | None:
    """rows: 오래된 것부터 [{'d','o','h','l','c','v'}], 마지막 줄 = 오늘(장중이면 지금까지)."""
    if len(rows) < MIN_ROWS:
        return None
    o = [float(r["o"]) for r in rows]
    h = [float(r["h"]) for r in rows]
    l = [float(r["l"]) for r in rows]
    c = [float(r["c"]) for r in rows]
    v = [float(r["v"]) for r in rows]
    k = len(rows) - 1
    window = range(k - PEAK_TO, k - PEAK_FROM + 1)
    peak_i = max(window, key=lambda i: h[i])
    peak = h[peak_i]
    base_low = min(l[max(0, peak_i - 5):peak_i]) if peak_i > 0 else l[0]
    rise = peak / base_low - 1.0 if base_low > 0 else 0.0
    if rise < RISE_MIN:
        return None
    rise_vol = max(v[max(0, peak_i - 2):peak_i + 1])
    history = v[max(0, peak_i - 22):max(0, peak_i - 2)]
    if not history or rise_vol < RISE_VOLUME * max(1.0, median(history)):
        return None
    if c[k] > peak * PULLBACK_KEEP:
        return None
    dry = v[k] / rise_vol if rise_vol > 0 else 1.0
    if dry > DRY_RATIO or dry < DRY_MIN:
        return None
    if c[k] / peak - 1.0 < -MAX_PULLBACK:
        return None
    if c[k] * v[k] < MIN_VALUE_TODAY:
        return None
    recent = [c[j] * v[j] for j in range(max(0, k - 20), k)]
    if not recent or mean(recent) < MIN_VALUE_20:
        return None
    ma5 = _ma(c, k)
    if ma5 is None or c[k] < ma5:
        return None
    broke = any(c[j] < (_ma(c, j) or 0) for j in range(peak_i + 1, k))
    hot = (k >= 6 and c[k - 1] / c[k - 6] - 1 >= 0.5) or (k >= 4 and c[k - 1] / c[k - 4] - 1 >= 0.3)
    return {
        "type": "ㄱ 5일선 재안착" if broke else "ㄴ 5일선 지지",
        "rise": rise, "pullback": c[k] / peak - 1.0, "dry": dry, "ma5": ma5, "close": c[k],
        "change": c[k] / c[k - 1] - 1.0 if c[k - 1] > 0 else 0.0,
        "peak_ago": k - peak_i, "hot": hot, "day": str(rows[k]["d"]),
        "bull": c[k] > o[k],
    }
