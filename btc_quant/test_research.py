import unittest
from technical import analyze
from flow import profile
class Tests(unittest.TestCase):
    def test_flat(self):
        b=[dict(h=101,l=99,c=100,v=1) for _ in range(80)]
        x=analyze(b)
        self.assertEqual(x["rsi"],50)
        self.assertEqual(x["adx"],0)
        self.assertEqual(x["atr"],2)
    def test_dedup(self):
        e=dict(kind="aggTrade",source="spot",trade_id=1,price=100,signed_btc=2)
        x=profile([e,e])
        self.assertEqual(x["cvd"],2)
        self.assertEqual(x["status"],"partial")
if __name__=="__main__":unittest.main()
