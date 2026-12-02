"""V7640 시험: 일봉 종가매수(11/30 소급·12/1부터 매 평일 — V7640d), 분봉 1차로 등록. 주문·네트워크 없음."""
from __future__ import annotations
import json, sys, tempfile, types, unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_s = types.ModuleType("msvcrt"); _s.LK_NBLCK = 2; _s.LK_LOCK = 1; _s.LK_UNLCK = 0; _s.LK_NBRLCK = 4; _s.LK_RLCK = 3
_s.locking = lambda *a, **k: None; sys.modules.setdefault("msvcrt", _s)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v7613_engine as base
import test_v7638_direct as t38
import test_v7639_daily_watch as t39
engine, KST = base.engine, base.KST
import v7640_close_buy_rules as C


def rows_ending(day: str, kind="ㄴ"):
    rows = t39.rows_for(kind)
    # 날짜를 day로 끝나게 다시 매긴다
    from datetime import datetime as dt, timedelta
    end = dt.strptime(day, "%Y%m%d")
    for i, row in enumerate(reversed(rows)):
        row["d"] = (end - timedelta(days=i)).strftime("%Y%m%d")
    return rows


class ModeTests(unittest.TestCase):
    def test_windows(self):
        k = lambda *a: datetime(*a, tzinfo=KST)
        self.assertEqual(C.mode(k(2026, 11, 30, 23, 50)), "catchup")
        self.assertEqual(C.mode(k(2026, 12, 1, 8, 30)), "catchup")
        self.assertEqual(C.mode(k(2026, 12, 1, 9, 0)), "")
        self.assertEqual(C.mode(k(2026, 12, 1, 15, 5)), "scan")
        self.assertEqual(C.mode(k(2026, 12, 2, 15, 16)), "buy")
        self.assertEqual(C.mode(k(2026, 12, 3, 15, 16)), "buy")       # V7640d: 12/2 뒤에도 계속
        self.assertEqual(C.mode(k(2026, 12, 5, 15, 16)), "")          # 토요일 쉼
        self.assertEqual(C.mode(k(2026, 12, 7, 15, 5)), "scan")       # 다음 월요일
        self.assertEqual(C.mode(k(2026, 12, 3, 9, 30)), "")           # 장중엔 안 함
        self.assertEqual(C.mode(k(2026, 12, 3, 8, 20)), "catchup")    # V7643: 12/2 종가 소급
        self.assertEqual(C.target_day(k(2026, 12, 3, 8, 20)), "20261202")
        self.assertEqual(C.mode(k(2026, 12, 2, 20, 0)), "catchup")
        self.assertEqual(C.mode(k(2026, 12, 4, 8, 20)), "")           # 다른 날 아침엔 소급 없음
        self.assertEqual(C.target_day(k(2026, 12, 1, 8, 30)), "20261130")
        self.assertEqual(C.target_day(k(2026, 12, 2, 15, 16)), "20261202")

    def test_group_cap(self):
        items = [{"symbol": f"00000{i}"} for i in range(8)]
        kept = C.cap_groups(items, lambda code: "화장품" if code < "000006" else "")
        self.assertEqual(len(kept), 7)                                   # 화장품 6개 중 5개만 + 업종 모름 2개

    def test_signal_either(self):
        rows = rows_ending("20261130")
        reason = C.signal(rows, v7628_signal=lambda r: None, v7639_classify=t39.W.classify)
        self.assertIn("ㄴ 5일선 지지", reason)
        self.assertIn("분봉로직 일봉판", C.signal(rows, v7628_signal=lambda r: {"reason": "x"}, v7639_classify=lambda r: None))
        self.assertIsNone(C.signal(rows, v7628_signal=lambda r: None, v7639_classify=lambda r: None))


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        folder = self.folder = Path(self.tmp.name)
        self.patches = [mock.patch.object(engine, name, folder / f"{name}.json") for name in
                        ("V7613_STATE_FILE", "V7613_VIEW_FILE", "V7620_OVERRIDE_FILE", "V7638_FILE", "V7640_FILE",
                         "V7644_AUDIT_DIR")]
        for p in self.patches:
            p.start()
        item = self.item = base.probe(folder)
        item.broker = t38.Broker()
        item.settings = item.broker.settings
        item.strategy = SimpleNamespace(mark_exit=lambda s: None, mark_entry=lambda s: None)
        item.last_position_observation_at = {}
        item.names = {}
        item._v7609_cost_rates = lambda: (0.00015, 0.0018)
        item.buy_blocked = set()
        self.daily = {"000777": rows_ending("20261130", "ㄴ") + [dict(d="20261201", o=1, h=1, l=1, c=1, v=1)],
                      "000888": rows_ending("20261130", "below")}
        item._v7628_daily_rows = lambda code: [dict(r) for r in self.daily[code]]
        item._v7640_universe = lambda: [("000777", "지지종목"), ("000888", "아래종목")]

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def run_until_done(self, now):
        for _ in range(20):
            self.item._v7640_next = 0.0
            self.item._v7640_step(now)
            day = C.target_day(now)
            if self.item._v7640_load()["days"].get(day, {}).get("phase") == "done":
                break

    def test_catchup_buys_at_1130_close_and_registers_split(self):
        self.run_until_done(datetime(2026, 12, 1, 8, 20, tzinfo=KST))
        pos = self.item.broker.positions["000777"]
        close = self.daily["000777"][-2]["c"]                       # 12/1 장전 줄은 빼고 11/30 종가
        self.assertAlmostEqual(pos.entry_price, close, delta=close * 0.002)
        self.assertGreaterEqual(pos.quantity * pos.entry_price, 900_000)
        self.assertNotIn("000888", self.item.broker.positions)
        self.assertEqual(self.item._v7613_info("000777")["tranche"], 1)   # 분봉 분할매수 1차로 등록
        saved = json.loads((self.folder / "V7640_FILE.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["days"]["20261130"]["bought"], ["000777"])
        # 다시 켜도 또 사지 않는다
        fresh_positions = dict(self.item.broker.positions)
        self.item._v7640_data = None
        self.run_until_done(datetime(2026, 12, 1, 8, 40, tzinfo=KST))
        self.assertEqual(self.item.broker.positions, fresh_positions)

    def test_close_buy_outside_budget(self):
        self.run_until_done(datetime(2026, 12, 1, 8, 20, tzinfo=KST))
        with mock.patch.object(engine, "V7630_CARRY_OUTSIDE_BUDGET", True):
            self.assertEqual(self.item._v7613_committed(), 0.0)

    def test_close_buy_not_counted_in_concurrent_cap(self):
        self.run_until_done(datetime(2026, 12, 1, 8, 20, tzinfo=KST))
        seen = {}
        def original(signal, quote, equity, cash, positions):
            seen["n"] = len(positions)
            return SimpleNamespace(approved=True, reason="ok", quantity=1)
        self.item.risk = SimpleNamespace(approve_entry=original)
        self.item.logger = base.SilentLogger()
        self.item._v7640c_install_cap()
        with mock.patch.object(engine, "V7642_NO_POSITION_CAP", False):
            self.item.risk.approve_entry(SimpleNamespace(symbol="123456"), None, 0, 0, self.item.broker.positions)
        self.assertEqual(len(self.item.broker.positions), 1)
        self.assertEqual(seen["n"], 0)                      # 종가매수 종목은 상한 계산에서 빠짐
        many = {f"{i:06d}": object() for i in range(50)}
        self.item.risk.approve_entry(SimpleNamespace(symbol="999999"), None, 0, 0, many)
        self.assertEqual(seen["n"], 0)                      # V7642: 50종목 보유여도 상한 없음
        self.item.risk.approve_entry(SimpleNamespace(symbol="000007"), None, 0, 0, many)
        self.assertEqual(seen["n"], 1)                      # 이미 보유 확인용으로 그 종목만 넘김

    def test_hold_all_blocks(self):
        self.item._v7638_apply({"kind": "V7638_HOLD_ALL", "command_id": "h"})
        self.run_until_done(datetime(2026, 12, 1, 8, 20, tzinfo=KST))
        self.assertNotIn("000777", self.item.broker.positions)

    def test_v7643_catchup_dec2_close_and_two_per_loop(self):
        self.daily["000777"] = rows_ending("20261202", "ㄴ") + [dict(d="20261203", o=1, h=1, l=1, c=1, v=1)]
        self.run_until_done(datetime(2026, 12, 3, 8, 20, tzinfo=KST))
        pos = self.item.broker.positions["000777"]
        close = self.daily["000777"][-2]["c"]                       # 12/3 장전 줄은 빼고 12/2 종가
        self.assertAlmostEqual(pos.entry_price, close, delta=close * 0.002)
        self.assertIn("12/2 종가 소급체결", self.item._v7613_info("000777")["fills"][0]["reason"])
        calls = []
        self.item.broker.positions["000001"] = object()
        self.item._v7640c_install_cap = lambda: None
        self.item._v7640d_install = lambda: None
        self.item._v7638_tick = lambda: None
        self.item._v7639_step = lambda now: None
        self.item._v7640_step = lambda now: None
        with mock.patch.object(engine, "_V7638_BASE_MONITOR", lambda s: calls.append(1) or True):
            self.item._monitor_one_position()
        self.assertEqual(len(calls), 2)                              # 한 바퀴에 보유 2종목

    def test_v7644_audit_saves_daily_rows_of_bought(self):
        self.run_until_done(datetime(2026, 12, 1, 8, 20, tzinfo=KST))
        self.item._v7644_next = 0.0
        self.item._v7644_audit_step()
        saved = json.loads((self.folder / "V7644_AUDIT_DIR.json" / "20261130.json").read_text(encoding="utf-8"))
        stock = saved["stocks"]["000777"]
        self.assertEqual(stock["rows"][-1]["d"], "20261130")          # 그날까지만(다음 날 줄 없음)
        self.assertIn("5일선", stock["reason"])

    def test_nothing_on_weekend(self):
        self.item._v7640_step(datetime(2026, 12, 5, 15, 16, tzinfo=KST))
        self.assertEqual(self.item._v7640_load()["days"], {})

    def test_v7640d_adds_on_close_buy_outside_budget(self):
        self.run_until_done(datetime(2026, 12, 1, 8, 20, tzinfo=KST))
        info = self.item._v7613_info("000777")
        today = datetime.now(KST).isoformat()
        info["fills"].append({"tranche": 2, "time": today, "price": 1.0, "quantity": 1, "notional": 2_000_000.0,
                              "reason": "V7613_2차분할|x"})
        with mock.patch.object(engine, "V7630_CARRY_OUTSIDE_BUDGET", True):
            self.assertEqual(self.item._v7613_committed(), 0.0)      # 종가매수 종목의 오늘 2차도 한도 밖

    def test_v7640d_monitor_delay_raised_and_v7628_off(self):
        self.item.logger = base.SilentLogger()
        self.item.max_monitor_delay_sec = 45.0
        with mock.patch.object(engine, "V7642_NO_POSITION_CAP", False):
            self.item._v7640d_install()
        self.assertEqual(self.item.max_monitor_delay_sec, 150.0)
        self.item._v7640d_installed = False
        self.item._v7640d_install()                                      # V7642: 상한 없음 → 지연 차단도 끔
        self.assertGreater(self.item.max_monitor_delay_sec, 1e8)
        called = []
        with mock.patch.object(engine, "_V7640D_BASE_V7628_STEP", lambda s, n: called.append(n)):
            self.item._v7628_step(datetime(2026, 12, 3, 15, 5, tzinfo=KST))
            self.assertEqual(called, [])                                 # 옛 종가배팅은 꺼짐
            self.item._v7640d_keep_v7628 = True
            self.item._v7628_step(datetime(2026, 12, 3, 15, 5, tzinfo=KST))
            self.assertEqual(len(called), 1)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
