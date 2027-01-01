"""Read only identified fields from a single Huawei body-scale observation."""
from datetime import datetime
import math
import re
from statistics import fmean

UNITS = {"脂肪率":"%", "骨骼肌量":"公斤", "脂肪量":"公斤", "去脂体重":"公斤",
         "水分率":"%", "水分量":"公斤", "蛋白质占比":"%", "蛋白质量":"公斤",
         "骨盐量":"公斤", "内脏脂肪等级":"级", "基础代谢率":"千卡/日", "BMI":"",
         "身体得分":"分", "身体年龄":"岁"}
NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
FIELD = re.compile(r"(BMI|脂肪率|骨骼肌量|内脏脂肪等级|基础代谢率|水分率|骨盐量|蛋白质|去脂体重|身体年龄)\s+("+NUM+r")\s*(千卡/日|公斤|%|级|岁)?(?:\s*(?:偏高|标准|偏低|正常|较少|较多|低|高|不足|超重|肥胖|偏瘦|优|达标|过高|低于标准|良好|健康|理想).*)?")
MASS={"体重":"体重","水分":"水分量","蛋白质":"蛋白质量","脂肪量":"脂肪量","骨盐量":"骨盐量"}


def valid(value):
    return type(value) in (int,float) and math.isfinite(value) and value>=0


def format_value(key,value,compact=False):
    if not valid(value):
        return "—"
    num=f"{value:.2f}".rstrip("0").rstrip(".")
    unit=UNITS[key]
    return num if compact or not unit else num+("" if unit=="%" else " ")+unit


def weight_start(root):
    """Optional, local first weigh-in. Never move the other sync cursors."""
    from library import js,TZ
    path=root/".称重起点.json"
    if path.is_symlink():
        raise ValueError("称重起点文件不能是链接")
    if not path.exists():
        return None
    t=datetime.fromisoformat(js(path)["起始时间"])
    if t.tzinfo is None:
        raise ValueError("称重起始时间需要包含时区")
    return t.astimezone(TZ)


def included(rec,start):
    if start is None:
        return True
    from library import TZ
    t=datetime.fromisoformat(rec["测量时间"])
    return (t if t.tzinfo else t.replace(tzinfo=TZ))>=start


def identity(rec):
    # Plain weigh-ins have no scale-detail slot. Slot 1 is already a real observation.
    return (rec["测量时间"],float(rec["体重_公斤"]),int(rec.get("同分钟序号",0)))


def location(rec):
    stamp=datetime.fromisoformat(rec["测量时间"])
    return f"{stamp.year}/体重记录/体成分/{stamp:%F_%H%M}_{identity(rec)[2]:02d}.json"


def detail_record(root,rec):
    from library import js
    if "同分钟序号" not in rec:
        return None
    dest=root/location(rec)
    if dest.parent.is_symlink() or dest.is_symlink():
        raise ValueError("无效的体成分记录路径")
    if not dest.exists():
        return None
    obj=js(dest)
    data=obj["指标"]
    if (identity(obj)!=identity(rec) or not isinstance(data,dict)
            or any(k not in UNITS or not valid(v) for k,v in data.items())
            or any(data.get(k)!=v for k,v in rec["体成分"].items())):
        raise ValueError("明细与称重记录不匹配")
    return obj


def load_detail(root,rec):
    doc=detail_record(root,rec)
    return doc["指标"] if doc else None


def attach(root,rec):
    if info:=detail_record(root,rec):
        result={**rec,"体成分":info["指标"]}
        if kind:=info.get("设备原始分类_不用于评分"):
            result["设备原始分类_不用于评分"]=kind
        return result
    return rec


def parse_detail(rec,*pages):
    stamp=datetime.fromisoformat(rec["测量时间"])
    values={}
    kind=None
    source=[]
    def put(name,text):
        num=float(text.replace(",",""))
        if not valid(num) or (UNITS.get(name)=="%" and num>100) or values.setdefault(name,num)!=num:
            raise ValueError("指标数值冲突")
    for i,page in enumerate(pages):
        items=[]
        for b,t in page:
            if t in {"同龄人对比","再次测量"}:break
            if b!="[0,0][0,0]" and len(t.strip())<=70:
                items.append(t.strip())
        if not i and "测量记录" in items:
            matches=[m for s in items if (m:=re.fullmatch(
                r"(\d{4})/(\d{1,2})/(\d{1,2})\s*(上午|下午)(\d{1,2}):(\d{2})",s))]
            if len(matches)!=1:
                raise ValueError("缺少测量记录时间")
            m=matches[0]
            hour=int(m[5])%12+12*(m[4]=="下午")
            if int(m[5])>12 or (int(m[1]),int(m[2]),int(m[3]),hour,int(m[6]))!=(
                    stamp.year,stamp.month,stamp.day,stamp.hour,stamp.minute):
                raise ValueError("测量记录时间不匹配")
        elif not i:
            dates=[m for s in items if (m:=re.fullmatch(
                r"(?:(\d{4})年)?(\d+)月(\d+)日\s*(?:周|星期)([一二三四五六日天])\s*(\d+):(\d+)的体脂秤数据",s))]
            if len(dates)!=1:
                raise ValueError("缺少测量日期")
            m=dates[0]
            if (int(m[1] or stamp.year),int(m[2]),int(m[3]),m[4].replace("天","日"),int(m[5]),int(m[6]))!=(
                    stamp.year,stamp.month,stamp.day,"一二三四五六日"[stamp.weekday()],stamp.hour,stamp.minute):
                raise ValueError("测量时间不匹配")
        # Keep the matched metric block for later checks, without the peer comparison.
        # The background of a stacked screen can contain unrelated health cards.
        first=next((j for j,t in enumerate(items) if t in ("测量记录","身体得分","人体成分")
                    or "的体脂秤数据" in t),len(items))
        relevant=items[first:]
        if relevant:source.append(relevant)
        inside=False
        for j,s in enumerate(items):
            if s.startswith("组成 (公斤)"):
                break
            nxt=items[j+1] if j+1<len(items) else ""
            if s=="人体成分":
                inside=True
            elif inside:
                if s in MASS and re.fullmatch(NUM,nxt):
                    put(MASS[s],nxt)
            elif s=="身体类型" and 1<len(nxt)<12:
                kind=nxt
            elif s in (*UNITS,"蛋白质") and re.fullmatch(NUM,nxt):
                k="蛋白质占比" if s=="蛋白质" else s
                if not UNITS[k] or items[j+2:j+3]==[UNITS[k]]:
                    put(k,nxt)
            elif re.fullmatch(NUM,s) and nxt=="公斤" and (not j or items[j-1] not in UNITS):
                put("体重",s)
            elif s.startswith("身体类型 ") and len(s)<=16:
                kind=s.split()[-1]
            elif m:=FIELD.fullmatch(s):
                k="蛋白质占比" if m[1]=="蛋白质" else m[1]
                if (m[3] or "")==UNITS[k]:
                    put(k,m[2])
    if (values.pop("体重",None)!=rec["体重_公斤"] or len(values)<=2
            or any(values.get(k)!=v for k,v in rec["体成分"].items())):
        raise ValueError("称重数值与页面不匹配")
    obj={k:rec[k] for k in ("测量时间","同分钟序号","体重_公斤")}
    obj.update({"来源":"华为运动健康 · 体脂秤测量详情", "指标":values,
                "单位":{k:UNITS[k] for k in values}})
    if kind:obj["设备原始分类_不用于评分"]=kind
    if source:obj["测量页面文本"]=source
    return obj


def save_detail(root,rec,*pages):
    from library import write_record
    obj=parse_detail(rec,*pages)
    if data:=load_detail(root,rec):
        if data!=obj["指标"]:
            raise ValueError("已有记录与当前显示的详情不一致")
        return False
    return write_record(root,location(rec),obj)


def summarize(records):
    """Daily averages have equal weight regardless of repeats. No imputation."""
    result={}
    for key in UNITS:
        days={}
        for rec in records:
            metrics=rec.get("体成分")
            if isinstance(metrics,dict) and valid(value:=metrics.get(key)):
                days.setdefault(rec["测量时间"][:10],[]).append(value)
        if days:
            daily=[fmean(days[d]) for d in sorted(days)]
            result[key]={"天数":len(daily),"均值":fmean(daily),"次数":sum(map(len,days.values()))}
    return result
