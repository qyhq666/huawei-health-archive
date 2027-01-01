"""All devices, identifiers and sessions in these tests are simulated."""
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os

import archive_paths
import device
import install
import weekly
from library import workout, TZ, write_record, js, records
from sports_data import is_run, is_fitness, sport_color, monthly, RUN_GREEN
from export_report import activity
from 核对 import build
from 运动详情 import save_detail


class FitnessTests(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.day=date(2027,1,1)

    def test_gym_summary_and_missing_distance(self):
        for name,tail,key,val in [
            ("健身","00:38:22",None,None),
            ("健身","00:38:22 262 千卡","列表热量_千卡",262),
            ("自由训练","332 总消耗 (千卡) 0:38:22","总消耗_千卡",332),
            ("力量训练","6 组 0:38:22","组数",6),
            ("健身房","30 个 00:38:22","重复次数",30),
            ("健身","活动热量 85 千卡 0:38:22",None,None)]:
            raw=f"{name} 1月1日 上午8:10 {tail}"
            rec=workout(raw,self.day)
            self.assertEqual(rec["原文"],raw)
            self.assertEqual(rec["项目"],name)
            self.assertEqual(rec["时长_秒"],2302)
            self.assertFalse({"距离_米","跳绳次数"} & rec.keys())
            if key=="列表热量_千卡":self.assertIsNone(weekly._energy(rec))
            if key:self.assertEqual(rec[key],val)
            else:self.assertIsNone(weekly._energy(rec))
        self.assertIsNone(workout("健身 1月1日 下午5:10 88 千卡",self.day))
        self.assertIsNone(workout("健身 1月1日 12:10 0:93:48",self.day))

    def test_details_to_local_report(self):
        rec=workout("健身 1月1日 08:35 6 组 0:12:00",self.day)
        write_record(self.root,"2027/运动记录/demo.json",rec)
        text=["健身","2027/01/01 08:35","0:12:00","145, 千卡, 总消耗热量",
              "115, 次/分钟, 平均心率","负重","10 公斤","48, 次, 重复次数","6, 组, 组数"]
        view=[("[190,165][470,245]",text[0])]+[("[105,800][700,1000]",s) for s in text[1:]]
        self.assertTrue(save_detail(self.root,rec,view))
        self.assertFalse(save_detail(self.root,rec,view))
        build(2027,self.root,self.day)
        actual=js(self.root/"2027/核对结果/每日索引.json")[0]["已存运动"][0]
        self.assertEqual(actual["明细指标"]["负重"],"10 公斤")
        self.assertEqual(records(self.root,2027)[0][0][0][3],"6 组")
        self.assertIn("负重 10 公斤",activity(actual))
        with patch("weekly._now",return_value=datetime(2027,1,1,22,tzinfo=TZ)):
            doc=weekly.session_report(self.root,actual,formal=True)
            self.assertEqual(doc["agent_data"]["健身"]["总消耗_千卡"],145)
            self.assertIn("48 次",doc["summary"])
            self.assertEqual(weekly.report(self.root,self.day,"month",formal=True)["agent_data"]["本期"]["各类运动次数"],{"健身":1})
        self.assertEqual(monthly([actual],"count")[0],{"健身":1})
        self.assertEqual(monthly([actual],"hours")[0],{"健身":.2})

    def test_all_running_variants_have_green_markers(self):
        for name in ("户外跑步","跑步机","间歇跑","操场跑步","越野跑","马拉松","跑后拉伸","Running"):
            self.assertEqual(sport_color(name),RUN_GREEN)
        self.assertFalse(is_run("跑后拉伸"))
        for name in ("健身","力量训练","自由训练"):
            self.assertTrue(is_fitness(name))
            self.assertNotEqual(sport_color(name),RUN_GREEN)

    def test_register_only_matching_phone_and_store_digest(self):
        with patch("device.run_hdc",side_effect=["fake USB Connected","a"*64]*2):
            install.pair_usb(self.root)
            install.pair_usb(self.root)
        path=self.root/".调试设备.json"
        self.assertNotIn("a"*64,path.read_text())
        self.assertNotIn("fake",path.read_text())
        self.assertEqual(path.stat().st_mode&0o077,0)
        with patch("device.run_hdc",side_effect=["other USB Connected","b"*64]):
            with self.assertRaises(ValueError):install.pair_usb(self.root)
        with patch("device.run_hdc",return_value="one USB Connected\ntwo USB Connected"):
            with self.assertRaises(device.Paused):install.pair_usb(self.root)

    def test_local_directories_and_file_pairing(self):
        with patch.dict(os.environ,{"HEALTH_ARCHIVE_HOME":str(archive_paths.SOURCE/"private")}):
            with self.assertRaises(ValueError):archive_paths.archive_directory()
        with patch.dict(os.environ,{"HEALTH_ARCHIVE_HOME":str(self.root/"data")}):
            archive_paths.prepare(archive_paths.archive_directory())
            self.assertTrue((self.root/"data/待导入").is_dir())
        with patch.object(device,"MOUNTS",self.root/"drives"):
            with self.assertRaises(ValueError):install.pair_files(self.root)
            p=device.MOUNTS/"mtp:synthetic"/"我的手机"/"Download"/"健康导出"
            p.mkdir(parents=True)
            install.pair_files(self.root)
            self.assertNotIn("synthetic",(self.root/".设备指纹").read_text())
