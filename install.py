#!/usr/bin/python3
"""Optional local launchers and explicit registration of one authorized phone."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
from archive_paths import ROOT, SOURCE, prepare
import device


def register(root,name,text):
    dest=root/name
    if dest.is_symlink():raise ValueError("登记文件不能是链接。")
    if dest.exists():
        if dest.read_text(encoding="utf-8").strip()==text.strip():return
        raise ValueError("已有设备登记，未覆盖。请先核对原设备和档案目录。")
    with tempfile.NamedTemporaryFile("w",encoding="utf-8",dir=root) as tmp:
        tmp.write(text+"\n")
        tmp.flush()
        os.fsync(tmp.fileno())
        os.link(tmp.name,dest)


def pair_usb(root):
    digest=device.device_digest(device.connected_device())
    path=root/".调试设备.json"
    if not path.is_symlink() and path.is_file():
        if json.loads(path.read_text(encoding="utf-8")).get("设备摘要")==digest:return
    register(root,path.name,json.dumps({"设备摘要":digest},ensure_ascii=False))


def pair_files(root):
    targets=[d for d in device.MOUNTS.glob("mtp:*") if not d.is_symlink() and d.is_dir()]
    if len(targets)!=1:raise ValueError("请只挂载一部手机，选传输文件，并在文件管理器中打开它。")
    folder=targets[0]
    for part in ("我的手机","Download","健康导出"):
        folder=folder/part
        if folder.is_symlink() or not folder.is_dir():
            raise ValueError("请在手机内部存储创建 Download/健康导出 文件夹。")
    register(root,".设备指纹",hashlib.sha256(os.fsencode(targets[0].name)).hexdigest())


def safe_path(value):
    path=str(value)
    if any(c in path for c in '\r\n"\\%$'+chr(96)):
        raise ValueError("启动项路径含不支持的特殊字符，请换用简单路径。")
    return path


def publish(path,text):
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    if path.is_symlink():raise ValueError("启动项不能是链接。")
    with tempfile.TemporaryDirectory(dir=path.parent) as d:
        tmp=Path(d)/path.name
        tmp.write_text(text,encoding="utf-8")
        os.chmod(tmp,0o600)
        os.replace(tmp,path)


def desktop():
    base=Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share")
    source=safe_path(SOURCE)
    env=f'"HEALTH_ARCHIVE_HOME={safe_path(ROOT)}"'
    if device.HDC:
        env+=f' "HEALTH_HDC={safe_path(device.HDC)}"'
    publish(base/"applications/huawei-health-local.desktop",f"""[Desktop Entry]
Type=Application
Name=运动健康档案
Comment=查看本机运动、睡眠、称重和健康趋势
Exec=/usr/bin/env {env} /usr/bin/python3 -B "{source}/助手.py" --maximized
Icon={source}/健康档案.svg
Terminal=false
StartupWMClass=huawei-health-local
Categories=Utility;
Keywords=运动;睡眠;体重;Health;
""")


def service():
    if not (ROOT/".设备指纹").is_file():raise ValueError("请先登记文件传输设备。")
    base=Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")
    publish(base/"systemd/user/huawei-health-archive.service",f"""[Unit]
Description=Local archive for exported health files
After=graphical-session.target

[Service]
Type=simple
Environment="HEALTH_ARCHIVE_HOME={safe_path(ROOT)}"
ExecStart=/usr/bin/python3 -B -E -s "{safe_path(SOURCE)}/归档.py" --watch
Restart=on-failure
RestartSec=20
UMask=0077
NoNewPrivileges=yes
RestrictAddressFamilies=AF_UNIX

[Install]
WantedBy=default.target
""")


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description="仅为当前用户配置。默认无操作。")
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--desktop",action="store_true",help="生成本地菜单入口")
    group.add_argument("--pair-usb",action="store_true",help="登记已授权的唯一 USB 调试设备")
    group.add_argument("--pair-files",action="store_true",help="登记已挂载的唯一文件传输设备")
    group.add_argument("--service",action="store_true",help="生成用户级归档服务文件，不自动启动")
    args=parser.parse_args()
    try:
        prepare(ROOT)
        if args.desktop:desktop()
        elif args.pair_usb:pair_usb(ROOT)
        elif args.pair_files:pair_files(ROOT)
        elif args.service:service()
    except (ValueError,device.Paused) as e:
        raise SystemExit(str(e)) from None
    except (OSError,subprocess.TimeoutExpired):
        raise SystemExit("操作未完成，请检查当前用户的文件权限及设备连接。") from None
    print("配置完成。")


if __name__=="__main__":main()
