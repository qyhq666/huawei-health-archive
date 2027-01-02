"""Daily history and crash-safe sync progress for the local archive."""
from datetime import date, datetime, timedelta
import json
import os
import tempfile
from library import TZ, js

DAY = timedelta(days=1)
FORMAL = date(2027,1,1)
REQUIRED = {"步数","心率","心率变异性","压力","情绪","血氧饱和度"}
OPTIONAL_SIGNALS = {"心率变异性","情绪"}
AMBIGUOUS_LIMIT = 2


def pending_reviews(doc,today):
    """Unresolved placeholders are not evidence that a historic day is complete."""
    pending={}
    for stamp,counts in doc.get("空值复核次数",{}).items():
        keys={k for k,n in counts.items() if k in OPTIONAL_SIGNALS and n>=AMBIGUOUS_LIMIT}
        d=date.fromisoformat(stamp)
        if keys and FORMAL<=d<today and not doc.get("每日完成",{}).get(stamp):
            pending[d]=keys
    return pending


def read_state(root):
    path=root/".同步进度.json"
    if path.is_symlink():
        raise ValueError("同步进度不能是链接")
    return js(path) if path.is_file() else {}


def write_state(root, doc):
    with tempfile.NamedTemporaryFile("w",encoding="utf8",dir=root,delete=False) as out:
        json.dump(doc,out,ensure_ascii=False,indent=1,sort_keys=True)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name,root/".同步进度.json")


def completed_dates(doc,today):
    return {d for k,done in doc.get("每日完成",{}).items()
            if done is True and (d:=date.fromisoformat(k))<today}


def saved_sleep(root, day):
    stamp = str(day)
    path = root / str(day.year) / "日常记录" / "睡眠" / (stamp + ".json")
    if path.is_symlink() or not path.is_file():
        return False
    try:
        record = js(path)
        return record.get("日期") == stamp and bool(record.get("页面文本"))
    except (OSError, ValueError, AttributeError):
        return False


class Plan:
    def __init__(self,root,today,review_days=0,*,start=None,end=None,force=False,reviews_only=False):
        self.root=root
        self.today=today
        self.path=root/".同步进度.json"
        self.doc=read_state(root)
        self.last=date.fromisoformat(self.doc["上次完整核对日"]) if self.doc.get("上次完整核对日") else None
        if self.last and self.last>today:
            raise ValueError("电脑日期早于上次核对日")
        self.reviews_only=reviews_only
        if reviews_only:
            if force or start or end:raise ValueError("仅复核待确认项不能和其他范围同时选择")
            self.review_targets=self.reviews()
            review_dates=sorted(self.review_targets,reverse=True)
            start,end=(review_dates[-1],review_dates[0]) if review_dates else (today,today)
        self.custom=start is not None or end is not None
        self.force=force
        if self.custom:
            if not start or not end or start>end:
                raise ValueError("开始日期不能晚于结束日期")
            if end>today:
                raise ValueError("结束日期不能晚于今天")
            self.start,self.end=start,end
        else:
            state=self.doc
            floor=self.last or today-6*DAY
            if review_days:
                floor=min(floor,today-(review_days-1)*DAY)
            self.start=min(floor,date.fromisoformat(state.get("待完成起点",str(floor))))
            beginning=self.doc.get("自动同步起点")
            if beginning and date.fromisoformat(beginning)<=today:
                self.start=max(self.start,date.fromisoformat(beginning))
            self.end=today
        self.count=(self.end-self.start).days+1
        self.done=completed_dates(self.doc,today)
        candidates=tuple(d for i in range(self.count) if
                        ((d:=self.end-i*DAY) not in self.done or force))
        if reviews_only:
            candidates=tuple(review_dates)
            self.count=len(candidates)
        self.no_data=set()
        self.attempted=set()
        self.incomplete=set()
        self.ready=False
        self.parts={d:set(self.doc.get("同步分项",{}).get(str(d),[]))
                    if not force and d<today else set() for d in candidates}
        if not force:
            self.restore_sleep(candidates)
        self.skipped=self.count-len(candidates)
        self.held=set()
        if not reviews_only and not force:
            for d,keys in self.reviews().items():
                if d in self.parts and (REQUIRED|{"基础核对","睡眠"})<=self.parts[d]|keys:
                    self.held.add(d)
        self.days=tuple(d for d in candidates if d not in self.held)
        self.targets=set(self.days)
        if force:self.done.difference_update(self.targets)
        self.core={d for d in self.days if not reviews_only and "基础核对" not in self.parts[d]}
        self.checked={d for d in self.days if "睡眠" in self.parts[d]}

    def restore_sleep(self, candidates):
        verified = set(self.doc.get("中断前已核对睡眠日", []))
        verified.update(self.doc.get("区间断点", {}).get("中断前已核对睡眠日", []))
        # Older versions could drop the sleep flag when finishing a resumed run.
        # Finishing required every selected day's sleep pass to have succeeded.
        previous = self.doc.get("最近同步范围", [])
        unfinished = set(self.doc.get("本次待复核", []))
        for day in candidates:
            if day >= self.today:
                continue
            stamp = str(day)
            parts = self.parts[day]
            finished_pass = (len(previous) == 2 and previous[0] <= stamp <= previous[1]
                             and stamp in unfinished and "基础核对" in parts)
            if "睡眠" not in parts and (stamp in verified or finished_pass):
                if saved_sleep(self.root, day):
                    parts.add("睡眠")

    def reviews(self):
        return pending_reviews(self.doc,self.today)

    def should_read(self,day,key):
        if day not in self.targets or self.verified(day,key):return False
        if self.reviews_only:return key in self.review_targets.get(day,set())
        if self.force:return True
        counts=self.doc.get("空值复核次数",{}).get(str(day),{})
        return key not in OPTIONAL_SIGNALS or counts.get(key,0)<AMBIGUOUS_LIMIT

    def outcome(self,day,key,state):
        """One decision per task, regardless of how many times the UI was sampled."""
        if day not in self.targets or key not in REQUIRED:raise ValueError("分项不在同步范围内")
        if (day,key) in self.attempted:return
        self.attempted.add((day,key))
        if day<self.today and key in OPTIONAL_SIGNALS:
            log=self.doc.setdefault("空值复核次数",{})
            counts=log.setdefault(str(day),{})
            if state=="空值待确认":
                counts[key]=min(AMBIGUOUS_LIMIT,counts.get(key,0)+1)
            else:
                # An actual read failure remains retryable, including after a manual check.
                counts.pop(key,None)
            if not counts:log.pop(str(day),None)
        if state in ("有记录","确认无数据"):
            if state=="确认无数据":self.no_data.add((day,key))
            self.verify(day,key)
        elif day<self.today:
            self.save()

    def verified(self,day,key):
        return key in self.parts.get(day,set())

    def verify(self,day,key):
        if day not in self.targets:raise ValueError("不能标记范围外的日期")
        self.parts[day].add(key)
        if day<self.today:
            self.close_day(day)
            self.save()

    def close_day(self,day):
        if (self.ready and day<self.today and day in self.checked and day not in self.incomplete
                and "基础核对" in self.parts[day]
                and (day<FORMAL or REQUIRED<=self.parts[day])):
            self.done.add(day)

    def remaining(self):
        return [d for d in self.days if not self.reviews_only and d not in self.checked]

    def describe(self):
        if self.reviews_only:return f"待确认的历史日期共 {len(self.days)} 天  ·  仅重读对应分项"
        held=f"  ·  待手动复核 {len(self.held)} 天" if self.held else ""
        partial=sum(d<self.today and bool(self.parts[d]) for d in self.days)
        resume=f"（其中 {partial} 天只补未完成分项）" if partial else ""
        return f"{self.start} 至 {self.end}  ·  需同步 {len(self.days)} 天{resume}  ·  跳过 {self.skipped} 天"+held

    def save(self,complete=False):
        now=datetime.now(TZ).isoformat(timespec="seconds")
        self.doc["每日完成"]={str(d):True for d in self.done if d<self.today}
        fields=self.doc.setdefault("同步分项",{})
        for d,keys in self.parts.items():
            if d<self.today:
                if keys:fields[str(d)]=sorted(keys)
                else:fields.pop(str(d),None)
            elif "睡眠" in keys:
                # Today's view stays refreshable, but its saved sleep can be
                # reused once this date becomes historical.
                fields[str(d)]=["睡眠"]
        if complete:
            self.doc["进度更新时间"]=now
            self.doc["最近同步范围"]=[str(self.start),str(self.end)]
            self.doc["本次待复核"]=[str(d) for d in sorted(self.incomplete)]
            if self.reviews_only:
                if self.incomplete:
                    earliest=str(min(self.incomplete))
                    self.doc["待完成起点"]=min(self.doc.get("待完成起点",earliest),earliest)
            elif self.custom:
                if self.incomplete:
                    self.doc["区间断点"]={"起始":str(self.start),"截止":str(self.end)}
                else:
                    self.doc.pop("区间断点",None)
            else:
                self.doc.pop("中断前已核对睡眠日",None)
                if self.incomplete:
                    self.doc["待完成起点"]=str(min(self.incomplete))
                else:
                    self.doc.pop("待完成起点",None)
                    self.doc["上次完整核对日"]=str(self.today)
        elif not self.reviews_only:
            if self.custom:
                state=self.doc["区间断点"]={"起始":str(self.start),"截止":str(self.end)}
            else:
                state=self.doc
                state["待完成起点"]=str(self.start)
            state["中断前已核对睡眠日"]=[str(d) for d in sorted(self.checked)]
        write_state(self.root,self.doc)

    def lists_checked(self,incomplete=()):
        """Only dates with all required list/detail passes can be closed by a sleep read."""
        self.incomplete=self.targets.intersection(incomplete)
        for d in self.core-self.incomplete:
            self.parts[d].add("基础核对")
        self.ready=True
        self.save()

    def check_coverage(self):
        if not self.ready:raise ValueError("运动和称重列表尚未完成核对")
        reviews=self.reviews()
        for d in self.days:
            missing=REQUIRED-self.parts[d] if d>=FORMAL else set()
            unverified=missing-reviews.get(d,set())
            if self.reviews_only:
                unverified &= self.review_targets[d]
            if unverified or (not self.reviews_only and ("基础核对" not in self.parts[d] or d not in self.checked)):
                self.incomplete.add(d)
            elif missing & reviews.get(d,set()):
                self.held.add(d)
            else:
                self.close_day(d)

    def mark(self,day):
        if day in self.targets:
            self.checked.add(day)
            self.parts[day].add("睡眠")
            self.close_day(day)
            self.save()

    def finish(self):
        if self.remaining():
            raise ValueError("还有未核对的日期，不更新完成时间")
        if not self.days:
            return
        self.check_coverage()
        self.save(complete=True)
