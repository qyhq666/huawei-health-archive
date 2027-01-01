"""Collect individual visible workout detail pages matched against an existing annual list."""
import os
from datetime import datetime
from pathlib import Path
import re
from threading import Event
import time
from device import Device, Paused, exclusive, require, center, box, labels
from library import ROOT, TZ, js, write_record

STAMP = re.compile(r"(?:统计时间|运动时间|开始时间)?[：:]?\s*(\d{4})[/年.-](\d+)[/月.-](\d+)日?\s*(上午|下午)?\s*(\d+):(\d+)(?::\d+)?")
DURATION = re.compile(r"(\d+):(\d+):(\d+)")


def capture(view, row):
    sport = row["项目"]
    when = datetime.fromisoformat(row["时间"])
    indices = [i for i,(b,v) in enumerate(view) if (v == sport or v.startswith(sport+" "))
               and 125 < center(b)[1] < 310 and box(b)[0] >= 150]
    if not indices and "训练成绩" in labels(view):
        indices = [i for i,(b,v) in enumerate(view)
                   if v==sport and 340 < center(b)[1] < 590 and box(b)[0] >= 60]
    if len(indices) != 1:
        raise Paused("未找到唯一运动项目标题。")
    values, stamps, times = [], set(), set()
    for b, v in view[indices[0]:]:
        if v in {"运动记录", "所有运动", "全部时间", "热门推荐", "相关推荐"}:
            break
        if not v.strip() or len(v) > 800:
            continue
        if m := STAMP.fullmatch(v):
            year, month, day, period, hour, minute = m.groups()
            h = int(hour)
            if period:
                h = h % 12 + (12 if period=="下午" else 0)
            stamps.add(datetime(int(year),int(month),int(day),h,int(minute),tzinfo=TZ))
        if m := DURATION.fullmatch(v):
            times.add(int(m[1])*3600+int(m[2])*60+int(m[3]))
        values.append(v)
    if stamps != {when}:
        raise Paused("运动日期或时间与列表不符。")
    if row["时长_秒"] not in times:
        raise Paused("详情时长与列表不符。")
    return {"时间":row["时间"],"项目":sport,"时长_秒":row["时长_秒"],
            "来源":"华为运动健康单次运动详情页文字","页面文本":values}


def location(root,row):
    when = datetime.fromisoformat(row["时间"])
    return root / str(when.year) / "运动详情" / (when.strftime("%F_%H%M")+".json")


def save_detail(root, row, view):
    path = location(root,row)
    obj = capture(view,row)
    if path.is_file() and js(path)["页面文本"]==obj["页面文本"]:
        return False
    obj["读取时间"]=datetime.now(TZ).isoformat(timespec="seconds")
    return write_record(root,path.relative_to(root),obj)


def collect(d, view, rows, root=ROOT, limit=None):
    wanted = {r["原文"]:r for r in rows}
    pending = set()
    for key, row in wanted.items():
        dest = location(root,row)
        if not dest.is_file():
            pending.add(key)
            continue
        prior=js(dest)
        if not all(prior.get(k)==row.get(k) for k in ("时间","项目","时长_秒")):
            raise Paused("已存详情和运动列表不匹配，需核对。")
    if not pending:
        return 0
    if {"今日","体重管理","运动记录"} <= labels(view):
        view = d.tap(d.home(view), "运动记录", 1.15)
    added = 0
    last = None
    oldest=min(datetime.fromisoformat(r["时间"]).date() for r in rows)
    for page in range(max(90, (d.today-oldest).days*3+10)):
        require(view,"所有运动","全部时间","运动记录")
        current = {v for b,v in view if b != "[0,0][0,0]" and re.search(r"\d+月\d+日 (?:上午|下午)\d+:\d+",v)}
        if last and not (current & last):
            raise Paused("列表翻页缺乏重叠，请检查本页。")
        for _ in range(20):
            require(view,"所有运动","全部时间","运动记录")
            target = next(((b,v) for b,v in view if v in pending and
                           575 < center(b)[1] < 2670 and 30 < box(b)[0] < 200
                           and box(b)[2] > 1020 and box(b)[3]-box(b)[1] > 150),None)
            if not target:
                break
            b, key = target
            row = wanted[key]
            detail = d.input("click", *center(b), delay=1.05, full=True)
            try:
                save_detail(root,row,detail)
            except Paused:
                time.sleep(.85)
                detail = d.view(True)
                save_detail(root,row,detail)
            pending.remove(key)
            added += 1
            d.progress(f"已核对运动详情 {len(wanted)-len(pending)} / {len(wanted)}")
            view = d.input("keyEvent","Back",delay=.65)
            require(view,"所有运动","全部时间","运动记录")
            if not pending or (limit and added>=limit):
                return added
        if current==last or not current:
            break
        last=current
        view=d.input("swipe",610,2320,610,925,1550,delay=.65)
    if pending:
        raise Paused(f"本次结束，仍有 {len(pending)} 条未采集。")
    return added


if __name__=="__main__":
    import argparse
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--year", type=int, default=datetime.now(TZ).year)
    p.add_argument("--limit", type=int)
    args=p.parse_args()
    with exclusive():
        d=Device(Event(),lambda s:print(s,flush=True))
        rows=js(ROOT/str(args.year)/"运动记录"/f"{args.year}年运动列表.json")
        try:
            collect(d,d.view(),rows,limit=args.limit)
        except Paused as exc:
            print(str(exc),flush=True)
            raise SystemExit(2)
