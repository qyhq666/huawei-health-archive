"""Synthetic data only, including the boundary between practice and formal tracking."""
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from library import write_record, TZ
import weekly
import export_report as export
from score import daily_score, year_dates, shade, PALETTE, heat_values, heat_text, heat_count, HEAT_COLORS
from report_data import period_data, comparison, points_for, weight_change, session_pace


class DashboardData(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.today=date(2027,1,3)
        self.now=datetime(2027,1,3,19,tzinfo=TZ)
        clock=patch("weekly._now",return_value=self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def index(self,rows):
        for year in {r["日期"][:4] for r in rows}:
            write_record(self.root,year+"/核对结果/每日索引.json",[r for r in rows if r["日期"].startswith(year)])

    def test_calendar(self):
        for year,count in ((2026,365),(2027,365),(2028,366),(2000,366)):
            days=year_dates(year)
            self.assertEqual(len(days),count)
            self.assertEqual(set(days.values()),{date(year,1,1)+timedelta(days=i) for i in range(count)})
            self.assertTrue(all(r==(d.weekday()+1)%7 for (c,r),d in days.items()))
        self.assertEqual(shade(None),PALETTE[0])
        self.assertNotEqual(shade(0),shade(None))
        self.assertEqual(shade(100),PALETTE[-1])

    def test_heatmap_readings_are_independent(self):
        a,b=self.today,self.today-timedelta(days=1)
        days={a:(83,[("睡眠",91)]),b:(None,[])}
        rows={a:{"睡眠":{"评分":91},"步数日记录":{"步数":9999},
              "已存运动":[{"项目":"快走"},{"项目":"游泳"},{"项目":"快走"}]},
              b:{"睡眠":{"夜间睡眠_分钟":438},"日间活动快照":{"指标":{"锻炼时长_分钟":12}}}}
        self.assertEqual(heat_values("score",rows,days),{a:83,b:None})
        self.assertEqual(heat_values("sleep",rows,days),{a:91,b:None})
        self.assertEqual(heat_values("steps",rows,days),{a:9999,b:None})
        activities=heat_values("sport",rows,days)
        self.assertEqual(heat_text("sport",activities[a]),"快走 × 2、游泳")
        self.assertEqual(heat_text("sport",activities[b]),"暂无运动记录")
        self.assertEqual(heat_count("sport",activities),1)
        self.assertEqual(shade(activities[b],"sport"),PALETTE[0])
        self.assertEqual(shade(activities[a],"sport"),shade(("游泳",),"sport"))
        self.assertNotIn("睡眠",heat_text("score",83))
        self.assertEqual(heat_text("sleep",91),"睡眠 91 分")
        self.assertNotEqual(heat_text("steps",None),heat_text("steps",0))

    def test_heatmap_limits_and_step_sources(self):
        for mode in ("score","sleep"):
            self.assertEqual([shade(v,mode) for v in (0,60,70,80,90)],list(HEAT_COLORS[mode]))
            self.assertEqual(shade(100,mode),HEAT_COLORS[mode][-1])
            self.assertEqual(shade(None,mode),PALETTE[0])
        for n in (0,9999,None):
            self.assertEqual(shade(n,"steps"),PALETTE[0])
        self.assertEqual([shade(v,"steps") for v in (10000,12000,14000,16000,20000)],list(HEAT_COLORS["steps"]))
        self.assertEqual(heat_text("steps",9999),"9,999 步")
        row={"步数日记录":{"步数":9999,"读取时间":"2027-01-03T10:00+08:00"},
             "日间活动快照":{"指标":{"目标步数":5000,"步数":10000},"读取时间":"2027-01-03T11:30+08:00"}}
        data=heat_values("steps",{self.today:row},{self.today:(None,[])})
        self.assertEqual(data[self.today],10000)
        self.assertEqual(heat_count("steps",data),1)

    def test_score_does_not_penalize_missing_sources(self):
        self.assertIsNone(daily_score({}, {},60)[0])
        self.assertEqual(daily_score({"睡眠":{"评分":85}}, {},60)[0],85)
        self.assertEqual(daily_score({"已存运动":[{"时长_秒":7200}],"睡眠":{"评分":80}},{"状态_1至5":3},60)[0],80)
        self.assertEqual(daily_score({"日间活动快照":{"指标":{"锻炼时长_分钟":0}}},{},60)[0],0)
        self.assertIsNone(daily_score({"已存运动":[{"时长_秒":320}]},{},None)[0])

    @staticmethod
    def run_row(day,seconds):
        return {"日期":day,"已存运动":[{"时间":day+"T08:00:00+08:00","项目":"户外跑步","时长_秒":seconds,"距离_米":5000}]}

    def test_formal_reports_exclude_practice_period(self):
        a=self.run_row("2026-12-31",2000)
        b=self.run_row("2027-01-01",1800)
        self.index([a,b])
        for kind in ("rolling","week","month"):
            doc=weekly.report(self.root,self.today,kind,formal=True)
            self.assertEqual(doc["start"],"2027-01-01")
            self.assertEqual(doc["through"],"2027-01-03")
            self.assertEqual(doc["agent_data"]["本期"]["运动时长合计_秒"],1800)
            self.assertEqual(doc["agent_data"]["参照期"]["已存运动次数"],0)
            self.assertEqual(len(period_data(self.root,doc)),3)
            path=weekly.save_report(self.root,self.today,kind,formal=True)
            self.assertEqual(path.parents[1].name,"2027")
        self.assertEqual(weekly.report(self.root,self.today,"rolling")["agent_data"]["本期"]["已存运动次数"],2)
        self.assertIsNone(weekly.report(self.root,date(2027,1,11),"rolling",formal=True)["through"])
        with patch("weekly._now",return_value=datetime(2026,12,29,14,tzinfo=TZ)):
            self.assertIsNone(weekly.report(self.root,date(2027,1,1),"rolling",formal=True)["through"])
        self.assertEqual(weekly.report(self.root,date(2026,12,31),"day",formal=True)["agent_data"]["本期"]["运动时长合计_秒"],2000)

    def test_workout_reference(self):
        first=self.run_row("2026-12-30",1423)
        second=self.run_row("2027-01-01",1600)
        third=self.run_row("2027-01-03",1550)
        self.index([first,second,third])
        doc=weekly.session_report(self.root,third["已存运动"][0],formal=True)
        stats=doc["agent_data"]["户外跑步"]
        self.assertEqual(stats["用于比较的同类次数"],1)
        self.assertEqual(stats["此前同类中位数_时长_秒"],1600)
        self.assertEqual(session_pace(stats),"5′10″ / 公里")
        self.assertEqual(session_pace({"折算配速_秒每100米":119.9}),"2′00″ / 100 米")

    def test_midnight(self):
        records=[{"夜间睡眠_分钟":431,"页面入睡时刻":s} for s in ("23:55","00:00","00:05","错误")]
        self.assertEqual(weekly.sleep_clock(records),(3,0,5))
        self.assertEqual(weekly.sleep_clock(records[:2]),(2,None,None))

    def test_mixed_readings_sparse_and_zero(self):
        a=self.run_row("2027-01-01",3600)
        a["已存运动"]*=2
        a["步数日记录"]={"步数":123,"读取时间":"2027-01-01T09:35+08:00"}
        a["日间活动快照"]={"指标":{"步数":245},"读取时间":"2027-01-01T14:00+08:00"}
        a["已存称重"]=[{"测量时间":"2027-01-01T08:00+08:00","体重_公斤":71},
                    {"测量时间":"2027-01-01T17:00+08:00","体重_公斤":73}]
        b={"日期":"2027-01-03","步数日记录":{"步数":0},"已存称重":[
            {"测量时间":"2027-01-03T09:00+08:00","体重_公斤":71}]}
        self.index([a,b])
        write_record(self.root,"2027/日常记录/每日补充/2027-01-02.json",{"日期":"2027-01-02","摄入_千卡":0,"状态_1至5":4})
        report=weekly.report(self.root,self.today,"month",formal=True)
        points=period_data(self.root,report)
        self.assertEqual([i["weight"] for i in points],[72,None,71])
        self.assertEqual([i["steps"] for i in points],[245,None,0])
        self.assertEqual([i["minutes"] for i in points],[60,None,None])
        self.assertEqual([i["intake"] for i in points],[None,0,None])
        self.assertEqual([i["mood"] for i in points],[None,4,None])
        self.assertEqual(report["agent_data"]["本期"]["记录日平均步数"],122.5)
        self.assertIn("-1.00",weight_change(points))
        self.assertEqual(len(points_for(points,"weight")),3)
        self.assertEqual(list(comparison(report["agent_data"]["本期"],{})),[])

    def test_rolling_navigation_across_years(self):
        self.assertEqual(export.range_for(self.today,"rolling"),(date(2026,12,28),self.today))
        self.assertEqual(export.shift(self.today,"rolling",-1),date(2026,12,27))
        self.assertEqual(export.range_for(date(2027,1,7),"rolling")[0],date(2027,1,1))


    def test_explicit_zero_and_corrupt_values(self):
        self.assertEqual(daily_score({"睡眠":{"评分":0}},{},None)[0],0)
        self.assertEqual(daily_score({"已存运动":[{"时长_秒":float("nan")}]},{"状态_1至5":True},30)[0],None)
        self.assertEqual(daily_score({"日间活动快照":{"指标":{"锻炼时长_分钟":8,"目标锻炼时长_分钟":"无"}}},{},20)[0],None)

    def test_manual_only_export_filters_notes_and_respects_formal_boundary(self):
        from datetime import datetime as real_datetime
        class TestDate(real_datetime):
            @classmethod
            def now(cls,tz=None): return cls(2027,1,3,18,tzinfo=tz)
        self.index([self.run_row("2026-12-31",900)])
        write_record(self.root,"2027/日常记录/每日补充/2027-01-02.json",{"日期":"2027-01-02","摄入_千卡":1991,"状态_1至5":4,"备注":"只在本机"})
        doc=weekly.report(self.root,self.today,"rolling",formal=True)
        with patch("export_report.datetime",TestDate):
            data=export.prepare(self.root,self.today,"rolling",doc)
            self.assertIn("2027-01-02",data)
            self.assertIn("1991",data)
            self.assertNotIn("2026-12-31",data)
            self.assertNotIn("只在本机",data)
            year=export.annual(self.root,self.today)
            self.assertIn("1991",year)
            self.assertNotIn("只在本机",year)

    def test_annual_scoring_goal_does_not_regrade_trial_year(self):
        from score import read_year
        self.index([self.run_row("2026-12-31",1800),self.run_row("2027-01-01",1800)])
        write_record(self.root,"2026/日常记录/今日概览/2026-12-31.json",{"指标":{"目标锻炼时长_分钟":60}})
        self.assertIsNone(read_year(self.root,2027,self.today)[2][date(2027,1,1)][0])
        write_record(self.root,"2027/日常记录/今日概览/2027-01-02.json",{"指标":{"目标锻炼时长_分钟":30}})
        self.assertEqual(read_year(self.root,2027,self.today)[2][date(2027,1,1)][0],100)
        self.assertEqual(read_year(self.root,2026,self.today)[2][date(2026,12,31)][0],50)
