"""Run as a script with a GTK display. In-memory drawings and synthetic fixtures only."""
if __name__ != "__main__":
    raise ImportError("请单独运行 verify_ui.py")

import os,tempfile
from pathlib import Path
import gi
gi.require_version("Gtk","3.0")
from gi.repository import Gtk,GLib,Gdk
Gtk.Window=Gtk.OffscreenWindow
import 助手 as app, dashboard,analysis_view,library,weekly,report_charts,trends
from datetime import date,timedelta,datetime

class TestTime(datetime):
    @classmethod
    def now(cls,tz=None):
        return cls(2026,12,29,18,tzinfo=tz)

for module in (app, dashboard, analysis_view, weekly, report_charts, trends):
    module.datetime = TestTime

from library import write_record
tmp=tempfile.TemporaryDirectory()
root=Path(tmp.name)
(root/"2027").mkdir()
for mod in [app,dashboard,analysis_view,library,weekly]:
    mod.ROOT=root
rows=[]
today=date(2026,12,29)
for i in range(363):
    d=date(2026,1,1)+timedelta(days=i)
    s={"日期":str(d),"睡眠":{"深睡_分钟":120,"浅睡_分钟":180,"快速眼动_分钟":70+i%7*20,"页面入睡时刻":"23:42","页面醒来时刻":"06:30","夜间睡眠_分钟":370+i%7*20,"评分":50+(i*13)%51,"记录情况":"夜间睡眠"} if i%5!=1 else None,
    "已存运动":[],"已存称重":[],"日间活动快照":None,"步数日记录":{"步数":2000+i*179%21000}}
    if i%3==0:
        s["已存运动"]=[{"时间":str(d)+"T09:00+08:00","项目":"户外跑步","时长_秒":1600+i*13%1300,"距离_米":4700,"明细指标":{"平均心率":"121 次/分钟","最大心率":"153 次/分钟","平均步频":"178 步/分钟","总消耗热量":"387 千卡","活动热量":"356 千卡"}}]
    if i%3==0:
        s["已存运动"][0]["项目"]=["健身","户外跑步","泳池游泳","户外骑行","跳绳","登山"][i//3%6]
        event=s["已存运动"][0]
        if event["项目"]=="健身":
            event.pop("距离_米")
            event["明细指标"].pop("平均步频")
            event["明细指标"].update({"组数":"6 组","重复次数":"48 次","负重":"12 公斤"})
        elif i%5==4:event.pop("距离_米")
    if i%14==3:
        s["已存称重"]=[{"测量时间":str(d)+"T09:50+08:00","体重_公斤":60+i*5%19*.18,"体成分":{"脂肪率":22+i%5/10,"骨骼肌量":32+i%4/10,"脂肪量":13+i%7/10}}]
    rows.append(s)
doc={"日期":str(today),"读取时间":"2026-12-29T12:01:02+08:00","指标":{"目标锻炼时长_分钟":30,"锻炼时长_分钟":21,"活动热量_千卡":250,"目标活动热量_千卡":450,"步数":5720,"目标步数":9000,"活动小时数":6,"目标活动小时数":12}}
rows[-1]["日间活动快照"]=doc
write_record(root,"2026/日常记录/今日概览/2026-12-29.json",doc)
write_record(root,"2026/日常记录/基本资料_2026-12-29.json",{"读取日期":"2026-12-29","资料":{"性别":"男","出生日期":"1992年3月8日","身高":"175 厘米","体重":"62.5 公斤"}})
write_record(root,"2026/核对结果/每日索引.json",rows)
write_record(root,"2026/运动记录/2026年运动列表.json",[s for r in rows for s in r["已存运动"]])
write_record(root,"2026/体重记录/样本.json",[s for r in rows for s in r["已存称重"]])
for r in rows[-42:]:
    sl=r["睡眠"]
    fields=[]
    if sl:
        h,m=divmod(sl["夜间睡眠_分钟"],60)
        fields=[f"夜间睡眠, {h}小时{m}分钟, 样本",f"{sl['评分']}, 分, 样本","入睡 23:42","醒来 06:30","深睡","2小时","浅睡","3小时","快速眼动",f"{sl['快速眼动_分钟']}分钟"]
    write_record(root,"2026/日常记录/睡眠/"+r["日期"]+".json",{"日期":r["日期"],"页面文本":fields})
app.Archive.check_status=lambda self:False
assert "本机档案" in app.sync_summary(root)
write_record(root,".同步进度.json",{"进度更新时间":"2026-12-29T18:00:00+08:00","上次完整核对日":"2026-12-29"})
assert "2026-12-29 18:00" in app.sync_summary(root)
win=app.Archive()
assert "上次同步完成" in win.status.get_text()
width,height=map(int,os.getenv("CHECK_SIZE","2460x1510").split("x"))
win.set_default_size(width,height)
win.set_size_request(width,height)
win.show_all()
def snap(name):
    pix=win.get_pixbuf()
    if os.getenv("QA_DIR") and name in ("home","past","day","session","run","sports","sleep","weight","month","hover","vitals","overlay"):
        pix.savev(str(Path(os.environ["QA_DIR"])/f"{width}-{name}.png"),"png",[],[])
    if name in ("home","past","zoom"):
        heat=win.dashboard.heat
        # The GTK viewport used to expose unpainted black strips on the margins.
        origin=win.dashboard.translate_coordinates(win,0,0)
        pixels=pix.get_pixels()
        for px,py in [(4,4),(4,60),(55,4)]:
            pos=(origin[1]+py)*pix.get_rowstride()+(origin[0]+px)*pix.get_n_channels()
            assert min(pixels[pos:pos+3])>160,("viewport background",name,px,py)
        left,top,step=heat.geometry()
        print("heat height",heat.get_allocated_height(),round(top+step*7),flush=True)
        assert heat.get_allocated_height()>=top+step*7-1
    print(name,pix.get_width(),pix.get_height(),win.tabs.get_current_page(),win.get_preferred_width(),flush=True)
def all_widgets(w):
    yield w
    if isinstance(w,Gtk.Container):
        for c in w.get_children():yield from all_widgets(c)

def scroll_once(child,dir):
    ev=Gdk.Event.new(Gdk.EventType.SCROLL)
    ev.scroll.window=child.get_window()
    ev.scroll.direction=dir
    ev.scroll.state=Gdk.ModifierType(0)
    ev.set_device(child.get_display().get_default_seat().get_pointer())
    Gtk.propagate_event(child,ev)

def check_scroll(scroller,key):
    adj=scroller.get_vadjustment()
    overflow=adj.get_upper()-adj.get_page_size()
    print("overflow",key,round(overflow),flush=True)
    if overflow<1:
        assert height>820
        return
    for w in [w for w in all_widgets(scroller) if isinstance(w,Gtk.DrawingArea) and w.get_mapped()]:
        adj.set_value(0)
        scroll_once(w,Gdk.ScrollDirection.DOWN)
        assert adj.get_value()>0,("wheel down",key,type(w))
        scroll_once(w,Gdk.ScrollDirection.UP)
        assert adj.get_value()==0,("wheel up",key,type(w))
    print("wheel OK",key,flush=True)

def pages():
    yield
    snap("home")
    assert not win.notice.get_visible()
    win.sync_notice("progress","等待手机就绪")
    yield
    assert win.notice.get_mapped() and not win.retry.get_visible() and not win.dismiss.get_visible()
    win.finish("请解锁手机并返回运动健康「今日」，再点重试。",True,False)
    yield
    assert win.retry.get_mapped() and win.dismiss.get_mapped() and win.notice_title.get_text()=="同步未完成"
    win.finish("运动、称重与睡眠已核对。",True,True)
    yield
    assert not win.retry.get_visible() and win.notice_title.get_text()=="同步完成"
    win.dismiss.clicked()
    yield
    assert not win.notice.get_visible()
    confirm=Gtk.Button()
    selection=app.SyncRange(root,today,confirm)
    selection.mode.set_active(2)
    assert selection.period.get_visible() and selection.plan.count==14
    selection.buttons[0].set_label("2026-12-31")
    selection.update()
    assert not confirm.get_sensitive()
    selection.buttons[0].set_label("2026-12-20")
    selection.update()
    assert confirm.get_sensitive() and selection.plan.count==10
    selection.force.set_active(True)
    assert selection.plan.force
    selection.mode.set_active(0)
    assert not selection.plan.force and selection.plan.count==1
    from syncplan import REQUIRED
    review_day=date(2027,1,3)
    original_progress=library.js(root/".同步进度.json")
    app.output(root/".同步进度.json",{"空值复核次数":{str(review_day):{"心率变异性":2}},
        "同步分项":{str(review_day):sorted((REQUIRED-{"心率变异性"})|{"基础核对","睡眠"})}})
    selection=app.SyncRange(root,date(2027,1,9),confirm)
    selection.mode.set_active(3)
    assert selection.plan.reviews_only and selection.plan.days==(review_day,)
    assert not selection.plan.core and not selection.force.get_visible()
    assert selection.plan.should_read(review_day,"心率变异性") and not selection.plan.should_read(review_day,"心率")
    app.output(root/".同步进度.json",original_progress)
    print("SYNC STATUS PASS",flush=True)
    check_scroll(win.dashboard,"home")
    adj=win.dashboard.get_vadjustment()
    adj.set_value(adj.get_upper()-adj.get_page_size())
    yield
    snap("heat")
    heat=win.dashboard.heat
    for (c,r),day in heat.days.items():
        x,y,sz=heat.geometry()
        assert heat.hit(x+(c+.3)*sz,y+(r+.3)*sz)==day
    from types import SimpleNamespace
    from score import heat_text,HEAT_LABELS
    from unittest.mock import Mock
    for mode in ("sleep","steps","sport","score"):
        dash=win.dashboard
        heat=dash.heat
        adj.set_value(adj.get_upper()-adj.get_page_size())
        dash.heat_buttons[mode].clicked()
        yield
        assert heat.mode==mode and dash.heat_mode==mode and dash.heat is heat
        assert dash.heat_help.get_visible()==(mode=="score")
        assert sum(b.get_active() for b in dash.heat_buttons.values())==1
        assert adj.get_value()>0 or adj.get_upper()<=adj.get_page_size()+1
        assert heat.get_allocated_width()>width*.88
        for tag in dash.heat_buttons.values():
            assert tag.get_allocated_width()>40 and tag.get_mapped()
        out=os.getenv("HEAT_TEST_DIR")
        if out:
            pix=win.get_pixbuf()
            pos=heat.get_parent().translate_coordinates(win,0,0)
            assert pos[1]>=0
            pix.new_subpixbuf(0,pos[1],pix.get_width(),min(pix.get_height()-pos[1],heat.get_parent().get_allocated_height())).savev(
                str(Path(out)/f"{width}-{mode}.png"),"png",[],[])
        x,y,sz=heat.geometry()
        for (c,r),d in heat.days.items():
            tip=Mock()
            px,py=x+(c+.4)*sz,y+(r+.4)*sz
            ok=heat.tooltip(heat,px,py,False,tip)
            assert ok==(d<=today)
            if ok:
                tip.set_text.assert_called_once_with(f"{d}   {heat_text(mode,heat.values[d])}")
            else:
                assert not heat.clicked(heat,SimpleNamespace(button=1,x=px,y=py))
        day=date(2026,4,25+list(HEAT_LABELS).index(mode))
        c,r=next(k for k,v in heat.days.items() if v==day)
        assert heat.clicked(heat,SimpleNamespace(button=1,x=x+(c+.3)*sz,y=y+(r+.3)*sz))
        assert dash.display_day==day and dash.heat.mode==mode
        yield
        assert adj.get_value()==0
    print("HEAT TABS PASS",flush=True)
    heat=win.dashboard.heat
    x,y,sz=heat.geometry()
    day=date(2026,4,28)
    c,r=next(k for k,v in heat.days.items() if v==day)
    assert heat.clicked(heat,SimpleNamespace(button=1,x=x+(c+.3)*sz,y=y+(r+.3)*sz))
    assert win.tabs.get_current_page()==0 and win.dashboard.display_day==day
    yield
    yield
    snap("past")
    check_scroll(win.dashboard,"past")
    assert win.dashboard.get_vadjustment().get_value()==0
    win.refresh()
    assert win.dashboard.display_day==day
    win.dashboard.go(day+timedelta(days=1))
    assert win.dashboard.display_day==date(2026,4,29)
    win.dashboard.go(today)
    assert win.dashboard.display_day==today
    win.dashboard.open_report(date(2026,7,14))
    assert win.reports.kind=="day" and win.reports.doc["start"]=="2026-07-14"
    yield
    snap("day")
    check_scroll(win.reports.scroll,"day")
    win.tabs.set_current_page(1)
    yield
    snap("sports")
    from sports_data import RUN_GREEN, sport_color
    choices=win.sports.filter
    assert win.sports.active[1]=="健身"
    run_index=next(i for i,item in enumerate(choices.get_model()) if item[0]=="户外跑步")
    choices.set_active(run_index)
    yield
    assert sport_color(choices.get_active_text())==RUN_GREEN
    assert any(getattr(w,"theme",None)=="running" for w in all_widgets(win.sports))
    snap("run")
    choices.set_active(0)
    yield
    assert len(win.sports.month_charts)==2
    assert all(len(c.records)==12 and any(len(parts)>1 for parts in c.segments) for c in win.sports.month_charts)
    win.sports.filter.set_active(1)
    assert all(len(parts)<=1 for parts in win.sports.month_charts[0].segments)
    win.sports.filter.set_active(0)
    yield
    assert win.sports.active and win.sports.active in win.sports.by_key
    first=win.sports.active
    win.sports.view.get_selection().select_path(1)
    assert first!=win.sports.active and win.sports.active in win.sports.by_key
    win.sports.analyze()
    yield
    assert win.reports.kind=="session"
    snap("session")
    check_scroll(win.reports.scroll,"session")
    win.reports.modes["week"].set_active(True)
    yield
    snap("week")
    check_scroll(win.reports.scroll,"week")
    win.reports.modes["month"].set_active(True)
    yield
    snap("month")
    chart=next(w for w in all_widgets(win.reports.scroll) if isinstance(w,dashboard.Series) and hasattr(w,"dates"))
    for trend in (w for w in all_widgets(win.reports.scroll) if isinstance(w,dashboard.Series)):
        gaps=[i for i,v in enumerate(trend.estimates) if v is not None]
        if trend.unit=="小时":
            assert gaps and "估算" in trend.reading(gaps[0]) and trend.records[gaps[0]][1] is None
        if trend.unit in ("步","千卡","分钟","分"):assert not gaps
    target=next(i for i,(_,value) in enumerate(chart.records) if value)
    x=2+(target+.5)*(chart.get_allocated_width()-4)/len(chart.records)
    chart.motion(chart,SimpleNamespace(x=x))
    yield
    assert chart.focus==target and chart.segments[target]
    snap("hover")
    chart.leave()
    assert chart.focus is None
    chart.open_day(chart, SimpleNamespace(x=4,button=1))
    assert win.tabs.get_current_page()==0 and win.dashboard.display_day==chart.dates[0]
    win.tabs.set_current_page(2)
    yield
    check_scroll(win.reports.scroll,"month")
    win.reports.toggle_week()
    win.reports.modes["week"].set_active(True)
    assert win.reports.period=="week"
    yield
    win.reports.toggle_week()
    assert win.reports.period=="rolling"
    for idx,tabname in ((1,"sleep"),(2,"weight")):
        panel=win.trends[idx]
        win.tabs.set_current_page(idx+2)
        yield
        yield
        snap(tabname)
        positions=[i for i,(_,value) in enumerate(panel.plot.data) if value is not None]
        if idx==1:assert len(panel.plot.data)==14
        else:assert len(positions)==26 and len(panel.plot.data)>26
        assert "虚线" in panel.caption.get_text()
        n=len(panel.all_points)
        panel.sliders["缩放"].set_value(n-6)
        assert len(panel.plot.data)==7
        bounds=panel.plot.bounds
        panel.sliders["平移"].set_value(1)
        assert len(panel.plot.data)==7 and panel.plot.data==panel.all_points[:7] and panel.plot.bounds==bounds
        panel.sliders["平移"].set_value(n-6)
        assert panel.plot.data==panel.all_points[-7:]
        panel.reset()
        assert all(stamp[:10]<=str(today) for stamp,v in panel.all_points)
        assert any(v is not None for _,v in panel.plot.data)
        _,_,_,left,step=panel.plot.geometry()
        target=positions[2]
        assert panel.plot.pressed(panel.plot,SimpleNamespace(button=1,x=left+step*target))
        model,it=panel.view.get_selection().get_selected()
        assert model[it][0]==panel.plot.data[target][0]
        gap=next(i for i,v in enumerate(panel.plot.fitted) if v is not None)
        tip=Mock()
        panel.plot.tooltip(panel.plot,left+step*gap,0,False,tip)
        assert "估算" in tip.set_text.call_args.args[0] and "不计入统计" in tip.set_text.call_args.args[0]
        assert not panel.plot.pressed(panel.plot,SimpleNamespace(button=1,x=left+step*gap))
        assert panel.plot.selected==target and panel.plot.data[gap][1] is None
        if idx==1:
            panel.fields.set_active(2)
            assert panel.metric=="睡眠评分" and panel.plot.data[-1][1] is not None
            panel.shift(-1)
            assert panel.end==28
            panel.reset()
            assert panel.end==42
            panel.view.get_selection().select_path(41)
            assert panel.plot.selected is not None and panel.start==0
        else:
            assert panel.period.get_active_id()=="all"
            panel.period.set_active_id("10")
            for expected in (10,10,6):
                assert sum(v is not None for _,v in panel.plot.data)==expected
                panel.shift(-1)
            panel.shift(1)
            assert sum(v is not None for _,v in panel.plot.data)==10
            panel.period.set_active_id("all")
            assert len(panel.tiles)==16 and len(panel.checks)==15
            panel.checks["脂肪率"].set_active(True)
            panel.checks["骨骼肌量"].set_active(True)
            assert set(panel.plot.layers)=={"脂肪率","骨骼肌量"}
            tip=Mock()
            panel.plot.tooltip(panel.plot,left+step*2,0,False,tip)
            assert "骨骼肌量" in tip.set_text.call_args.args[0] and "估算" in tip.set_text.call_args.args[0]
            yield
            snap("overlay")
            panel.checks["脂肪率"].set_active(False)
            panel.checks["骨骼肌量"].set_active(False)
            assert not panel.plot.layers
            panel.fields.set_active(1)
            yield
            assert panel.metric=="脂肪率" and sum(v is not None for _,v in panel.plot.data)==26
            panel.select(panel.plot.data[-1])
            assert panel.plot.selected==len(panel.plot.data)-1
            panel.fields.set_active(2)
            assert panel.metric=="骨骼肌量" and panel.plot.selected==len(panel.plot.data)-1
            panel.fields.set_active(4)
            assert not panel.plot.data
            panel.fields.set_active(0)
    import health_notes
    health_notes.pressure(root,today,"08:22","115","74","67",now=TestTime.now(app.TZ))
    analysis_view.save_journal(today,"",4,"",{"早餐":"400","午餐":"500","晚餐":"600"})
    assert library.js(analysis_view.journal_path(today))["摄入_千卡"]==1500
    assert len(health_notes.readings(root,2026,today))==1
    rows[-1]["健康监测"]={"心率":{"读取状态":"有记录","指标":{"最低心率":65,"最高心率":115,"静息心率":66}},
        "情绪":{"读取状态":"确认无数据","指标":{}},"血氧饱和度":{"读取状态":"有记录","指标":{"平均血氧":98,"最低血氧":96,"最高血氧":99}}}
    app.output(root/"2026/核对结果/每日索引.json",rows)
    win.dashboard.go(today)
    yield
    assert any("115/74" in w.get_text() for w in all_widgets(win.dashboard) if isinstance(w,Gtk.Label))
    snap("vitals")
    win.reports.modes["month"].set_active(True)
    win.reports.set_day(today)
    win.tabs.set_current_page(2)
    yield
    assert any(w.get_text()=="静息心率" for w in all_widgets(win.reports.scroll) if isinstance(w,Gtk.Label))
    history=win.trends[2]
    original=list(history.rows)
    prior=("2025-12-20 10:00","60","sample",*(["—"]*15))
    future=("2027-01-01 11:00","70","sample",*(["—"]*15))
    history.load(original,original+[prior,future])
    assert history.plot.data[0][0]==prior[0] and history.plot.data[-1][0]!=future[0]
    history.period.set_active_id("0")
    assert history.plot.data[0][0]!=prior[0]
    history.period.set_active_id("all")
    history.load(original)
    win.dashboard.go(today)
    # Open each native dialog in the isolated UI and exit without any live I/O.
    # Offscreen windows cannot be transient parents on the Broadway backend.
    real_dialog=Gtk.Dialog
    class LocalDialog(real_dialog):
        def __init__(self,*a,**kw):
            kw.pop('transient_for',None)
            super().__init__(*a,**kw)
    Gtk.Dialog=LocalDialog
    for launch in (win.ask_device,win.reports.edit_day,lambda:win.reports.edit_pressure(today)):
        found=[]
        def close():
            for dlg in Gtk.Window.list_toplevels():
                if isinstance(dlg,Gtk.Dialog):
                    found.append(True)
                    dlg.response(Gtk.ResponseType.CANCEL)
            return False
        GLib.timeout_add(100,close)
        launch()
        assert found
    Gtk.Dialog=real_dialog
    win.zoom(3)
    win.tabs.set_current_page(0)
    win.dashboard.get_vadjustment().set_value(0)
    yield
    yield
    snap("zoom")
    win.year.set_active_id("2027")
    yield
    assert not win.reports.doc.get("through")
    assert win.dashboard.display_day==date(2027,1,1)
    assert not win.dashboard.heat.values
    win.year.set_active_id("2026")
    yield
    assert win.dashboard.display_day.year==2026
    global passed
    passed=True
    print("PAGES PASS",flush=True)
    Gtk.main_quit()
passed=False
pg=pages()
def run():
    try:next(pg);return True
    except StopIteration:return False
    except Exception:
        import traceback
        traceback.print_exc()
        Gtk.main_quit()
        return False
GLib.timeout_add(310,run)
GLib.timeout_add_seconds(35,lambda:Gtk.main_quit())
Gtk.main()
if not passed:raise SystemExit(1)
