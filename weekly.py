"""On-device reporting from the normalized health archive. No network or API keys."""
from __future__ import annotations

import argparse
import calendar
import body_scale as scale
from sports_data import FITNESS, FITNESS_FIELDS, is_run as _is_run, is_fitness
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
import json
import math
import os
from pathlib import Path
import re
from statistics import fmean, median
import tempfile
from zoneinfo import ZoneInfo
from archive_paths import ROOT


TZ = ZoneInfo("Asia/Shanghai")
DAY = timedelta(days=1)
FORMAL_START = date(2027,1,1)
NAMES = {"rolling":"近7天周报", "day": "日报", "week": "周报", "month": "月报"}
PREVIOUS = {"rolling":"前7天", "day": "前一天", "week": "上周同期", "month": "上月同期"}
SAFE_SPORTS = FITNESS | {"越野跑","马拉松","半程马拉松","间歇跑","泳池游泳", "开放水域游泳", "户外跑步", "室内跑步", "操场跑步", "HIIT 间歇跑",
               "户外骑行", "室内骑行", "跳绳", "跑后拉伸", "登山", "爬楼", "户外步行", "徒步",
               "力量训练", "自由训练", "瑜伽", "椭圆机", "划船机", "跑步", "游泳", "步行"}


def _now():
    return datetime.now(TZ)


def _read(path):
    if path.is_symlink():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError, RecursionError):
        return None


def _num(x, lo=0, hi=1e9):
    if type(x) in (int, float) and lo <= x <= hi and math.isfinite(x):
        return x
    return None


def _parsed(x, unit=""):
    if isinstance(x, str):
        hit = re.fullmatch(r"([0-9][0-9,]*(?:\.[0-9]+)?)\s*" + re.escape(unit), x.strip())
        if hit:
            return _num(float(hit[1].replace(",", "")))
        return None
    return _num(x)


def _list(x):
    return [r for r in x if isinstance(r, dict)] if isinstance(x, list) else []


def _stamp(s):
    try:
        t = datetime.fromisoformat(s)
        return t.astimezone(TZ) if t.tzinfo else t.replace(tzinfo=TZ)
    except (ValueError, TypeError, OverflowError):
        return None


def _values(values):
    return [v for v in values if v is not None]


def _avg(values):
    return round(fmean(values), 2) if values else None


def _sum(values):
    return round(sum(values), 2) if values else None


def _fmt(v, digits=1):
    return f"{v:.{digits}f}".rstrip("0").rstrip(".") if digits else str(round(v))


def _time(seconds):
    h, rest = divmod(round(seconds), 3600)
    m, s = divmod(rest, 60)
    return (f"{h}小时" if h else "") + (f"{m}分" if m else "") + (
        f"{s}秒" if s or not (h or m) else "")


def _pace(sec, unit):
    m, s = divmod(round(sec), 60)
    return f"{m}分{s:02d}秒/{unit}"


def _clean(value, limit=80):
    return " ".join(str(value).split())[:limit]


def _section(title, lines):
    return {"title":title, "body":"\n".join(x for x in lines if x)}


def _period(anchor, kind, today):
    if isinstance(anchor, datetime):
        anchor = (anchor.astimezone(TZ) if anchor.tzinfo else anchor).date()
    if not isinstance(anchor, date) or kind not in NAMES:
        raise ValueError("请提供有效日期以及 day、week、rolling 或 month")
    if kind == "month":
        start = anchor.replace(day=1)
        end = anchor.replace(day=calendar.monthrange(anchor.year, anchor.month)[1])
        prev_end = start - DAY
        prev = prev_end.replace(day=1)
    elif kind == "rolling":
        start, end = anchor-6*DAY, anchor
        prev, prev_end = start-7*DAY, start-DAY
    elif kind == "week":
        start = anchor - timedelta(days=anchor.weekday())
        end, prev = start + 6*DAY, start - 7*DAY
        prev_end = start - DAY
    else:
        start = end = anchor
        prev = prev_end = start - DAY
    stop = min(end, today)
    if stop < end:
        prev_end = min(prev_end, prev + (stop-start))
    return start, end, stop, prev, prev_end


def _index(root, through):
    """Load only local yearly indexes and deduplicate by their ISO date."""
    rows, failed = {}, 0
    for p in sorted(root.glob("[0-9][0-9][0-9][0-9]/核对结果/每日索引.json")):
        if int(p.parents[1].name) > through.year:
            continue
        doc = _read(p)
        if not isinstance(doc, list):
            failed += 1
            continue
        for row in _list(doc):
            try:
                d = date.fromisoformat(row["日期"])
            except (ValueError, KeyError, TypeError):
                failed += 1
                continue
            if d <= through and str(d.year) == p.parents[1].name:
                rows[d] = row
    return rows, failed


def _profile(root, stop, today):
    choices = []
    for p in root.glob("[0-9][0-9][0-9][0-9]/日常记录/基本资料*.json"):
        doc = _read(p)
        if not isinstance(doc, dict) or not isinstance(doc.get("资料"), dict):
            continue
        try:
            day = date.fromisoformat(doc["读取日期"])
        except (KeyError, TypeError, ValueError):
            continue
        if day <= today:
            choices.append((day, doc["资料"]))
    if not choices:
        return "尚无基本资料快照。"
    available = [p for p in choices if p[0] <= stop]
    day, info = max(available or choices, key=lambda p:p[0])
    fields = []
    if info.get("性别") in ("男", "女"):
        fields.append(info["性别"])
    birth = re.fullmatch(r"(\d{4})[年/-](\d{1,2})[月/-](\d{1,2})日?", str(info.get("出生日期","")))
    if birth:
        try:
            born = date(*map(int,birth.groups()))
            age = stop.year - born.year - ((stop.month,stop.day) < (born.month,born.day))
            if 0 <= age <= 130:
                fields.append(f"期末 {age} 岁")
        except ValueError:
            pass
    height = _parsed(info.get("身高"),"厘米")
    weight = _parsed(info.get("体重"),"公斤")
    if height:
        fields.append(f"身高 {_fmt(height)} 厘米")
    if weight:
        fields.append(f"资料体重 {_fmt(weight,2)} 公斤（单独列示）")
    qualifier = "期后资料，仅供参考" if day > stop else "资料快照"
    return f"{day} {qualifier}　" + (" · ".join(fields) or "未显示可识别的基本信息。")


def _sport(rec):
    return _clean(rec.get("项目") or "未标注项目",40)


def _metrics(rec):
    values=dict(rec["明细指标"]) if isinstance(rec.get("明细指标"),dict) else {}
    if is_fitness(_sport(rec)):
        if _num(rec.get("列表热量_千卡")) is not None and "总消耗热量" not in values:
            values["列表热量（类型未标明）"]=f'{rec["列表热量_千卡"]:g} 千卡'
        for key,unit in (("组数","组"),("重复次数","次")):
            if _num(rec.get(key)) is not None:values.setdefault(key,f"{rec[key]} {unit}")
    return values


def _energy(rec):
    # Each workout contributes at most one total. Activity calories are a separate field.
    total = _parsed(_metrics(rec).get("总消耗热量"), "千卡")
    return total if total is not None else _num(rec.get("总消耗_千卡"))


def _distance(m):
    return f"{_fmt(m/1000,3)} 公里" if m >= 1000 else f"{_fmt(m)} 米"


def _sport_summary(name, sessions):
    durations = _values(_num(r.get("时长_秒")) for r in sessions)
    distances = _values(_num(r.get("距离_米")) for r in sessions)
    parts = [f"{name} {len(sessions)} 次"]
    if distances:
        parts.append(_distance(sum(distances)) + (f"（{len(distances)} 次有距离）" if len(distances)<len(sessions) else ""))
    if durations:
        parts.append(_time(sum(durations)) + (f"（{len(durations)} 次有时长）" if len(durations)<len(sessions) else ""))
    swim = "游泳" in name
    pairs = [(r["时长_秒"], r["距离_米"]) for r in sessions
             if _num(r.get("时长_秒"),1) and _num(r.get("距离_米"),1)]
    if pairs and (swim or _is_run(name)):
        pace = sum(p[0] for p in pairs) / sum(p[1] for p in pairs) * (100 if swim else 1000)
        parts.append("按总时长折算 " + _pace(pace,"100 米" if swim else "公里"))
    if is_fitness(name):
        for keys,unit in ((("组数","训练组数","总组数"),"组"),(("重复次数","动作次数","总次数"),"次")):
            readings=[]
            for r in sessions:
                measures=_metrics(r)
                value=next((measures[k] for k in keys if k in measures),None)
                parsed=_parsed(value,unit)
                if parsed is not None:readings.append(parsed)
            if readings:parts.append(f"已记录 {sum(readings):g} {unit}（{len(readings)} 场）")
    if "跳绳" in name:
        jumps = _values(_num(r.get("跳绳次数")) for r in sessions)
        if jumps:
            parts.append(f"累计 {sum(jumps):g} 个")
    if swim:
        turns = _values(_parsed(_metrics(r).get("趟数")) for r in sessions)
        strokes = _values(_parsed(_metrics(r).get("划水次数"),"次") for r in sessions)
        if turns:
            parts.append(f"{sum(turns):g} 趟（{len(turns)} 次）")
        if strokes:
            parts.append(f"划水 {sum(strokes):g} 次（{len(strokes)} 场）")
        keys = [("平均SWOLF", "", "SWOLF"), ("平均划水频率","次/分钟","划频")]
    elif _is_run(name):
        keys = [("平均步频","步/分钟","步频"), ("平均步幅","厘米","步幅")]
    else:
        keys = []
    for key, unit, label in keys:
        vals = _values(_parsed(_metrics(r).get(key),unit) for r in sessions)
        if vals:
            parts.append(f"{label}均值 {_fmt(fmean(vals))}{unit}（{len(vals)} 次）")
    return " · ".join(parts)


def _measurements(row, d, now):
    seen = set()
    for x in _list(row.get("已存称重")):
        t = _stamp(x.get("测量时间"))
        kg = _num(x.get("体重_公斤"),0.01,1500)
        key = (t,kg,str(x.get("同分钟序号",0)))
        if t and kg is not None and t.date()==d and t<=now and key not in seen:
            seen.add(key)
            yield t,kg,x


def _weighings(row,d,now):
    return [(t,v) for t,v,r in _measurements(row,d,now)]


def step_value(item,fields):
    """The two step readings overlap. Use the newer observation without adding them."""
    record=item.get("步数日记录") or {}
    logged=_num(record.get("步数"))
    snapshot=_num(fields.get("步数"))
    if logged is None:return snapshot
    if snapshot is None:return logged
    a=_stamp(record.get("读取时间"))
    b=_stamp((item.get("日间活动快照") or {}).get("读取时间"))
    return snapshot if a and b and b>a else logged


def sleep_clock(records):
    # Cut the clock at noon so that 23:55 and 00:05 are just ten minutes apart.
    offsets=[]
    for rec in records:
        if rec.get("记录情况")=="仅小睡" or not _num(rec.get("夜间睡眠_分钟"),1,1440):
            continue
        found=re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)",str(rec.get("页面入睡时刻","")))
        if found:
            offsets.append((int(found[1])*60+int(found[2])+720)%1440-720)
    if len(offsets)<3:
        return len(offsets),None,None
    center=median(offsets)
    return len(offsets),round(center)%1440,round(median(abs(v-center) for v in offsets))


def _aggregate(root, rows, start, stop, now):
    count = max(0, (stop-start).days+1)
    items, weight, naps, snapshots, logs = {}, {}, [], [], []
    scale_records = []
    sleep_records = []
    steps=[]
    sleep, scored, stages, wake = [], [], [], []
    read = incomplete = hidden = errors = 0
    for n in range(count):
        d = start + n*DAY
        row = rows.get(d,{})
        for r in _list(row.get("已存运动")):
            t = _stamp(r.get("时间"))
            if t and t.date()==d and t<=now:
                items[(t,_sport(r))] = r
        collected=list(_measurements(row,d,now))
        values=sorted((t,kg) for t,kg,_ in collected)
        scale_records.extend(r for _,_,r in collected)
        if values:
            weight[d]=values
        s = row.get("睡眠")
        if isinstance(s,dict):
            sleep_records.append(s)
            read += 1
            minutes = _num(s.get("夜间睡眠_分钟"),1,1440)
            if s.get("记录情况")=="仅小睡":
                naps.append(_num(s.get("总时长_分钟"),1,1440))
            elif minutes is not None:
                sleep.append(minutes)
                if (score:=_num(s.get("评分"),0,100)) is not None:
                    scored.append(score)
                if (times:=_num(s.get("清醒次数"))) is not None:
                    wake.append(times)
                phase = tuple(_num(s.get(k+"_分钟"),0,1440) for k in ("深睡","浅睡","快速眼动"))
                if None not in phase:
                    stages.append(phase)
            elif s.get("记录情况")=="未显示":
                hidden += 1
            else:
                incomplete += 1
        fields={}
        snap = row.get("日间活动快照")
        if isinstance(snap,dict) and isinstance(snap.get("指标"),dict):
            ts = _stamp(snap.get("读取时间"))
            if ts and ts.date()==d and ts<=now:
                fields=snap["指标"]
                snapshots.append((ts,fields))
        step=step_value(row,fields)
        if step is not None:
            steps.append(step)
        note = root/str(d.year)/"日常记录"/"每日补充"/f"{d}.json"
        if note.exists():
            entry = _read(note)
            if isinstance(entry,dict) and entry.get("日期")==str(d):
                logs.append((d,entry))
            else:
                errors+=1
    sports = [items[k] for k in sorted(items)]
    weigh = [pair for day in weight.values() for pair in day]
    daily = [(d, fmean([v for _,v in w])) for d,w in sorted(weight.items())]
    duration = _values(_num(x.get("时长_秒")) for x in sports)
    kcal = _values(_energy(x) for x in sports)
    intake = _values(_num(x.get("摄入_千卡")) for _,x in logs)
    mood = [x["状态_1至5"] for _,x in logs if type(x.get("状态_1至5")) is int
            and 1 <= x["状态_1至5"] <= 5]
    groups = defaultdict(list)
    for r in sports:
        groups[_sport(r)].append(r)
    times_count,bedtime,variation=sleep_clock(sleep_records)
    stats = {
        "入睡时间记录晚数":times_count,"入睡时刻中位数_距零点分钟":bedtime,"入睡时间偏差中位数_分钟":variation,
        "统计天数":count, "有索引天数":sum(start<=d<=stop for d in rows),
        "有运动记录天数":len({k[0].date() for k in items}), "已存运动次数":len(items),
        "运动时长合计_秒":_sum(duration),"含时长次数":len(duration),
        "运动总消耗合计_千卡":_sum(kcal),"含总消耗次数":len(kcal),
        "睡眠已查看天数":read,"夜间睡眠天数":len(sleep),"平均夜间睡眠_分钟":_avg(sleep),
        "仅小睡天数":len(naps),"有评分天数":len(scored),"睡眠平均评分":_avg(scored),
        "分期时长齐全天数":len(stages),"平均深睡_分钟":_avg([x[0] for x in stages]),
        "平均浅睡_分钟":_avg([x[1] for x in stages]),"平均快速眼动_分钟":_avg([x[2] for x in stages]),
        "步数记录天数":len(steps),"记录日平均步数":_avg(steps),
        "记录日平均体重_公斤":_avg([x[1] for x in daily]),
        "称重天数":len(daily),"称重次数":len(weigh),
        "首末两日均重差_公斤":round(daily[-1][1]-daily[0][1],2) if len(daily)>1 else None,
        "摄入记录天数":len(intake),"有记录日平均摄入_千卡":_avg(intake),
        "自评天数":len(mood),"状态平均分_满分5":_avg(mood),"活动快照天数":len(snapshots),
    }
    # Only allow fixed categories as dictionary keys for an optional external summary.
    categories = Counter()
    by_sport = defaultdict(list)
    for key, group in groups.items():
        safe_name = key if key in SAFE_SPORTS else "其他项目"
        categories[safe_name] += len(group)
        by_sport[safe_name].extend(group)
    stats["各类运动次数"] = dict(categories)
    stats["各类运动小计"] = {
        name:{"已存时长_秒":_sum(_values(_num(r.get("时长_秒")) for r in group)),
              "已存距离_米":_sum(_values(_num(r.get("距离_米")) for r in group)),
              "有距离次数":sum(_num(r.get("距离_米")) is not None for r in group)}
        for name,group in by_sport.items()
    }
    return dict(stats=stats, steps=steps, sports=sports, groups=groups, sleep=sleep, scored=scored,
                stages=stages, wake=wake, naps=naps, hidden=hidden, incomplete=incomplete,
                snapshots=snapshots, daily=daily, weigh=weigh, logs=logs, errors=errors,
                scale_records=scale_records, body=scale.summarize(scale_records),
                mood=mood, intake=intake, kcal=kcal, duration=duration, sleep_records=sleep_records)


def _summary(a):
    s=a["stats"]
    parts = []
    if a["sports"]:
        parts.append(f"运动 {len(a['sports'])} 次" + (f" · {_time(sum(a['duration']))}" if len(a["duration"])==len(a["sports"]) else ""))
    if a["sleep"]:
        parts.append(f"夜间平均 {_time(round(fmean(a['sleep']))*60)}（{len(a['sleep'])} 晚）")
    if a["daily"]:
        parts.append(f"称重 {len(a['daily'])} 天")
    if a["mood"]:
        parts.append(f"状态 {_fmt(s['状态平均分_满分5'])}/5")
    if a["intake"]:
        parts.append(f"饮食记录 {len(a['intake'])} 天")
    return "　|　".join(parts) or "当期可用数据有限，先核对记录覆盖情况。"


def _movement(a):
    s, sports = a["stats"],a["sports"]
    if not sports:
        return ["当期未找到运动记录，无法判断实际锻炼量。"]
    lines=[f"{s['有运动记录天数']} 天有运动 · {len(sports)} 次 · {sum(bool(_metrics(x)) for x in sports)} 次有详情"]
    if a["duration"]:
        lines.append(f"已记录时长 {_time(sum(a['duration']))}（{len(a['duration'])}/{len(sports)} 次）")
    for name, group in sorted(a["groups"].items(),key=lambda x:-len(x[1])):
        lines.append(_sport_summary(name,group))
    rates=_values(_parsed(_metrics(x).get("平均心率"),"次/分钟") for x in sports)
    if rates:
        lines.append(f"{len(rates)} 次运动的单次平均心率范围 {_fmt(min(rates))}–{_fmt(max(rates))} 次/分钟。")
    if a["kcal"]:
        lines.append(f"运动总消耗合计 {_fmt(sum(a['kcal']))} 千卡（{len(a['kcal'])}/{len(sports)} 次有值）。")
    else:
        lines.append("未显示运动总消耗。")
    return lines


def _sleep(a):
    s = a["stats"]
    nights, scores = a["sleep"], a["scored"]
    lines=[f"有夜间时长 {len(nights)}/{s['统计天数']} 晚 · 仅小睡 {len(a['naps'])} 天 · 未显示 {a['hidden']} 天 · 未读取 {s['统计天数']-s['睡眠已查看天数']} 天"]
    if a["incomplete"]:
        lines.append(f"另有 {a['incomplete']} 天记录不完整。")
    if nights:
        line = "夜间平均 " + _time(round(fmean(nights))*60)
        if len(nights)>1:
            line+=f" · 最短 {_time(min(nights)*60)} · 最长 {_time(max(nights)*60)}"
        lines.append(line)
        if s["统计天数"]==1:
            rec=a["sleep_records"][0]
            lines[-1]="夜间睡眠 " + _time(nights[0]*60)
            parts=[]
            for key, caption in (("页面入睡时刻","入睡"),("页面醒来时刻","醒来")):
                raw=rec.get(key)
                if isinstance(raw,str) and re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d",raw):
                    parts.append(f"{caption} {raw}")
            hr=rec.get("睡眠心率范围_次每分钟")
            if isinstance(hr,str) and re.fullmatch(r"\d+(?:[-–]\d+)?",hr):
                parts.append(f"睡眠心率 {hr} 次/分钟")
            if parts:
                lines.append(" · ".join(parts))
    else:
        lines.append("没有可用的夜间时长。小睡未计入夜间平均值。")
    minute=s["入睡时刻中位数_距零点分钟"]
    if minute is not None:
        lines.append(f"{s['入睡时间记录晚数']} 晚的入睡时刻中位数为 {minute//60:02d}:{minute%60:02d}，"
                     f"各晚与该时刻相差的绝对值中位数为 {s['入睡时间偏差中位数_分钟']} 分钟。")
    if scores:
        lines.append(f"手表平均评分 {_fmt(fmean(scores))} 分（{len(scores)} 晚）。")
    if a["stages"]:
        means=[_time(round(fmean(v))*60) for v in zip(*a["stages"])]
        lines.append(f"{len(a['stages'])} 晚有完整分期时长，平均深睡 {means[0]}、浅睡 {means[1]}、快速眼动 {means[2]}。")
    if a["wake"]:
        lines.append(f"{len(a['wake'])} 晚有清醒次数，平均 {_fmt(fmean(a['wake']))} 次。")
    if _values(a["naps"]):
        lines.append(f"仅小睡日期合计记录 {_time(sum(_values(a['naps']))*60)}。")
    return lines


def _weight(a, rows, end, now):
    daily=a["daily"]
    lines=[]
    if daily:
        t,kg=a["weigh"][-1]
        lines.append(f"{len(a['weigh'])} 次称重，分布在 {len(daily)} 天。最近一次为 {t:%m月%d日 %H:%M}，{_fmt(kg,2)} 公斤。")
        if a["stats"]["统计天数"]==1 and len(a["weigh"])>1:
            lines.append(" · ".join(f"{at:%H:%M} {_fmt(v,2)} 公斤" for at,v in a["weigh"]))
        lines.append(f"按每日均重等权计算，记录日均重 {_fmt(fmean(x[1] for x in daily),2)} 公斤。")
        if len(daily)>1:
            delta = a["stats"]["首末两日均重差_公斤"]
            lines.append(f"{daily[0][0]:%m/%d} 至 {daily[-1][0]:%m/%d} 首末日均重变化 {delta:+.2f} 公斤。"
                         + ("样本较少，暂不判断趋势。" if len(daily)<3 else "首末差值可能受单日波动影响。"))
        else:
            lines.append("只有一天有记录，不判断趋势。")
    else:
        lines.append("当期没有称重记录。")
        for d in sorted((x for x in rows if x<=end), reverse=True):
            earlier=sorted(_weighings(rows[d],d,now))
            if earlier:
                t,kg=earlier[-1]
                lines.append(f"此前最近一次为 {t:%Y-%m-%d %H:%M}，{_fmt(kg,2)} 公斤。此值未填入本期。")
                break
    return lines


def _body_lines(a,b,period,previous):
    stats=a["body"]
    if not stats:return []
    daily=period=="day"
    lines=["同日多条按分项取均值，缺测留空。体成分为设备估计值，不计入表现分。"]
    if daily:
        lines.append("当日均值")
    else:
        lines.append("按有记录的日期等权统计。两期各有至少 3 天同项数据时才显示均值差。")
    for key,metric in stats.items():
        mean=metric["均值"]
        line=f"{key}  {scale.format_value(key,mean)}"
        if not daily:
            line+=f"  ·  {metric['天数']} 天"
            prior=b["body"].get(key)
            if prior and min(metric["天数"],prior["天数"])>=3:
                diff=round(mean-prior["均值"],2)
                unit="个百分点" if scale.UNITS[key]=="%" else scale.UNITS[key]
                line+=f"  ·  较{previous} {diff:+.2f} {unit}" if diff else f"  ·  与{previous}持平"
        elif metric["次数"]<len(a["weigh"]):
            line+=f"（{metric['次数']} 条有值）"
        lines.append(line)
    return lines


def _activity(a):
    lines=[]
    if a["steps"]:
        lines.append(f"步数有记录 {len(a['steps'])} 天，记录日平均 {fmean(a['steps']):,.0f} 步。当天按读取时累计值统计。")
    if not a["snapshots"]:
        return lines or ["缺少日间活动快照，未计算全天步数或日消耗。"]
    for t, snapshot in a["snapshots"][-3:]:
        parts = []
        for key,label,unit in [("步数","步数","步"),("活动热量_千卡","活动热量","千卡"),
                               ("锻炼时长_分钟","锻炼","分钟"),("活动小时数","活动","小时")]:
            value=_num(snapshot.get(key))
            if value is not None:
                parts.append(f"{label} {_fmt(value)} {unit}")
        if parts:
            lines.append(f"{t:%m月%d日 %H:%M}　" + " · ".join(parts))
    if not lines:
        lines.append("快照未显示可识别的数值。")
    lines.append(f"共 {len(a['snapshots'])} 天有快照，仅展示最近三份已读快照。" if len(a["snapshots"])>3
                 else "只反映读取当时的累计值。")
    lines.append("活动热量可能包含运动消耗，两者不相加。")
    return lines


def _diet(a, period):
    days=a["stats"]["统计天数"]
    lines=[]
    if a["intake"]:
        lines.append(f"摄入记录 {len(a['intake'])}/{days} 天 · 记录日平均 {_fmt(fmean(a['intake']))} 千卡 · 已录合计 {_fmt(sum(a['intake']))} 千卡。")
    else:
        lines.append("没有摄入热量记录，无法估算日均摄入。")
    if a["mood"]:
        lines.append(f"状态自评 {len(a['mood'])}/{days} 天 · 平均 {_fmt(fmean(a['mood']))}/5 · 最近一次 {a['mood'][-1]:g}/5。")
    else:
        lines.append("没有状态自评记录。")
    if period=="day":
        for _, entry in a["logs"]:
            if entry.get("备注"):
                lines.append("当日备注　"+_clean(entry["备注"],400))
    lines.append("摄入来自手动补充。缺少完整全天消耗时不计算热量缺口。")
    return lines


def _compare(a,b,label):
    current, previous = a["stats"], b["stats"]
    lines=[]
    if a["sports"] and b["sports"]:
        lines.append(f"已存运动 {len(a['sports'])} 次，对比 {len(b['sports'])} 次。")
        if len(a["duration"])==len(a["sports"]) and len(b["duration"])==len(b["sports"]):
            lines.append(f"运动时长 {_time(sum(a['duration']))}，对比 {_time(sum(b['duration']))}。")
    for key, name, unit in (("sleep","平均夜间睡眠","分钟"),("steps","记录日平均步数","步"),("mood","状态自评均分","分"),
                            ("intake","记录日平均摄入","千卡"),("scored","睡眠评分","分")):
        if a[key] and b[key]:
            lines.append(f"{name} {_fmt(fmean(a[key]))} {unit}，对比 {_fmt(fmean(b[key]))} {unit}（各 {len(a[key])}、{len(b[key])} 天）。")
    if a["daily"] and b["daily"]:
        def period_mean(x):
            return _fmt(fmean(row[1] for row in x["daily"]),2)
        lines.append(f"记录日均重 {period_mean(a)} 公斤，对比 {period_mean(b)} 公斤（各 {len(a['daily'])}、{len(b['daily'])} 天）。")
    header = f"本期 {current['统计天数']} 天，{label} {previous['统计天数']} 天。只比较双方均有记录的项目。"
    if not lines:
        return [header,"双方没有足够的同类记录，暂不计算变化。"]
    return [header]+lines


def _tips(a,b,period):
    tips=[]
    count=a["stats"]["统计天数"]
    if a["mood"] and a["mood"][-1]<=2:
        tips.append("最近一次状态自评偏低。下次训练前先记录精力和不适感，感觉不适时别勉强完成计划。")
    if len(a["sleep"])<count:
        tips.append(f"{count-len(a['sleep'])} 天缺少夜间睡眠时长。先检查佩戴、手表电量和手机同步，再评估作息。")
    elif len(a["sleep"])>1 and len(b["sleep"])==b["stats"]["统计天数"] and b["sleep"]:
        change=round(fmean(a["sleep"])-fmean(b["sleep"]))
        if change:
            tips.append(f"夜间平均时长较参照期{'增加' if change>0 else '减少'} {abs(change)} 分钟。结合这段时间的作息和次日自评复盘，先不归因于某次训练。")
    elif len(a["sleep"])>1:
        tips.append("对照最短和最长睡眠日的作息、训练和次日自评，找出值得试着调整的一项习惯。")
    if not a["sports"]:
        tips.append("打开运动健康核对本期运动历史，区分休息日和漏同步。")
    elif len(a["sports"])>len(a["kcal"]):
        tips.append("部分运动缺少总消耗，补齐单次详情后再比较训练日的热量。")
    elif a["sports"] and period=="day":
        tips.append("下次同类训练后记录主观用力感，再结合距离、时长和配速比较。")
    else:
        most=max(a["groups"].items(),key=lambda x:len(x[1]))
        tips.append(f"本期记录最多的是{most[0]}（{len(most[1])} 次）。选取条件接近的两次训练，对照时长和主观用力感。"
                    if len(most[1])>1 else "下次同类训练后记录主观用力感，方便以后复盘。")
    if len(a["daily"]) < min(3,count):
        tips.append("尽量在相近时段、相同条件下称重，积累多个日期后再看变化。")
    if len(a["intake"])<count:
        tips.append("先补记一整天的正餐、零食和饮料，汇总后填入摄入热量。没有记录的日子留空。")
    if not a["mood"]:
        tips.append("每天固定时间给精力状态打 1–5 分，训练日和休息日都记一笔。")
    return tips[:5]


def report(root: Path, anchor: date, period: str="week", *, formal=False) -> dict:
    """Return a JSON-safe local report. Only agent_data is intended for an optional preview."""
    root=Path(root)
    now=_now()
    today=now.date()
    start,end,stop,prev,prev_end=_period(anchor,period,today)
    bounded=formal and anchor>=FORMAL_START
    if bounded:
        start=max(start,FORMAL_START)
        prev=max(prev,FORMAL_START)
    label=f"{start:%Y年%m月%d日}" if period=="day" else f"{start:%Y年%m月%d日} 至 {end:%Y年%m月%d日}"
    if start>today:
        return dict(period=label, summary="该时段尚未开始。", sections=[_section("记录覆盖",["未来日期不参与统计。"])],
                    agent_data={}, start=str(start), end=str(end), through=None)
    if stop<end:
        label+=f"（截至 {stop:%m月%d日}）"
    rows,failed=_index(root,stop)
    if bounded:
        rows={day:r for day,r in rows.items() if day>=FORMAL_START}
    a=_aggregate(root,rows,start,stop,now)
    b=_aggregate(root,rows,prev,prev_end,now)
    s=a["stats"]
    cover=[f"已过 {s['统计天数']} 天 · 日索引 {s['有索引天数']} 天 · 睡眠页面 {s['睡眠已查看天数']} 天 · 活动快照 {s['活动快照天数']} 天。",
           "仅统计已存记录。缺失值不作零处理，手表评分和自评不能替代医学评估。"]
    if bounded and prev==FORMAL_START:
        cover.insert(0,"正式分析从 2027 年 1 月 1 日开始，未纳入试用期记录。")
    if stop==today:
        cover.insert(0,f"今天尚未结束，{now:%H:%M} 后的记录以及未同步的记录未计入。")
    if failed or a["errors"] or b["errors"]:
        cover.append(f"有 {failed+a['errors']+b['errors']} 份文件或记录无法识别，请核对原件。")
    previous = "上月" if period=="month" and stop==end else PREVIOUS[period]
    sections = [
        _section("基本信息",[_profile(root,stop,today)]),
        _section("运动与训练",_movement(a)),
        _section("睡眠与分期",_sleep(a)),
        _section("体重记录",_weight(a,rows,stop,now)),
        _section("日间活动快照",_activity(a)),
        _section("摄入与自评",_diet(a,period)),
        _section("与"+previous+"对比",_compare(a,b,previous)),
        _section("下一步建议",_tips(a,b,period)),
        _section("记录覆盖",cover),
    ]
    if a["body"]:
        sections.insert(4,_section("体成分分项",_body_lines(a,b,period,previous)))
    return dict(period=label,summary=_summary(a),sections=sections,
                agent_data={"本期":s,"参照期":b["stats"]},
                start=str(start), end=str(end), through=str(stop))


def session_report(root: Path, rec: dict, *, formal=False) -> dict:
    """Compare with up to five earlier workouts of exactly the same type."""
    if not isinstance(rec,dict) or not (t:=_stamp(rec.get("时间"))):
        raise ValueError("请先选择带有有效日期的运动记录")
    if t>_now():
        raise ValueError("尚未发生的运动不能生成报告")
    root=Path(root)
    name=_sport(rec)
    rows,_=_index(root,t.date())
    earlier={}
    for d,row in rows.items():
        if formal and t.date()>=FORMAL_START and d<FORMAL_START:
            continue
        for old in _list(row.get("已存运动")):
            stamp = _stamp(old.get("时间"))
            if stamp and stamp.date()==d and stamp<t and _sport(old)==name:
                earlier[stamp]=old
            elif stamp==t and _sport(old)==name:
                rec={**old,**rec}
    history=[earlier[k] for k in sorted(earlier,reverse=True)[:5]]
    metrics=_metrics(rec)
    info=_sport_summary(name,[rec])
    heart=_parsed(metrics.get("平均心率"), "次/分钟")
    peak=_parsed(metrics.get("最大心率"), "次/分钟")
    total=_energy(rec)
    active=_parsed(metrics.get("活动热量"),"千卡")
    physical=[]
    if heart is not None:
        physical.append(f"平均心率 {_fmt(heart)} 次/分钟")
    if peak is not None:
        physical.append(f"最大心率 {_fmt(peak)} 次/分钟")
    if total is not None:
        physical.append(f"总消耗 {_fmt(total)} 千卡")
    if active is not None:
        physical.append(f"活动热量 {_fmt(active)} 千卡")
    detail=[]
    for key in ("平均配速","最快配速","平均速度","最高速度","平均步频","最大步频","平均步幅",
                "步数","主泳姿","泳池长度","趟数","划水次数","平均划水频率","平均SWOLF","最佳 SWOLF",
                "累计爬升","累计下降","中断次数")+FITNESS_FIELDS:
        v=metrics.get(key)
        if v is not None:
            text = "、".join(_clean(x) for x in v) if isinstance(v,list) else _clean(v)
            detail.append(f"{key}　{text}")
    compare=[]
    stats={"时长_秒":_num(rec.get("时长_秒")), "距离_米":_num(rec.get("距离_米")),
           "跳绳次数":_num(rec.get("跳绳次数")),"平均心率_次每分钟":heart,"最大心率_次每分钟":peak,
           "总消耗_千卡":total,"活动热量_千卡":active,"用于比较的同类次数":len(history)}
    for key,title,fmt in (("时长_秒","时长",_time),("距离_米","距离",_distance),
                          ("跳绳次数","次数",lambda x:_fmt(x)+" 个")):
        values=_values(_num(s.get(key)) for s in history)
        if stats[key] is not None and values:
            midpoint=median(values)
            stats["此前同类中位数_"+key]=midpoint
            compare.append(f"{title} {fmt(stats[key])}，此前 {len(values)} 次同类记录中位数为 {fmt(midpoint)}。")
    if (_is_run(name) or "游泳" in name) and stats["时长_秒"] and stats["距离_米"]:
        scale=100 if "游泳" in name else 1000
        unit="100 米" if scale==100 else "公里"
        pace=stats["时长_秒"]/stats["距离_米"]*scale
        previous=[r["时长_秒"]/r["距离_米"]*scale for r in history
                  if _num(r.get("时长_秒"),1) and _num(r.get("距离_米"),1)]
        stats[f"折算配速_秒每{scale}米"]=round(pace,1)
        if previous:
            compare.append(f"折算配速 {_pace(pace,unit)}，此前 {len(previous)} 次同类记录中位数为 {_pace(median(previous),unit)}。")
    notes=[]
    if not metrics:
        notes.append("目前只有运动列表摘要，待补充单次详情后再比较心率、配速或热量。")
    if "游泳" in name:
        notes.append("复盘时优先对照相同泳姿和泳池长度的记录，再看配速、趟数和划水次数。")
    elif _is_run(name):
        notes.append("对照距离、路线起伏和停顿时间接近的跑步，再比较折算配速与平均心率。")
    else:
        notes.append("记录本次主观用力感，下次和时长、强度相近的训练一起复盘。")
    if history:
        notes.append("比较采用此前最近至多 5 次同项目记录，时长和距离变化不直接代表体能变化。")
    return dict(period=f"{t:%Y年%m月%d日 %H:%M} · {name}",summary=info,
                sections=[_section("运动摘要",[info]),
                          _section("心率与能量",[" · ".join(physical) or "没有可用的心率或消耗数据。",
                                               "活动热量与总消耗不重复相加，二者都不代表摄入。"]),
                          _section("项目指标",detail or ["未读取到更多项目指标。"]),
                          _section("同类运动对比",compare or ["暂无可比较的同类历史记录。"]),
                          _section("复盘建议",notes)],
                agent_data={name if name in SAFE_SPORTS else "其他项目":stats},
                start=str(t.date()),end=str(t.date()),through=str(t.date()))


def _save(path, doc):
    text=doc["period"]+"\n\n"+doc["summary"]+"\n"
    for section in doc["sections"]:
        text+="\n"+section["title"]+"\n"+section["body"]+"\n"
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError("不写入链接目录或链接文件")
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False,mode="w",encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(f.name,path)
    finally:
        Path(f.name).unlink(missing_ok=True)
    return path


def save_report(root: Path, anchor: date, period: str="week", *, formal=False) -> Path:
    doc=report(root,anchor,period,formal=formal)
    if not doc["through"]:
        raise ValueError("未来时段暂无报告可保存")
    kind=NAMES[period]
    key=doc["end"] if period=="rolling" else doc["start"]
    return _save(Path(root)/key[:4]/kind/(key+"_"+kind+".txt"),doc)


def save_session(root: Path, rec: dict, *, formal=False) -> Path:
    doc=session_report(root,rec,formal=formal)
    stamp=_stamp(rec["时间"])
    label=re.sub(r"[^A-Za-z0-9一-龥_-]+","_",_sport(rec))[:32]
    return _save(Path(root)/str(stamp.year)/"单次分析"/f"{stamp:%Y-%m-%d_%H%M%S}_{label}.txt",doc)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="保存本机的运动健康日报、周报或月报。")
    parser.add_argument("anchor",nargs="?",type=date.fromisoformat,default=_now().date())
    parser.add_argument("--period",choices=tuple(NAMES),default="week")
    options=parser.parse_args()
    os.umask(0o077)
    save_report(ROOT,options.anchor,options.period,formal=True)
    print("已生成"+NAMES[options.period]+"，请在对应年度的报告目录内查看。")
