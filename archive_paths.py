"""Data lives outside the checkout. No account names or machine paths in source."""
import os
from pathlib import Path

SOURCE=Path(__file__).resolve().parent


def archive_directory():
    explicit=os.environ.get("HEALTH_ARCHIVE_HOME")
    if explicit:
        folder=Path(explicit).expanduser()
        if not folder.is_absolute():
            raise ValueError("HEALTH_ARCHIVE_HOME 需要绝对路径。")
    elif (SOURCE/".use-parent-archive").is_file():
        # A local-only marker keeps the original installation's storage layout.
        folder=SOURCE.parent
    else:
        base=Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share")
        folder=base/"health-archive"
    target=folder.resolve()
    if target.is_relative_to(SOURCE) or target in (Path.home(),Path("/")):
        raise ValueError("请选择源码目录以外的专用档案目录。")
    return target


ROOT=archive_directory()


def prepare(root):
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if root.stat().st_uid!=os.getuid() or root.stat().st_mode & 0o077:
        raise PermissionError("请使用仅当前用户可访问的专用档案目录（权限 700）。")
    incoming=root/"待导入"
    if incoming.is_symlink():
        raise ValueError("待导入目录不能是符号链接。")
    incoming.mkdir(mode=0o700,exist_ok=True)
