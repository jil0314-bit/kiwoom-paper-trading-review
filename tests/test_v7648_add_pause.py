"""V7648 시험: 지수 급락 진행 중 2·3차 추가매수 멈춤. 주문·네트워크 없음."""
from __future__ import annotations
import subprocess, sys, types, unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

_s = types.ModuleType("msvcrt"); _s.LK_NBLCK = 2; _s.LK_LOCK = 1; _s.LK_UNLCK = 0; _s.LK_NBRLCK = 4; _s.LK_RLCK = 3
_s.locking = lambda *a, **k: None; sys.modules.setdefault("msvcrt", _s)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v7613_engine as base
engine = base.engine
NOW = datetime(2026, 12, 11, 9, 30, tzinfo=base.KST)


def snap(state="NORMAL", daily=(-0.01, -0.005), age=10):
    return SimpleNamespace(state=state, daily_changes=daily, measured_at=NOW - timedelta(seconds=age))


class PauseTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.item = base.probe(Path(tempfile.mkdtemp()))

    def test_states_and_day_drop(self):
        it = self.item
        it._market_snapshot = snap(); self.assertEqual(it._v7648_add_pause(NOW), "")
        it._market_snapshot = snap("SHOCK"); self.assertIn("SHOCK", it._v7648_add_pause(NOW))
        it._market_snapshot = snap("RECOVERY_WAIT"); self.assertIn("RECOVERY_WAIT", it._v7648_add_pause(NOW))
        it._market_snapshot = snap("CAUTION"); self.assertEqual(it._v7648_add_pause(NOW), "")
        it._market_snapshot = snap("NORMAL", (-0.045, -0.03)); self.assertIn("-4.5%", it._v7648_add_pause(NOW))   # 12/11 09:27
        it._market_snapshot = snap("NORMAL", (-0.019, -0.01)); self.assertEqual(it._v7648_add_pause(NOW), "")
        it._market_snapshot = snap("SHOCK", age=600); self.assertEqual(it._v7648_add_pause(NOW), "")    # 오래된 판정은 무시
        del it._market_snapshot; self.assertEqual(it._v7648_add_pause(NOW), "")
        it._market_snapshot = snap("SHOCK")
        orig = engine.V7648_ENABLED
        try:
            engine.V7648_ENABLED = False; self.assertEqual(it._v7648_add_pause(NOW), "")
        finally:
            engine.V7648_ENABLED = orig

    def test_wired_before_add_signal(self):
        src = Path(engine.__file__).read_text(encoding="utf-8")
        body = src[src.index("    def _v7613_try_add("):]
        body = body[:body.index("\n    def ", 10)]
        self.assertLess(body.index("self._v7648_add_pause(now)"), body.index("self._v7613_regular_bars(raw)"))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
