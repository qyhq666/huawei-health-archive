"""Rebuild derived daily indexes strictly from records on disk, without medical inference."""
from collections import Counter
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import os
import re
import tempfile
from library import ROOT, TZ, js, display_sleep
from device import DAY
from syncplan import completed_dates, read_state, pending_reviews
import vitals
import body_scale
from sports_data import FITNESS_FIELDS


def workout_fields(obj):
    """Extract explicitly labelled values. Retain original units instead of guessing."""
    metrics = {}
    accepted = re.compile(r"(?:(?:平均|最快|最低|最大|最小|最佳|最高|累计|总|活动|运动|有氧|无氧|训练|恢复)"
                          r"[一-龥A-Za-z ]{1,16}|主泳姿|趟数|划水次数|泳池长度|步数|步频|步幅|爬升|下降|"
                          r"爬楼层数|跳绳次数|中断次数|垂直振幅|触地时间|左右触地平衡|跑步能力指数)")
    for v in obj["页面文本"]:
        pieces = [p.strip() for p in re.split(r"[,，]\s+|，",v)]
        if not 2 <= len(pieces) <= 3 or not (accepted.fullmatch(pieces[-1]) or pieces[-1] in FITNESS_FIELDS):
            continue
        if not pieces[0] or len(pieces[0]) > 40:
            continue
        value = " ".join(pieces[:-1])
        metrics.setdefault(pieces[-1], [])
        if value not in metrics[pieces[-1]]:
            metrics[pieces[-1]].append(value)
    for key,value in zip(obj["页面文本"],obj["页面文本"][1:]):
        if key in FITNESS_FIELDS and re.fullmatch(r"\d+(?:[.,]\d+)*\s*(?:组|次|公斤|千克|kg|磅|分钟|秒)?",value,re.I):
            values=metrics.setdefault(key,[])
            if value not in values:values.append(value)
    return {k:v[0] if len(v)==1 else v for k,v in metrics.items()}


def minutes(s):
    m = re.fullmatch(r"(?:(\d+)小时)?(?:(\d+)分钟)?", s.replace(" ",""))
    if not m or not any(m.groups()):
        return None
    return int(m[1] or 0) * 60 + int(m[2] or 0)


def sleep_summary(obj):
    d, kind, total, night, score, onset, wake, deep, light, rem, hr, awake = display_sleep(obj)
    dt = date.fromisoformat(d)
    dates = [m for v in obj["页面文本"] if (m := DAY.fullmatch(v))]
    if not dates or any(date(int(m[1] or dt.year),int(m[2]),int(m[3])) != dt or
                        m[4].replace("天","日") != "一二三四五六日"[dt.weekday()] for m in dates):
        raise ValueError("日期不一致")
    return {"记录情况": kind, "总时长_分钟": minutes(total), "夜间睡眠_分钟": minutes(night),
            "评分": int(score) if score.isdecimal() else None,
            "页面入睡时刻": None if onset=="—" else onset, "页面醒来时刻": None if wake=="—" else wake,
            "深睡_分钟":minutes(deep), "浅睡_分钟":minutes(light), "快速眼动_分钟":minutes(rem),
            "睡眠心率范围_次每分钟":None if hr=="—" else hr,
            "清醒次数":int(awake) if awake.isdecimal() else None}


def output(path, obj):
    path.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
    data = (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode()
    if path.is_file() and not path.is_symlink() and path.read_bytes() == data:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    os.replace(file.name, path)


def gaps(days):
    runs = []
    for day in sorted(days):
        if runs and runs[-1][-1] + timedelta(days=1) == day:
            runs[-1][-1] = day
        else:
            runs.append([day,day])
    return [str(a) if a==b else f"{a} 至 {b}" for a,b in runs]


def build(year, root=ROOT, until=None):
    year = int(year)
    base = root / str(year)
    start = date(year,1,1)
    today = until or datetime.now(TZ).date()
    end = min(today, date(year,12,31))
    if end < start or not base.exists():
        return None
    weight_start=body_scale.weight_start(root)
    progress=read_state(root)
    reviews=pending_reviews(progress,today)
    done = {str(d) for d in completed_dates(progress,today)}
    data = {}
    for n in range((end-start).days+1):
        d = str(start + timedelta(days=n))
        data[d] = {"日期":d, "同步完成":d in done, "睡眠":None, "已存运动":[], "已存称重":[], "日间活动快照":None,"步数日记录":None}
    defects, snapshots = [], Counter()
    for key in vitals.PAGES:
        folder=base/"日常记录"/"健康监测"/key
        for path in sorted(folder.glob("????-??-??*.json"),key=lambda p:p.stat().st_mtime_ns):
            try:
                obj=js(path)
                if path.is_symlink() or obj["日期"]!=path.name[:10] or obj["项目"]!=key:
                    raise ValueError()
                state=obj["读取状态"]
                if state=="空值待确认" and key in reviews.get(date.fromisoformat(obj["日期"]),set()):
                    state="待手动复核"
                data[obj["日期"]].setdefault("健康监测",{})[key]={
                    "读取状态":state,"判定依据":obj.get("判定依据"),"指标":obj["指标"],"读取时间":obj["读取时间"],
                    "来源文件":str(path.relative_to(base))}
            except (KeyError,ValueError,OSError,TypeError):
                defects.append(str(path.relative_to(base)))
    for path in sorted((base/"日常记录/步数").glob("????-??-??*.json"),key=lambda p:p.stat().st_mtime_ns):
        try:
            obj=js(path)
            if obj["日期"]!=path.name[:10]:
                raise ValueError()
            data[obj["日期"]]["步数日记录"]={"步数":obj["步数"], "读取时间":obj["读取时间"]}
        except (KeyError,ValueError,OSError,TypeError):
            defects.append(str(path.relative_to(base)))
    for path in sorted((base/"日常记录/今日概览").glob("*.json"),key=lambda p:p.stat().st_mtime_ns):
        try:
            obj = js(path)
            if path.is_symlink() or obj["日期"] != obj["读取时间"][:10]:
                raise ValueError()
            data[obj["日期"]]["日间活动快照"] = obj
        except (KeyError, ValueError, TypeError, OSError):
            defects.append(str(path.relative_to(base)))
    for category in ["运动记录", "体重记录", "日常记录/睡眠"]:
        loaded = {}
        for path in sorted((base/category).glob("*.json"), key=lambda p:p.stat().st_mtime_ns):
            if path.is_symlink() or path.name.startswith("."):
                continue
            try:
                obj = js(path)
                if category.endswith("睡眠"):
                    d = obj["日期"]
                    if not path.name.startswith(d) or d not in data:
                        raise ValueError()
                    entry = sleep_summary(obj)
                    entry["来源文件"] = str(path.relative_to(base))
                    data[d]["睡眠"] = entry
                    snapshots[d] += 1
                    continue
                sport = category == "运动记录"
                for item in (obj if isinstance(obj,list) else [obj]):
                    stamp = item["时间" if sport else "测量时间"]
                    key = (stamp, item["项目" if sport else "体重_公斤"])
                    if not sport:
                        if not body_scale.included(item,weight_start):
                            continue
                        key = body_scale.identity(item)
                        try:
                            item=body_scale.attach(base.parent,item)
                        except (ValueError,KeyError,OSError,TypeError):
                            defects.append(body_scale.location(item))
                    d = str(datetime.fromisoformat(stamp).astimezone(TZ).date())
                    if d not in data:
                        raise ValueError()
                    loaded[key] = (d, {k:v for k,v in item.items() if k not in
                                        ("原始文件","原文","来源","当日日均原文")})
            except (KeyError, ValueError, TypeError, OSError, AttributeError):
                defects.append(str(path.relative_to(base)))
        for k in sorted(loaded):
            d, value = loaded[k]
            data[d]["已存运动" if category=="运动记录" else "已存称重"].append(value)
    details = []
    for path in sorted((base/"运动详情").glob("*.json")):
        if path.is_symlink() or path.name.startswith("."):
            continue
        try:
            obj = js(path)
            row = data[obj["时间"][:10]]
            match = [s for s in row["已存运动"] if all(s[k]==obj[k] for k in ("时间","项目","时长_秒"))]
            if len(match)!=1:
                raise ValueError()
            entry = match[0]
            entry["详情文件"] = str(path.relative_to(base))
            entry["明细指标"] = workout_fields(obj)
            details.append(entry)
        except (KeyError, ValueError, TypeError, OSError, AttributeError):
            defects.append(str(path.relative_to(base)))
    rows = list(data.values())
    missing = [date.fromisoformat(k) for k,r in data.items() if r["睡眠"] is None]
    kinds = Counter(r["睡眠"]["记录情况"] for r in rows if r["睡眠"])
    scores = sum(bool(r["睡眠"] and r["睡眠"]["评分"] is not None) for r in rows)
    actual = Counter(int(k[5:7]) for k,r in data.items() for s in r["已存运动"])
    weights = {k:v["已存称重"] for k,v in data.items() if v["已存称重"]}
    verified, w_verified, annual = None, None, None
    report = base / "核对结果"
    check = report / "运动记录逐月核对.json"
    if check.is_file():
        verified = sum(actual[x["月份"]] == x["App显示运动次数"] for x in js(check))
    check = report / "称重逐日核对.json"
    if check.is_file():
        w_verified = 0
        for x in js(check):
            day_weights = weights.get(x["日期"],[])
            if day_weights and len(day_weights) == x["已读取条数"]:
                avg = sum(w["体重_公斤"] for w in day_weights)/len(day_weights)
                w_verified += abs(avg - x["App日均体重_公斤"]) <= .051
    checked_days={x["日期"] for x in js(check)} if check.is_file() else set()
    for d,day_weights in weights.items():
        if d in checked_days:
            continue
        # Read the latest visible daily mean for new scale data independently of the old batch.
        files=sorted((base/"体重记录").glob(d+"_????_秤*.json"),key=lambda f:f.stat().st_mtime_ns)
        if files:
            try:
                doc=js(next(f for f in reversed(files) if not f.is_symlink()))
                match=re.fullmatch(r"(\d{4}/\d+/\d+) 日均 ([\d.]+) 公斤",doc["当日日均原文"])
                if match and datetime.strptime(match[1],"%Y/%m/%d").date().isoformat()==d:
                    avg=sum(w["体重_公斤"] for w in day_weights)/len(day_weights)
                    w_verified=(w_verified or 0)+int(abs(avg-float(match[2]))<=.051)
            except (KeyError,OSError,TypeError,ValueError,StopIteration):
                pass
    annual_file = base / "原始数据/运动健康界面/睡眠_年度.json"
    if annual_file.is_file():
        annual = next((int(m[1]) for b,v in js(annual_file)["页面文本"]
                       if (m:=re.fullmatch(r"穿戴科学睡眠,\s*(\d+) 天", v))), None)
    summary = {
      "健康分项已读天数":{k:sum(r.get("健康监测",{}).get(k,{}).get("读取状态")=="有记录" for r in rows) for k in vitals.PAGES},
      "健康分项确认无数据天数":{k:sum(r.get("健康监测",{}).get(k,{}).get("读取状态")=="确认无数据" for r in rows) for k in vitals.PAGES},
      "已完成同步天数":sum(r["同步完成"] for r in rows),
      "核对区间":[str(start),str(end)], "核对天数":len(rows), "无法解析的原件":defects,
      "运动列表条数":sum(actual.values()), "有运动的日期数":sum(bool(r["已存运动"]) for r in rows),
      "运动列表与手机月报一致的月份数":verified,
      "已保存运动详情页数":len(details),
      "有日间活动快照的日期数":sum(bool(r["日间活动快照"]) for r in rows),
      "有步数日记录的日期数":sum(r["步数日记录"] is not None and r["步数日记录"]["步数"] is not None for r in rows),
      "称重条数":sum(len(v) for v in weights.values()), "有称重的日期数":len(weights),
      "称重与手机均值相符的日期数":w_verified,
      "含体成分的称重条数":sum(bool(x.get("体成分")) for day in weights.values() for x in day),
      "体成分分项覆盖条数":dict(Counter(k for day in weights.values() for x in day
                                    for k in x.get("体成分",{}) if k in body_scale.UNITS)),
      "已核对睡眠日视图":len(snapshots), "未读取的日期范围":gaps(missing),
      "睡眠分类":dict(kinds), "显示睡眠分期的日视图":kinds["夜间睡眠"]+kinds["有分期未评分"],
      "显示评分的日视图":scores, "手机年报显示穿戴科学睡眠天数":annual,
      "说明":["本文件统计电脑上已保存的记录。睡眠未显示、未读取和没有测量是不同情况。",
             "睡眠按应用显示日期归档，时间采用页面原文，不推算跨午夜的入睡日期。",
             "有评分的日视图和年报的统计口径可能不同。运动列表只有摘要，详情页另存。",
             "空数组表示尚无已存记录，空值表示缺少字段。不能据此判定当天没有活动。"]
    }
    output(report/"每日索引.json", rows)
    output(report/"运动详情索引.json", details)
    output(report/"归档进度.json", summary)
    return summary


if __name__ == "__main__":
    import argparse
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("year",nargs="?",type=int,default=datetime.now(TZ).year)
    summary = build(parser.parse_args().year)
    if summary:
        print(f"已核对 {summary['核对天数']} 天，睡眠页面 {summary['已核对睡眠日视图']} 份，"
              f"运动 {summary['运动列表条数']} 条，称重 {summary['称重条数']} 条，异常原件 {len(summary['无法解析的原件'])} 份。")
