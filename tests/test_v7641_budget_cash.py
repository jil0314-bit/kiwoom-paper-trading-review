"""V7641 시험: 하루 운용한도 해제(예수금 다 쓸 때까지, 모의 검증용). 주문·네트워크 없음."""
from __future__ import annotations
import sys, tempfile, types, unittest
from pathlib import Path
from unittest import mock

_s = types.ModuleType("msvcrt"); _s.LK_NBLCK = 2; _s.LK_LOCK = 1; _s.LK_UNLCK = 0; _s.LK_NBRLCK = 4; _s.LK_RLCK = 3
_s.locking = lambda *a, **k: None; sys.modules.setdefault("msvcrt", _s)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v7613_engine as base
engine = base.engine


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.item = base.probe(Path(self.tmp.name))
        self.item.broker = base.FakeBroker(cash=300_000_000.0)
        self.item.settings = self.item.broker.settings
        self.item._v7613_committed = lambda: 80_000_000.0          # 오늘 이미 8,000만 매입(옛 한도 5,000만 초과)

    def tearDown(self):
        self.tmp.cleanup()

    def test_limit_is_cash_when_on(self):
        with mock.patch.object(engine, "V7641_BUDGET_TO_CASH", True):
            self.assertEqual(self.item._v7641_limit(80_000_000.0), 380_000_000.0)
            self.assertTrue(self.item._v7613_cash_allows_new("005930"))

    def test_old_limit_when_off(self):
        with mock.patch.object(engine, "V7641_BUDGET_TO_CASH", False):
            self.assertEqual(self.item._v7641_limit(80_000_000.0), 50_000_000.0)
            self.assertFalse(self.item._v7613_cash_allows_new("005930"))

    def test_cash_runs_out_blocks(self):
        self.item.broker.cash = 3_000_000.0                         # 1차 100만 + 3차 자리 600만이 안 남음
        with mock.patch.object(engine, "V7641_BUDGET_TO_CASH", True):
            self.assertFalse(self.item._v7613_cash_allows_new("005930"))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
