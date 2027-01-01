#!/usr/bin/python3
"""GTK viewer and manual capture tool, local to this account."""
import os
import sys
import subprocess
import threading
from pathlib import Path
from datetime import date, datetime, timedelta
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GdkPixbuf","2.0")
from gi.repository import Gtk, GLib, Gio, Gdk, Pango, GdkPixbuf
from archive_paths import prepare
from library import ROOT, TZ, records, js
from device import Paused, exclusive, paired, channel, wireless_target
from syncplan import Plan,pending_reviews
from 核对 import build, output
from analysis_view import Reports
from trends import TrendTab
from glass import backdrop, tab_mark
from body_scale import UNITS
from dashboard import Dashboard, Sports, font_css, BLUE, VIOLET, AMBER, TEAL

os.umask(0o077)
HERE = Path(__file__).resolve().parent
FIELDS = [
    ("运动", ["开始时间", "运动项目", "时长", "距离 / 次数 / 消耗", "列表附加指标"]),
    ("睡眠", ["日期", "记录情况", "总时长", "夜间睡眠", "评分", "入睡", "醒来",
             "深睡", "浅睡", "快速眼动", "心率（次/分）", "清醒次数"]),
    ("称重", ["测量时间", "体重（公斤）", "测量原文"]+
             [k+(f"（{unit}）" if unit else "") for k,unit in UNITS.items()]+["身体类型（设备分类）"]),
    ("导出文件", ["接收日期", "文件名", "文件大小（字节）"]),
]


def label(text, name=""):
    w = Gtk.Label(label=text, xalign=0)
    if name:
        w.set_name(name)
    w.set_line_wrap(True)
    return w


def button(text, handler):
    w = Gtk.Button(label=text)
    w.connect("clicked", handler)
    return w


def sync_summary(root):
    progress=root/".同步进度.json"
    if not progress.exists():
        return "本机档案  ·  点击日历查看当天图表  ·  F11 全屏"
    try:
        plan=js(progress)
        if plan.get("待完成起点"):
            return "手机数据尚未核对完  ·  点击「同步手机」可继续"
        if pending:=plan.get("区间断点"):
            return f'{pending["起始"]} 至 {pending["截止"]} 尚未核对完  ·  可在同步窗口继续'
        if plan.get("本次待复核"):
            return "有健康分项待复核  ·  请在同步窗口选择原日期范围继续"
        checks=pending_reviews(plan,datetime.now(TZ).date())
        if checks:return f"有 {len(checks)} 天的空值待手动复核  ·  日常同步不会反复读取"
        stamp=datetime.fromisoformat(plan["进度更新时间"]).astimezone(TZ)
        span=plan.get("最近同步范围")
        suffix=" 至 ".join(span) if span else "本机档案"
        return f"上次同步完成  {stamp:%Y-%m-%d %H:%M}   ·   {suffix}"
    except (KeyError,ValueError,OSError,TypeError,AttributeError):
        return "无法读取同步进度，请检查本机档案"


class SyncRange(Gtk.Box):
    __gtype_name__="LocalArchiveSyncRange"
    """Preview the same filtered dates that the worker will read under lock."""
    def __init__(self,root,today,confirm):
        super().__init__(orientation=Gtk.Orientation.VERTICAL,spacing=9)
        self.root,self.today,self.confirm=root,today,confirm
        self.mode=Gtk.ComboBoxText()
        preview=Plan(root,today)
        pending=preview.doc.get("区间断点",{})
        for title in ("自动补齐到今天","最近 14 天","自选日期范围"):
            self.mode.append_text(title)
        reviews=preview.reviews()
        if reviews:self.mode.append_text(f"仅复核待确认项（{len(reviews)} 天）")
        self.mode.set_active(2 if pending else 0)
        self.pack_start(self.mode,False,False,0)
        self.period=Gtk.Box(spacing=10)
        self.buttons=[]
        for title,initial in (("从",pending.get("起始",str(today-timedelta(days=13)))),
                              ("至",pending.get("截止",str(today)))):
            btn=button(initial,self.open_calendar)
            self.period.pack_start(label(title),False,False,0)
            self.period.pack_start(btn,True,True,0)
            self.buttons.append(btn)
        self.period.show_all()
        self.period.set_no_show_all(True)
        self.pack_start(self.period,False,False,0)
        self.force=Gtk.CheckButton(label="重新核对已完成日期（手表晚传或补录后使用）")
        self.force.set_no_show_all(True)
        self.pack_start(self.force,False,False,0)
        self.text=label("","summary")
        self.pack_start(self.text,False,False,0)
        if reviews:
            names="、".join(sorted(set().union(*reviews.values())))
            self.pack_start(label(f"{names}有 {len(reviews)} 天待手动复核，最近一天为 {max(reviews)}。\n自动同步会跳过这些空值，选「仅复核待确认项」可重读。","tip"),False,False,0)
        self.mode.connect("changed",self.update)
        self.force.connect("toggled",self.update)
        self.update()

    def open_calendar(self,btn):
        value=date.fromisoformat(btn.get_label())
        pop=Gtk.Popover.new(btn)
        box=Gtk.Box(orientation=Gtk.Orientation.VERTICAL,spacing=8,border_width=10)
        cal=Gtk.Calendar()
        cal.select_month(value.month-1,value.year)
        cal.select_day(value.day)
        def choose(*_):
            y,m,d=cal.get_date()
            if d:
                btn.set_label(str(date(y,m+1,d)))
                self.update()
                pop.popdown()
        cal.connect("day-selected-double-click",choose)
        box.add(cal)
        box.add(button("选定日期",choose))
        pop.add(box)
        pop.connect("closed",lambda p:p.destroy())
        pop.show_all()
        pop.popup()

    def update(self,*_):
        choice=self.mode.get_active()
        self.period.set_visible(choice==2)
        self.force.set_visible(choice in (1,2))
        self.options={"force":choice in (1,2) and self.force.get_active()}
        self.plan=None
        try:
            if choice==3:
                self.options["reviews_only"]=True
            elif choice:
                start,end=[date.fromisoformat(b.get_label()) for b in self.buttons]
                if choice==1:
                    start,end=self.today-timedelta(days=13),self.today
                self.options.update(start=start,end=end)
            self.plan=Plan(self.root,self.today,**self.options)
            self.text.set_text(self.plan.describe())
        except (ValueError,OSError,KeyError) as exc:
            self.text.set_text(str(exc) if isinstance(exc,ValueError) else "无法读取同步进度")
        self.confirm.set_sensitive(self.plan is not None)
        message="开始同步"
        if self.plan and not self.plan.days:
            message="仅余待手动复核项，关闭" if self.plan.held else "已全部完成，关闭"
        self.confirm.set_label(message)


class Archive(Gtk.Window):
    __gtype_name__ = "HealthLocalArchive"
    def __init__(self):
        prepare(ROOT)
        super().__init__(title="运动健康档案")
        self.set_name("main")
        self.set_default_size(1250, 835)
        self.set_icon_from_file(str(HERE / "健康档案.svg"))
        self.connect("delete-event", self.close_requested)
        self.connect("destroy", lambda *_: Gtk.main_quit() if Gtk.main_level() else None)
        self.busy = False
        self.stop = threading.Event()
        css = Gtk.CssProvider()
        css.load_from_path(str(HERE/"glass.css"))
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, 600)
        self.font_provider=Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(),self.font_provider,650)
        try:
            self.font_size=int(js(ROOT/".显示设置.json")["字号"])
        except (OSError,ValueError,KeyError,TypeError):
            self.font_size=18
        self.zoom(0)
        self.connect("size-allocate",self.responsive)
        self.connect("key-press-event",self.full_screen_key)
        shell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,name="shell")
        shell.connect("draw",backdrop)
        self.add(shell)
        banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12, name="banner")
        shell.pack_start(banner, False, False, 0)
        mark=Gtk.Image.new_from_pixbuf(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(HERE/"健康档案.svg"),42,42,True))
        banner.pack_start(mark,False,False,0)
        title = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        brand=label("运动健康档案", "brand")
        brand.set_line_wrap(False)
        title.set_valign(Gtk.Align.CENTER)
        title.pack_start(brand, False, False, 0)
        banner.pack_start(title, False, False, 0)
        self.usb = label("正在检查文件归档服务…", "tagline")
        base = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7, name="base")
        shell.pack_start(base, True, True, 0)
        self.notice=Gtk.Box(spacing=12)
        self.notice.set_no_show_all(True)
        self.notice_title=label("","sync-heading")
        self.notice_text=label("")
        self.notice_text.set_max_width_chars(70)
        self.retry=button("重试同步",self.ask_device)
        self.dismiss=button("关闭",lambda *_:self.notice.hide())
        for item in (self.notice_title,self.notice_text,self.retry,self.dismiss):
            self.notice.pack_start(item,item is self.notice_text,item is self.notice_text,0)
        base.pack_start(self.notice,False,False,0)
        bar = Gtk.Box(spacing=10)
        banner.pack_start(bar, True, True, 0)
        self.year = Gtk.ComboBoxText()
        years = sorted({p.name for p in ROOT.iterdir() if p.name.isdecimal() and
                        len(p.name)==4 and p.is_dir()} | {str(datetime.now(TZ).year)}, reverse=True)
        for year in years:
            self.year.append(year, year + " 年")
        self.calendar_day=datetime.now(TZ).date()
        self.year.set_active_id(str(self.calendar_day.year))
        self.year.connect("changed", self.refresh)
        bar.pack_start(self.year, False, False, 0)
        bar.pack_start(button("刷新", self.refresh), False, False, 0)
        bar.pack_start(button("A−",lambda *_:self.zoom(-1)), False, False, 0)
        bar.pack_start(button("A＋",lambda *_:self.zoom(1)), False, False, 0)
        bar.pack_start(button("档案", lambda *_: self.open_path(ROOT)), False, False, 0)
        bar.pack_start(button("说明", lambda *_: self.open_path(ROOT/"使用说明.md" if (ROOT/"使用说明.md").is_file() else HERE/"README.md")), False, False, 0)
        self.sync = button("同步手机", self.ask_device)
        self.sync.set_name("primary")
        self.local = button("导入文件", self.import_files)
        self.cancel = button("停止", lambda *_: self.stop.set())
        self.cancel.set_sensitive(False)
        for item in [self.sync,self.cancel,self.local]:
            bar.pack_end(item, False, False, 0)
        self.summary = label("", "summary")
        self.tabs, self.tables, self.titles = Gtk.Notebook(), [], []
        self.trends={}
        base.pack_start(self.tabs, True, True, 0)
        for idx, (name, columns) in enumerate(FIELDS):
            model = Gtk.ListStore(*([str]*len(columns)))
            view = Gtk.TreeView(model=model)
            view.set_grid_lines(Gtk.TreeViewGridLines.HORIZONTAL)
            for n, col in enumerate(columns):
                renderer = Gtk.CellRendererText(xpad=12, ypad=9)
                if n>0:
                    renderer.set_property("foreground", [BLUE,VIOLET,AMBER,TEAL][idx])
                    renderer.set_property("weight",Pango.Weight.BOLD)
                if col in ("列表附加指标","文件名"):
                    renderer.set_property("ellipsize",Pango.EllipsizeMode.END)
                c = Gtk.TreeViewColumn(col, renderer, text=n)
                c.set_resizable(True)
                if n == 0:
                    c.set_sort_column_id(0)
                if col in ("列表附加指标","测量原文","文件名"):
                    c.set_expand(True)
                    c.set_min_width(170)
                if idx==2:
                    c.set_visible(n in (0,1,3,4,5))
                    c.set_expand(n>0)
                view.append_column(c)
            view.connect("row-activated", self.details, idx)
            panel = Gtk.ScrolledWindow()
            panel.add(view)
            self.tables.append(model)
            title = Gtk.Label(label=name)
            self.titles.append(title)
            if idx==0:
                self.sports=Sports(self,panel)
                panel=self.sports
            elif idx in (1,2):
                panel=TrendTab(panel,weight=idx==2)
                self.trends[idx]=panel
            self.tabs.append_page(panel, tab_mark(title,(1,3,4,5)[idx]))
        self.hint = label("", "tip")
        self.status = label(sync_summary(ROOT), "tip")
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        foot=Gtk.Box(spacing=10,name="footer")
        foot.set_border_width(4)
        foot.pack_start(self.status,True,True,0)
        foot.pack_end(self.usb,False,False,0)
        base.pack_end(foot,False,False,0)
        self.reports=Reports(self)
        self.tabs.insert_page(self.reports,tab_mark(Gtk.Label(label="状态分析"),2),1)
        self.dashboard=Dashboard(self)
        self.tabs.prepend_page(self.dashboard,tab_mark(Gtk.Label(label="今日"),0))
        self.dashboard.show_all()
        self.reports.show_all()
        self.tabs.set_current_page(0)
        self.refresh()
        self.check_status()
        GLib.timeout_add_seconds(18, self.check_status)
        GLib.timeout_add_seconds(45,self.follow_calendar)

    def follow_calendar(self):
        current=datetime.now(TZ).date()
        if self.busy or self.calendar_day==current or self.reports.locked:
            return True
        previous,self.calendar_day=self.calendar_day,current
        if self.dashboard.follow_today and self.reports.kind!="session" and self.reports.anchor==previous:
            self.reports.anchor=current
        if self.dashboard.follow_today and (self.tabs.get_current_page()==0 or
                (self.reports.anchor==current and self.tabs.get_current_page()==2)):
            if str(current.year)!=self.year.get_active_id():
                if not self.year.set_active_id(str(current.year)):
                    self.year.prepend(str(current.year),f"{current.year} 年")
                    self.year.set_active_id(str(current.year))
            else:
                self.refresh()
        return True

    def zoom(self,delta):
        self.font_size=max(15,min(25,self.font_size+delta))
        self.responsive(self,self.get_allocation())
        if delta:
            output(ROOT/".显示设置.json",{"字号":self.font_size})

    def responsive(self,w,a):
        wide=max(0,min(15,round((a.width-1230)/90)))
        size=min(self.font_size+wide, max(19,int(a.width/65))) if a.width>100 else self.font_size
        controls=min(size,max(16,int(a.width/72))) if a.width>100 else size
        if getattr(self,"_scale",None)==(size,controls):
            return
        self._scale=size,controls
        if hasattr(self,"tabs"):
            for i in range(self.tabs.get_n_pages()):
                tab=self.tabs.get_tab_label(self.tabs.get_nth_page(i))
                tab.get_children()[0].set_size_request(controls+3,controls+3)
        bar=f"#report-bar button, #report-bar combobox, #report-bar #segment {{font-size:{controls}px;}}"
        self.font_provider.load_from_data((font_css(size)+bar).encode())

    def full_screen_key(self,w,event):
        if event.keyval in (Gdk.KEY_F11,Gdk.KEY_Escape):
            if self.get_window().get_state() & Gdk.WindowState.FULLSCREEN:
                self.unfullscreen()
            elif event.keyval==Gdk.KEY_F11:
                self.fullscreen()
            return True
        return False

    def open_path(self, p):
        try:
            Gio.AppInfo.launch_default_for_uri(p.as_uri(), None)
        except GLib.Error:
            self.status.set_text(f"请用文件管理器打开 {p}")

    def check_status(self):
        def check():
            try:
                active = subprocess.run(["systemctl","--user","is-active","--quiet",
                                         "huawei-health-archive.service"], timeout=4,
                                        capture_output=True).returncode == 0
                mount = paired()
                usb = "文件传输已连接" if mount else "等待文件传输"
                info = ("文件归档已启用" if active else "文件归档未运行") + "  ·  " + usb
            except (OSError, subprocess.SubprocessError):
                info = "请检查文件归档服务"
            GLib.idle_add(self.usb.set_text, info)
        threading.Thread(target=check, daemon=True).start()
        return True

    def refresh(self, *_):
        year = self.year.get_active_id()
        rows, bad = records(ROOT, year)
        for i, model in enumerate(self.tables):
            model.clear()
            for row in rows[i]:
                model.append([str(x) for x in row])
            self.titles[i].set_text(f"{FIELDS[i][0]}   {len(rows[i])}")
        kinds = [row[1] for row in rows[1]]
        full = kinds.count('夜间睡眠') + kinds.count('有分期未评分')
        self.summary.set_text(f"运动 {len(rows[0])} 次      夜间睡眠 {full} 天"
                              f"      仅小睡 {kinds.count('仅小睡')} 天      称重 {len(rows[2])} 次")
        msg = (f"睡眠已检查 {len(kinds)} 天，其中 {sum(r[4]!='—' for r in rows[1])} 天有评分，"
               f"{kinds.count('未显示')} 天未显示时长。双击表格行查看详情。")
        if bad:
            msg += f" 有 {len(bad)} 份档案未能识别，请核对原件。"
        self.hint.set_text(msg)
        if hasattr(self,"sports"):
            self.sports.load(rows[0])
            self.trends[1].load(rows[1])
            history=list(rows[2])
            for folder in ROOT.glob("[0-9][0-9][0-9][0-9]"):
                if folder.name!=year and folder.is_dir() and not folder.is_symlink():
                    previous,issues=records(ROOT,folder.name,weights_only=True)
                    history.extend(previous[2])
                    bad.extend(issues)
            self.trends[2].load(rows[2],sorted(history,reverse=True))
            self.dashboard.render(int(year))
            self.status.set_tooltip_text(msg)
        if hasattr(self,"reports"):
            self.reports.refresh()

    def details(self, view, path, column, idx):
        values = list(view.get_model()[path])
        info = "\n".join(f"{k}    {v}" for k,v in zip(FIELDS[idx][1],values))
        year = self.year.get_active_id()
        if idx == 2:
            info = "\n".join(f"{k}    {v}" for k,v in zip(FIELDS[2][1],values)
                             if k!="测量原文" and v!="—")
            info += "\n\n列表原文\n"+values[2]
            if any(v!="—" for v in values[3:]):
                info += "\n\n体成分为设备估计值。每条数据独立保存，不计入每日表现分。"
        if idx == 1:
            folder = ROOT / year / "日常记录" / "睡眠"
            try:
                f = max(folder.glob(values[0]+"*.json"),key=lambda p:p.stat().st_mtime_ns)
                doc = js(f)
                info += "\n\n页面原文    " + doc["读取时间"] + "\n\n" + "\n".join(doc["页面文本"])
            except (KeyError, OSError, ValueError, TypeError):
                info += "\n页面原文不可用。"
        if idx == 0:
            folder = ROOT / year / "运动记录"
            for f in sorted(folder.glob("*.json")):
                try:
                    obj = js(f)
                    for rec in obj if isinstance(obj,list) else [obj]:
                        if (rec["时间"][:16].replace("T"," ")==values[0] and rec["项目"]==values[1]):
                            info += "\n\n列表原文\n" + rec.get("原文", "—")
                            break
                    else:
                        continue
                    break
                except (OSError, KeyError, ValueError, TypeError):
                    continue
            try:
                stamp = datetime.strptime(values[0],"%Y-%m-%d %H:%M")
                detail = ROOT/year/"运动详情"/f"{stamp:%F_%H%M}.json"
                if detail.exists():
                    obj = js(detail)
                    if obj["项目"] == values[1] and obj["时间"][:16].replace("T"," ") == values[0]:
                        info += "\n\n详情页原文\n" + "\n".join(obj["页面文本"])
                else:
                    info += "\n\n当前保留了列表摘要，尚无单次详情。"
            except (OSError, KeyError, ValueError, TypeError):
                info += "\n\n详情原件暂时不可用。"
        if idx == 3:
            info += "\n\n归档位置\n" + str(ROOT/year/"原始数据"/values[0])
        win = Gtk.Dialog(title=FIELDS[idx][0]+"详情", transient_for=self, modal=True)
        win.add_button("关闭", Gtk.ResponseType.CLOSE)
        if idx==0:
            win.add_button("查看单次分析",Gtk.ResponseType.OK)
        win.set_default_size(550, 470)
        scroll = Gtk.ScrolledWindow()
        body = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                            top_margin=16, left_margin=20, right_margin=20, bottom_margin=16)
        body.get_buffer().set_text(info)
        scroll.add(body)
        win.get_content_area().pack_start(scroll,True,True,0)
        win.show_all()
        response=win.run()
        win.destroy()
        if idx==0 and response==Gtk.ResponseType.OK:
            self.reports.select_workout(values[0],values[1])

    def ask_device(self, *_):
        today = datetime.now(TZ).date()
        try:
            plan = Plan(ROOT,today)
        except (ValueError,KeyError,OSError):
            self.status.set_text("请检查电脑日期或同步进度文件。原始档案不受影响。")
            return
        d = Gtk.Dialog(title="同步手机",transient_for=self, modal=True)
        body = d.get_content_area()
        body.set_spacing(12)
        body.set_border_width(20)
        d.add_button("取消",Gtk.ResponseType.CANCEL)
        confirm=d.add_button("开始同步",Gtk.ResponseType.OK)
        selection=SyncRange(ROOT,today,confirm)
        body.pack_start(selection,False,False,0)
        body.pack_start(label("请先解锁手机并同步手表和体脂秤。开始后助手会尝试打开运动健康。\n请停在「今日」页，读取中切换应用或锁屏会暂停。"),False,False,0)
        mode = Gtk.ComboBoxText()
        mode.append_text("数据线  ·  需要已授权的 USB 调试")
        mode.append_text("无线调试  ·  仅限可信的同一局域网")
        mode.set_active(0)
        body.pack_start(mode,False,False,0)
        addr = Gtk.Entry(placeholder_text="填写手机无线调试页的 IP:端口")
        addr.set_no_show_all(True)
        body.pack_start(addr,False,False,0)
        mode.connect("changed",lambda m:addr.set_visible(m.get_active()==1))
        details = Gtk.CheckButton(label="补充新运动的单次详情，已保存的会跳过")
        details.set_active(True)
        body.pack_start(details,False,False,0)
        body.pack_start(label("历史日确认无数据也算核对完成。读取失败仅补缺项，今天仍可更新。","tip"),False,False,0)
        d.show_all()
        response = d.run()
        address = addr.get_text().strip()
        wifi, include = mode.get_active()==1,details.get_active()
        plan,options=selection.plan,selection.options
        d.destroy()
        if response == Gtk.ResponseType.OK and plan:
            if not plan.days:
                self.sync_notice("ok",plan.describe()+"，无需连接手机。")
                return
            if wifi:
                try:
                    address = wireless_target(address)
                except Paused as exc:
                    self.status.set_text(str(exc))
                    return
            self.start(True,address if wifi else "",include=include,**options)

    def import_files(self, *_):
        if not any((ROOT/"待导入").iterdir()):
            self.open_path(ROOT/"待导入")
            self.status.set_text("请把下载的副本放入已打开的「待导入」文件夹，然后再次点击归档。")
            return
        self.start(False)

    def sync_notice(self, state, msg):
        self.notice.set_name("sync-"+state)
        self.notice_title.set_text({"progress":"同步中","ok":"同步完成","warn":"同步未完成"}[state])
        self.notice_text.set_text(msg)
        self.notice_title.show()
        self.notice_text.show()
        self.retry.set_visible(state=="warn")
        self.dismiss.set_visible(state!="progress")
        self.notice.show()
        self.status.set_text(msg)
        return False

    def start(self, phone, address="", review=0, include=True, **options):
        if self.busy:
            return
        self.busy = True
        self.stop.clear()
        self.cancel.set_sensitive(phone)
        self.sync.set_sensitive(False)
        self.local.set_sensitive(False)
        if phone:
            self.sync_notice("progress","正在检查已授权手机…")
        else:
            self.notice.hide()
            self.status.set_text("正在校验并复制待导入文件…")
        def task():
            completed=False
            try:
                if phone:
                    progress=lambda s:GLib.idle_add(self.sync_notice,"progress",s)
                    with exclusive():
                        plan=Plan(ROOT,datetime.now(TZ).date(),review,**options)
                        if not plan.days:
                            msg=plan.describe()+"，无需连接手机。"
                        else:
                            with channel(self.stop,progress,address,plan=plan) as device:
                                try:
                                    msg = device.sync(include)
                                finally:
                                    for year in sorted({day.year for day in plan.days}):
                                        build(year)
                    completed=True
                else:
                    p = subprocess.run(["/usr/bin/python3","-B","-E","-s","-X","utf8",str(HERE/"归档.py"),"--local"],
                                       text=True, capture_output=True)
                    msg = p.stdout.strip() or "本地文件导入未完成，请检查磁盘空间和文件。"
            except Paused as exc:
                msg = str(exc)
            except Exception:
                msg = "读取中断。已保存的文件仍可查看，请检查手机连接、文件内容和磁盘空间。"
            GLib.idle_add(self.finish,msg,phone,completed)
        threading.Thread(target=task,daemon=True).start()

    def finish(self, msg, phone=False, completed=False):
        self.busy = False
        self.local.set_sensitive(True)
        self.sync.set_sensitive(True)
        self.cancel.set_sensitive(False)
        self.status.set_text(msg)
        self.refresh()
        if phone:
            self.sync_notice("ok" if completed else "warn",msg)

    def close_requested(self, *_):
        if self.busy:
            self.stop.set()
            self.status.set_text("正在结束本次操作，待当前文件写入完成后再关闭。")
        return self.busy


if __name__ == "__main__":
    GLib.set_prgname("huawei-health-local")
    window = Archive()
    if "--maximized" in sys.argv:
        window.maximize()
    window.show_all()
    if "--self-test" in sys.argv:
        def verify():
            window.year.set_active_id("2027")
            window.year.set_active_id("2026")
            for k in ("day","month","session","week"):
                window.reports.modes[k].set_active(True)
                print(k,len(window.reports.doc.get("sections",[])),flush=True)
            print("GTK rows", [len(t) for t in window.tables],flush=True)
            Gtk.main_quit()
            return False
        GLib.timeout_add(450, verify)
    Gtk.main()
