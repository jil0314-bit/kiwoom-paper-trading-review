"""V7639 시험: 일봉 관찰(4위 안→밖 테마·업종, 조정·거래감소·5일선 위 ㄱ/ㄴ). 주문·네트워크 없음."""
from __future__ import annotations
import json, sys, tempfile, types, unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_s = types.ModuleType("msvcrt"); _s.LK_NBLCK = 2; _s.LK_LOCK = 1; _s.LK_UNLCK = 0; _s.LK_NBRLCK = 4; _s.LK_RLCK = 3
_s.locking = lambda *a, **k: None; sys.modules.setdefault("msvcrt", _s)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_v7613_engine as base
engine, KST = base.engine, base.KST
import v7639_daily_watch_rules as W


def rows_for(kind: str) -> list[dict]:
    """30일 평탄 → 2일 급등(+30%, 거래 5배) → 조정 3~4일(거래 줄어듦) → 오늘."""
    out, day = [], datetime(2026, 10, 1)
    price, vol = 10000.0, 300000.0
    for i in range(28):
        out.append(dict(d=(day + timedelta(days=i)).strftime("%Y%m%d"), o=price, h=price * 1.01, l=price * 0.99, c=price, v=vol))
    seq = [(11500, 600000), (13000, 500000)]                     # 1차 상승
    if kind == "ㄴ":
        seq += [(12600, 150000), (12550, 100000)]   # 5일선 위 유지하며 조정
    elif kind == "ㄱ":
        seq += [(12000, 200000), (11600, 150000), (11900, 120000), (12500, 100000)]   # 깼다가 재안착
    elif kind == "below":
        seq += [(12000, 200000), (11600, 150000), (11300, 120000), (11200, 100000)]   # 5일선 아래
    elif kind == "heavy":
        seq += [(12600, 150000), (12550, 400000)]   # 거래 안 줄어듦
    n = len(out)
    prev = price
    for j, (close, v) in enumerate(seq):
        out.append(dict(d=(day + timedelta(days=n + j)).strftime("%Y%m%d"), o=prev, h=max(prev, close) * 1.005,
                        l=min(prev, close) * 0.995, c=close, v=v * 3))      # V7640b 유동성 기준(20일 평균 20억) 넘게
        prev = close
    return out


class RuleTests(unittest.TestCase):
    def test_types(self):
        self.assertEqual(W.classify(rows_for("ㄴ"))["type"], "ㄴ 5일선 지지")
        self.assertEqual(W.classify(rows_for("ㄱ"))["type"], "ㄱ 5일선 재안착")
        self.assertIsNone(W.classify(rows_for("below")))        # 5일선 아래면 제외
        self.assertIsNone(W.classify(rows_for("heavy")))        # 거래가 안 줄면 제외
        self.assertIsNone(W.classify(rows_for("ㄴ")[:20]))       # 자료 부족
        thin = rows_for("ㄴ")
        for row in thin:
            row["v"] = row["v"] / 10                               # 거래대금이 작으면 제외(V7640b)
        self.assertIsNone(W.classify(thin))
        dead = rows_for("ㄴ")
        dead[-1]["v"] = dead[-3]["v"] * 0.05                       # 거래가 상승 때의 10% 미만 → 제외
        self.assertIsNone(W.classify(dead))

    def test_cooling_top4_to_out(self):
        days = {
            "20261126": {"ranks": {"반도체": 1, "로봇": 5}, "members": {"반도체": ["000001"], "로봇": ["000002"]}},
            "20261127": {"ranks": {"반도체": 3, "로봇": 2}, "members": {"반도체": ["000003"], "로봇": ["000002"]}},
            "20261130": {"ranks": {"반도체": 6, "로봇": 4}, "members": {"반도체": ["000004"]}},
        }
        found = W.cooling(days, "20261130")
        self.assertEqual([(x["name"], x["best"], x["now"]) for x in found], [("반도체", 1, 6)])   # 로봇은 아직 4위 안
        self.assertEqual(found[0]["members"], ["000001", "000003", "000004"])
        self.assertEqual(W.cooling(days, "20261127"), [])

    def test_candidates_from_collector_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / "themes").mkdir()
            for day, themes in (("2026-11-26", ["A", "B", "C", "D", "E"]), ("2026-11-27", ["B", "A", "C", "D", "E"]),
                                ("2026-11-30", ["B", "C", "D", "E", "A"])):
                (data / "themes" / f"{day}.json").write_text(json.dumps({"themes": [
                    {"name": n, "member_codes": [f"00000{i}"], "leaders": [{"code": "0158S0"}] if n == "A" else []}
                    for i, n in enumerate(themes, 1)]}), encoding="utf-8")
                folder = data / day / "snapshot-x"
                folder.mkdir(parents=True)
                (data / day / "latest.json").write_text(json.dumps({"folder": "snapshot-x"}), encoding="utf-8")
                (folder / "ranking.csv").write_text("rank,code,name,rate,price\n1,111111,가,29,1000\n2,222222,나,20,1000\n",
                                                    encoding="utf-8")
            (data / "stock_sectors.json").write_text(json.dumps({"items": {"111111": {"labels": ["반도체"]}}}), encoding="utf-8")
            cand = W.candidates(data, "20261130")
            self.assertIn("0158S0", cand)                    # 영문 섞인 코드도
            self.assertTrue(any("테마 A 1위→5위" in x for x in cand["0158S0"]))
            self.assertNotIn("111111", cand)                 # 업종 반도체는 계속 1위 → 밀려나지 않음


class EngineTests(unittest.TestCase):
    def test_step_builds_file_and_window_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            item = base.probe(folder)
            item.names = {"000777": "시험지지"}
            item.client.get_daily_bars = None
            daily = {"000777": rows_for("ㄴ"), "000888": rows_for("below")}
            item._v7628_daily_rows = lambda code: daily[code]
            with mock.patch.object(engine, "V7639_FILE", folder / "watch.json"), \
                    mock.patch.object(engine._WATCH39, "candidates",
                                      return_value={"000777": ["테마 반도체 1위→6위"], "000888": ["업종 화학 2위→7위"]}), \
                    mock.patch.object(engine, "_v7638_master_names", return_value={}):
                now = datetime.now(KST).replace(hour=10, minute=0)
                for _ in range(10):
                    state = getattr(item, "_v7639_state", None)
                    if state and state["phase"] == "idle":
                        break
                    if state:
                        state["next"] = 0.0
                    item._v7639_step(now)
                data = engine._v7639_read(folder / "watch.json")
            self.assertEqual([r["symbol"] for r in data["rows"]], ["000777"])
            self.assertEqual(data["rows"][0]["name"], "시험지지")
            self.assertEqual(data["rows"][0]["groups"], ["테마 반도체 1위→6위"])
            self.assertEqual(item._v7639_state["phase"], "idle")

    def test_outside_hours_does_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            item = base.probe(Path(tmp))
            item._v7639_step(datetime.now(KST).replace(hour=22))
            self.assertIsNone(getattr(item, "_v7639_state", None))


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=1)
