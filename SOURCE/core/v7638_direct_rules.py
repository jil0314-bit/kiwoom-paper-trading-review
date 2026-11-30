"""V7638 형 직접 지시 해석 — 2026-11-30 형 지시. 순수 계산(주문·파일·네트워크 없음).

형 취지: 폭락장 같은 상황은 형이 직관으로 바로 안다. 그래서 자동 방어 대신
형이 대시보드에 적은 지시를 로직보다 먼저, 그대로 실행한다.

  ① "삼성전자 4주 20만원에 지금 매수해"   → 4주, 지정가 20만원 (지금 매도1호가 ≤ 20만원이면 바로, 아니면 그 값이 올 때까지 대기)
  ② "삼성전자 4주 매수" / "삼성전자 300만원어치 사"  → 지금 바로 그 수량·금액만큼 (가격 없으면 시장가처럼 매도1호가)
  ③ "삼성전자 매수" (수량·금액 없음)        → 1차 금액(100만원)만큼 지금 바로. 보유 중이어도 더 산다
  ④ "삼성전자 10주 21만원에 매도" / "삼성전자 절반 팔아" / "삼성전자 30% 매도" / "삼성전자 팔아"(전량)
  ⑤ "모든 종목 매수 보류" / "전체 매수 보류" / "매수 보류"  → 자동매수 전부(신규 1차·2·3차·종가배팅) 멈춤. 매도는 그대로
  ⑥ "매수 보류 해제" / "매수 재개"          → ⑤ 풀기
  ⑦ "삼성전자 매수 보류" / "삼성전자 보류 해제" → 그 종목만 자동매수 멈춤/풀기 (보유 중이면 추가매수도 멈춤)
  ⑧ "삼성전자 주문 취소" / "대기 주문 모두 취소" → 아직 체결 안 된 지정가 대기 주문 취소

형 직접 주문(①~④)은 시장가드·13시·운용한도·보류에 막히지 않는다(형 지시 최우선). 예수금이 모자라면 거절.
부정문("사지 마")·조건문("오르면 사")·예약("내일 사")은 주문으로 읽지 않는다(None → 기존 해석기).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

FIRST_NOTIONAL = 1_000_000.0       # 수량·금액이 없을 때 1차 금액

CODE_RE = r"(?<![0-9A-Z])([0-9][0-9A-Z]{5})(?![0-9A-Z])"
_BUY = r"매수|(?:^|\s)사(?:줘|라|자|요)?(?=\s|$|[.!])|담아"
_SELL = r"매도|팔(?:아|자|어|고|아줘)?|정리|청산|익절|손절"
_HOLD = r"보류|중지|정지|멈춰|멈춤|스톱|stop"
_RELEASE = r"해제|풀어|풀기|취소|끝|재개|다시"
_ALL = r"전체|모든\s*종목|모두|전\s*종목|다\s"
_NEG = r"말고|하지\s*마|마라|마세요|하지\s*말|금지"
_COND = r"(?:오르|내리|빠지|떨어지|올라가|내려가|넘|돌파|이탈|도달)\S{0,3}면|(?:되|오|가|맞으)면|충족|이상이면|이하이면"
_FUTURE = r"내일|모레|나중|이따|다음\s*주|예약|\d+\s*시\s*(?:에|되면)"


@dataclass
class Direct:
    kind: str                 # V7638_BUY / V7638_SELL / V7638_HOLD_ALL / V7638_HOLD_ALL_OFF / V7638_HOLD / V7638_HOLD_OFF / V7638_CANCEL / ERROR
    symbol: str = ""
    name: str = ""
    quantity: int = 0         # 주 (0 = 미지정)
    amount: float = 0.0       # 원어치 (0 = 미지정)
    price: float = 0.0        # 지정가 (0 = 지금 바로)
    sell_mode: str = ""       # 전량 / 절반 / 수량 / 비율
    sell_value: float = 0.0   # 수량(주) 또는 비율(%)
    summary: str = ""
    errors: list[str] = field(default_factory=list)


def won(number: str, unit: str) -> float:
    value = float(number.replace(",", ""))
    unit = unit.replace(" ", "")
    if unit.startswith("억"):
        return value * 100_000_000
    if unit.startswith("천만"):
        return value * 10_000_000
    if unit.startswith("백만"):
        return value * 1_000_000
    if unit.startswith("만"):
        return value * 10_000
    if unit.startswith("천"):
        return value * 1_000
    return value


_MONEY = r"(\d[\d,]*(?:\.\d+)?)\s*(억\s*원?|천만\s*원?|백만\s*원?|만\s*원?|천\s*원|원)"


def normalize_money(text: str) -> str:
    """'7만2천원'·'7만 2,500원'·'1억2천만원' 같은 합성 금액을 한 숫자 + '원'으로 바꾼다."""
    def repl(match: re.Match) -> str:
        eok = float((match.group(1) or "0").replace(",", ""))
        man = float((match.group(2) or "0").replace(",", ""))
        cheon = float((match.group(3) or "0").replace(",", ""))
        rest = float((match.group(4) or "0").replace(",", ""))
        total = eok * 100_000_000 + man * 10_000 + cheon * 1_000 + rest
        return f"{total:.0f}원"
    pattern = (r"(?:(\d[\d,]*)\s*억\s*)?(?:(\d[\d,]*)\s*만\s*)?(?:(\d[\d,]*)\s*천\s*)?(?:(\d[\d,]*)\s*)?원")
    text = re.sub(r"(\d[\d,]*)\s*천\s*만", lambda m: f"{int(m.group(1).replace(',', '')) * 1000}만", text)
    text = re.sub(r"(\d[\d,]*)\s*백\s*만", lambda m: f"{int(m.group(1).replace(',', '')) * 100}만", text)
    out = []
    last = 0
    for match in re.finditer(pattern, text):
        parts = [g for g in match.groups() if g]
        units = sum(1 for key in ("억", "만", "천") if key in match.group(0))
        if len(parts) >= 2 and units >= 1:       # 두 단위 이상 합쳐진 것만 바꾼다(20만원 같은 단일 단위는 그대로)
            out.append(text[last:match.start()])
            out.append(repl(match))
            last = match.end()
    out.append(text[last:])
    return "".join(out)


def money_parts(text: str) -> tuple[float, float]:
    """(지정가, 금액어치). 'N원어치'·'N만원 어치'는 금액, 나머지 'N원(에)'는 가격."""
    text = normalize_money(text)
    price, amount = 0.0, 0.0
    for match in re.finditer(_MONEY + r"\s*(어치|치|만큼|씩)?", text):
        value = won(match.group(1), match.group(2))
        if value <= 0:
            continue
        if match.group(3):
            amount = value
        else:
            price = value
    return price, amount


def quantity_of(text: str) -> int:
    matches = re.findall(r"(?<![\d,])(\d[\d,]*)\s*주(?!식|가|문|도|간|말|봉)", text)
    if not matches:
        return 0
    try:
        return max(0, int(matches[-1].replace(",", "")))
    except ValueError:
        return 0


def percent_of(text: str) -> float:
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|퍼센트|퍼|프로)", text)
    return float(match.group(1)) if match else 0.0


def names_in(text: str, known: dict[str, str]) -> list[tuple[str, str]]:
    """긴 이름부터(삼성전자우 > 삼성전자) 찾고, 6자리 코드도 받는다. 글 속 순서대로."""
    found: list[tuple[int, str, str]] = []
    taken: list[tuple[int, int]] = []
    for name in sorted(known, key=len, reverse=True):
        if len(name) < 2:
            continue
        start = text.find(name)
        while start >= 0:
            end = start + len(name)
            if not any(a < end and start < b for a, b in taken):
                taken.append((start, end))
                found.append((start, known[name], name))
                break
            start = text.find(name, end)
    by_code = {code: name for name, code in known.items()}
    for match in re.finditer(CODE_RE, text):
        start, end = match.span(1)
        if any(a < end and start < b for a, b in taken):
            continue
        code = match.group(1)
        if code.isdigit() or any(c.isalpha() for c in code):
            found.append((start, code, by_code.get(code, code)))
    found.sort()
    out: list[tuple[str, str]] = []
    for _pos, code, name in found:
        if (code, name) not in out:
            out.append((code, name))
    return out


def _strip_money_and_qty(text: str) -> str:
    """종목 찾기 전에 '20만원'·'4주' 같은 숫자를 지워 코드로 오인하지 않게 한다."""
    text = re.sub(_MONEY + r"\s*(?:어치|치|만큼|씩)?", " ", normalize_money(text))
    text = re.sub(r"(?<![\d,])\d[\d,]*\s*주(?!식|가|문)", " ", text)
    text = re.sub(r"\d+(?:\.\d+)?\s*(?:%|퍼센트|퍼|프로)", " ", text)
    return text


def interpret(text: str, *, selected_symbol: str = "", selected_name: str = "",
              known_names: dict[str, str] | None = None, held: set[str] | None = None) -> Direct | None:
    raw = " ".join(str(text or "").split())
    if not raw:
        return None
    held = set(held or ())
    known = dict(known_names or {})
    named = names_in(_strip_money_and_qty(raw), known)

    def target() -> tuple[str, str]:
        if named:
            return named[0]
        if re.fullmatch(r"[0-9][0-9A-Z]{5}", selected_symbol or ""):
            return selected_symbol, selected_name or selected_symbol
        return "", ""

    negative = bool(re.search(_NEG, raw))
    has_buy = bool(re.search(_BUY, raw))
    has_sell = bool(re.search(_SELL, raw))
    says_all = bool(re.search(_ALL, raw + " "))

    # ---------------------------------------------------------------- ⑧ 대기 주문 취소
    if re.search(r"주문\S{0,2}\s*(?:\S{1,3}\s+)?(?:취소|삭제|없애|지워)", raw) and not negative:
        if says_all or not named:
            return Direct("V7638_CANCEL", summary="아직 체결 안 된 형 지정가 대기 주문을 모두 취소")
        symbol, name = named[0]
        return Direct("V7638_CANCEL", symbol, name, summary=f"{name} 형 지정가 대기 주문 취소")

    # ---------------------------------------------------------------- ⑤⑥⑦ 매수 보류 / 해제
    hold_word = re.search(_HOLD, raw)
    if hold_word and (has_buy or re.search(r"보류", raw)) and not has_sell:
        release = bool(re.search(r"(?:" + _HOLD + r")\s*(?:을|를)?\s*(?:" + _RELEASE + r")", raw)) \
            or bool(re.search(r"매수\s*재개", raw))
        if named and not says_all:
            symbol, name = named[0]
            if release:
                return Direct("V7638_HOLD_OFF", symbol, name, summary=f"{name} 매수 보류 해제 → 다시 로직대로 자동매수")
            return Direct("V7638_HOLD", symbol, name,
                          summary=f"{name} 자동매수 보류(신규 1차·2·3차 추가매수 모두) · 매도는 그대로 · '{name} 보류 해제'까지")
        if release:
            return Direct("V7638_HOLD_ALL_OFF", summary="모든 종목 매수 보류 해제 → 다시 로직대로 자동매수")
        if negative:
            return None
        return Direct("V7638_HOLD_ALL",
                      summary="모든 종목 자동매수 보류(신규 1차·2·3차 추가매수·종가배팅) · 매도와 형 직접 주문은 그대로 · 해제하거나 오늘 장 끝날 때까지")
    if re.search(r"매수\s*재개", raw) and not negative:
        if named and not says_all:
            symbol, name = named[0]
            return Direct("V7638_HOLD_OFF", symbol, name, summary=f"{name} 매수 보류 해제 → 다시 로직대로 자동매수")
        return Direct("V7638_HOLD_ALL_OFF", summary="모든 종목 매수 보류 해제 → 다시 로직대로 자동매수")

    # ---------------------------------------------------------------- 주문이 아닌 문장은 넘긴다
    if negative or re.search(_COND, raw) or re.search(_FUTURE, raw):
        return None
    if re.search(r"순매수|순매도|매수세|매도세|매수\s*신호|매도\s*신호|왜|\?", raw):
        return None
    if has_buy == has_sell:            # 둘 다 없거나 둘 다 있으면 직접 주문으로 보지 않는다
        return None

    price, amount = money_parts(raw)
    quantity = quantity_of(raw)
    symbol, name = target()

    # ---------------------------------------------------------------- ①②③ 매수
    if has_buy:
        if not symbol:
            return Direct("ERROR", errors=["어느 종목인지 종목명이나 6자리 코드를 적어주세요."])
        if not named and not selected_symbol:
            return Direct("ERROR", errors=["종목을 찾지 못했습니다. 종목명이나 6자리 코드를 적어주세요."])
        errors = []
        if price and price < 1:
            errors.append("가격이 잘못됐습니다.")
        if quantity:
            how = f"{quantity:,}주"
        elif amount:
            how = f"{amount:,.0f}원어치"
        else:
            how = f"{FIRST_NOTIONAL:,.0f}원어치(1차 금액)"
        when = f"지정가 {price:,.0f}원 (지금 그 값 이하면 바로, 아니면 그 값이 올 때까지 오늘 대기)" if price else "지금 바로(매도1호가)"
        extra = " · 보유 중이라 추가로 삽니다" if symbol in held else ""
        return Direct("V7638_BUY" if not errors else "ERROR", symbol, name, quantity=quantity, amount=amount, price=price,
                      summary=f"{name} {how} 매수 · {when}{extra} · 형 지시 최우선(시장가드·보류·한도 무시)", errors=errors)

    # ---------------------------------------------------------------- ④ 매도
    if not symbol:
        return Direct("ERROR", errors=["어느 종목인지 종목명이나 6자리 코드를 적어주세요."])
    errors = []
    if symbol not in held:
        errors.append(f"{name}은(는) 지금 보유 중이 아닙니다.")
    pct = percent_of(raw)
    if re.search(r"절반|반만|반\s*(?:매도|팔)", raw):
        mode, value, how = "절반", 0.0, "절반"
    elif quantity:
        mode, value, how = "수량", float(quantity), f"{quantity:,}주"
    elif pct:
        if not 0 < pct <= 100:
            errors.append("매도 비율은 0~100% 사이로 적어주세요.")
        mode, value, how = "비율", pct, f"{pct:g}%"
    else:
        mode, value, how = "전량", 0.0, "전량"
    when = f"지정가 {price:,.0f}원 (지금 그 값 이상이면 바로, 아니면 그 값이 올 때까지 오늘 대기)" if price else "지금 바로(매수1호가)"
    return Direct("V7638_SELL" if not errors else "ERROR", symbol, name, quantity=quantity, price=price,
                  sell_mode=mode, sell_value=value, summary=f"{name} {how} 매도 · {when}", errors=errors)


# -------------------------------------------------------------------- 실행 판단(순수)
def buy_quantity(order: dict, ask: float) -> int:
    """지금 매도1호가 기준 살 수량."""
    if ask <= 0:
        return 0
    if int(order.get("quantity") or 0) > 0:
        return int(order["quantity"])
    amount = float(order.get("amount") or 0) or FIRST_NOTIONAL
    return int(amount // ask)


def buy_ready(order: dict, ask: float) -> bool:
    price = float(order.get("price") or 0)
    return ask > 0 and (price <= 0 or ask <= price)


def sell_ready(order: dict, bid: float) -> bool:
    price = float(order.get("price") or 0)
    return bid > 0 and (price <= 0 or bid >= price)
