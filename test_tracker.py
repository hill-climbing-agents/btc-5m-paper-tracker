import sqlite3, unittest
import server as app

class TrackerTests(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(":memory:")
        self.c.row_factory=sqlite3.Row
        app.setup(self.c)
        self.addCleanup(self.c.close)
    def test_only_preopen_and_never_replaced(self):
        for timestamp in [0,297,300,310]:
            self.assertFalse(app.lock(self.c,300,.8,300,1,timestamp))
        self.assertTrue(app.lock(self.c,300,.8,300,1,257))
        self.assertFalse(app.lock(self.c,300,.2,300,-1,290))
        self.assertEqual(self.c.execute("SELECT side FROM calls").fetchone()[0],1)
    def test_closed_candles_only_and_no_double_count(self):
        app.lock(self.c,300,.3,400,-1,260)
        bars=[(t,100,101,98,99,10,5) for t in range(300,600,60)]
        app.settle(self.c,bars,599,False)
        self.assertEqual(app.report(self.c)["summary"]["total"],0)
        app.settle(self.c,bars[:-1],610,False)
        self.assertEqual(app.report(self.c)["summary"]["total"],0)
        app.settle(self.c,bars,610,False)
        app.settle(self.c,bars,615,False)
        s=app.report(self.c)["summary"]
        self.assertEqual((s["total"],s["correct"],s["wins"]),(1,1,1))
        self.assertAlmostEqual(s["gross"],1000)
        self.assertAlmostEqual(s["net"],1000)
    def test_wrong_call_loses_whole_stake(self):
        app.lock(self.c,300,.8,400,1,260)
        app.settle(self.c,[(t,100,101,98,99,10,5) for t in range(300,600,60)],610,False)
        s=app.report(self.c)["summary"]
        self.assertEqual((s["correct"],s["wins"]),(0,0))
        self.assertAlmostEqual(s["net"],-1000)
    def test_tie_and_costs(self):
        app.lock(self.c,300,.8,300,1,251)
        app.settle(self.c,[(t,100,100,100,100,1,.5) for t in range(300,600,60)],603,False)
        s=app.report(self.c)["summary"]
        # unchanged price counts as UP
        self.assertEqual((s["ties"],s["correct"],s["total"]),(0,1,1))
        self.assertAlmostEqual(s["net"],1000)
    def test_no_future_inputs(self):
        rows=[(i*60,100,102,98,101 if i%2 else 99,2,1) for i in range(1500)]
        target=1500*60
        first=app.train(rows,target)
        rows[-1]=(target-60,1,2,1,2,100,10)
        rows.append((target,500,1000,100,700,100,70))
        self.assertEqual(first,app.train(rows,target))
        with self.assertRaises(ValueError):app.train(rows[:100]+rows[101:],target)
    def test_unsure_calls_are_skipped(self):
        self.assertFalse(app.lock(self.c,300,.51,300,1,257))
        self.assertFalse(app.lock(self.c,300,.485,300,1,257))
        self.assertTrue(app.lock(self.c,300,.52,300,1,257))
    def test_skips_recorded_without_pnl(self):
        self.c.execute("INSERT INTO skips(start,locked,prob,samples,version) VALUES(300,257,.49,400,'t')")
        app.settle(self.c,[(t,100,101,98,99,10,5) for t in range(300,600,60)],610,False)
        r=app.report(self.c)
        self.assertEqual(r["skips"][0]["actual"],-1)
        self.assertEqual(r["skip_summary"],{"total":1,"lean_right":1})
        self.assertEqual(r["summary"]["total"],0)
        self.assertIn("300",r["skipped"])
    def test_breakdown_per_model_version(self):
        bars=[(t,100,101,98,99,10,5) for t in range(300,900,60)]
        app.lock(self.c,300,.3,400,-1,260)
        app.lock(self.c,600,.8,400,1,560)
        self.c.execute("UPDATE calls SET version='old' WHERE start=300")
        app.settle(self.c,bars,910,False)
        v=app.report(self.c)["by_version"]
        self.assertEqual([(x["version"],x["bets"],x["correct"],x["net"]) for x in v],
                         [("old",1,1,1000),(app.VERSION,1,0,-1000)])
    def test_usd_price_is_median_and_needs_two_sources(self):
        orig=app.usd_candles
        self.addCleanup(setattr,app,"usd_candles",orig); self.addCleanup(app.usd_cache.clear)
        app.usd_cache.clear()
        app.usd_candles=lambda t:{"a":{600:(100.,101.)},"b":{600:(102.,103.)},"c":{600:(110.,99.)}}
        self.assertEqual(app.usd_price(600,"open",603),102.)
        self.assertIsNone(app.usd_price(600,"close",650))   # minute not finished yet
        self.assertEqual(app.usd_price(600,"close",700),101.)
        app.usd_cache.clear()
        app.usd_candles=lambda t:{"a":{600:(100.,101.)}}
        self.assertIsNone(app.usd_price(600,"open",603))    # one source is not enough
if __name__=='__main__':unittest.main()
