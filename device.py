"""Only foreground text from the paired Huawei Health app. No background UI access."""
import fcntl
import hashlib
import ipaddress
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta
from contextlib import contextmanager
from library import ROOT, TZ, js, write_record, workout
from syncplan import Plan,FORMAL,REQUIRED
import body_scale

_LOCAL_HDC = Path(__file__).resolve().parent / "工具" / "hdc"
HDC = os.environ.get("HEALTH_HDC") or (_LOCAL_HDC if _LOCAL_HDC.is_file() else shutil.which("hdc"))
BUNDLE = "com.huawei.hmos.health"
MOUNTS = Path("/run/user", str(os.getuid()), "gvfs")
DAY = re.compile(r"(?:(\d{4})年)?(\d+)月(\d+)日 (?:周|星期)([一二三四五六日天])")
MONTH = re.compile(r"(\d{4})年(\d+)月")
WEIGHT = re.compile(r"(\d{4}/\d+/\d+) 日均 ([\d.]+) 公斤")
MEASURE = re.compile(r"(\d+(?:\.\d+)?) 公斤 (?:(\d+(?:\.\d+)?)% (\d+(?:\.\d+)?) 公斤 )?(\d+:\d+)")
STOP_SLEEP = {"洞察", "热门推荐", "更多分析", "相关服务"}


class Paused(Exception):
    pass


class NotForeground(Paused):
    pass


class PageLoading(Paused):
    pass


def paired():
    if not (ROOT/".设备指纹").is_file():return None
    key = (ROOT / ".设备指纹").read_text().strip()
    for p in MOUNTS.glob("mtp:*"):
        if hashlib.sha256(os.fsencode(p.name)).hexdigest() == key and not p.is_symlink():
            return p
    return None


@contextmanager
def exclusive():
    with (ROOT / ".前台读取锁").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Paused("正在读取其他日期，请等当前任务结束。") from None
        yield


def flatten(tree):
    out = {}
    def visit(node):
        a = node.get("attributes", {})
        text = a.get("text") or a.get("description")
        box = a.get("bounds", "")
        if text and re.fullmatch(r"\[\d+,\d+\]\[\d+,\d+\]", box):
            out[(box, text)] = None
        for child in node.get("children", []):
            visit(child)
    if isinstance(tree, list):
        if len(tree) != 1:
            raise PageLoading("运动健康页面不可见。请解锁并回到「今日」。")
        tree = tree[0]
    visit(tree)
    if not out:
        raise PageLoading("运动健康没有显示可读文字。")
    return list(out)


def box(b):
    return tuple(map(int, re.findall(r"\d+", b)))


def center(b):
    x, y, xx, yy = box(b)
    return (x+xx)//2, (y+yy)//2


def labels(view):
    return {v for b, v in view if b != "[0,0][0,0]"}


def require(view, *names):
    if not set(names) <= labels(view):
        raise Paused("页面与预期不符，已暂停。请回到运动健康「今日」顶部再试。")


def calendar_cell(view, day):
    month = None
    for b, v in view:
        if m := MONTH.fullmatch(v):
            month = (int(m[1]), int(m[2]))
        if month == (day.year, day.month) and v == str(day.day):
            x, y, xx, yy = box(b)
            if 350 < y and 95 < xx-x < 170 and 500 < (y+yy)//2 < 2730:
                return ((x+xx)//2, min((y+yy)//2, y+62))
    return None


def sleep_text(view, day):
    start = next((i for i,(b,v) in enumerate(view) if v == "睡眠"
                  and 120 < center(b)[1] < 300), None)
    if start is None:
        raise Paused("请先打开睡眠日视图。")
    data = []
    for b, v in view[start:]:
        if v in STOP_SLEEP:
            break
        if v.strip() and len(v) < 200:
            data.append(v)
    dates = [m for v in data if (m := DAY.fullmatch(v))]
    if not dates or not {"日", "周", "月", "半年", "年"} <= set(data):
        raise Paused("睡眠日视图还没加载好，未写入这一天。")
    for m in dates:
        if ((int(m[1] or day.year), int(m[2]), int(m[3])) != (day.year, day.month, day.day)
                or "一二三四五六日"[day.weekday()] != m[4].replace("天", "日")):
            raise Paused("手机日期与目标日期不符，已保留之前的记录。")
    return data


def persist_sleep(root, day, data):
    name = f"{day.year}/日常记录/睡眠/{day}.json"
    dest = root / name
    if dest.exists():
        latest = max(dest.parent.glob(f"{day}*.json"), key=lambda f: f.stat().st_mtime_ns)
        if js(latest)["页面文本"] == data:
            return False
    return write_record(root, name, {"日期":str(day), "来源":"华为运动健康睡眠日视图",
                        "读取时间":datetime.now(TZ).isoformat(timespec="seconds"), "页面文本":data})


def store_measure(root, category, stamp, rec):
    """Reuse initial bulk records when the phone still shows the same observation."""
    if category=="体重记录" and not body_scale.included(rec,body_scale.weight_start(root)):
        return False
    kind = "年运动列表" if category == "运动记录" else "年每次称重"
    key = "时间" if category == "运动记录" else "测量时间"
    batch = root / str(stamp.year) / category / f"{stamp.year}{kind}.json"
    if batch.is_file() and any(old[key] == rec[key] and old["原文"] == rec["原文"]
                               for old in js(batch)):
        return False
    suffix = ""
    if category=="体重记录" and "同分钟序号" in rec:
        suffix = f"_秤{rec['同分钟序号']:02d}"
    name=f"{stamp.year}/{category}/{stamp:%F_%H%M}{suffix}.json"
    if suffix and (root/name).is_file() and not (root/name).is_symlink():
        old=js(root/name)
        # The phone's running daily mean changes as new observations arrive.
        if old["原文"]==rec["原文"] and body_scale.identity(old)==body_scale.identity(rec):
            return False
    return write_record(root,name,rec)


def weight_groups(view):
    groups = []
    for b, v in view:
        if b == "[0,0][0,0]":
            continue
        if m := WEIGHT.fullmatch(v):
            groups.append([datetime.strptime(m[1], "%Y/%m/%d").date(), v, None, []])
        elif groups and v in ("展开", "收起"):
            groups[-1][2] = (v, center(b))
        elif groups and (m := MEASURE.fullmatch(v)):
            stamp = datetime.strptime(f"{groups[-1][0]} {m[4]}", "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
            rec = {"测量时间":stamp.isoformat(timespec="minutes"),
                   "体重_公斤":float(m[1]), "原文":v, "当日日均原文":groups[-1][1]}
            if m[2]:
                rec["体成分"] = {"脂肪率":float(m[2]), "骨骼肌量":float(m[3])}
            groups[-1][3].append(rec)
    for group in groups:
        counts = {}
        for rec in reversed(group[3]):
            if "体成分" in rec:
                t = rec["测量时间"]
                counts[t] = counts.get(t,0)+1
                rec["同分钟序号"] = counts[t]
    return groups


def today_card(view):
    """Keep only identifiable fields from Today's summary above recommendation cards."""
    require(view,"今日")
    if not {"运动记录","睡眠","体重管理"} <= labels(view):
        require(view,"我的","设备","活动热量","锻炼时长","活动小时数")
    text = [v for b,v in view if 140 < center(b)[1] < 1600]
    out = {}
    for idx, v in enumerate(text):
        if m := re.fullmatch(r"([\d,]+)\s*/\s*([\d,]+) 步",v):
            out["步数"] = int(m[1].replace(",", ""))
            out["目标步数"] = int(m[2].replace(",", ""))
        units = {"活动热量":("千卡","活动热量_千卡"),"锻炼时长":("分钟","锻炼时长_分钟"),
                 "活动小时数":("小时","活动小时数")}
        if v in units and idx+2 < len(text):
            unit, key = units[v]
            if re.fullmatch(r"[\d,]+",text[idx+1]) and text[idx+2].endswith(unit):
                out[key] = int(text[idx+1].replace(",",""))
                if m := re.fullmatch(r"/\s*([\d,]+)\s*"+unit,text[idx+2]):
                    out["目标"+key] = int(m[1].replace(",",""))
    return out


def run_hdc(*args):
    if not HDC or not Path(HDC).is_absolute() or not os.access(HDC,os.X_OK):
        raise Paused("未找到可执行的 hdc，请按说明配置工具路径。")
    env = dict(os.environ, OHOS_HDC_SERVER_PORT="18710")
    result = subprocess.run([str(HDC), *args], env=env, capture_output=True,
                            encoding="utf-8", errors="replace", timeout=25)
    if result.returncode:
        raise Paused("手机连接中断，已保存读取成功的部分。")
    return result.stdout


def wireless_target(value):
    try:
        ip, port = value.strip().split(":")
        host = ipaddress.IPv4Address(ip)
        networks = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        if not any(host in ipaddress.ip_network(n) for n in networks):
            raise ValueError()
        if not re.fullmatch("[0-9]{1,5}",port) or not 1 <= int(port) <= 65535:
            raise ValueError()
        return f"{host}:{int(port)}"
    except ValueError:
        raise Paused("请填写手机「无线调试」显示的局域网 IPv4 地址和端口。") from None


@contextmanager
def channel(stop,progress,address="",review_days=0,plan=None):
    target = wireless_target(address) if address else None
    attached = False
    try:
        if target:
            prior = run_hdc("list","targets","-v").splitlines()
            if not any(x.split() and x.split()[0] == target for x in prior):
                progress("正在连接无线调试，请在自己的手机上确认本机授权…")
                attached = True
                run_hdc("tconn",target)
                for _ in range(35):
                    items = run_hdc("list","targets","-v").splitlines()
                    if any(x.split() and x.split()[0]==target and "Connected" in x.split()
                           for x in items):
                        break
                    if stop.wait(1):
                        raise Paused("已取消无线连接。")
        yield Device(stop,progress,target,review_days,plan=plan)
    finally:
        if attached:
            try:
                run_hdc("tconn",target,"-remove")
            except (Paused,subprocess.SubprocessError,OSError):
                progress("请在手机上关闭本次无线调试。")


def connected_device(wireless=None):
    online=[line.split()[0] for line in run_hdc("list","targets","-v").splitlines()
            if "Connected" in line.split() and
            (line.split()[0]==wireless if wireless else "USB" in line.split())]
    if len(online)!=1:
        raise Paused("未识别到唯一已授权设备。请检查调试授权、数据线或无线调试地址。")
    return online[0]


def device_digest(target):
    ids=re.findall(r"(?<![a-fA-F0-9])[a-fA-F0-9]{64}(?![a-fA-F0-9])",
                   run_hdc("-t",target,"shell","bm","get","-u"))
    if len(ids)!=1:raise Paused("无法核实手机身份。")
    return hashlib.sha256(("health-archive/1:"+ids[0].lower()).encode()).hexdigest()


class Device:
    def __init__(self, stop, progress, wireless=None, review_days=0, plan=None):
        self.stop, self.progress = stop, progress
        self.today = datetime.now(TZ).date()
        self.plan = plan or Plan(ROOT,self.today,review_days)
        if self.plan.today != self.today:
            raise Paused("日期已变，请重新选择同步范围。")
        self.since = min(self.plan.core,default=self.plan.start)
        if not (ROOT/".调试设备.json").is_file():
            raise Paused("请先按说明通过 USB 登记本人的调试设备。")
        self.target = connected_device(wireless)
        expected = js(ROOT/".调试设备.json")["设备摘要"]
        if not secrets.compare_digest(expected,device_digest(self.target)):
            raise Paused("设备与之前登记的手机不一致，未读取健康页面。")

    def call(self, *args):
        return run_hdc("-t", self.target, *args)

    def guard(self):
        if self.stop.is_set():
            raise Paused("已停止。已核对的记录保留在电脑上。")
        if self.today != datetime.now(TZ).date():
            raise Paused("日期已变，请重新开始。")
        windows = self.call("shell", "hidumper", "-s", "WindowManagerService", "-a", '"-a"')
        focus = re.search(r"(?m)^Focus window:\s*(\d+)\b", windows)
        if not focus or not re.search(r"(?m)^health0\s+\d+\s+\d+\s+" + focus[1] + r"\s", windows):
            raise NotForeground("运动健康已离开前台。请解锁手机，打开运动健康「今日」，再点重试。")

    def start_view(self):
        """Wait only before capture. Never take focus back during a running sync."""
        for attempt in range(26):
            try:
                view=self.view()
            except PageLoading:
                if attempt in (0,3,10):
                    self.progress("正在等待运动健康加载，请解锁并停在「今日」…")
            except NotForeground:
                if attempt==0:
                    self.progress("正在打开运动健康，请保持手机解锁…")
                    self.call("shell","aa","start","-b",BUNDLE,"-a","MainAbility")
                elif attempt in (3,10,20):
                    self.progress("请解锁手机并打开运动健康「今日」，就绪后会自动继续…")
            else:
                try:
                    self.check_today(view)
                except Paused:
                    if attempt in (0,2,8,16):
                        self.progress("请在手机上切换到运动健康「今日」，就绪后会自动继续…")
                else:
                    return view
            if attempt<25 and self.stop.wait(1):
                raise Paused("已停止同步，保留已读取的数据。")
        raise Paused("未检测到运动健康「今日」。请解锁手机，打开「今日」并点重试。")

    def view(self, full=False):
        self.guard()
        name = "/data/local/tmp/health_check_" + secrets.token_hex(12) + ".json"
        try:
            mode = ["-i"] if full else []
            result = self.call("shell", "uitest", "dumpLayout", "-b", BUNDLE, *mode, "-p", name)
            if not re.search("success|saved", result, re.I):
                raise PageLoading("未获得运动健康页面文字。")
            with tempfile.TemporaryDirectory() as temp:
                p = Path(temp) / "layout.json"
                self.call("file", "recv", name, str(p))
                return flatten(js(p))
        finally:
            self.call("shell", "rm", "-f", name)

    def input(self, *args, delay=.75, full=False):
        self.guard()
        result = self.call("shell", "uitest", "uiInput", *map(str,args))
        if re.search("fail|error|invalid|usage", result.replace("No Error",""), re.I):
            raise Paused("手机未接受页面操作，已暂停。")
        time.sleep(delay)
        return self.view(full)

    def tap(self, view, label, delay=.9):
        targets = {center(b) for b,v in view if v == label and b != "[0,0][0,0]"}
        if len(targets) != 1:
            raise Paused(f"未找到唯一的「{label}」，请检查手机页面。")
        x, y = targets.pop()
        if not (0 < x < 1260 and 130 < y < 2720):
            raise Paused("目标控件不在屏幕内，已停止。")
        return self.input("click", x, y, delay=delay)

    @staticmethod
    def check_today(view):
        require(view, "今日")
        if not any(v == "今日" and 120 < center(b)[1] < 300 for b,v in view):
            raise Paused("请回到运动健康「今日」页。")
        if not {"设备","我的"} <= labels(view):
            require(view,"睡眠","体重管理","运动记录")

    def top(self, view):
        for i in range(3):
            self.check_today(view)
            if any(re.fullmatch(r"[\d,]+\s*/\s*[\d,]+ 步",s) for b,s in view if 250<center(b)[1]<1040):
                return view
            if i<2:
                view=self.input("swipe",650,625,650,2330,1350,delay=1.2)
        raise Paused("请将「今日」页拉回顶部，确保步数和活动圆环可见。")

    def home(self, view):
        for i in range(3):
            self.check_today(view)
            cards=("运动记录","睡眠","体重管理")
            if all(sum(s==key and 335<center(b)[1]<2520 for b,s in view)==1 for key in cards):
                return view
            if i==2: break
            if any(s=="运动记录" and 0<center(b)[1]<=335 for b,s in view):
                view=self.input("swipe",650,865,650,1350,960,delay=1.1)
            else:
                view=self.input("swipe",650,2110,650,1020,1400,delay=1.1)
        raise Paused("未找到今日的运动记录、睡眠或体重管理卡片，请检查首页布局。")

    def sports(self, home):
        self.progress(f"正在核对 {self.since} 至 {max(self.plan.core)} 的运动列表…")
        view = self.tap(self.home(home), "运动记录")
        previous, recent = set(), {}
        anchors={}
        for i in range(max(35, (self.today-self.since).days*3+10)):
            require(view, "所有运动", "全部时间", "运动记录")
            page = []
            upper=self.today
            for b,v in view:
                if b == "[0,0][0,0]":
                    continue
                try:
                    w=workout(v,anchors.get(v,upper))
                except ValueError:
                    raise Paused("运动日期与列表顺序不符，请核对。") from None
                if w:
                    stamp=datetime.fromisoformat(w["时间"]).date()
                    if stamp>upper:raise Paused("运动日期没有按时间排列。")
                    upper=stamp
                    page.append(w)
                elif re.search(r"\d+月\d+日\s*(?:上午|下午)?\s*\d+[:：]\d+",v):
                    raise Paused("有无法识别的运动行，未推进同步日期。")
            if not page:
                raise Paused("当前运动列表没有可识别的记录，已停止。")
            texts = {r["原文"] for r in page}
            if previous and not previous.intersection(texts):
                raise Paused("运动列表翻页没有重叠，已停止以免漏记。")
            older = False
            for rec in page:
                when = datetime.fromisoformat(rec["时间"])
                if when.date() < self.since:
                    older = True
                    continue
                if when.date() not in self.plan.core:
                    continue
                rec["来源"] = "华为运动健康运动列表"
                recent[rec["原文"]] = rec
                store_measure(ROOT, "运动记录", when, rec)
            if older or {"没有更多了","没有更多数据","暂无更多数据"} & labels(view):
                break
            if previous == texts:
                raise Paused("未翻到上一次运动记录，已保留进度。")
            previous = texts
            anchors={r["原文"]:datetime.fromisoformat(r["时间"]).date() for r in page}
            view = self.input("swipe",610,2320,610,925,1550)
        else:
            raise Paused("已到达翻页上限，请核对本周运动列表。")
        return self.home(self.input("keyEvent", "Back")), list(recent.values())

    @staticmethod
    def measure_targets(view,day,measures):
        require(view,"所有数据","返回")
        active=False
        targets=[]
        for b,text in view:
            if b=="[0,0][0,0]":
                continue
            if m:=WEIGHT.fullmatch(text):
                active=datetime.strptime(m[1],"%Y/%m/%d").date()==day
            elif active and MEASURE.fullmatch(text):
                targets.append((center(b),text))
            elif active and "公斤" in text and ":" in text:
                raise Paused("有未识别的称重格式，已停止以免漏记。")
        if not targets or [t for _,t in targets]!=[r["原文"] for r in measures]:
            raise Paused("称重列表已变动，请重新同步。")
        return [point for point,t in targets]

    def scale_detail(self,view,day,measures,i):
        rec=measures[i]
        try:
            if "同分钟序号" not in rec or body_scale.load_detail(ROOT,rec):
                return view
        except (KeyError,TypeError,ValueError) as exc:
            raise Paused("体成分原件无法核实，请检查该次记录。") from exc
        x,y=self.measure_targets(view,day,measures)[i]
        if not (80<x<1180 and 340<y<2570):
            raise Paused("本次称重未完整显示，保留进度以便重试。")
        self.progress(f"正在读取 {day} 第 {i+1} / {len(measures)} 条称重的体成分…")
        head=self.input("click",x,y,delay=1.1)
        require(head,"测量记录","返回","身体得分","脂肪率","骨骼肌量")
        tail=self.input("swipe",608,2250,608,965,1350,delay=.85)
        require(tail,"测量记录","人体成分","返回")
        try:
            body_scale.save_detail(ROOT,rec,head,tail)
        except ValueError as exc:
            raise Paused(f"未写入体成分明细，{exc}。") from None
        view=self.input("keyEvent","Back",delay=1.05)
        self.measure_targets(view,day,measures)
        return view

    def weights(self, home):
        start=body_scale.weight_start(ROOT)
        wanted={d for d in self.plan.core if not start or d>=start.date()}
        if not wanted:
            return home,0
        since=min(wanted)
        self.progress("正在查找每一次称重…")
        view = self.tap(self.home(home), "体重管理", 1.2)
        require(view, "体重管理", "日", "周", "年", "更多选项")
        view = self.tap(view, "更多选项", 1.1)
        view = self.tap(view, "所有数据", 1.1)
        recent, seen, expanded = set(), set(), set()
        for _ in range(max(36,(self.today-since).days*5+10)):
            require(view, "所有数据", "返回")
            groups = weight_groups(view)
            if not groups:
                raise Paused("未识别到称重日期，已暂停。")
            action = None
            for day, _, switch, measures in groups:
                if day not in wanted:
                    continue
                seen.add(day)
                if not switch:
                    continue
                state, (x,y) = switch
                if day in expanded:
                    continue
                if state == "展开" and 335 < y < 1900 and 1130 < x < 1200:
                    action = ("click",x,y)
                    break
                if state == "收起" and measures:
                    if not any(g[0]<day for g in groups) and y>650:
                        action=("swipe",600,2120,600,2120-min(900,y-550),1080)
                        break
                    targets=self.measure_targets(view,day,measures)
                    if y>1680 or targets[-1][1]>2500:
                        if y<700:
                            raise Paused("同日记录过多，未能在一页内核对，请检查称重明细。")
                        action=("swipe",600,2150,600,2150-min(1000,y-590),1150)
                        break
                    if y<295:
                        raise Paused("称重日期仅部分可见，未推进进度。")
                    # Keep original row positions when only part of the boundary day is in scope.
                    keep=[i for i,rec in enumerate(measures) if body_scale.included(rec,start)]
                    for i in keep:
                        rec=measures[i]
                        rec["来源"] = "华为运动健康体重管理"
                        stamp = datetime.fromisoformat(rec["测量时间"])
                        store_measure(ROOT, "体重记录", stamp, rec)
                        recent.add(body_scale.identity(rec))
                    for i in keep:
                        view=self.scale_detail(view,day,measures,i)
                    expanded.add(day)
                    action=("refresh",)
                    break
            if action:
                if action[0]!="refresh":
                    view = self.input(*action,delay=.9)
            elif seen <= expanded and (min(g[0] for g in groups) < since
                                       or wanted<=expanded
                                       or {"没有更多了","没有更多数据","暂无更多数据"} & labels(view)):
                break
            else:
                more = self.input("swipe",600,2140,600,1000,1280)
                if weight_groups(more) == groups:
                    raise Paused("称重列表翻页未完成，请检查后重试。")
                view = more
        else:
            raise Paused("已到称重翻页上限，未推进进度。")
        if seen - expanded:
            raise Paused("有未能完全展开的称重日期，请在手机上核对。")
        view = self.input("keyEvent", "Back")
        require(view, "体重管理", "更多选项")
        return self.home(self.input("keyEvent", "Back")), len(recent)

    def sleep(self, home):
        pending = self.plan.remaining()
        if not pending:
            return home
        self.progress("正在打开睡眠日历…")
        view = self.tap(self.home(home), "睡眠", 1.1)
        require(view, "睡眠", "半年", "日", "年")
        for offset, day in enumerate(pending):
            self.progress(f"正在核对 {day} 的睡眠记录   {offset+1} / {len(pending)}")
            require(view,"睡眠","半年","日","年")
            if offset == 0 and day == self.today:
                initial = self.view(True)
                try:
                    data = sleep_text(initial, day)
                except Paused:
                    pass
                else:
                    persist_sleep(ROOT, day, data)
                    self.plan.mark(day)
                    view = initial
                    continue
            date_controls = [(b,v) for b,v in view if DAY.fullmatch(v)
                             and 500 < center(b)[1] < 670]
            if not date_controls:
                raise Paused("没有找到睡眠日历入口，请检查是否为日视图。")
            view = self.input("click", *center(date_controls[0][0]))
            for _ in range(5+(self.today-day).days//14):
                require(view,"睡眠","半年")
                pos = calendar_cell(view, day)
                if pos:
                    break
                months = [(int(m[1]),int(m[2])) for b,v in view if (m := MONTH.fullmatch(v))]
                if not months:
                    raise Paused("无法识别日历月份。")
                if months[0] >= (day.year,day.month):
                    view = self.input("swipe",600,935,600,1840,1150)
                else:
                    view = self.input("swipe",600,1840,600,935,1150)
            else:
                raise Paused("未找到目标日期，已保留已核对的数据。")
            view = self.input("click", *pos, delay=.95, full=True)
            try:
                data = sleep_text(view, day)
            except Paused:
                time.sleep(.85)
                view = self.view(True)
                data = sleep_text(view, day)
            persist_sleep(ROOT, day, data)
            self.plan.mark(day)
        require(view,"睡眠","半年")
        return self.home(self.input("keyEvent", "Back"))

    def sync(self, details=True):
        if not self.plan.days:
            return self.plan.describe()+"，无需连接手机。"
        top = self.top(self.start_view())
        self.plan.save()
        if self.today in self.plan.targets and (fields := today_card(top)):
            write_record(ROOT, f"{self.today.year}/日常记录/今日概览/{self.today}.json",
                         {"日期":str(self.today),"来源":"运动健康今日页，读取时的部分累计值",
                          "读取时间":datetime.now(TZ).isoformat(timespec="seconds"),"指标":fields})
        home,sports,weights=top,[],0
        if self.plan.core:
            home, sports = self.sports(top)
            home, weights = self.weights(home)
        from 运动详情 import collect, location
        added=0
        if details and sports:
            self.progress("正在核对单次运动详情…")
            added = collect(self, home, sports)
            if added:
                require(self.view(),"运动记录","全部时间","所有运动")
                home=self.home(self.input("keyEvent","Back"))
        incomplete=set()
        for row in sports:
            path=location(ROOT,row)
            prior=js(path) if path.is_file() else {}
            if any(prior.get(k)!=row.get(k) for k in ("时间","项目","时长_秒")):
                incomplete.add(datetime.fromisoformat(row["时间"]).date())
        if details and incomplete:
            raise Paused("部分单次运动详情尚未核对，请重试。")
        self.plan.lists_checked(incomplete)
        home=self.sleep(home)
        formal=[d for d in self.plan.days if d>=FORMAL]
        if formal:
            from vitals import collect as collect_vitals
            collect_vitals(self,home,ROOT,formal)
        self.plan.finish()
        suffix=""
        if self.plan.no_data:suffix+=f"已确认 {len(self.plan.no_data)} 个分项无数据。"
        if self.plan.held:suffix+=f"{len(self.plan.held)} 天有空值待手动复核，自动同步不再重读这些空值。"
        if self.plan.incomplete:
            missing=sorted(self.plan.incomplete)
            needed=set()
            for day in missing:
                if day>=FORMAL:
                    wanted=self.plan.review_targets[day] if self.plan.reviews_only else REQUIRED
                    needed.update(wanted-self.plan.parts[day]-self.plan.reviews().get(day,set()))
                if day in incomplete:needed.add("单次运动详情")
            names="、".join(sorted(needed))
            raise Paused(f"已保留本次记录。{missing[0]} 起有 {len(missing)} 天待重试（{names}）。{suffix}")
        if self.plan.reviews_only:
            return f"已复核 {len(self.plan.days)} 天的待确认项。"+suffix
        return (f"{self.plan.start} 至 {self.plan.end} 已核对 {len(self.plan.days)} 天，"
                f"跳过 {self.plan.skipped} 天。运动 {len(sports)} 条，新增详情 {added} 条，称重 {weights} 次。"+suffix)
