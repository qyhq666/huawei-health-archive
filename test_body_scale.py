"""Synthetic scale recordings only. No live phone or network is needed."""
from datetime import date,datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch,Mock
import unittest

import body_scale as scale
import device
from device import weight_groups,store_measure,Device,Paused,today_card
from library import TZ,js,records,write_record
from 核对 import build
from trends import samples,measure
from report_data import period_data
import weekly


def screen(*parts):
    return [(f"[30,{360+i*90}][1080,{429+i*90}]",s) for i,s in enumerate(parts)]


class ScaleTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.day=date(2027,1,2)
        self.now=datetime(2027,1,2,18,tzinfo=TZ)
        self.view=screen("返回","所有数据","2027/1/2 日均 70.00 公斤","收起",
                         "70.00 公斤 20.0% 28.0 公斤 12:34","70.00 公斤 20.0% 28.0 公斤 12:34",
                         "2026/12/27 日均 70.2 公斤","展开")
        self.rows=weight_groups(self.view)[0][3]
        self.top=screen("返回","测量记录","2027/01/02 下午12:34","70.00","公斤",
            "身体得分","76","分","BMI","23.5","脂肪率","20.0","%","骨骼肌量","28.0","公斤",
            "内脏脂肪等级","5","级","基础代谢率","1,500","千卡/日","骨盐量","3.0","公斤",
            "水分率","60.0","%","蛋白质","15.7","%","去脂体重","56","公斤","身体年龄","28","岁")
        self.tail=screen("返回","测量记录","人体成分","体重","70","水分","42","蛋白质","11",
                         "脂肪量","14","骨盐量","3.0","同龄人对比","脂肪量","7")

    def test_exact_same_minute_is_idempotent(self):
        self.assertEqual([r["同分钟序号"] for r in self.rows],[2,1])
        for r in self.rows:
            t=datetime.fromisoformat(r["测量时间"])
            self.assertTrue(store_measure(self.root,"体重记录",t,r))
            self.assertFalse(store_measure(self.root,"体重记录",t,dict(r,当日日均原文="日均变化")))
            self.assertTrue(scale.save_detail(self.root,r,self.top,self.tail))
            self.assertFalse(scale.save_detail(self.root,r,self.top,self.tail))
            self.assertEqual((self.root/scale.location(r)).stat().st_mode&0o077,0)
        stats=build(2027,self.root,self.day)
        self.assertEqual(stats["称重条数"],2)
        self.assertEqual(stats["称重与手机均值相符的日期数"],1)
        self.assertEqual(stats["体成分分项覆盖条数"],dict.fromkeys(scale.UNITS,2))
        values,bad=records(self.root,2027)
        self.assertFalse(bad)
        self.assertNotEqual(values[2][0][0],values[2][1][0])
        self.assertEqual([v for t,v in samples(values[2],"脂肪率")],[20,20])
        self.assertEqual([v for t,v in samples(values[2],"蛋白质量")],[11,11])
        with patch("weekly._now",return_value=self.now):
            doc=weekly.report(self.root,self.day,"day",formal=True)
            self.assertEqual(doc["agent_data"]["本期"]["称重次数"],2)
            self.assertNotIn("骨骼肌量",str(doc["agent_data"]))
            self.assertIn("骨骼肌量",str(doc["sections"]))

    def test_plain_and_detailed_same_minute(self):
        view=screen("返回","所有数据","2027/1/2 日均 70.00 公斤","收起",
                    "70.00 公斤 20.0% 28.0 公斤 12:34","70.00 公斤 12:34")
        pair=weight_groups(view)[0][3]
        self.assertEqual(len({scale.identity(r) for r in pair}),2)
        for r in pair:
            t=datetime.fromisoformat(r["测量时间"])
            self.assertTrue(store_measure(self.root,"体重记录",t,r))
            self.assertFalse(store_measure(self.root,"体重记录",t,r))
        scale.save_detail(self.root,pair[0],self.top,self.tail)
        info=build(2027,self.root,self.day)
        self.assertEqual((info["称重条数"],info["含体成分的称重条数"]),(2,1))
        data,bad=records(self.root,2027)
        self.assertFalse(bad)
        self.assertEqual(len({r[0] for r in data[2]}),2)
        self.assertEqual(len(samples(data[2],"脂肪率")),1)
        with patch("weekly._now",return_value=self.now):
            doc=weekly.report(self.root,self.day,"day",formal=True)
            self.assertEqual(doc["agent_data"]["本期"]["称重次数"],2)

    def test_detail_units_and_no_peers(self):
        values=scale.parse_detail(self.rows[0],self.top,self.tail)["指标"]
        self.assertEqual(set(values),set(scale.UNITS))
        self.assertEqual((values["水分率"],values["水分量"],values["蛋白质占比"],values["蛋白质量"]),(60,42,15.7,11))
        self.assertEqual(values["脂肪量"],14)
        self.assertEqual(measure(values["脂肪率"],"脂肪率"),"20%")
        self.assertEqual(values["基础代谢率"],1500)
        self.assertEqual(scale.format_value("内脏脂肪等级",0),"0 级")

    def test_refuse_mismatched_value_or_date(self):
        for before,after in [("下午","上午"),("01/02","01/03"),("70.00","70.02"),
                             ("20.0","21.0"),("28.0","27.9")]:
            top=[(b,s.replace(before,after)) for b,s in self.top]
            with self.assertRaises(ValueError):
                scale.parse_detail(self.rows[0],top,self.tail)
        with self.assertRaises(Paused):
            Device.measure_targets(self.view[:-3],self.day,self.rows)

    def test_capture_skips_verified_and_avoids_wrong_row(self):
        d=object.__new__(Device)
        d.progress=lambda s:None
        d.input=Mock(side_effect=[self.top,self.tail,self.view])
        with patch.object(device,"ROOT",self.root):
            d.scale_detail(self.view,self.day,self.rows,1)
            d.scale_detail(self.view,self.day,self.rows,1)
            self.assertEqual(d.input.call_count,3)
            self.assertEqual(d.input.call_args_list[0].args[1:],device.center(self.view[5][0]))
            self.assertIsNone(scale.load_detail(self.root,self.rows[0]))

    def test_summary_excludes_future_and_trial(self):
        def entry(day,when,value):
            return {"测量时间":day+"T"+when+"+08:00","体重_公斤":70,"体成分":{"脂肪率":value}}
        old,first,second="2026-12-31","2027-01-01","2027-01-02"
        days=[{"日期":first,"已存称重":[entry(first,"08:00",19),entry(first,"10:00",21)]},
              {"日期":second,"已存称重":[entry(second,"12:00",24),entry(second,"23:00",40)]}]
        write_record(self.root,"2026/核对结果/每日索引.json",[{"日期":old,"已存称重":[entry(old,"09:00",45)]}])
        write_record(self.root,"2027/核对结果/每日索引.json",days)
        with patch("weekly._now",return_value=self.now):
            doc=weekly.report(self.root,self.day,"week",formal=True)
            section=next(x["body"] for x in doc["sections"] if x["title"]=="体成分分项")
            self.assertIn("22%",section)
            self.assertNotIn("个百分点",section)
            data=period_data(self.root,doc)
            self.assertEqual([d["fat"] for d in data],[20,24])
            self.assertIsNone(data[0]["muscle"])

    def test_percent_changes_need_three_days_in_both_periods(self):
        def period(days,value):
            return {"body":{"水分率":{"天数":days,"均值":value,"次数":days}}}
        for count in (1,2,3):
            body=weekly._body_lines(period(3,50),period(count,49),"week","上周")
            self.assertEqual("个百分点" in str(body),count>=3)

    def test_new_scale_cutoff_does_not_affect_other_health_data(self):
        old=dict(self.rows[0],测量时间="2027-01-02T12:33+08:00")
        write_record(self.root,"2027/体重记录/旧.json",old)
        write_record(self.root,".称重起点.json",{"起始时间":"2027-01-02T12:34+08:00"})
        self.assertFalse(store_measure(self.root,"体重记录",datetime.fromisoformat(old["测量时间"]),old))
        write_record(self.root,"2027/运动记录/旧.json",{"时间":"2027-01-01T06:30+08:00","时长_秒":270,"项目":"户外跑步"})
        for r in self.rows:
            self.assertTrue(store_measure(self.root,"体重记录",datetime.fromisoformat(r["测量时间"]),r))
        stats=build(2027,self.root,self.day)
        self.assertEqual(stats["称重条数"],2)
        self.assertEqual(stats["运动列表条数"],1)
        data,bad=records(self.root,2027)
        self.assertEqual(len(data[2]),2)
        self.assertFalse(bad)

    def test_live_card_layout(self):
        top=[("[60,170][230,265]","今日")]+screen("设备","我的","3,000 / 8,000 步","实时动态",
            "活动热量","60","/ 500 千卡","锻炼时长","10","/ 30 分钟","活动小时数","3","/ 8 小时")
        self.assertEqual(len(today_card(top)),8)
        d=object.__new__(Device)
        ready=top[:1]+screen("运动记录","睡眠","体重管理")
        d.input=Mock(return_value=ready)
        self.assertIs(d.top(top),top)
        self.assertIs(d.home(top),ready)
        self.assertEqual(d.input.call_count,1)
