"""Private manual health entries. These records never go to an API automatically."""
from datetime import datetime
import re
from library import TZ,write_record,js

MEALS=("早餐","午餐","晚餐","加餐")


def kcal(value):
    value=value.strip()
    if not value:return None
    if not re.fullmatch(r"[0-9]{1,5}",value):
        raise ValueError("热量请填整数千卡，未记录留空。")
    return int(value)


def dietary(total,meals):
    items={name:kcal(meals.get(name,"")) for name in MEALS}
    subtotal=sum(x for x in items.values() if x is not None)
    complete=all(items[k] is not None for k in MEALS[:3])
    manual=kcal(total)
    if manual is not None and manual<subtotal:
        raise ValueError("全天热量小于已填餐次合计，请核对或清空全天热量。")
    return {"三餐与加餐_千卡":items,"全天手填_千卡":manual,
            "摄入_千卡":manual if manual is not None else subtotal if complete else None}


def pressure(root,day,clock,high,low,pulse="",now=None):
    if not re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d",clock):
        raise ValueError("请按 24 小时制填写测量时间，例如 08:30。")
    stamp=datetime.strptime(f"{day} {clock}","%Y-%m-%d %H:%M").replace(tzinfo=TZ)
    if stamp>(now or datetime.now(TZ)):
        raise ValueError("测量时间不能晚于当前时间。")
    if any(not re.fullmatch(r"[0-9]{1,3}",s) or not int(s) for s in (high,low,*([pulse] if pulse else []))):
        raise ValueError("请填写正整数，脉搏可留空。")
    if int(high)<=int(low):
        raise ValueError("请核对高压和低压的填写顺序。")
    row={"测量时间":stamp.isoformat(timespec="minutes"),"收缩压_mmHg":int(high),
         "舒张压_mmHg":int(low),"脉搏_次每分钟":int(pulse) if pulse else None,"来源":"手动输入"}
    name=f"{day.year}/日常记录/血压/{stamp:%F_%H%M}.json"
    dest=root/name
    if dest.is_symlink() or dest.parent.is_symlink():raise ValueError("血压记录路径无效。")
    if dest.exists() and js(dest)!=row:
        raise ValueError("这一分钟已有另一条血压记录。请核对时间，原记录已保留。")
    return write_record(root,name,row)


def readings(root,year,day=None):
    directory=root/str(year)/"日常记录"/"血压"
    paths=directory.glob((str(day) if day else "????-??-??")+"_????.json")
    result=[]
    for path in sorted(paths,reverse=True):
        if path.is_symlink():continue
        obj=js(path)
        ts=datetime.fromisoformat(obj["测量时间"]).astimezone(TZ)
        if ts.strftime("%F_%H%M")==path.stem and int(year)==ts.year:
            result.append(obj)
    return result


def pressure_label(rec):
    pulse=rec.get("脉搏_次每分钟")
    return f'{rec["收缩压_mmHg"]}/{rec["舒张压_mmHg"]} mmHg'+(f'  ·  脉搏 {pulse} 次/分' if pulse else '')
