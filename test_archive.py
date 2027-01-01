"""Offline regression tests, using only temporary synthetic data."""
import json
import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from threading import Event
from unittest.mock import patch, Mock

from library import TZ, display_sleep, js, records, write_record, workout
from device import (Device, Paused, sleep_text, persist_sleep, flatten, calendar_cell,
                    weight_groups, exclusive, store_measure)
from 核对 import build, minutes, gaps
from 运动详情 import capture
import 归档


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.fake = self.root / "fake"
        self.fake.mkdir()
        self.when = datetime(2026,12,29,12,tzinfo=TZ)

    def test_import_retries_deduplicates_and_skips_symlinks(self):
        source = self.fake/"sample.zip"
        source.write_bytes(b"invalid zip deliberately archived untouched")
        (self.fake/"same.JSON").write_bytes(source.read_bytes())
        (self.fake/"link.zip").symlink_to(source)
        (self.fake/"empty.csv").touch()
        (self.fake/"sub").mkdir()
        (self.fake/"sub"/"skip.zip").write_bytes(b"ignored")
        (self.fake/"not_supported.sh").write_bytes(b"ignored")
        result = 归档.scan(self.fake, self.root, {}, self.when, 0)
        self.assertEqual((result["new"],result["known"],result["ignored"]),(1,1,4))
        sig = 归档.signature(source)
        source.write_bytes(b"new")
        with self.assertRaises(OSError):
            归档.archive(source, sig, self.root, self.when)
        result = 归档.scan(self.fake, self.root, {}, self.when, 0)
        self.assertEqual(result["new"],1)
        self.assertEqual(len(list((self.root/"2026/原始数据/2026-12-29").iterdir())),2)
        self.assertEqual(source.read_bytes(), b"new")

    def test_version_and_retained_original(self):
        self.assertTrue(write_record(self.root,"entry.json",{"x":1}))
        self.assertFalse(write_record(self.root,"entry.json",{"x":1}))
        self.assertTrue(write_record(self.root,"entry.json",{"x":2}))
        self.assertEqual(len(list(self.root.glob("entry*.json"))),2)
        self.assertEqual(js(self.root/"entry.json"),{"x":1})
        self.assertEqual((self.root/"entry.json").stat().st_mode & 0o077,0)

    def test_sports_boundary(self):
        row = workout("户外跑步 12月31日 上午12:15 3.21 公里 00:20:03", date(2027,1,3))
        self.assertEqual(row["时间"],"2026-12-31T00:15+08:00")
        self.assertEqual(row["距离_米"],3210)
        self.assertEqual(row["时长_秒"],1203)
        row2 = workout("跳绳 1月1日 下午12:15 1,100 个 00:10:02", date(2027,1,3))
        self.assertEqual(row2["时间"],"2027-01-01T12:15+08:00")
        self.assertEqual(row2["跳绳次数"],1100)
        self.assertIsNone(workout("月度统计",date(2027,1,3)))

    def test_calendar_and_date_guard(self):
        view=[("[216,183][352,262]",v) for v in ("睡眠","日","周","月","半年","年","12月29日 周二",
              "--,  小时, --, 分钟","--\u200b次/分钟","更多分析","other")]
        day = self.when.date()
        raw=sleep_text(view,day)
        self.assertNotIn("other",raw)
        self.assertTrue(persist_sleep(self.root,day,raw))
        self.assertFalse(persist_sleep(self.root,day,raw))
        with self.assertRaises(Paused):
            sleep_text(view,date(2026,12,28))
        with self.assertRaises(Paused):
            sleep_text(view,date(2025,12,29))
        report=build(2026,self.root,day)
        self.assertEqual(report["睡眠分类"],{"未显示":1})
        self.assertEqual(report["未读取的日期范围"],["2026-01-01 至 2026-12-28"])
        row=js(self.root/"2026/核对结果/每日索引.json")[-1]
        self.assertIsNone(row["睡眠"]["总时长_分钟"])
        calendar=[("[481,587][779,650]","2026年12月"),("[54,731][190,907]","29")]
        self.assertEqual(calendar_cell(calendar,day),(122,793))
        self.assertIsNone(calendar_cell(calendar,date(2026,11,29)))

    def test_sleep_classification(self):
        base = {"日期":"2026-12-29","页面文本":["12月29日 周二", "23, 分钟","零星小睡"]}
        self.assertEqual(display_sleep(base)[1:3],("仅小睡","23分钟"))
        base["页面文本"] = ["7,  小时 , 25, 分钟","总睡眠 8 小时 0 分钟", "入睡 23:45",
                            "深睡","1 小时 30 分钟","浅睡","5 小时","快速眼动","55 分钟",
                            "夜间睡眠, 7小时25分钟, 正常","80,  分, 超过 50% 的用户"]
        self.assertEqual(display_sleep(base)[1:5],("夜间睡眠","8小时0分钟","7小时25分钟","80"))
        self.assertEqual(minutes(display_sleep(base)[7]),90)
        self.assertIsNone(minutes("--"))
        self.assertEqual(gaps([]),[])

    def test_multiple_weights(self):
        rows = [("[54,357][1128,439]","2026/12/26 日均 65.0 公斤"),
                ("[1128,377][1209,419]","收起"),
                ("[0,479][1260,668]","65.5 公斤 09:36"),
                ("[0,668][1260,857]","64.5 公斤 08:00")]
        group = weight_groups(rows)[0]
        self.assertEqual(len(group[3]),2)
        for rec in group[3]:
            stamp = datetime.fromisoformat(rec["测量时间"])
            self.assertTrue(store_measure(self.root,"体重记录",stamp,rec))
            self.assertFalse(store_measure(self.root,"体重记录",stamp,rec))
        self.assertEqual(len(records(self.root,2026)[0][2]),2)

    def test_guard(self):
        d = object.__new__(Device)
        d.stop = Event()
        d.today = datetime.now(TZ).date()
        d.call = lambda *args: "health0 0 100 39 0\nFocus window: 42"
        with self.assertRaises(Paused):
            d.guard()
        d.call = lambda *args: "health0 0 100 39 0\nFocus window: 39"
        d.guard()
        d.stop.set()
        with self.assertRaises(Paused):
            d.guard()
        with patch("device.ROOT", self.root):
            with exclusive():
                with self.assertRaises(Paused):
                    with exclusive():
                        pass
        with self.assertRaises(Paused):
            flatten([])

    def test_foreground_retry_only_at_start(self):
        from device import NotForeground,PageLoading
        d=object.__new__(Device)
        d.stop=Mock()
        d.stop.wait.return_value=False
        d.progress=Mock()
        d.call=Mock()
        top=[("[12,140][200,230]","今日"),("[50,930][165,990]","设备"),("[55,700][136,921]","我的")]
        d.view=Mock(side_effect=[NotForeground(),NotForeground(),PageLoading(),[("[33,60][120,115]","返回")],top])
        self.assertEqual(d.start_view(),top)
        d.call.assert_called_once_with("shell","aa","start","-b","com.huawei.hmos.health","-a","MainAbility")
        self.assertEqual(d.stop.wait.call_count,4)
        d.call.reset_mock()
        d.view=Mock(return_value=top)
        self.assertEqual(d.start_view(),top)
        d.call.assert_not_called()
        d.view=Mock(side_effect=NotForeground())
        d.stop.wait.return_value=True
        with self.assertRaisesRegex(Paused,"停止"):
            d.start_view()
        d.view=Mock(side_effect=Paused("日期已变"))
        d.call.reset_mock()
        with self.assertRaisesRegex(Paused,"日期已变"):
            d.start_view()
        d.call.assert_not_called()

    def test_synthetic_reconciliation(self):
        for text in ("户外跑步 12月25日 上午9:30 3 公里 0:18:10",
                     "健身 12月26日 下午5:00 8 组 00:30:00"):
            rec=workout(text,self.when.date())
            for _ in range(2):
                store_measure(self.root,"运动记录",datetime.fromisoformat(rec["时间"]),rec)
        rows,bad=records(self.root,2026)
        self.assertEqual(len(rows[0]),2)
        self.assertEqual(rows[0][0][3],"8 组")
        self.assertFalse(bad)

    def test_details_match_exactly_one_session(self):
        view=[("[180,150][500,250]","健身"),("[10,400][600,460]","2026/12/26 17:00"),
              ("[10,500][600,580]","0:30:00")]
        rec=workout("健身 12月26日 下午5:00 00:30:00",self.when.date())
        self.assertEqual(capture(view,rec)["项目"],"健身")
        for change in ({"时长_秒":-1},{"项目":"瑜伽"},{"时间":"2026-12-26T17:15+08:00"}):
            with self.assertRaises(Paused):capture(view,{**rec,**change})


if __name__ == "__main__":
    os.umask(0o077)
    unittest.main()
