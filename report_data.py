"""Date-aligned local chart values. Only comparable measurements enter averages."""
from datetime import date, timedelta
from statistics import fmean
from collections import defaultdict
from pathlib import Path
import weekly
import body_scale
from score import active_target, daily_score


def period_data(root, doc, now=None):
    start=date.fromisoformat(doc["start"])
    stop=date.fromisoformat(doc["through"])
    now=now or weekly._now()
    rows,_=weekly._index(Path(root),stop)
    data=weekly._aggregate(Path(root),rows,start,stop,now)
    notes=dict(data["logs"])
    weights=dict(data["daily"])
    events=defaultdict(list)
    for r in data["sports"]:
        events[weekly._stamp(r["时间"]).date()].append(r)
    snaps={stamp.date():fields for stamp,fields in data["snapshots"]}
    goals={y:active_target(Path(root),min(now.date(),date(y,12,31))) for y in range(start.year,stop.year+1)}
    result=[]
    for n in range((stop-start).days+1):
        day=start+timedelta(days=n)
        item=rows.get(day,{})
        log=notes.get(day,{})
        sessions=events[day]
        fields=snaps.get(day,{})
        sl=item.get("睡眠") or {}
        night=weekly._num(sl.get("夜间睡眠_分钟"),1,1440) if sl.get("记录情况")!="仅小睡" else None
        times=[weekly._num(r.get("时长_秒")) for r in sessions]
        energy=[weekly._energy(r) for r in sessions]
        steps=weekly.step_value(item,fields)
        mood=log.get("状态_1至5")
        score,_=daily_score({"已存运动":sessions,"睡眠":sl,"日间活动快照":{"指标":fields}},log,goals[day.year])
        scale=body_scale.summarize([r for _,_,r in weekly._measurements(item,day,now)])
        vitals=item.get("健康监测",{})
        def field(key,name):
            return weekly._num(vitals.get(key,{}).get("指标",{}).get(name))
        result.append(dict(day=day,sessions=sessions,steps=steps,
                           resting=field("心率","静息心率"),oxygen=field("血氧饱和度","平均血氧"),
                           stress=field("压力","最高压力"),weight=weights.get(day),score=score,
                           fat=scale.get("脂肪率",{}).get("均值"),
                           muscle=scale.get("骨骼肌量",{}).get("均值"),
                           fat_mass=scale.get("脂肪量",{}).get("均值"),
                           mood=mood if type(mood) is int and 1<=mood<=5 else None,
                           intake=weekly._num(log.get("摄入_千卡")),count=len(sessions),
                           minutes=sum(times)/60 if times and None not in times else None,
                           energy=sum(energy) if energy and None not in energy else None,
                           sleep=night/60 if night else None))
    return result


def values(points,name):
    return [item[name] for item in points if item[name] is not None]


def points_for(points,name):
    long=len(points)>7
    return [(str(item["day"].day) if long else item["day"].strftime("%m/%d"),item[name])
            for item in points]


def change(current,prior,unit,precision=0):
    if current is None or prior is None:
        return ""
    delta=round(current-prior,precision)
    if not delta:
        return "与参照期持平"
    return f"较参照期 {delta:+,.{precision}f} {unit}"


def comparison(stats,before):
    specs=[("运动时长合计_秒","训练","分钟",60,0),
           ("平均夜间睡眠_分钟","夜间睡眠","分钟",1,0),
           ("记录日平均体重_公斤","平均体重","公斤",1,2),
           ("记录日平均步数","日均步数","步",1,0),
           ("睡眠平均评分","睡眠评分","分",1,1),
           ("状态平均分_满分5","状态自评","分",1,1),
           ("有记录日平均摄入_千卡","摄入","千卡",1,0)]
    for key,title,unit,scale,precision in specs:
        a,b=stats.get(key),before.get(key)
        if key=="运动时长合计_秒" and any(s.get("含时长次数")!=s.get("已存运动次数") or not s.get("统计天数") for s in (stats,before)):
            continue
        if key=="运动时长合计_秒" and stats.get("统计天数")!=before.get("统计天数"):
            continue
        if a is not None and b is not None:
            yield title,change(a/scale,b/scale,unit,precision)


def weight_change(points):
    vals=values(points,"weight")
    if len(vals)<2:
        return "仅 1 天有测量" if vals else "暂无称重记录"
    return f"首末日均重差  {vals[-1]-vals[0]:+.2f} 公斤"


def sleep_summary(points):
    nights=values(points,"sleep")
    if not nights:return ""
    mins=round(fmean(nights)*60)
    return f"{mins//60} 小时 {mins%60} 分"


def session_pace(stats):
    for scale in (100,1000):
        seconds=stats.get(f"折算配速_秒每{scale}米")
        if seconds is not None:
            m,s=divmod(round(seconds),60)
            return f"{m}′{s:02}″ / {('100 米' if scale==100 else '公里')}"
    return ""
