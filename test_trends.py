"""Offline checks for measurement order, missing nights and readable chart labels."""
import unittest
from trends import samples,measure,calendar_slots,reading,weighings
from charts import estimates


class TrendTests(unittest.TestCase):
    def test_nights_without_records_are_gaps(self):
        data=[("2027-01-04","夜间睡眠","8小时","7小时32分钟","86"),
              ("2027-01-02","仅小睡","15分钟","—","—"),
              ("2027-01-01","夜间睡眠","6小时","6小时","80")]
        self.assertEqual([v for _,v in samples(data,"夜间睡眠")],[360,None,None,452])
        self.assertEqual([v for _,v in samples(data,"总睡眠")],[360,15,None,480])
        self.assertEqual([v for _,v in samples(data,"睡眠评分")],[80,None,None,86])
        self.assertEqual(measure(452,"夜间睡眠",True),"7:32")

    def test_individual_weighings(self):
        data=[("2027-01-04 14:00","65.3"),("2027-01-04 06:00","65.02"),
              ("2027-01-03 06:10","65.1")]
        self.assertEqual([v for _,v in samples(data,"体重")],[65.1,65.02,65.3])
        self.assertEqual(measure(65.3,"体重",True),"65.30")
        self.assertEqual(samples([],"体重"),[])

    def test_missing_is_different_from_zero(self):
        data=[("2027-01-01",)+("—",)*10+("0",)]
        self.assertEqual(samples(data,"清醒次数"),[("2027-01-01",0)])
        self.assertEqual(samples(data,"深睡"),[("2027-01-01",None)])
        self.assertEqual(measure(None,"清醒次数"),"未记录")

    def test_gap_keeps_every_weigh_in(self):
        points=[("2027-01-01 08:00",60),("2027-01-01 08:01",61),("2027-01-04 07:00",64)]
        slots=calendar_slots(points)
        self.assertEqual(slots,points[:2]+[("2027-01-02",None),("2027-01-03",None)]+points[2:])
        self.assertEqual(estimates([v for _,v in slots]),[None,None,62,63,None])
        self.assertEqual([p for p in slots if p[1] is not None],points)
        self.assertEqual(reading(None,62,"体重"),"估算 62.00 公斤")
        self.assertEqual(reading(60,None,"体重"),"60.00 公斤")
        self.assertEqual(calendar_slots([]),[])

    def test_sleep_only_estimates_interior(self):
        values=[None,360,None,None,450,None]
        fitted=estimates(values)
        self.assertEqual(fitted,[None,None,390,420,None,None])
        self.assertEqual(values,[None,360,None,None,450,None])
        self.assertEqual(reading(None,fitted[2],"夜间睡眠"),"估算 6 小时 30 分")
        self.assertEqual(reading(None,None,"夜间睡眠"),"未记录")
        self.assertEqual(estimates([None,None,0,None,2]),[None,None,None,1,None])
        for seq in ([],[None],[44],[44,None,None],[None,55],[84,84]):
            self.assertEqual(estimates(seq),[None]*len(seq))

    def test_overlay_preserves_same_minute_measurements(self):
        stamp="2027-01-01 08:00"
        rows=[(stamp,"60","sample","20"),(stamp,"61","sample","—"),(stamp,"62","sample","24")]
        weight=calendar_slots(weighings(rows,"体重"))
        fat=calendar_slots(weighings(rows,"脂肪率"))
        self.assertEqual([v for _,v in weight],[60,61,62])
        self.assertEqual([v for _,v in fat],[20,None,24])
        self.assertEqual(estimates([v for _,v in fat]),[None,22,None])
        self.assertEqual(samples(rows,"脂肪率"),[(stamp,20),(stamp,24)])
