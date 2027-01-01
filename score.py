"""Simple, transparent habit index. Not a medical assessment."""
from datetime import date, timedelta
import math
import statistics
from bisect import bisect_right
from collections import Counter
from weekly import step_value
from library import js

PALETTE = ("#E6EBF0","#CDEDD9","#93DAB5","#57BE91","#239266","#116440")


HEAT_LABELS={"score":"每日评分","sleep":"睡眠评分","steps":"每日步数","sport":"运动记录"}
HEAT_COLORS={
    "score":PALETTE[1:],
    "sleep":("#E8DEFC","#CEB7F7","#AA84E8","#8655CE","#59309B"),
    "steps":("#FFDFB4","#FFBF76","#FA9943","#E8741F","#B84C0C"),
    "sport":("#4281DE",),
}
HEAT_LIMITS={"score":(60,70,80,90),"sleep":(60,70,80,90),
             "steps":(12000,14000,16000,20000)}
STEP_MIN=10000


def heat_values(mode,rows,scores):
    """Every elapsed day is navigable, even with no reading for this metric."""
    result={}
    for day,(total,_) in scores.items():
        row=rows.get(day,{})
        if mode=="score":
            value=total
        elif mode=="sleep":
            value=(row.get("睡眠") or {}).get("评分")
            if type(value) not in (int,float) or not 0<=value<=100:
                value=None
        elif mode=="steps":
            fields=(row.get("日间活动快照") or {}).get("指标",{})
            value=step_value(row,fields)
            if value is not None:
                value=int(value)
        elif mode=="sport":
            value=tuple(str(r.get("项目") or "未命名运动").strip() or "未命名运动"
                        for r in row.get("已存运动",[]) if isinstance(r,dict))
        else:
            raise ValueError("未知的年度日历类型")
        result[day]=value
    return result


def heat_text(mode,value):
    if mode=="sport":
        if not value:
            return "暂无运动记录"
        return "、".join(k+(f" × {n}" if n>1 else "") for k,n in Counter(value).items())
    if mode=="steps":
        return "暂无步数记录" if value is None else f"{value:,} 步"
    name="睡眠" if mode=="sleep" else "表现"
    return f"暂无{name}评分" if value is None else f"{name} {value:g} 分"


def heat_count(mode,values):
    if mode=="steps":
        return sum(v is not None and v>=STEP_MIN for v in values.values())
    if mode=="sport":
        return sum(bool(v) for v in values.values())
    return sum(v is not None for v in values.values())


def year_dates(year):
    start=date(year,1,1)
    end=date(year,12,31)
    base=start-timedelta(days=(start.weekday()+1)%7)
    return {((d-base).days//7,(d.weekday()+1)%7):d for n in range((end-start).days+1)
            if (d:=start+timedelta(days=n))}


def shade(value,mode="score"):
    if mode=="sport":
        return HEAT_COLORS[mode][0] if value else PALETTE[0]
    if value is None or (mode=="steps" and value<STEP_MIN):
        return PALETTE[0]
    return HEAT_COLORS[mode][bisect_right(HEAT_LIMITS[mode],value)]


def active_target(root, end):
    # Prefer the latest explicit exercise-minute goal, without interpreting it as medical advice.
    for f in sorted(root.glob(f"{end.year}/日常记录/今日概览/*.json"),key=lambda f:(f.name[:10],f.stat().st_mtime_ns),reverse=True):
        if f.name[:10]>str(end):
            continue
        try:
            goal=js(f)["指标"].get("目标锻炼时长_分钟")
            if type(goal) is int and 1<=goal<=1440:
                return goal
        except (KeyError,ValueError,OSError,TypeError,AttributeError):
            continue
    return None


def daily_score(row, journal, reference):
    fields=[]
    snap=(row.get("日间活动快照") or {}).get("指标",{})
    seconds=[s.get("时长_秒") for s in row.get("已存运动",[])]
    minutes=snap.get("锻炼时长_分钟")
    if seconds and all(type(s) in (int,float) and 0<=s<=1e9 for s in seconds):
        minutes=sum(seconds)/60
    goal=snap.get("目标锻炼时长_分钟",reference)
    if type(minutes) in (int,float) and math.isfinite(minutes) and minutes>=0 and type(goal) in (int,float) and 0<goal<=1440:
        fields.append(("运动",min(100,100*minutes/goal)))
    sleep=(row.get("睡眠") or {}).get("评分")
    if type(sleep) in (int,float) and 0<=sleep<=100:
        fields.append(("睡眠",sleep))
    mood=journal.get("状态_1至5")
    if type(mood) is int and 1<=mood<=5:
        fields.append(("自评",mood*20))
    return (int(statistics.fmean(v for _,v in fields)+.5) if fields else None),fields


def read_year(root,year,today):
    base=root/str(year)
    index=base/"核对结果"/"每日索引.json"
    rows={date.fromisoformat(r["日期"]):r for r in js(index)} if index.exists() else {}
    notes={}
    for p in (base/"日常记录"/"每日补充").glob("????-??-??.json"):
        if not p.is_symlink():
            try:
                entry=js(p)
                if isinstance(entry,dict) and entry.get("日期")==p.stem:
                    notes[date.fromisoformat(p.stem)]=entry
            except (ValueError,OSError):
                pass
    target=active_target(root,min(today,date(year,12,31))) if year<=today.year else None
    values={day:daily_score(rows.get(day,{}),notes.get(day,{}),target)
            for day in year_dates(year).values() if day<=today}
    return rows,notes,values,target
