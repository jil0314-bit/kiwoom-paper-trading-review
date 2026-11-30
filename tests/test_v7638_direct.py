"""V7638 시험: 형 직접 지시(수량·지정가 매수/매도, 대기 주문, 전체/종목 매수 보류). 주문·네트워크 없음."""
from __future__ import annotations
import json, math, sys, tempfile, types, unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_s = types.ModuleType("msvcrt"); _s.LK_NBLCK = 2; _s.LK_LOCK = 1; _s.LK_UNLCK = 0; _s.LK_NBRLCK = 4; _s.LK_RLCK = 3
_s.locking = lambda *a, **k: None; sys.modules.setdefault("msvcrt", _s)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v7613_engine as base
engine, KST, V753, SYMBOL = base.engine, base.KST, base.V753, base.SYMBOL
import v7638_direct_rules as D

KNOWN = {"삼성전자": "005930", "삼성전자우": "005935", "에코프로": "086520", "엘리스": "0158S0"}


class ParseTests(unittest.TestCase):
    def ask(self, text, held=("005930",)):
        return D.interpret(text, known_names=KNOWN, held=set(held))

    def test_brother_example_quantity_and_limit(self):
        r = self.ask("삼성전자 4주 20만원에 지금 매수해")
        self.assertEqual((r.kind, r.symbol, r.quantity, r.price), ("V7638_BUY", "005930", 4, 200000.0))

    def test_buy_amount_quantity_default(self):
        self.assertEqual(self.ask("에코프로 300만원어치 사").amount, 3_000_000.0)
        self.assertEqual(self.ask("에코프로 1억2천만원어치 매수").amount, 120_000_000.0)
        self.assertEqual(self.ask("에코프로 1주 7만2천원에 매수").price, 72_000.0)
        r = self.ask("에코프로 매수")
        self.assertEqual((r.kind, r.quantity, r.amount, r.price), ("V7638_BUY", 0, 0.0, 0.0))
        self.assertEqual(self.ask("삼성전자우 5주 매수").symbol, "005935")     # 긴 이름 먼저
        self.assertEqual(self.ask("엘리스 매수해줘").symbol, "0158S0")          # 영문 섞인 새 코드
        self.assertEqual(self.ask("005930 2주 매수").symbol, "005930")
        self.assertIn("추가로", self.ask("삼성전자 매수").summary)               # 보유 중이어도 산다

    def test_sell_forms(self):
        self.assertEqual((self.ask("삼성전자 10주 21만원에 매도").sell_mode, self.ask("삼성전자 10주 21만원에 매도").price),
                         ("수량", 210000.0))
        self.assertEqual(self.ask("삼성전자 절반 팔아").sell_mode, "절반")
        self.assertEqual(self.ask("삼성전자 30% 매도").sell_value, 30.0)
        self.assertEqual(self.ask("삼성전자 팔아").sell_mode, "전량")
        self.assertEqual(self.ask("에코프로 팔아").kind, "ERROR")                # 보유 아님

    def test_holds_and_cancel(self):
        self.assertEqual(self.ask("모든 종목 매수 보류").kind, "V7638_HOLD_ALL")
        self.assertEqual(self.ask("전체 매수 보류").kind, "V7638_HOLD_ALL")
        self.assertEqual(self.ask("매수 보류 해제").kind, "V7638_HOLD_ALL_OFF")
        self.assertEqual(self.ask("매수 재개").kind, "V7638_HOLD_ALL_OFF")
        self.assertEqual(self.ask("에코프로 매수 보류").kind, "V7638_HOLD")
        self.assertEqual(self.ask("에코프로 보류 해제").kind, "V7638_HOLD_OFF")
        self.assertEqual(self.ask("대기 주문 모두 취소").kind, "V7638_CANCEL")
        self.assertEqual(self.ask("에코프로 주문 취소").symbol, "086520")

    def test_not_orders(self):
        for text in ("에코프로 사지 마", "에코프로 오르면 매수", "내일 에코프로 매수", "외국인 순매수 강하다",
                     "에코프로 왜 매수 안돼?", "삼성전자 매도하지 마"):
            self.assertIsNone(self.ask(text), text)


class Quote(SimpleNamespace):
    pass


class Broker(base.FakeBroker):
    def buy(self, symbol, quantity, quote, reason, *, stop_loss_pct=None, take_profit_pct=None, pattern=""):
        if symbol in self.positions:
            raise ValueError("동일 종목 중복매수 차단")
        price = quote.best_ask
        fee = price * quantity * self.settings.commission_pct
        if price * quantity + fee > self.cash:
            raise ValueError("PAPER 현금 부족")
        self.cash -= price * quantity + fee
        self.sequence += 1
        self.positions[symbol] = V753.Position(symbol, quantity, price, datetime.now(KST), price, price * 0.9,
                                               price * 1.02, fee, pattern, True)
        fill = V753.Fill(f"PAPER-{self.sequence:06d}", datetime.now(KST), symbol, "BUY", quantity, price, fee, 0.0, -fee, reason)
        self._record_fill(fill)
        return fill


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.patches = [mock.patch.object(engine, "V7613_STATE_FILE", self.folder / "split.json"),
                        mock.patch.object(engine, "V7613_VIEW_FILE", self.folder / "view.json"),
                        mock.patch.object(engine, "V7620_OVERRIDE_FILE", self.folder / "override.json"),
                        mock.patch.object(engine, "V7638_FILE", self.folder / "direct.json"),
                        mock.patch.object(engine, "V7638_MASTER_FILE", self.folder / "master.json")]
        for p in self.patches:
            p.start()
        self.item = base.probe(self.folder)
        self.item.broker = Broker()
        self.item.settings = self.item.broker.settings
        self.item.strategy = SimpleNamespace(mark_exit=lambda s: None, mark_entry=lambda s: None)
        self.item.last_position_observation_at = {}
        self.item.names = {}
        self.item._v7609_cost_rates = lambda: (0.00015, 0.0018)
        self.item._v7619_conservative = lambda now=None: (False, "")
        self.item._print_sell = lambda fill: None
        self.item._save_command_state = lambda: None
        self.item.trailing_stop_pct = {}
        self.item._fresh_enriched_quote = lambda s, side: self.quote
        self.set_price(10000)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def set_price(self, price, symbol=SYMBOL):
        self.quote = Quote(price=float(price), best_ask=float(price), best_bid=float(price), timestamp=datetime.now(KST),
                           symbol=symbol, spread_pct=0.001, name="시험종목")
        self.item.client.get_quote = lambda s: self.quote
        self.item.client.get_orderbook = lambda s, fresh, side="buy": self.quote

    def apply(self, **command):
        command.setdefault("command_id", f"c{len(self.item.broker.recorded)}-{command.get('kind')}-{command.get('price', 0)}")
        command.setdefault("symbol", SYMBOL)
        command.setdefault("name", "시험종목")
        return self.item._v7638_apply(command)

    def test_buy_now_quantity_creates_position(self):
        message = self.apply(kind="V7638_BUY", quantity=4)
        self.assertIn("4주", message)
        self.assertEqual(self.item.broker.positions[SYMBOL].quantity, 4)

    def test_buy_default_amount_and_add_without_symbol_cap(self):
        self.apply(kind="V7638_BUY")                                 # 1차 금액 100만 → 99주(슬리피지 포함 가격)
        first = self.item.broker.positions[SYMBOL].quantity
        self.assertGreater(first, 90)
        self.set_price(9000)
        self.apply(kind="V7638_BUY", amount=20_000_000, command_id="big")   # 종목 1천만 한도보다 큼
        pos = self.item.broker.positions[SYMBOL]
        self.assertGreater(pos.quantity * pos.entry_price, 15_000_000)
        self.assertLess(pos.entry_price, 10000)                         # 가중평균 평단

    def test_limit_buy_waits_then_fills_on_tick(self):
        message = self.apply(kind="V7638_BUY", quantity=10, price=9500)
        self.assertIn("대기 등록", message)
        self.assertNotIn(SYMBOL, self.item.broker.positions)
        data = json.loads((self.folder / "direct.json").read_text(encoding="utf-8"))
        self.assertEqual([o["status"] for o in data["orders"]], ["대기"])
        self.item._v7638_master_tried = engine._v7638_today()
        self.item._v7638_tick()                                          # 아직 10,000원 → 대기
        self.assertNotIn(SYMBOL, self.item.broker.positions)
        self.set_price(9500)
        self.item._v7638_tick_mono = 0.0
        self.item._v7638_tick()
        self.assertEqual(self.item.broker.positions[SYMBOL].quantity, 10)
        data = json.loads((self.folder / "direct.json").read_text(encoding="utf-8"))
        self.assertEqual(data["orders"][0]["status"], "체결")
        self.item._v7638_tick_mono = 0.0
        self.item._v7638_tick()                                          # 다시 체결되지 않음
        self.assertEqual(self.item.broker.positions[SYMBOL].quantity, 10)

    def test_limit_price_above_market_fills_now(self):
        self.apply(kind="V7638_BUY", quantity=3, price=12000)
        self.assertEqual(self.item.broker.positions[SYMBOL].quantity, 3)

    def test_cash_shortage_rejected(self):
        self.item.broker.cash = 50_000
        with self.assertRaises(ValueError):
            self.apply(kind="V7638_BUY", quantity=10)

    def test_sell_partial_quantity_and_not_held(self):
        with self.assertRaises(ValueError):
            self.apply(kind="V7638_SELL", sell_mode="전량")
        self.apply(kind="V7638_BUY", quantity=10)
        with mock.patch.object(engine, "paper_partial_sell", create=True) as partial:
            calls = []
            self.item._manual_sell = lambda s, mode, value=None: calls.append((s, mode, value)) or "ok"
            self.apply(kind="V7638_SELL", sell_mode="수량", sell_value=4, command_id="s1")
            self.apply(kind="V7638_SELL", sell_mode="수량", sell_value=40, command_id="s2")   # 보유보다 많으면 전량
        self.assertEqual(calls, [(SYMBOL, "수량", 4.0), (SYMBOL, "전량", None)])

    def test_limit_sell_waits_for_price(self):
        self.apply(kind="V7638_BUY", quantity=10)
        calls = []
        self.item._manual_sell = lambda s, mode, value=None: calls.append(mode) or "ok"
        self.assertIn("대기 등록", self.apply(kind="V7638_SELL", sell_mode="전량", price=10500, command_id="ls"))
        self.assertEqual(calls, [])
        self.set_price(10500)
        self.item._v7638_master_tried = engine._v7638_today()
        self.item._v7638_tick_mono = 0.0
        self.item._v7638_tick()
        self.assertEqual(calls, ["전량"])

    def test_hold_all_blocks_auto_buys_and_close_bet_until_released(self):
        self.assertFalse(self.item._v7619_blocked(SYMBOL, "신규1차"))
        self.apply(kind="V7638_HOLD_ALL")
        self.assertTrue(self.item._v7619_blocked(SYMBOL, "신규1차"))
        self.assertTrue(self.item._v7619_blocked("999990", "추가매수"))
        self.item.logger = base.SilentLogger()
        with mock.patch.object(engine, "_V7638_BASE_CLOSE_BET", return_value=True) as close_bet:
            self.assertFalse(self.item._v7628_buy({"symbol": SYMBOL, "name": "시험"}, datetime.now(KST)))
            close_bet.assert_not_called()
        # 형 직접 주문은 보류 중에도 된다
        self.apply(kind="V7638_BUY", quantity=2)
        self.assertEqual(self.item.broker.positions[SYMBOL].quantity, 2)
        self.apply(kind="V7638_HOLD_ALL_OFF")
        self.assertFalse(self.item._v7619_blocked(SYMBOL, "신규1차"))

    def test_symbol_hold_only_that_symbol_and_survives_restart(self):
        self.apply(kind="V7638_HOLD")
        self.assertTrue(self.item._v7619_blocked(SYMBOL, "추가매수"))
        self.assertFalse(self.item._v7619_blocked("999990", "신규1차"))
        fresh = base.probe(self.folder)
        fresh._v7619_conservative = lambda now=None: (False, "")
        self.assertTrue(fresh._v7619_blocked(SYMBOL, "신규1차"))
        self.apply(kind="V7638_HOLD_OFF")
        self.assertFalse(self.item._v7619_blocked(SYMBOL, "신규1차"))

    def test_cancel_pending(self):
        self.apply(kind="V7638_BUY", quantity=10, price=9000)
        self.assertIn("1건", self.apply(kind="V7638_CANCEL", symbol="", command_id="cx"))
        data = json.loads((self.folder / "direct.json").read_text(encoding="utf-8"))
        self.assertEqual(data["orders"][0]["status"], "취소")

    def test_next_day_clears_hold_all_and_pending_keeps_symbol_hold(self):
        yesterday = (datetime.now(KST) - timedelta(days=1)).strftime("%Y%m%d")
        (self.folder / "direct.json").write_text(json.dumps({
            "date": yesterday, "hold_all": {"at": "x"}, "hold": {SYMBOL: {"name": "시험"}},
            "orders": [{"id": "o1", "status": "대기", "side": "BUY", "symbol": SYMBOL, "price": 1}]}), encoding="utf-8")
        data = engine._v7638_read(self.folder / "direct.json")
        self.assertEqual((data["hold_all"], list(data["hold"]), data["orders"]), ({}, [SYMBOL], []))

    def test_route_through_apply_command(self):
        message = engine._v7609_apply_command(self.item, {"kind": "V7638_HOLD_ALL", "command_id": "r1"})
        self.assertIn("보류", message)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
