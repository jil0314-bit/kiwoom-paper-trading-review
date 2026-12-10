"""V7645 시험: 현재가 기준 총자산(예수금 + 보유 전 종목 현재가×수량), 합계칸 글자. 주문·네트워크 없음."""
from __future__ import annotations
import subprocess, sys, tempfile, types, unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_s = types.ModuleType("msvcrt"); _s.LK_NBLCK = 2; _s.LK_LOCK = 1; _s.LK_UNLCK = 0; _s.LK_NBRLCK = 4; _s.LK_RLCK = 3
_s.locking = lambda *a, **k: None; sys.modules.setdefault("msvcrt", _s)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v7613_engine as base
engine = base.engine


class TotalAssetTests(unittest.TestCase):
    def test_cash_plus_market_value_of_every_position(self):
        folder = Path(tempfile.mkdtemp())
        with mock.patch.object(engine, "V7613_STATE_FILE", folder / "s.json"), mock.patch.object(engine, "V7613_VIEW_FILE", folder / "v.json"):
            item = base.probe(folder)
            item.broker.cash = 900_000_000.0
            item.broker.settings = SimpleNamespace(initial_cash=1_000_000_000.0)
            V = base.V753
            now = datetime.now(base.KST)
            item.broker.positions = {
                "111111": V.Position("111111", 100, 10000.0, now, 10000.0, 0.0, 10050.0, 0.0, engine.PATTERN, True),
                "222222": V.Position("222222", 10, 50000.0, now, 50000.0, 0.0, 50250.0, 0.0, engine.PATTERN, True),
            }
            item.latest_quotes = {"111111": SimpleNamespace(price=9000.0)}     # 222222는 현재가 없음 → 평단
            got = item._v7645_total_assets()
            self.assertAlmostEqual(got["holdings_value"], 100 * 9000 + 10 * 50000)
            self.assertAlmostEqual(got["total_assets"], 900_000_000 + 1_400_000)
            self.assertEqual(got["start_capital"], 1_000_000_000.0)

    def test_summary_text(self):
        self.assertEqual(engine.v7645_asset_text({"total_assets": 986_450_123.0, "start_capital": 1e9}), "986,450,123 (-1.35%)")
        self.assertEqual(engine.v7645_asset_text({}), "-")
        self.assertIn(engine.V7645_ASSET_NAME, "총자산(현재가)")


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
