"""Offline checks for catch-up, the API boundary and export. No network or real keys."""
from datetime import date, timedelta
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch
from device import Paused, wireless_target, persist_sleep
from syncplan import Plan
from library import js, write_record
from export_report import prepare, annual, save_text
import weekly
import 点评 as ai


class Checks(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.day=date(2026,12,29)

    def baseline(self):
        write_record(self.root,".同步进度.json",{"上次完整核对日":str(self.day)})

    def test_catchup_delay(self):
        self.baseline()
        for days in (0,2,7,8,12,35,74):
            p=Plan(self.root,self.day+timedelta(days=days))
            self.assertEqual(p.count,days+1)
            self.assertEqual(p.remaining()[-1],self.day)
        self.assertEqual(Plan(self.root,self.day,14).count,14)
        self.assertEqual(Plan(self.root,self.day+timedelta(days=28),14).count,29)

    def test_resume(self):
        self.baseline()
        now=self.day+timedelta(days=11)
        p=Plan(self.root,now)
        for d in p.remaining()[:4]:
            persist_sleep(self.root,d,["synthetic"])
            p.mark(d)
        with self.assertRaises(ValueError):
            p.finish()
        self.assertEqual(js(p.path)["上次完整核对日"],str(self.day))
        p=Plan(self.root,now)
        self.assertEqual(len(p.remaining()),9)
        self.assertEqual(p.remaining()[0],now)
        p.lists_checked()
        for day in p.remaining():
            persist_sleep(self.root,day,["synthetic"])
            p.mark(day)
        from syncplan import REQUIRED
        for day in p.days:
            if day.year>=2027:
                for key in REQUIRED:p.verify(day,key)
        p.finish()
        self.assertEqual(Plan(self.root,now).remaining(),[now])
        self.assertEqual(Plan(self.root,now+timedelta(days=2)).count,3)

    def test_address(self):
        # Fabricated network validation inputs, never contacted.
        for t in ["127.0.0.1:1234","0.0.0.0:3333","192.168.1.5:0","192.168.1.5:123;sh",
                  "10.0.0.1:82000","8.8.8.8:1234","my-device:123",""]:
            with self.assertRaises(Paused):
                wireless_target(t)
        self.assertEqual(wireless_target("192.168.43.1:23001"),"192.168.43.1:23001")

    def test_export_filter(self):
        write_record(self.root,"2026/日常记录/基本资料_2026-12-29.json",
                     {"读取日期":str(self.day),"资料":{"出生日期":"1997年10月20日","性别":"男",
                      "身高":"182 厘米","昵称":"不输出该标识"}})
        write_record(self.root,"2026/日常记录/每日补充/2026-12-29.json",{"日期":str(self.day),
                     "备注":"独有隐私行\n与下一行","摄入_千卡":2100,"状态_1至5":4})
        write_record(self.root,"2026/核对结果/每日索引.json",[{"日期":str(self.day),
                     "已存称重":[],"已存运动":[],"睡眠":None}])
        d=weekly.report(self.root,self.day,"day")
        exports=[prepare(self.root,self.day,"day",d),annual(self.root,self.day),ai.preview(d["agent_data"])]
        for content in exports:
            for private in ["独有隐私行","与下一行","不输出该标识","1997年10月20日","/home/"]:
                self.assertNotIn(private,content)
        self.assertNotIn("182 厘米",prepare(self.root,self.day,"day",d,False))
        self.assertIn("2100",exports[0])
        out=save_text(self.root,self.day,"day",exports[0])
        self.assertEqual(out.read_text(),exports[0])
        self.assertEqual(out.stat().st_mode & 0o077,0)

    def test_api_exclusion(self):
        for data in ({"生日":"1997-01-01"},{"备注":"敏感"},{"外部":"https://example.com"},{"a":"2025-11-12"}):
            with self.assertRaises(ValueError):
                ai.preview(data)

    def test_api_mock(self):
        with patch.object(ai.http.client,"HTTPSConnection") as fake:
            http=fake.return_value
            res=http.getresponse.return_value
            res.status=200
            res.read.return_value=json.dumps({"choices":[{"message":{"content":"模拟点评"}}]}).encode()
            sample=ai.preview({"本期":{"已存运动次数":2}})
            self.assertEqual(ai.request("synthetic-token-only",sample),"模拟点评")
            self.assertEqual(fake.call_args.args[0],"api.deepseek.com")
            post=http.request.call_args
            self.assertEqual(post.args,("POST","/chat/completions"))
            self.assertEqual(json.loads(post.kwargs["body"])["messages"][1]["content"],sample)
            res.status=302
            with self.assertRaises(RuntimeError):
                ai.request("synthetic-token-only",sample)
            self.assertEqual(http.request.call_count,2)


if __name__=="__main__":
    unittest.main()
