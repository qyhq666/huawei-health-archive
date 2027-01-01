"""Local workout groups shared by the activity list and the report charts."""
from collections import defaultdict
import hashlib
import math

RUN_GREEN="#078052"
FITNESS={"健身","健身训练","室内健身","健身房","力量训练","自由训练","自重训练","核心训练",
         "器械训练","功能性训练","交叉训练","高强度间歇训练","HIIT","传统力量训练","自由力量训练"}
FITNESS_FIELDS=("训练组数","总组数","组数","训练次数","动作次数","总次数","重复次数","动作数量",
                "负重","重量","最大重量","总重量","训练容量","总容量","休息时长","休息时间","训练时长")
COLORS = {"泳池游泳":"#2265C9","户外骑行":"#097591","跳绳":"#8349C3",
          "登山":"#336791","爬楼":"#97700B","户外步行":"#717F24",
          "开放水域游泳":"#157C9E","室内骑行":"#4560A2","徒步":"#177057",
          "力量训练":"#B2561A","自由训练":"#AC4364","健身":"#BD4C2A"}


def is_run(name):
    return ("跑" in name or "马拉松" in name or name.casefold() in ("run","running","trail running")) and "拉伸" not in name


def is_fitness(name):
    return name in FITNESS or "健身" in name or "力量训练" in name


def sport_card(name):
    if is_run(name) or "跑" in name:return "card-mint"
    return "card-peach" if is_fitness(name) else "card-blue"


def sport_color(name):
    if is_run(name) or "跑" in name:return RUN_GREEN
    if name in COLORS:return COLORS[name]
    if is_fitness(name):return "#B44B31"
    # Stable for a new sport even when the user filters to one project.
    rgb=hashlib.sha256(str(name).encode("utf8")).digest()
    return "#%02x%02x%02x" % tuple(30+b%125 for b in rgb[:3])


def km(metres):
    if metres is None:
        return "—"
    return f"{metres/1000:,.3f}".rstrip("0").rstrip(".")+" 公里"


def number(value):
    return type(value) in (int,float) and math.isfinite(value) and value>=0


def groups(sessions):
    """Distances count only actual measurements, including measured zero."""
    data=defaultdict(list)
    for rec in sessions:
        data[rec["项目"]].append(rec)
    result=[]
    for name,events in sorted(data.items(),key=lambda p:(-len(p[1]),p[0])):
        distances=[s["距离_米"] for s in events if number(s.get("距离_米"))]
        result.append((name,len(events),sum(distances) if distances else None,len(distances)))
    return result


def parts(sessions,metric):
    totals=defaultdict(float)
    for rec in sessions:
        if metric=="energy":
            import weekly
            value=weekly._energy(rec)
        elif metric=="count":
            value=1
        else:
            value=rec.get("时长_秒")
            if number(value):
                value/=3600 if metric=="hours" else 60
        if not number(value):
            return {}
        totals[rec["项目"]]+=value
    return dict(sorted(totals.items()))


def monthly(sessions,metric):
    months=[[] for _ in range(12)]
    for rec in sessions:
        months[int(rec["时间"][5:7])-1].append(rec)
    return [parts(month,metric) for month in months]
