"""V7649·V7650 시험: 종가매수 종목 2차 = 원래 3차 자리 / 밤사이 나스닥 급락 날 멈춤 / 나스닥·수급 자료 해석. 주문·네트워크 없음."""
from __future__ import annotations
import sys, types, unittest, tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

_s = types.ModuleType("msvcrt"); _s.LK_NBLCK = 2; _s.LK_LOCK = 1; _s.LK_UNLCK = 0; _s.LK_NBRLCK = 4; _s.LK_RLCK = 3
_s.locking = lambda *a, **k: None; sys.modules.setdefault("msvcrt", _s)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v7613_engine as base
engine = base.engine
R = base.R
F = engine._FEED50
KST = base.KST
SYMBOL = base.SYMBOL


class CloseBuySecondTests(base.V7613Tests):
    """base.V7613Tests의 setUp/opened를 그대로 쓰고 시험은 아래 것만 돈다."""

    def _close_buy(self):
        item, entry_time = self.opened()
        info = item._v7613_info(SYMBOL)
        info["fills"][0]["reason"] = "V7640|종가|시험"
        item._v7650_started = True          # 시험에서는 나스닥 조회 스레드를 띄우지 않는다
        bars = base.history(base.DAY.replace(hour=9, minute=30)) + [
            base.make_bar(base.DAY.replace(hour=10, minute=0), 10000, 10010, 9990, 10000, 1000)]
        return item, bars

    def test_skip_second_then_buy_at_third_point(self):
        item, bars = self._close_buy()
        self.assertTrue(item._v7649_close_buy_rule(SYMBOL))
        seq2 = base.add_sequence(base.DAY.replace(hour=10, minute=1), 10000)
        now2 = seq2[-1].timestamp + timedelta(minutes=1, seconds=5)
        base.set_quote(item, seq2[-1].close)
        self.assertFalse(item._v7613_try_add(SYMBOL, bars + seq2, now2))          # 원래 2차 자리: 안 산다
        info = item._v7613_info(SYMBOL)
        self.assertEqual(info["tranche"], 1)
        self.assertEqual(info["v7649_skip"]["price"], seq2[-1].close)
        self.assertIn("건너뜀", info["watch"])
        self.assertEqual(len(item.broker.recorded), 0)
        self.assertFalse(item._v7613_try_add(SYMBOL, bars + seq2, now2))          # 같은 봉 반복해도 그대로
        # 원래 3차 자리(건너뛴 2차 가격 아래 재출현) → 2차 200만
        seq3 = base.add_sequence(seq2[-1].timestamp + timedelta(minutes=1), info["v7649_skip"]["price"])
        now3 = seq3[-1].timestamp + timedelta(minutes=1, seconds=5)
        base.set_quote(item, seq3[-1].close)
        self.assertTrue(item._v7613_try_add(SYMBOL, bars + seq2 + seq3, now3))
        info = item._v7613_info(SYMBOL)
        self.assertEqual(info["tranche"], 2)
        self.assertTrue(R.NOTIONALS[1] * 0.99 <= info["fills"][-1]["notional"] <= R.NOTIONALS[1])
        self.assertLess(info["fills"][-1]["price"], info["v7649_skip"]["price"])
        # 더는 없음(3차 금지)
        seq4 = base.add_sequence(seq3[-1].timestamp + timedelta(minutes=1), info["last_fill_price"])
        now4 = seq4[-1].timestamp + timedelta(minutes=1, seconds=5)
        self.assertFalse(item._v7613_try_add(SYMBOL, bars + seq2 + seq3 + seq4, now4))
        self.assertIn("종가매수 2차까지 완료", item._v7613_info(SYMBOL)["watch"])

    def test_first_signal_not_below_skip_price_is_ignored(self):
        item, bars = self._close_buy()
        seq2 = base.add_sequence(base.DAY.replace(hour=10, minute=1), 10000)
        base.set_quote(item, seq2[-1].close)
        item._v7613_try_add(SYMBOL, bars + seq2, seq2[-1].timestamp + timedelta(minutes=1, seconds=5))
        skip = item._v7613_info(SYMBOL)["v7649_skip"]["price"]
        seq3 = base.add_sequence(seq2[-1].timestamp + timedelta(minutes=1), skip + 300)   # 건너뛴 자리보다 위 → 신호 아님
        now3 = seq3[-1].timestamp + timedelta(minutes=1, seconds=5)
        self.assertFalse(item._v7613_try_add(SYMBOL, bars + seq2 + seq3, now3))
        self.assertEqual(item._v7613_info(SYMBOL)["tranche"], 1)

    def test_night_nasdaq_pause(self):
        item, bars = self._close_buy()
        seq2 = base.add_sequence(base.DAY.replace(hour=10, minute=1), 10000)
        now2 = seq2[-1].timestamp + timedelta(minutes=1, seconds=5)
        item._v7650_nq = {"price": 21000.0, "night": -0.0267, "night_window": "x", "measured_at": now2.isoformat()}
        base.set_quote(item, seq2[-1].close)
        self.assertFalse(item._v7613_try_add(SYMBOL, bars + seq2, now2))
        info = item._v7613_info(SYMBOL)
        self.assertIn("멈춤", info["watch"]); self.assertNotIn("v7649_skip", info)
        item._v7650_nq["night"] = -0.01                                        # -1% 는 멈추지 않음
        self.assertFalse(item._v7613_try_add(SYMBOL, bars + seq2, now2))
        self.assertIn("v7649_skip", item._v7613_info(SYMBOL))

    def test_minute_position_keeps_three_tranches(self):
        item, entry_time = self.opened()
        self.assertFalse(item._v7649_close_buy_rule(SYMBOL))


# base 클래스의 시험은 여기서 다시 돌리지 않는다
for _name in [n for n in dir(base.V7613Tests) if n.startswith("test_")]:
    setattr(CloseBuySecondTests, _name, None)


def chart(points, prev=21000.0, price=None):
    return {"chart": {"result": [{"meta": {"regularMarketPrice": price or points[-1][1], "previousClose": prev},
                                  "timestamp": [int(t.timestamp()) for t, _ in points],
                                  "indicators": {"quote": [{"close": [c for _, c in points]}]}}]}}


class FeedTests(unittest.TestCase):
    def test_nq_night_and_session(self):
        d0 = datetime(2026, 12, 10, 15, 30, tzinfo=KST)
        pts = [(d0 - timedelta(minutes=5), 21000.0), (d0, 21000.0), (d0 + timedelta(hours=10), 20500.0),
               (datetime(2026, 12, 11, 8, 55, tzinfo=KST), 20370.0), (datetime(2026, 12, 11, 9, 0, tzinfo=KST), 20400.0),
               (datetime(2026, 12, 11, 10, 0, tzinfo=KST), 20500.0)]
        now = datetime(2026, 12, 11, 10, 1, tzinfo=KST)
        s = F.nq_summary(chart(pts, prev=20600.0), now)
        self.assertAlmostEqual(s["night"], 20370 / 21000 - 1)
        self.assertAlmostEqual(s["session"], 20500 / 20400 - 1)
        self.assertIn("밤사이", F.night_pause(s, now))
        self.assertIn("밤-3.0%", F.nq_text(s))
        early = F.nq_summary(chart(pts[:3]), datetime(2026, 12, 11, 7, 0, tzinfo=KST))
        self.assertIsNone(early["night"]); self.assertEqual(F.night_pause(early, now), "")   # 08:55 전에는 미정
        self.assertEqual(F.night_pause(s, now + timedelta(hours=2)), "")                    # 30분 넘게 묵은 자료
        self.assertIsNone(F.nq_summary({"chart": {"result": []}}, now))

    def test_monday_uses_friday_close(self):
        self.assertEqual(F.prev_weekday(datetime(2026, 12, 14).date()).isoformat(), "2026-12-11")

    def test_flow_parsers(self):
        rows = [{"inds_cd": "001_AL", "inds_nm": "종합(KOSPI)", "cur_prc": "+506432", "flu_rt": "-536",
                 "frgnr_netprps": "-26,647", "orgn_netprps": "-5203", "ind_netprps": "+23093"}]
        k = F.kiwoom_total(rows)
        self.assertEqual(k["foreign"], -26647.0); self.assertEqual(k["index_rate_raw"], "-536")
        self.assertIsNone(F.kiwoom_total([{"inds_cd": "002_AL"}]))
        n = F.naver_trend({"bizdate": "20261211", "personalValue": "-2,433", "foreignValue": "+5,738", "institutionalValue": "-3,033"})
        self.assertEqual(n["foreign"], 5738.0)
        self.assertTrue(F.flow_window(datetime(2026, 12, 11, 10, 0, tzinfo=KST)))
        self.assertFalse(F.flow_window(datetime(2026, 12, 12, 10, 0, tzinfo=KST)))

    def test_wiring(self):
        src = Path(engine.__file__).read_text(encoding="utf-8")
        body = src[src.index("    def _v7613_try_add("):]
        body = body[:body.index("\n    def ", 10)]
        self.assertLess(body.index("self._v7648_add_pause(now)"), body.index("self._v7650_night_pause(now)"))
        self.assertLess(body.index("self._v7650_night_pause(now)"), body.index("_SPLIT13.replay("))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
