"""Generate a local, reviewable plain-text file for a user-selected external analyst."""
import calendar
from datetime import date, timedelta, datetime
import re
from pathlib import Path
from library import js, TZ
import hashlib
import os
import tempfile
from weekly import SAFE_SPORTS, step_value


def range_for(anchor, kind):
    if kind == "day" or kind == "session":
        return anchor, anchor
    if kind == "rolling":
        return anchor-timedelta(days=6),anchor
    if kind == "week":
        begin = anchor-timedelta(days=anchor.weekday())
        return begin, begin+timedelta(days=6)
    if kind == "month":
        return anchor.replace(day=1),anchor.replace(day=calendar.monthrange(anchor.year,anchor.month)[1])
    raise ValueError("不支持的日期范围")


def shift(anchor,kind,n):
    if kind == "month":
        y,m = divmod(anchor.year*12+anchor.month-1+n,12)
        return date(y,m+1,min(anchor.day,calendar.monthrange(y,m+1)[1]))
    return anchor+timedelta(days=n*(7 if kind in ("week","rolling") else 1))


def day_rows(root, start, end):
    for y in range(start.year,end.year+1):
        f = root/str(y)/"核对结果"/"每日索引.json"
        if f.is_file():
            for row in js(f):
                if str(start)<=row["日期"]<=str(end):
                    yield row


def profile_lines(root, anchor):
    files = sorted(root.glob("????/日常记录/基本资料_????-??-??.json"))
    if not files:
        return ["尚无基础资料快照。"]
    doc = js(files[-1])
    data = doc["资料"]
    result = []
    if data.get("性别") in {"男性","女性","男","女"}:
        result.append("性别  "+data["性别"])
    if m:=re.fullmatch(r"(\d{4})年(\d+)月(\d+)日",data.get("出生日期","")):
        birth = date(*map(int,m.groups()))
        age = anchor.year - birth.year - ((anchor.month,anchor.day)<(birth.month,birth.day))
        if 0<=age<130:
            result.append(f"年龄段  {age//5*5}–{age//5*5+4} 岁")
    if re.fullmatch(r"\d{2,3}(?:\.\d+)?\s*厘米",data.get("身高","")):
        result.append("身高  "+data["身高"])
    return result or ["未提供可导出的基础资料。"]


def cleaned(text):
    private = re.compile(r"姓名|昵称|完整生日|出生|生日|密钥|身份证|备注|手机号|设备标识|序列号|账号|"
                         r"地址|经纬度|轨迹点|/home/|\.json|https?://|@|sk-[\w\-]+|\d{11,}")
    return "\n".join(line for line in text.splitlines() if not private.search(line))


def activity(row):
    name = row.get("项目","运动")
    if name not in SAFE_SPORTS:
        name="运动"
    parts = [name, f"{row['时长_秒']/60:.1f} 分钟"]
    if "距离_米" in row:
        parts.append(f"{row['距离_米']} 米")
    if "跳绳次数" in row:
        parts.append(f"{row['跳绳次数']} 次")
    from weekly import _metrics
    from sports_data import FITNESS_FIELDS
    metrics = _metrics(row)
    for k in ("平均心率","最大心率","平均配速","总消耗热量","平均步频","平均SWOLF","趟数")+FITNESS_FIELDS:
        value = metrics.get(k)
        if isinstance(value,str) and re.fullmatch(r"""[\d.,:/\s'″′"一-龥-]{1,32}""",value):
            parts.append(k+" "+value)
    return "，".join(parts)


def prepare(root, anchor, kind, report, include_profile=True, include_days=True, session=None):
    names={"day":"日报","week":"周报","rolling":"近7天周报","month":"月报","session":"单次运动"}
    begin,end=range_for(anchor,kind)
    if report.get("start"):begin=date.fromisoformat(report["start"])
    end=min(end,datetime.now(TZ).date())
    if report.get("through"):end=min(end,date.fromisoformat(report["through"]))
    heading = "个人健康与运动记录 · "+names[kind]
    text=[heading,report["period"],"",
          "用途","请依据以下记录点评我的运动、休息和体重管理，区分观察结果与推测。先指出哪些数据不足，再给出一至三条可执行的建议。不要把未测项目当作零，不要作疾病诊断。",""]
    if include_profile:
        text+=["基础资料",*profile_lines(root, min(anchor,end)),""]
    text+=["本机统计",cleaned(report["summary"]),""]
    for section in report["sections"]:
        title=section["title"]
        if re.search("基础|个人资料|档案|基本信息|基本资料|个人概况|备注|项目指标",title):
            continue
        body=cleaned(section["body"])
        if not include_profile:
            body="\n".join(l for l in body.splitlines() if not re.search("年龄|身高|性别|岁|厘米",l))
        if body:
            text.extend([cleaned(title),body,""])
    if include_days and kind!="session":
        text+=["逐日记录","各日只列已保存的项目。活动快照是当时累计值，可能不是全天总数。"]
        by_date={r["日期"]:r for r in day_rows(root,begin,end)}
        for i in range((end-begin).days+1):
            t=str(begin+timedelta(days=i))
            r=by_date.get(t,{})
            items=[]
            sleep=r.get("睡眠") or {}
            if sleep.get("总时长_分钟") is not None:
                items.append(f"睡眠 {sleep['总时长_分钟']} 分钟（{sleep['记录情况']}）")
            if sleep.get("夜间睡眠_分钟") is not None:
                items.append(f"夜间 {sleep['夜间睡眠_分钟']} 分钟")
            if sleep.get("评分") is not None:
                items.append(f"睡眠评分 {sleep['评分']}")
            weights=r.get("已存称重",[])
            if weights:
                items.append("称重 "+"、".join(str(w["体重_公斤"]) for w in weights)+" 公斤")
            snap=(r.get("日间活动快照") or {}).get("指标",{})
            steps=step_value(r,snap)
            if steps is not None:
                items.append(f"已记录 {steps:,} 步")
            daily=root/t[:4]/"日常记录"/"每日补充"/(t+".json")
            if daily.is_file():
                doc=js(daily)
                for field,desc in [("摄入_千卡","摄入千卡"),("状态_1至5","自评（1 至 5）")]:
                    if isinstance(doc.get(field),(int,float)):
                        items.append(f"{desc} {doc[field]}")
            events=r.get("已存运动",[])
            if items or events:
                text.append(t+"    "+"  ·  ".join(items))
                text.extend("  - "+activity(w) for w in events)
    if kind=="session" and session:
        text.extend(["单次运动摘要", activity(session)])
    text+=["","说明","运动消耗不能代替饮食摄入，也不能与含运动的全天总消耗重复相加。缺失数据不说明当天没有运动或睡眠。以上是个人设备记录，仅作日常管理参考。"]
    return "\n".join(text).strip()+"\n"


def save_text(root,anchor,kind,content):
    folder=root/str(anchor.year)/"供外部分析"
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    filetype={"day":"日报","week":"周报","rolling":"近7天周报","month":"月报","session":"单次运动","year":"年度概览"}[kind]
    data=content.encode("utf8")
    name=f"健康基础信息_{filetype}_{anchor}_{hashlib.sha256(data).hexdigest()[:10]}.txt"
    path=folder/name
    with tempfile.NamedTemporaryFile(dir=folder) as dest:
        dest.write(data)
        dest.flush()
        os.fsync(dest.fileno())
        try:
            os.link(dest.name,path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes()!=data:
                raise OSError("本地已有不同的同名文件。")
    return path



def annual(root,anchor,include_profile=True):
    from statistics import fmean
    from collections import Counter,defaultdict
    cutoff=min(date(anchor.year,12,31),datetime.now(TZ).date())
    rows=list(day_rows(root,date(anchor.year,1,1),cutoff))
    present={r["日期"] for r in rows}
    for path in (root/str(anchor.year)/"日常记录"/"每日补充").glob("????-??-??.json"):
        try:
            d=date.fromisoformat(path.stem)
        except ValueError:
            continue
        if d.year==anchor.year and d<=cutoff and path.stem not in present and not path.is_symlink():
            rows.append({"日期":path.stem,"已存运动":[],"已存称重":[]})
    rows.sort(key=lambda r:r["日期"])
    if not rows:
        raise ValueError("选择的年份没有已索引的记录。")
    out=[f"{anchor.year} 年健康基础信息与运动记录",f"统计至 {cutoff}，当日数据可能尚未完整。","",
        "分析目标","请基于现有资料评价训练规律、睡眠、体重变化和记录质量。结合数据量指出哪些结论不可靠，列出下阶段最值得追踪的三项指标，并给出容易坚持的行动建议。请勿推算缺失的热量、睡眠和体重，也不要据此作医学诊断。",""]
    if include_profile:
        out+=["基础资料",*profile_lines(root,cutoff),""]
    events=[s for row in rows for s in row['已存运动']]
    weights=[(r["日期"],fmean(w["体重_公斤"] for w in r["已存称重"])) for r in rows if r["已存称重"]]
    sessions=defaultdict(list)
    for s in events:
        sessions[s["项目"] if s["项目"] in SAFE_SPORTS else "其他运动"].append(s)
    nights=[r["睡眠"] for r in rows if r.get("睡眠") and r["睡眠"].get("夜间睡眠_分钟") is not None]
    scores=[r["评分"] for r in nights if r.get("评分") is not None]
    kinds=Counter((r.get("睡眠") or {}).get("记录情况","未读取") for r in rows)
    out+=["覆盖情况",f"日索引 {len(present)} 天，已存运动 {len(events)} 次，分布于 {sum(bool(r['已存运动']) for r in rows)} 天，"
           f"有单次详情 {sum(bool(s.get('详情文件')) for s in events)} 次。",
           f"有夜间时长 {len(nights)} 天，有评分 {len(scores)} 天，仅小睡 {kinds['仅小睡']} 天，"
           f"未显示睡眠时长 {kinds['未显示']} 天，未读取 {kinds['未读取']} 天。",
           f"有称重 {len(weights)} 天，共 {sum(len(r['已存称重']) for r in rows)} 次。","",
           "运动概览"]
    steps=[v for r in rows if (v:=step_value(r,(r.get("日间活动快照") or {}).get("指标",{}))) is not None]
    if steps:
        out.append(f"已有步数 {len(steps)} 天，记录日均值 {fmean(steps):,.0f} 步，可能含当日部分累计值。")
    for name,group in sorted(sessions.items(),key=lambda kv:-len(kv[1])):
        line=f"{name}   {len(group)} 次，{sum(s['时长_秒'] for s in group)/3600:.2f} 小时"
        meters=[s["距离_米"] for s in group if s.get("距离_米") is not None]
        if meters:
            line+=f"，有距离的 {len(meters)} 次合计 {sum(meters)/1000:.2f} 公里"
        bpm=[]
        for s in group:
            v=str(s.get("明细指标",{}).get("平均心率",""))
            if m:=re.fullmatch(r"(\d+)\s*次/分钟",v):
                bpm.append(int(m[1]))
        if bpm:
            line+=f"，{len(bpm)} 次的单次平均心率均值 {fmean(bpm):.0f} 次/分"
        out.append(line)
    out+=["","睡眠和体重"]
    if nights:
        out.append(f"仅按有记录的日期计算，平均夜间睡眠 {fmean(r['夜间睡眠_分钟'] for r in nights)/60:.2f} 小时。")
    if scores:
        out.append(f"有评分的 {len(scores)} 晚平均 {fmean(scores):.1f} 分。")
    if weights:
        out.append(f"按有称重的日期等权计算，日均重均值 {fmean(v for _,v in weights):.2f} 公斤。未测日期不做插值。")
        out+=["各次称重按日期合并后的日均重（公斤）","  ·  ".join(f"{day[5:]}  {v:.2f}" for day,v in weights)]
    out+=["","按月比较","月份    运动次数 / 小时    有夜间时长的天数 / 平均小时    称重天数    有摄入记录的天数 / 日均千卡    平均自评 / 5"]
    for month in range(1,13):
        monthly=[r for r in rows if int(r["日期"][5:7])==month]
        if not monthly:
            continue
        group=[s for row in monthly for s in row["已存运动"]]
        sleep=[r["睡眠"]["夜间睡眠_分钟"]/60 for r in monthly if r.get("睡眠") and r["睡眠"].get("夜间睡眠_分钟") is not None]
        intake,mood=[],[]
        for row in monthly:
            p=root/str(anchor.year)/"日常记录"/"每日补充"/(row["日期"]+".json")
            if p.is_file():
                doc=js(p)
                for k,lst in (("摄入_千卡",intake),("状态_1至5",mood)):
                    if isinstance(doc.get(k),(int,float)):
                        lst.append(doc[k])
        def avg(values):
            return f"{fmean(values):.2f}" if values else "—"
        hours=f"{sum(s['时长_秒'] for s in group)/3600:.2f}" if group else "—"
        out.append(f"{month:02d} 月    {len(group)} / {hours}    {len(sleep)} / {avg(sleep)}    "
                   f"{sum(bool(r['已存称重']) for r in monthly)}    {len(intake)} / {avg(intake)}    {avg(mood)}")
    out+=["","如何理解这份记录","空缺表示缺少可用记录。运动总消耗和饮食摄入属于不同指标。活动快照只有读取时的累计值，未用它推算全天步数、全天热量或能量缺口。不同运动的心率均值不直接代表体能好坏。"]
    return "\n".join(out)+"\n"
