"""本地桌面文件夹选择器。

浏览器出于安全原因不会把 ``<input type="file">`` 选择到的绝对目录交给
网页。这个应用本来就只监听回环地址，因此由本机 Flask 进程打开系统目录
选择窗口，既不用手抄路径，也不会上传照片。路由层仍会再次确认请求来自
loopback，避免远程页面触发桌面窗口。
"""
from __future__ import annotations

import threading
from pathlib import Path


class FolderPickerUnavailable(RuntimeError):
    """当前 Python/桌面会话无法显示原生目录选择窗口。"""


class FolderPickerBusy(RuntimeError):
    """已经有一个目录选择窗口等待用户操作。"""


_picker_lock = threading.Lock()


def pick_directory(initial_directory: Path | None = None) -> Path | None:
    """打开系统目录选择窗口；取消时返回 ``None``。

    Tkinter 随 Windows Python 一同提供，不需要再引入前端文件上传或额外
    桌面依赖。每次调用都在当前请求线程创建并销毁一个隐藏根窗口；全局锁
    防止快速连点产生多个系统对话框。
    """

    if not _picker_lock.acquire(blocking=False):
        raise FolderPickerBusy("已经打开了一个文件夹选择窗口")

    root = None
    try:
        try:
            import tkinter as tk
            from tkinter import filedialog
        except ImportError as exc:  # pragma: no cover - 取决于本机 Python 发行版
            raise FolderPickerUnavailable("当前 Python 环境没有图形目录选择组件") from exc

        options: dict[str, object] = {
            "title": "选择要翻阅的照片文件夹",
            "mustexist": True,
        }
        initial = _existing_directory(initial_directory)
        if initial is not None:
            options["initialdir"] = str(initial)

        try:
            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            root.update_idletasks()
            options["parent"] = root
            selected = filedialog.askdirectory(**options)
        except Exception as exc:  # TclError 在无桌面会话中才会出现
            raise FolderPickerUnavailable("当前桌面会话无法打开文件夹选择窗口") from exc

        if not selected:
            return None

        chosen = Path(selected).expanduser().resolve()
        if not chosen.is_dir():
            raise FolderPickerUnavailable("选择的文件夹已经不存在或不可访问")
        return chosen
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:  # pragma: no cover - 仅用于清理已经失效的 Tcl 窗口
                pass
        _picker_lock.release()


def _existing_directory(candidate: Path | None) -> Path | None:
    if candidate is None:
        return None
    try:
        path = Path(candidate).expanduser().resolve()
        return path if path.is_dir() else None
    except (OSError, RuntimeError):
        return None
