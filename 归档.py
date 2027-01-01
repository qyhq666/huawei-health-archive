#!/usr/bin/python3
"""本地归档华为手机指定目录下的导出文件。不会修改手机，也不会解包。"""

import argparse
import fcntl
import hashlib
import os
from pathlib import Path
import signal
import stat
import tempfile
import time
from datetime import datetime
from zoneinfo import ZoneInfo


from archive_paths import ROOT as HOME, prepare
MOUNTS = Path("/run/user", str(os.getuid()), "gvfs")
ZONE = ZoneInfo("Asia/Shanghai")
TYPES = set("zip 7z gz tar json jsonl csv tsv txt xml fit gpx kml kmz tcx pdf xlsx "
            "jpg jpeg png heic heif webp bmp".split())


def folder(mounts, fingerprint):
    # 只匹配已登记手机，忽略其他挂载和同品牌设备。
    for device in mounts.glob("mtp:*"):
        if hashlib.sha256(os.fsencode(device.name)).hexdigest() != fingerprint:
            continue
        path = device
        for part in ("我的手机", "Download", "健康导出"):
            path /= part
            if path.is_symlink() or not path.is_dir():
                return None
        return path
    return None


def signature(path):
    info = path.lstat()
    if stat.S_ISREG(info.st_mode) and info.st_size:
        return info.st_size, info.st_mtime_ns
    return None


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def archive(source, expected, home, now):
    # 临时副本写完并校验后，才让文件出现在正式档案中。
    year = str(now.year)
    target = home / year / "原始数据" / now.date().isoformat()
    with tempfile.TemporaryDirectory(prefix=".正在归档-", dir=home) as tmp:
        stage = Path(tmp) / "copy"
        checksum = hashlib.sha256()
        with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW), "rb") as src:
            with stage.open("xb") as out:
                while block := src.read(1024 * 1024):
                    checksum.update(block)
                    out.write(block)
                out.flush()
                os.fsync(out.fileno())
        if signature(source) != expected or stage.stat().st_size != expected[0]:
            raise OSError("文件仍在传输")
        key = checksum.hexdigest()
        if digest(stage) != key:
            raise OSError("副本校验失败")
        # 不仅比较文件名。相同内容换名不重存，同名新内容保留两个版本。
        for old in home.glob(f"*/原始数据/*/*--{key[:16]}.*"):
            if not old.is_symlink() and old.is_file() and digest(old) == key:
                return False
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        stem = "".join(c if c.isprintable() else "_" for c in source.stem)[:54]
        suffix = source.suffix.lower()
        for n in range(10000):
            tag = f"-{n}" if n else ""
            dest = target / f"{stem}{tag}--{key[:16]}{suffix}"
            try:
                os.link(stage, dest)
                return True
            except FileExistsError:
                if not dest.is_symlink() and dest.is_file() and digest(dest) == key:
                    return False
        raise OSError("同名文件过多")


def scan(src, home, cache, now, settle=2):
    counts = dict(new=0, known=0, ignored=0, retry=0)
    current = {}
    waiting = {}
    for item in src.iterdir():
        try:
            if item.name.startswith(".") or item.suffix[1:].lower() not in TYPES:
                counts["ignored"] += 1
                continue
            sig = signature(item)
            if sig is None:
                counts["ignored"] += 1
            elif cache.get(item) == sig:
                current[item] = sig
                counts["known"] += 1
            else:
                waiting[item] = sig
        except OSError:
            counts["retry"] += 1
    if waiting:
        time.sleep(settle)
    for item, sig in waiting.items():
        try:
            if signature(item) != sig:
                counts["retry"] += 1
                continue
            added = archive(item, sig, home, now)
            current[item] = sig
            counts["new" if added else "known"] += 1
        except OSError:
            counts["retry"] += 1
    cache.clear()
    cache.update(current)
    return counts


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--watch", action="store_true", help="登录期间检测已登记的手机")
    options.add_argument("--local", action="store_true", help="仅归档本机待导入目录")
    args = parser.parse_args()
    prepare(HOME)
    fingerprint = None if args.local else (HOME / ".设备指纹").read_text().strip()
    if fingerprint is not None and len(fingerprint) != 64:
        raise SystemExit("请检查设备登记信息")
    cache = {}
    last = None
    def stop(*_):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop)
    with (HOME / ".归档锁").open("a") as lock:
        while True:
            now = datetime.now(ZONE)
            try:
                src = HOME / "待导入" if args.local else folder(MOUNTS, fingerprint)
                if src is None:
                    cache.clear()
                    status = "等待手机连接并选择传输文件，或检查 Download/健康导出 目录。"
                    result = 2
                else:
                    fcntl.flock(lock, fcntl.LOCK_EX)
                    try:
                        counts = scan(src, HOME, cache, now)
                    finally:
                        fcntl.flock(lock, fcntl.LOCK_UN)
                    status = ("新增 {new}，已有 {known}，跳过 {ignored}，"
                              "待重试 {retry}。").format(**counts)
                    result = 1 if counts["retry"] else 0
            except OSError as exc:
                cache.clear()
                status = f"暂时无法访问目录或文件（错误码 {exc.errno}），请检查连接和磁盘空间。"
                result = 1
            if status != last:
                print(now.strftime("%F %T"), status, flush=True)
                last = status
            if not args.watch:
                return result
            time.sleep(12 if cache else 6)


if __name__ == "__main__":
    raise SystemExit(main())
