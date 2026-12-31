"""Reveal verified production files without launching their associated applications."""
import ctypes
import os
from pathlib import Path
import subprocess


def _check(hr: int) -> None:
    if hr < 0:
        raise OSError(f"资源管理器无法定位文件（HRESULT 0x{hr & 0xffffffff:08X}）")


def _select(model: Path, ole, shell) -> None:
    # FastAPI worker threads may already belong to a different COM apartment.
    hr = ole.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
    if hr & 0xffffffff != 0x80010106:  # RPC_E_CHANGED_MODE
        _check(hr)
    pidl = ctypes.c_void_p()
    try:
        _check(shell.SHParseDisplayName(str(model), None, ctypes.byref(pidl), 0, None))
        # With cidl=0 the absolute PIDL identifies the file, not the folder.
        _check(shell.SHOpenFolderAndSelectItems(pidl, 0, None, 0))
    finally:
        if pidl:
            ole.CoTaskMemFree(pidl)
        if hr >= 0:
            ole.CoUninitialize()


# Explorer can reuse a minimized or obscured window. Match the full path, since
# many runs use the same leaf name (result or eyelid_finish).
_WINDOW = """
$shell = New-Object -ComObject Shell.Application
for ($i = 0; $i -lt 12; $i++) {
    foreach ($window in $shell.Windows()) {
        if ($window.Document.Folder.Self.Path -eq $env:KF_MODEL_DIR) {
            [Console]::WriteLine($window.HWND)
            return
        }
    }
    Start-Sleep -Milliseconds 100
}
"""


def _raise_existing(folder: Path, user) -> str:
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        # CREATE_NO_WINDOW is sufficient. Using -WindowStyle as well can stall
        # Windows PowerShell waiting for a console that the launcher never owns.
        result = subprocess.run(
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", _WINDOW],
            env={**os.environ, "KF_MODEL_DIR": str(folder)}, stdin=subprocess.DEVNULL,
            capture_output=True, timeout=3,
            creationflags=subprocess.CREATE_NO_WINDOW, check=True,
        )
        handle = ctypes.c_void_p(int(result.stdout.strip() or b"0"))
        if handle:
            if user.IsIconic(handle):
                user.ShowWindowAsync(handle, 9)  # SW_RESTORE
            if user.SetForegroundWindow(handle):
                return "foreground"
            # Windows can deny keyboard focus to a background server. Raise
            # just this Explorer window without taking focus or pinning it.
            user.SetWindowPos(handle, None, 0, 0, 0, 0, 0x4013)  # ASYNC | NOACTIVATE | NOMOVE | NOSIZE
            return "background"
    except (OSError, subprocess.SubprocessError, ValueError):
        # Selection succeeded. Foreground activation is optional on Windows.
        pass
    return "requested"


def open_model(model: Path) -> str:
    if model.suffix.lower() != ".blend":
        raise ValueError("模型文件不存在或路径无效，请重新核对制作结果")
    return open_result(model)


def open_result(file: Path) -> str:
    if not file.is_absolute() or not file.is_file():
        raise ValueError("结果文件不存在或路径无效，请重新核对制作结果")
    if os.name != "nt":
        raise OSError("请在 Windows 工作台打开结果目录")
    _select(file, ctypes.windll.ole32, ctypes.windll.shell32)
    return _raise_existing(file.parent, ctypes.windll.user32)
