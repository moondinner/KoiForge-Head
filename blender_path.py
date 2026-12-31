from pathlib import Path
import os

def blender_path(root):
    value=os.environ.get('KOI_HEAD_BLENDER')
    if value:
        path=Path(value.strip('"'))
        if path.is_absolute() and path.name.lower()=='blender.exe' and path.is_file():
            return path.resolve()
        raise ValueError('KOI_HEAD_BLENDER 必须指向本机 blender.exe 绝对路径')
    for path in (root/'blender/blender.exe', Path(os.environ.get('ProgramFiles','C:/Program Files'))/'Blender Foundation/Blender 5.2/blender.exe'):
        if path.is_file():
            return path.resolve()
    raise ValueError('请安装 Blender 5.2 或设置 KOI_HEAD_BLENDER 指向可信的 blender.exe')
