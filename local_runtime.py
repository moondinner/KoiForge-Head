"""Resolve NumPy's private MSVC filename using the installed Windows x64 runtime."""
from pathlib import Path
import ctypes
import os
import shutil
import tempfile

ALIAS = 'msvcp140-a4c2229bdc2a2a630acdc095b4d86008.dll'
RUNTIME_NAMES = {ALIAS,'vcruntime140.dll','vcruntime140_1.dll'}

def prepare(root):
    buf=ctypes.create_unicode_buffer(32768)
    size=ctypes.windll.kernel32.GetSystemDirectoryW(buf,len(buf))
    if not 0<size<len(buf):
        raise OSError("无法定位 Windows 系统目录")
    dll=Path(buf.value)/'msvcp140.dll'
    if not dll.is_file():
        raise FileNotFoundError("请安装 Microsoft Visual C++ v14 x64 运行库 https://aka.ms/vs/17/release/vc_redist.x64.exe")
    for name in ('python','native'):
        folder=root/name/'Lib/site-packages/numpy.libs'
        target=folder/ALIAS
        if folder.resolve()!=folder or not folder.is_dir() or target.resolve()!=target:
            raise ValueError('Invalid NumPy runtime directory')
        if target.is_file():
            continue
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            staged=Path(tmp)/ALIAS
            shutil.copyfile(dll,staged)
            try:
                staged.rename(target)
            except FileExistsError:
                if not target.is_file():raise

if __name__=='__main__':
    prepare(Path(__file__).resolve().parent)
