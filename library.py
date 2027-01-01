"""Local data model. A device snapshot stays separate from normalized entries."""
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import hashlib
import json
import os
import re
import tempfile
import body_scale
from sports_data import is_fitness
from archive_paths import ROOT

TZ = ZoneInfo("Asia/Shanghai")


def write_record(root, name, obj):
    """Publish a complete UTF-8 record. Preserve earlier versions on edits."""
    payload = (json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode()
    target = root / name
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".写入-") as tmp:
        tmp.write(payload)
        tmp.flush()
        os.fsync(tmp.fileno())
        for f in (target, target.with_name(target.stem + "_" +
                  hashlib.sha256(payload).hexdigest()[:16] + ".json")):
            try:
                os.link(tmp.name, f)
                return True
            except FileExistsError:
                if f.is_symlink():
                    raise OSError("不写入符号链接")
                if f.read_bytes() == payload:
                    return False
    raise OSError("内容校验失败，请检查归档文件")


def display_sleep(record):
    text = record["页面文本"]
    def match(pattern):
        return next((hit[1] for v in text if (hit := re.fullmatch(pattern, v))), "—")

    def phase(label):
        for key, value in zip(text, text[1:]):
            if key == label and re.fullmatch(r"(?:\d+\s*小时\s*)?\d+\s*分钟|\d+\s*小时", value):
                return value.replace(" ", "")
        return "—"

    night = match(r"夜间睡眠[,，] *([^,，]+).*")
    score = match(r"(\d+),\s*分,.*")
    rate = match(r"(\d+(?:[\-–]\d+)?)\u200b?次/分钟")
    durations = []
    for item in text:
        if item.startswith("正在加载") or item == "睡眠心率":
            break
        duration = re.fullmatch(r"(?:(\d+),\s*小时\s*,\s*)?(\d+),\s*分钟", item)
        if duration:
            durations.append((f"{duration[1]}小时" if duration[1] else "") +
                             f"{duration[2]}分钟")
        elif whole := re.fullmatch(r"(\d+),\s*小时", item):
            durations.append(f"{whole[1]}小时")
    if night == "—" and phase("深睡") != "—" and durations:
        night = durations[0]
    if night != "—":
        kind = "夜间睡眠"
    elif {"深睡","浅睡","快速眼动"} <= set(text) and durations:
        kind = "有分期未评分"
        night = durations[0]
    elif "零星小睡" in text and durations:
        kind = "仅小睡"
    elif durations or score != "—" or rate != "—":
        kind = "部分记录"
    else:
        kind = "未显示"
    total = match(r"总睡眠 (.+)").replace(" ", "")
    if total == "—":
        total = durations[0] if durations else night
    return (record["日期"], kind, total, night, score, match(r"入睡 (\d+:\d+)"),
            match(r"醒来 (\d+:\d+)"), phase("深睡"), phase("浅睡"),
            phase("快速眼动"), rate, match(r"清醒次数,\s*(\d+)次.*"))


def js(path):
    return json.loads(path.read_text(encoding="utf8"))


def records(root, year, *, weights_only=False):
    parent = root / str(year)
    workouts, weights, sleep = {}, {}, {}
    start=body_scale.weight_start(root)
    files, bad = [], []
    for path in ([] if weights_only else sorted(parent.glob("原始数据/????-??-??/*"))):
        if not path.is_symlink() and path.is_file():
            files.append((path.parent.name, path.name, f"{path.stat().st_size:,}"))
    categories=("体重记录",) if weights_only else ("运动记录","体重记录","日常记录/睡眠")
    for category in categories:
        for f in sorted((parent / category).glob("*.json"), key=lambda p:p.stat().st_mtime_ns):
            if f.name.startswith(".") or f.is_symlink():
                continue
            try:
                obj = js(f)
                if category.endswith("睡眠"):
                    row = display_sleep(obj)
                    if not row[0].startswith(str(year) + "-"):
                        raise ValueError("年份不符")
                    sleep[row[0]] = row
                    continue
                for rec in obj if isinstance(obj, list) else [obj]:
                    if category == "运动记录":
                        key = (rec["时间"], rec["项目"])
                        stamp = datetime.fromisoformat(key[0]).strftime("%Y-%m-%d %H:%M")
                        if "距离_米" in rec:
                            volume = f'{rec["距离_米"]:,} 米'
                        elif "组数" in rec:
                            volume = f'{rec["组数"]:,} 组'
                        elif "重复次数" in rec:
                            volume = f'{rec["重复次数"]:,} 次'
                        elif "跳绳次数" in rec:
                            volume = f'{rec["跳绳次数"]:,} 个'
                        elif "总消耗_千卡" in rec:
                            volume = f'{rec["总消耗_千卡"]:g} 千卡'
                        elif "列表热量_千卡" in rec:
                            volume = f'{rec["列表热量_千卡"]:g} 千卡'
                        else:
                            volume = "—"
                        workouts[key] = (stamp, key[1], str(timedelta(seconds=rec["时长_秒"])),
                                         volume, rec.get("列表附加指标原文", "—"))
                    else:
                        if not body_scale.included(rec,start):
                            continue
                        key = body_scale.identity(rec)
                        stamp = datetime.fromisoformat(key[0]).strftime("%Y-%m-%d %H:%M")
                        try:
                            rec=body_scale.attach(root,rec)
                        except (ValueError,KeyError,TypeError,OSError):
                            bad.append(root/body_scale.location(rec))
                        if key[2]>1:
                            stamp+=f" · {key[2]:02d}"
                        vals=rec.get("体成分",{})
                        extra=tuple(str(vals[k]) if body_scale.valid(vals.get(k)) else "—"
                                    for k in body_scale.UNITS)
                        weights[key] = (stamp, str(key[1]), rec.get("原文", "—"), *extra,rec.get("设备原始分类_不用于评分","—"))
            except (ValueError, KeyError, TypeError, OSError, AttributeError, OverflowError):
                bad.append(f)
    for key,row in tuple(weights.items()):
        if key[2]==0 and (*key[:2],1) in weights:
            weights[key]=(row[0]+" · 仅体重",*row[1:])
    sort = lambda rows: [rows[k] for k in sorted(rows, reverse=True)]
    return [sort(workouts), sort(sleep), sort(weights), files[::-1]], bad


def workout(text, upper):
    # Keep the original row byte-for-byte for detail matching. Gym workouts may
    # have no distance, or put calories after the elapsed time.
    line=" ".join(text.replace("\u200b","").replace("：",":").split())
    m=re.fullmatch(r"(.+?) (?:(\d{4})年)?(\d+)月(\d+)日 (上午|下午)?\s*(\d{1,2}):(\d{2}) "
                   r"(?:(.+?) )?(\d+):([0-5]\d):([0-5]\d)(?: (.*))?",line)
    if not m:return None
    sport,year,mo,da,ap,hr,mi,volume,h,minute,sec,extra=m.groups()
    gym=is_fitness(sport)
    if not gym and (not volume or not ap):return None
    if ap and not 1<=int(hr)<=12:raise ValueError("运动时间格式不符")
    hour=int(hr) if not ap else int(hr)%12+(12 if ap=="下午" else 0)
    guessed=upper.year-int((int(mo),int(da))>(upper.month,upper.day))
    when = datetime(int(year or guessed), int(mo), int(da), hour, int(mi), tzinfo=TZ)
    if when.date() > upper:
        raise ValueError("运动记录显示了未来日期")
    out = {"时间": when.isoformat(timespec="minutes"), "项目": sport, "原文": text,
           "时长_秒": int(h)*3600 + int(minute)*60 + int(sec)}
    vol = (volume or "").replace(",", "").strip()
    if re.fullmatch(r"[\d.]+ 公里", vol):
        out["距离_米"] = round(float(vol.split()[0])*1000)
    elif re.fullmatch(r"[\d.]+ 米", vol):
        out["距离_米"] = round(float(vol.split()[0]))
    elif not gym and re.fullmatch(r"\d+\s*个", vol):
        out["跳绳次数"] = int(vol[:-1].strip())
    elif re.fullmatch(r"\d+ 总消耗 \(千卡\)", vol):
        out["总消耗_千卡"] = int(vol.split()[0])
    if gym:
        for item in (vol,extra or ""):
            item=item.replace(",","").strip()
            if n:=re.fullmatch(r"(\d+)\s*组",item):out["组数"]=int(n[1])
            elif n:=re.fullmatch(r"(\d+)\s*(?:次|个)",item):out["重复次数"]=int(n[1])
            elif n:=re.fullmatch(r"(?:总消耗(?:热量)?\s*)?(\d+(?:\.\d+)?)\s*(?:千卡|kcal|总消耗\s*[(（]千卡[)）])",item,re.I):
                # A label-free kcal value can mean active or total energy.
                field="总消耗_千卡" if "总消耗" in item else "列表热量_千卡"
                out[field]=float(n[1])
    if extra:
        out["列表附加指标原文"] = extra
    return out
