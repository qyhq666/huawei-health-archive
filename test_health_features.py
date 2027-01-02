"""Offline regression tests with synthetic observations. No hardware or network."""
from datetime import date,datetime,timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock,patch
from device import Device, Paused, persist_sleep
from library import js,TZ,write_record
from syncplan import Plan,read_state,write_state,REQUIRED
from sports_data import parts,groups,monthly,km,sport_color
from health_notes import dietary,pressure,readings
from 核对 import build
import vitals


class ArchiveChanges(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.day=date(2027,1,2)
        self.today=self.day+timedelta(days=3)
        self.now=datetime(2027,1,5,13,tzinfo=TZ)

    def test_automatic_cursor_waits_for_missing_fields(self):
        write_state(self.root,{"上次完整核对日":str(self.day)})
        plan=Plan(self.root,self.today)
        plan.lists_checked()
        for day in plan.days:
            plan.mark(day)
            for field in REQUIRED:
                if not (day==self.day and field=="情绪"):plan.verify(day,field)
        plan.finish()
        resumed=Plan(self.root,self.today)
        self.assertEqual(resumed.last,self.day)
        self.assertEqual(resumed.days,(self.today,self.day))
        self.assertTrue(resumed.verified(self.day,"压力"))
        self.assertFalse(resumed.verified(self.day,"情绪"))
        self.assertFalse(resumed.verified(self.today,"压力"))
        resumed.lists_checked()
        resumed.verify(self.day,"情绪")
        for key in REQUIRED:resumed.verify(self.today,key)
        resumed.mark(self.today)
        resumed.finish()
        self.assertEqual(Plan(self.root,self.today).last,self.today)
        self.assertEqual(Plan(self.root,self.today+timedelta(days=9)).count,10)

    def test_progress_is_not_advanced_by_an_unverified_day(self):
        p=Plan(self.root,self.today,start=self.day,end=self.day)
        p.mark(self.day)
        with self.assertRaises(ValueError):p.finish()
        self.assertFalse(read_state(self.root).get("每日完成"))

    def test_no_cross_year_or_leap_day_ambiguity(self):
        from library import workout
        text="游泳 2024年2月29日 下午1:45 100 米 0:05:00"
        self.assertTrue(workout(text,self.today)["时间"].startswith("2024-02-29"))
        self.assertTrue(workout(text.replace("2024年",""),date(2025,1,1))["时间"].startswith("2024-02-29"))

    def test_range_and_skips(self):
        write_state(self.root,{"上次完整核对日":"2026-12-29","自动同步起点":"2027-01-01",
                               "每日完成":{"2027-01-02":True,"2027-01-05":True,"2027-01-04":False}})
        p=Plan(self.root,self.today)
        self.assertEqual((p.count,len(p.days),p.skipped),(5,4,1))
        self.assertEqual(p.days[0],self.today)
        self.assertNotIn(self.day,p.targets)
        self.assertEqual(Plan(self.root,self.today,start=self.day,end=self.day,force=True).days,(self.day,))
        for start,end in ((self.today,self.day),(self.day,self.today+timedelta(days=1)),(self.today,None)):
            with self.assertRaises(ValueError):Plan(self.root,self.today,start=start,end=end)
        d=object.__new__(Device)
        d.start_view=Mock(side_effect=AssertionError)
        d.plan=Plan(self.root,self.today,start=self.day,end=self.day)
        self.assertIn("无需连接",d.sync())
        d.start_view.assert_not_called()

    def test_history_close_and_resume(self):
        write_state(self.root,{"上次完整核对日":"2026-12-30"})
        p=Plan(self.root,self.today,start=self.day,end=self.today)
        p.lists_checked({self.day})
        for d in p.days:
            p.mark(d)
            for k in REQUIRED:
                if d.day!=3 or k!="血氧饱和度":p.verify(d,k)
        # A verified day survives loss of power before finish.
        self.assertEqual(read_state(self.root)["每日完成"],{"2027-01-04":True})
        p.finish()
        new=Plan(self.root,self.today,start=self.day,end=self.today)
        self.assertEqual(new.skipped,1)
        self.assertEqual(new.remaining(),[self.today])
        self.assertEqual(new.core,{self.day,self.today})
        self.assertEqual(new.last,date(2026,12,30))
        self.assertFalse(new.verified(date(2027,1,3),"血氧饱和度"))
        self.assertTrue(new.verified(date(2027,1,3),"心率"))
        new.lists_checked()
        new.mark(self.today)
        for k in REQUIRED:new.verify(self.today,k)
        new.verify(date(2027,1,3),"血氧饱和度")
        new.finish()
        self.assertEqual(Plan(self.root,self.today,start=self.day,end=self.today).days,(self.today,))
        self.assertNotIn(str(self.today),read_state(self.root)["每日完成"])
        self.assertNotIn("区间断点",read_state(self.root))
        self.assertEqual((self.root/".同步进度.json").stat().st_mode&0o077,0)

    def test_cross_year_daily_flag_and_index(self):
        p=Plan(self.root,self.today,start=date(2026,12,31),end=date(2027,1,1))
        p.lists_checked()
        for d in p.days:p.mark(d)
        p.finish()
        self.assertEqual(p.incomplete,{date(2027,1,1)})
        self.assertEqual(p.done,{date(2026,12,31)})
        (self.root/"2026").mkdir()
        self.assertEqual(build(2026,self.root,self.today)["已完成同步天数"],1)
        self.assertTrue(js(self.root/"2026/核对结果/每日索引.json")[-1]["同步完成"])

    def test_range_never_writes_unselected_sports(self):
        write_state(self.root,{"每日完成":{"2027-01-03":True}})
        d=object.__new__(Device)
        d.today=self.today
        d.since=self.day
        d.plan=Plan(self.root,d.today,start=self.day,end=date(2027,1,4))
        d.progress=Mock()
        d.home=lambda x:x
        d.tap=lambda *args:[("x",k) for k in ["所有运动","全部时间","运动记录"]+
                           [f"户外跑步 1月{a}日 下午6:50 3 公里 0:16:21" for a in range(5,0,-1)]]
        d.input=Mock(return_value=[])
        with patch("device.ROOT",self.root):
            _,rows=d.sports([])
        self.assertEqual([r["时间"][:10] for r in rows],["2027-01-04","2027-01-02"])
        self.assertEqual(len(list((self.root/"2027/运动记录").glob("*.json"))),2)

    def test_step_only_and_scale_cutoff(self):
        d=object.__new__(Device)
        d.plan=Plan(self.root,self.today,start=self.day,end=self.day)
        d.plan.core.clear()
        d.tap=Mock(side_effect=AssertionError)
        self.assertEqual(d.weights([]),([],0))
        d.plan.checked.add(self.day)
        self.assertEqual(d.sleep([]),[])

    def test_grouping(self):
        events=[{"项目":name,"时长_秒":1800,"时间":"2027-01-01","距离_米":dist} for name,dist in
                [("泳池游泳",750),("户外跑步",3000),("泳池游泳",1250),("跳绳",None)]]
        self.assertEqual(parts(events,"minutes")["泳池游泳"],60)
        self.assertEqual(monthly(events,"hours")[0]["户外跑步"],.5)
        self.assertEqual(monthly(events,"count")[0]["泳池游泳"],2)
        self.assertEqual(len(monthly(events,"hours")),12)
        self.assertIn(("跳绳",1,None,0),groups(events))
        self.assertIn(("泳池游泳",2,2000,2),groups(events))
        self.assertEqual(km(750),"0.75 公里")
        self.assertNotEqual(sport_color("泳池游泳"),sport_color("户外跑步"))

    def test_meals_and_pressure(self):
        self.assertIsNone(dietary("",{"早餐":"400"})["摄入_千卡"])
        meals={"早餐":"400","午餐":"600","晚餐":"500","加餐":"125"}
        self.assertEqual(dietary("",meals)["摄入_千卡"],1625)
        self.assertEqual(dietary("1700",meals)["摄入_千卡"],1700)
        with self.assertRaises(ValueError):dietary("100",meals)
        for stamp in ("09:15","19:26"):
            self.assertTrue(pressure(self.root,self.day,stamp,"118","72","65",self.now))
            self.assertFalse(pressure(self.root,self.day,stamp,"118","72","65",self.now))
        with self.assertRaises(ValueError):pressure(self.root,self.day,"19:26","120","74",now=self.now)
        with self.assertRaises(ValueError):pressure(self.root,self.today,"19:26","120","74",now=self.now)
        with self.assertRaises(ValueError):pressure(self.root,self.day,"09:50","66","98",now=self.now)
        self.assertEqual(len(readings(self.root,2027)),2)
        self.assertFalse(readings(self.root,2027,self.today))

    def page(self,key,*lines):
        return [("[10,170][140,260]",vitals.PAGES[key])]+[
            ("[80,370][145,410]",s) for s in ["日","周","月","半年","年"]]+[
            ("[45,500][490,640]","1月2日 周六")]+[
            ("[70,706][560,780]",s) for s in lines]

    def test_health_text_date_and_scope(self):
        samples={"心率":(["56-110, 次/分钟","次/分钟","静息心率 61 次/分钟","心电图","不应混入"],"静息心率",61),
                 "心率变异性":(["42, 毫秒","毫秒"],"HRV_毫秒",42),
                 "情绪":(["平静","愉悦","平静","不愉悦"],"页面情绪",["平静"]),
                 "压力":(["30, 正常","12-60, 压力范围"],"最低压力",12),
                 "血氧饱和度":(["95-100, %","平均血氧","98\u200b%","血氧小知识","不应混入"],"平均血氧",98)}
        for key,(texts,field,expected) in samples.items():
            page=self.page(key,*texts)
            if key=="情绪":
                page[-3:]=[("[70,1500][540,1560]",t) for t in texts[-3:]]
            row=vitals.parse(page,self.day,key)
            self.assertNotIn("不应混入",row["页面文本"])
            self.assertEqual(row["指标"][field],expected)
            with self.assertRaises(Paused):vitals.parse(page,self.today,key)
            for _ in range(2):vitals.persist(self.root,self.day,key,row)
            self.assertEqual(len(list(vitals.directory(self.root,self.day,key).glob("*.json"))),1)
        self.assertEqual(build(2027,self.root,self.today)["健康分项已读天数"],dict.fromkeys(samples,1))

    def test_formal_step_formats(self):
        from 步数 import parse_day
        for entry in ("8,120, 步","8,120 步","8120步"):
            page=[("[150,176][259,240]","步数"),("[95,530][475,640]","1月3日 星期天"),
                  ("[84,694][521,788]",entry)]
            self.assertEqual(parse_day(page,date(2027,1,3))["步数"],8120)
            with self.assertRaises(Paused):parse_day(page,self.day)

    def test_legends_and_other_tabs_are_not_measurements_or_empty_proof(self):
        legend=["愉悦","平静","不愉悦"]
        row=vitals.parse(self.page("情绪","--",*legend,"正在加载…"),self.day,"情绪")
        self.assertEqual(row["读取状态"],"空值待确认")
        self.assertFalse(row["指标"])
        for key,lines in [("心率变异性",["--, 毫秒","暂无心率数据"]),
                          ("情绪",["--",*legend,"暂无压力记录"])]:
            row=vitals.parse(self.page(key,*lines),self.day,key)
            self.assertEqual(row["读取状态"],"读取失败")
        for key,msg in [("心率变异性","当前设备不支持HRV监测"),("情绪","手表暂不支持情绪监测")]:
            row=vitals.parse(self.page(key,msg),self.day,key)
            self.assertEqual(row["读取状态"],"确认无数据")

    def test_manual_review_does_not_certify_other_missing_fields(self):
        key="情绪"
        write_state(self.root,{"空值复核次数":{str(self.day):{key:2}}})
        manual=Plan(self.root,self.today,reviews_only=True)
        manual.lists_checked()
        manual.outcome(self.day,key,"确认无数据")
        manual.finish()
        self.assertFalse(manual.incomplete)
        self.assertFalse(manual.done)
        self.assertFalse(manual.held)
        resume=Plan(self.root,self.today,start=self.day,end=self.day)
        self.assertTrue(resume.should_read(self.day,"心率"))
        self.assertFalse(resume.should_read(self.day,key))

    def test_loading_not_a_zero(self):
        page=self.page("心率变异性","--, 毫秒","毫秒","正在加载…")
        doc=vitals.parse(page,self.day,"心率变异性")
        self.assertEqual(doc["读取状态"],"空值待确认")
        self.assertEqual(doc["指标"],{})
        stable=vitals.parse(page[:-1],self.day,"心率变异性")
        self.assertEqual(stable["读取状态"],"空值待确认")
        with patch("vitals.time.sleep"):
            d=Mock()
            d.view.return_value=page[:-1]
            _,stable=vitals.read_signal(d,page[:-1],self.day,"心率变异性")
            self.assertEqual(stable["读取状态"],"确认无数据")
            d.view.assert_called_once_with(True)

    def prepare_signals(self,key,**options):
        plan=Plan(self.root,self.today,**options)
        plan.lists_checked()
        for day in plan.days:
            if day not in plan.checked:plan.mark(day)
            for name in REQUIRED:
                if day!=self.day or name!=key:
                    if not plan.verified(day,name):plan.verify(day,name)
        return plan

    def test_confirmed_empty_is_complete_without_fake_measurements(self):
        for signal,labels in [("心率变异性",["暂无心率变异性数据"]),("情绪",["暂无情绪数据"])]:
            page=self.page(signal,*labels)
            row=vitals.parse(page,self.day,signal)
            self.assertEqual(row["读取状态"],"确认无数据")
            self.assertFalse(row["指标"])
            vitals.persist(self.root,self.day,signal,row)
        p=Plan(self.root,self.today,start=self.day,end=self.day)
        p.lists_checked()
        p.mark(self.day)
        for key in REQUIRED:
            p.outcome(self.day,key,"确认无数据" if key in ("心率变异性","情绪") else "有记录")
        p.finish()
        summary=build(2027,self.root,self.today)
        self.assertEqual(summary["健康分项确认无数据天数"]["情绪"],1)
        self.assertEqual(summary["健康分项已读天数"]["情绪"],0)
        repeated=Plan(self.root,self.today,start=self.day,end=self.day)
        self.assertFalse(repeated.days)
        self.assertTrue(Plan(self.root,self.today,start=self.day,end=self.day,force=True).should_read(self.day,"情绪"))

    def test_real_error_does_not_close_an_empty_day(self):
        for _ in range(3):
            plan=self.prepare_signals("心率变异性")
            self.assertTrue(plan.should_read(self.day,"心率变异性"))
            page=self.page("心率变异性","--, 毫秒","网络异常，请重试","暂无数据")
            doc=vitals.parse(page,self.day,"心率变异性")
            self.assertEqual(doc["读取状态"],"读取失败")
            plan.outcome(self.day,"心率变异性",doc["读取状态"])
            plan.finish()
            self.assertFalse(plan.reviews())
            self.assertEqual(plan.incomplete,{self.day})
            self.assertNotIn(self.day,plan.done)

    @patch("vitals.time.sleep")
    def test_ambiguous_placeholder_stops_automatic_reads_and_can_recover(self,sleep):
        day,key=self.day,"心率变异性"
        view=self.page(key,"--, 毫秒","毫秒","正在加载…")
        d=Mock()
        d.view.return_value=view
        for run in (1,2):
            plan=self.prepare_signals(key)
            self.assertTrue(plan.should_read(day,key))
            _,doc=vitals.read_signal(d,view,day,key)
            self.assertEqual(doc["读取状态"],"空值待确认")
            vitals.persist(self.root,day,key,doc)
            for _ in range(3):plan.outcome(day,key,doc["读取状态"])
            plan.finish()
            self.assertEqual(plan.doc["空值复核次数"][str(day)][key],run)
            self.assertNotIn(day,plan.done)
        self.assertEqual(plan.held,{day})
        self.assertFalse(plan.incomplete)
        self.assertFalse(Plan(self.root,self.today,14).should_read(day,key))
        custom=Plan(self.root,self.today,start=day,end=day)
        self.assertFalse(custom.days)
        self.assertEqual(custom.held,{day})
        self.assertTrue(Plan(self.root,self.today,start=day,end=day,force=True).should_read(day,key))
        build(2027,self.root,self.today)
        item=js(self.root/"2027/核对结果/每日索引.json")[1]
        self.assertEqual(item["健康监测"][key]["读取状态"],"待手动复核")
        self.assertFalse(item["同步完成"])
        manual=Plan(self.root,self.today,reviews_only=True)
        self.assertEqual(manual.days,(day,))
        self.assertFalse(manual.core)
        self.assertFalse(manual.remaining())
        self.assertEqual({k for k in REQUIRED if manual.should_read(day,k)},{key})
        manual.lists_checked()
        manual.outcome(day,key,"有记录")
        manual.finish()
        self.assertIn(day,manual.done)
        self.assertFalse(manual.reviews())

    @patch("vitals.time.sleep")
    def test_slow_value_replaces_placeholder(self,sleep):
        d=Mock()
        start=self.page("心率变异性","--, 毫秒","毫秒")
        d.view.return_value=self.page("心率变异性","46, 毫秒","毫秒")
        _,doc=vitals.read_signal(d,start,self.day,"心率变异性")
        self.assertEqual(doc["指标"],{"HRV_毫秒":46})
        vitals.persist(self.root,self.day,"心率变异性",doc)
        vitals.persist(self.root,self.day,"心率变异性",vitals.parse(start,self.day,"心率变异性"))
        self.assertEqual(vitals.latest(self.root,self.day,"心率变异性")["指标"],doc["指标"])

    @patch("vitals.open_card")
    def test_sync_one_retry_while_other_signal_waits_for_review(self,open_card):
        day=self.day
        pending={"情绪","心率变异性"}
        write_state(self.root,{"上次完整核对日":str(day),
            "同步分项":{str(day):sorted((REQUIRED-pending)|{"睡眠","基础核对"})},
            "空值复核次数":{str(day):{"心率变异性":2}}})
        home=[("[120,501][350,580]","情绪健康")]
        device=Mock()
        plan=device.plan=Plan(self.root,self.today,start=day,end=day)
        plan.lists_checked()
        open_card.return_value=self.page("情绪")+[("[120,1300][360,1380]","情绪")]
        device.input.side_effect=[self.page("情绪","暂无情绪记录"),home]
        _,unverified=vitals.collect(device,home,self.root,plan.days)
        open_card.assert_called_once_with(device,home,"情绪健康")
        self.assertFalse(unverified)
        self.assertEqual(plan.no_data,{(day,"情绪")})
        plan.finish()
        self.assertFalse(plan.done)
        self.assertEqual(plan.held,{day})
        later=Plan(self.root,self.today,start=day,end=day)
        self.assertFalse(later.days)
        manual=Plan(self.root,self.today,reviews_only=True)
        manual.lists_checked()
        manual.outcome(day,"心率变异性","读取失败")
        manual.finish()
        resumed=Plan(self.root,self.today)
        self.assertTrue(resumed.should_read(day,"心率变异性"))
        self.assertFalse(resumed.should_read(day,"情绪"))
        self.assertNotIn(day,resumed.core)
        self.assertNotIn(day,resumed.remaining())

    def test_today_empty_is_not_frozen(self):
        p=Plan(self.root,self.today,start=self.today,end=self.today)
        p.lists_checked()
        p.mark(self.today)
        for name in REQUIRED:p.outcome(self.today,name,"确认无数据")
        p.finish()
        for now in (self.today,self.today+timedelta(days=1)):
            self.assertTrue(Plan(self.root,now,start=self.today,end=self.today).should_read(self.today,"情绪"))

    def test_sleep_progress_survives_midnight(self):
        day = self.day
        persist_sleep(self.root, day, ["模拟睡眠记录"])
        plan = Plan(self.root, day, start=day, end=day)
        plan.lists_checked()
        plan.mark(day)
        for key in REQUIRED:
            plan.verify(day, key)
        plan.finish()

        self.assertEqual(Plan(self.root, day).remaining()[0], day)
        tomorrow = day + timedelta(days=1)
        next_run = Plan(self.root, tomorrow, start=day, end=day)
        self.assertFalse(next_run.remaining())
        self.assertEqual(next_run.core, {day})
        self.assertTrue(next_run.should_read(day, "步数"))
        forced = Plan(self.root, tomorrow, start=day, end=day, force=True)
        self.assertEqual(forced.remaining(), [day])

    def test_resume_restores_sleep_flag_from_old_progress(self):
        day = self.day
        stamp = str(day)
        missing = {"情绪", "心率变异性"}
        state = {
            "自动同步起点": stamp,
            "待完成起点": stamp,
            "最近同步范围": [stamp, str(self.today)],
            "本次待复核": [stamp],
            "同步分项": {stamp: sorted((REQUIRED - missing) | {"基础核对"})},
        }
        write_state(self.root, state)
        self.assertIn(day, Plan(self.root, self.today).remaining())
        persist_sleep(self.root, day, ["模拟睡眠记录"])
        plan = Plan(self.root, self.today, start=day, end=day)
        self.assertFalse(plan.remaining())
        self.assertFalse(plan.core)
        self.assertEqual({key for key in REQUIRED if plan.should_read(day, key)}, missing)
        plan.lists_checked()
        plan.outcome(day, "情绪", "确认无数据")
        plan.outcome(day, "心率变异性", "读取失败")
        plan.finish()

        retry = Plan(self.root, self.today, start=day, end=day)
        self.assertFalse(retry.remaining())
        self.assertTrue(retry.should_read(day, "心率变异性"))
        retry.lists_checked()
        retry.outcome(day, "心率变异性", "确认无数据")
        retry.finish()
        self.assertFalse(Plan(self.root, self.today, start=day, end=day).days)
