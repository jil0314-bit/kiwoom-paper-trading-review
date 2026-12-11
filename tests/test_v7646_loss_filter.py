"""V7646 2단계안 + V7647 한 번 정리 시험. 네트워크 없음(받기는 가짜)."""
from __future__ import annotations
import json, subprocess, sys, tempfile, time, types, unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_s = types.ModuleType("msvcrt"); _s.LK_NBLCK = 2; _s.LK_LOCK = 1; _s.LK_UNLCK = 0; _s.LK_NBRLCK = 4; _s.LK_RLCK = 3
_s.locking = lambda *a, **k: None; sys.modules.setdefault("msvcrt", _s)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v7613_engine as base
engine = base.engine
import v7646_financial_rules as F


def payload(keys, rows, consensus=()):
    titles = [{"key": k, "isConsensus": "N"} for k in keys] + [{"key": k, "isConsensus": "Y"} for k in consensus]
    return {"financeInfo": {"trTitleList": titles,
                            "rowList": [{"title": t, "columns": {k: {"value": str(v)} for k, v in cols.items()}} for t, cols in rows.items()]}}


INNO_A = payload(["202312", "202412", "202512"], {"영업이익": {"202312": -159, "202412": -329, "202512": -722, "202612": -500},
                                                  "매출액": {"202312": 2, "202412": 0, "202512": 27}}, consensus=["202612"])
INNO_Q = payload(["202512", "202603", "202606", "202609"], {"매출액": {"202512": 10, "202603": 12, "202606": 9, "202609": 15},
                                                            "영업이익": {"202512": -200, "202603": -150, "202606": -180, "202609": -160},
                                                            "부채비율": {"202609": 80}, "유보율": {"202609": 900}})


def fin(annual_op=(), annual_sales=(), consensus=None, q_op=(), q_sales=(), debt=None, reserve=None):
    return {"annual_op": [list(x) for x in annual_op], "annual_sales": [list(x) for x in annual_sales], "consensus_op": consensus,
            "quarter_op": [list(x) for x in q_op], "quarter_sales": [list(x) for x in q_sales], "debt_ratio": debt, "reserve_ratio": reserve}


class RuleTests(unittest.TestCase):
    def test_extract(self):
        got = F.extract(INNO_A, INNO_Q)
        self.assertEqual(got["annual_op"], [["202312", -159.0], ["202412", -329.0], ["202512", -722.0]])
        self.assertEqual(got["consensus_op"], -500.0)
        self.assertEqual(len(got["quarter_sales"]), 4)
        self.assertEqual((got["debt_ratio"], got["reserve_ratio"]), (80.0, 900.0))
        self.assertEqual(F.extract({}, {})["annual_op"], [])

    def test_hard(self):
        self.assertEqual(F.classify(fin(), "관리종목")[0], F.HARD)
        self.assertEqual(F.classify(fin(reserve=-60))[0], F.HARD)                                  # 자본잠식 60%
        self.assertEqual(F.classify(fin(reserve=-40))[0], "")
        self.assertEqual(F.classify(fin(q_sales=[("a", 5), ("b", 6), ("c", 7), ("d", 8)]))[0], F.HARD)   # 연매출 26억
        self.assertEqual(F.classify(fin(annual_sales=[("2025", 20)]))[0], F.HARD)                  # 분기 자료 없으면 연간
        self.assertEqual(F.flag_text({"state": "관리종목", "auditInfo": "투자주의환기종목", "orderWarning": "0"}), "관리종목·투자주의환기")
        self.assertEqual(F.flag_text({"state": "증거금100%", "auditInfo": "정상", "orderWarning": "3"}), "")   # 단기과열은 상장 위험 아님
        self.assertEqual(F.flag_text({"state": "", "auditInfo": "정상", "orderWarning": "2"}), "정리매매")

    def test_first_only(self):
        tier, why = F.classify(F.extract(INNO_A, INNO_Q))                                          # 이노스페이스: 연매출 46억이라 1단계 아님
        self.assertEqual(tier, F.FIRST_ONLY); self.assertIn("3년 연속", why)
        self.assertEqual(F.classify(fin(annual_op=[("2025", 400)], consensus=150))[0], F.FIRST_ONLY)    # 예상 반토막
        self.assertEqual(F.classify(fin(annual_op=[("2025", 400)], consensus=250))[0], "")
        self.assertEqual(F.classify(fin(annual_op=[("2025", 400)], q_op=[("a", 20), ("b", 30), ("c", 25), ("d", 17)]))[0], F.FIRST_ONLY)  # 4분기 92억
        self.assertEqual(F.classify(fin(q_sales=[("a", 40), ("b", 20), ("c", 25), ("d", 30)]))[0], F.FIRST_ONLY)   # 평균 28.75억
        self.assertEqual(F.classify(fin(debt=250, q_op=[("a", -1), ("b", -2), ("c", 1), ("d", -1)]))[0], F.FIRST_ONLY)
        self.assertEqual(F.classify(fin(debt=250, q_op=[("a", 5), ("b", 5), ("c", 5), ("d", 5)]))[0], "")     # 부채만 높으면 통과
        self.assertEqual(F.classify(fin(annual_op=[("2024", -10), ("2025", -20)]))[0], "")                  # 2년 적자는 통과
        self.assertEqual(F.classify(fin()), ("", ""))                                                       # 자료 없음


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.patches = [mock.patch.object(engine, "V7646_CACHE_FILE", self.folder / "fin.json"),
                        mock.patch.object(engine, "V7638_MASTER_FILE", self.folder / "master.json"),
                        mock.patch.object(engine, "V7647_FILE", self.folder / "cleanup.json"),
                        mock.patch.object(engine, "V7613_STATE_FILE", self.folder / "s.json"),
                        mock.patch.object(engine, "V7613_VIEW_FILE", self.folder / "v.json")]
        for p in self.patches: p.start()
        self.item = base.probe(self.folder)

    def tearDown(self):
        for p in self.patches: p.stop()

    def put(self, code, data):
        self.item._v7646_cache()[code] = {"at": time.time(), "ok": True, "fin": data}

    def test_tiers_and_wrappers(self):
        self.put("462350", F.extract(INNO_A, INNO_Q))
        self.put("111111", fin(reserve=-70))
        self.assertEqual(self.item._v7646_tier("462350")[0], F.FIRST_ONLY)
        self.assertEqual(self.item._v7646_loss_reason("462350"), "")              # 1차는 허용
        self.assertIn("자본잠식", self.item._v7646_loss_reason("111111"))          # 아예 제외
        (self.folder / "master.json").write_text(json.dumps({"date": "x", "names": {}, "flags": {"222222": "관리종목"}}), encoding="utf-8")
        self.assertIn("관리종목", self.item._v7646_loss_reason("222222"))         # 실적 받기 전에도 거래소 지정으로 제외

    def test_old_format_cache_is_refetched(self):
        self.item._v7646_cache()["462350"] = {"at": time.time(), "ok": True, "years": [["2025", -1]]}
        def fake(code):
            self.put(code, F.extract(INNO_A, INNO_Q))
        with mock.patch.object(self.item, "_v7646_fetch", side_effect=fake) as fetched:
            self.assertEqual(self.item._v7646_tier("462350", fetch=True)[0], F.FIRST_ONLY)
            fetched.assert_called_once()

    def test_fetch_reads_annual_and_quarter(self):
        import urllib.request
        seen = []
        def opener(request, timeout=0):
            seen.append(request.full_url)
            return SimpleNamespace(read=lambda: json.dumps(INNO_A if "annual" in request.full_url else INNO_Q).encode())
        with mock.patch.object(urllib.request, "urlopen", side_effect=opener):
            self.item._v7646_fetch("462350")
        self.assertEqual(len(seen), 2)
        saved = json.loads((self.folder / "fin.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["462350"]["fin"]["annual_op"][-1], ["202512", -722.0])

    def test_adds_blocked_for_both_tiers(self):
        source = Path(engine.__file__).read_text(encoding="utf-8")
        self.assertIn("tier, loss = self._v7646_tier(symbol)", source)
        self.assertIn('loss = self._v7646_loss_reason(symbol, fetch=True)', source)     # 1차 관문: 1단계만
        self.assertIn('loss = self._v7646_loss_reason(code, fetch=True)', source)       # 종가매수: 1단계만

    def test_cleanup_sells_flagged_holdings_once(self):
        V = base.V753
        now = datetime(2026, 12, 11, 9, 5, tzinfo=base.KST)
        for code in ("462350", "005930", "111111"):
            self.item.broker.positions[code] = V.Position(code, 10, 1000.0, now, 1000.0, 0.0, 1010.0, 0.0, engine.PATTERN, True)
        self.put("462350", F.extract(INNO_A, INNO_Q))       # 실적부진 → 정리
        self.put("111111", fin(reserve=-70))                # 부실 → 정리
        self.put("005930", fin(annual_op=[("2025", 100)], consensus=120))   # 정상 → 유지
        sold = []
        def sell(order):
            sold.append(order["symbol"]); self.item.broker.positions.pop(order["symbol"], None); return "ok"
        self.item._v7638_sell_now = sell
        with mock.patch.object(engine.time, "monotonic", side_effect=[float(i * 10) for i in range(1, 40)]):
            for _ in range(8):
                self.item._v7647_cleanup_step(now)
        self.assertEqual(sorted(sold), ["111111", "462350"])
        state = json.loads((self.folder / "cleanup.json").read_text(encoding="utf-8"))
        self.assertTrue(state["done"])
        self.assertEqual([k["symbol"] for k in state["kept"]], ["005930"])
        fresh = base.probe(self.folder); fresh._v7638_sell_now = sell
        fresh.broker.positions["462350"] = self.item.broker.positions.get("005930")
        fresh._v7647_cleanup_step(now)                        # 한 번 끝나면 다시 안 함
        self.assertEqual(sorted(sold), ["111111", "462350"])

    def test_cleanup_waits_for_regular_session(self):
        self.item._v7638_sell_now = mock.Mock()
        self.item._v7647_cleanup_step(datetime(2026, 12, 11, 8, 59, tzinfo=base.KST))
        self.item._v7647_cleanup_step(datetime(2026, 12, 12, 10, 0, tzinfo=base.KST))     # 토요일
        self.assertFalse((self.folder / "cleanup.json").exists())


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
