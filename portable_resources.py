"""Private Head template cache. Never include this cache in a distribution."""
from hashlib import file_digest
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

GAME = ("game/abdata/chara/bo_head_00.unity3d", "game/abdata/list/customshape.unity3d")
PMX = ("pmx/model.pmx", *("pmx/" + name + "_MT_CT.png" for name in (
    "cf_m_mayuge_00", "cf_m_eyeline_00_up", "cf_m_eyeline_down", "cf_m_noseline_00",
    "cf_m_hitomi_00_cf_Ohitomi_L02", "cf_m_hitomi_00_cf_Ohitomi_R02")))
STOCK = GAME + tuple('game/abdata/chara/mt_'+part+'_00.unity3d'
                     for part in ('eyebrow','eyeline_up','eyeline_down','nose','eye'))
FILES = GAME + PMX
NATIVE = GAME + ('pmx/skin.json',) + PMX[1:]


def inputs(expected):
    return NATIVE if 'pmx/skin.json' in expected else FILES


def cache_base(root,local):
    base=local/'KoiForgeHeadPortableResources'
    marker=root/'runtime/custom_nodes/koiforge_kkm/generated-data.json'
    return base/digest(marker) if marker.is_file() else base

def configure(root):
    import private_template
    private_template.ensure(root)
    local = Path(os.environ["LOCALAPPDATA"]).resolve()
    cache = cache_base(root,local)
    settings = local / "KoiForgeHeadPortable.json"
    cfg = {}
    if not (cache / "v1").exists():
        if settings.is_file():
            cfg = json.loads(settings.read_bytes())
        for key in ("KK_GAME", "KK_PMX_EXPORT"):
            if os.getenv(key):
                cfg.setdefault(key, os.environ[key])
    try:
        return install(root, cache, cfg)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        raise RuntimeError(f"本机模板校验失败。请核对资源版本和目录。缓存位置 {cache}。{error}") from error


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def verify(folder, expected):
    manifest = folder / "checksums.json"
    if folder.resolve() != folder or manifest.resolve() != manifest:
        raise ValueError("模板缓存不能使用链接")
    hashes = json.loads(manifest.read_bytes())
    if not isinstance(hashes, dict) or set(hashes) != set(inputs(expected)):
        raise ValueError("本机模板清单不完整")
    for name in inputs(expected):
        path = folder / name
        if path.resolve() != path or not path.is_file() or digest(path) != hashes[name]:
            raise ValueError("本机资源丢失或损坏，请备份缓存后重新导入 " + name)
        if name not in GAME and expected.get(name) != hashes[name]:
            raise ValueError("与当前 KKM 模板不匹配 " + name)


def install(root, cache, cfg):
    engine = root / "runtime/custom_nodes/koiforge_kkm/engine"
    expected = json.loads((engine / "cache/kk_neutral_template_v01/manifest.json").read_bytes())["inputs"]
    folder = cache / "v1"
    if not folder.exists():
        paths = {}
        for key, label in (("KK_GAME", "游戏根目录"), ("KK_PMX_EXPORT", "PMX 导出目录")):
            value = cfg.get(key, "")
            while not value or not Path(value).is_absolute() or not Path(value).is_dir():
                value = input(label + "（拖入目录后回车） ").strip().strip('"')
            paths[key] = Path(value).resolve(strict=True)
        cache.mkdir(exist_ok=True, parents=True)
        with TemporaryDirectory(dir=cache) as tmp:
            stage = Path(tmp) / "new"
            hashes = {}
            for name in inputs(expected):
                source = paths["KK_GAME" if name in GAME else "KK_PMX_EXPORT"] / name.split("/", 1)[1]
                if source.resolve() != source or not source.is_file():
                    raise ValueError("缺少原始文件或目录使用了链接 " + str(source))
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                hashes[name] = digest(source)
                shutil.copyfile(source, target)
            (stage / "checksums.json").write_text(json.dumps(hashes, indent=2), encoding="utf8")
            verify(stage, expected)
            # Validate actual slider extraction before committing the cache.
            subprocess.run([root / "native/python.exe", "-Es", "-B", "-X", "utf8",
                            engine / "tools/extract_kk_face_sliders.py", stage / "game/abdata",
                            Path(tmp) / "sliders"], check=True, timeout=120)
            try:
                stage.rename(folder)
            except FileExistsError:
                # Another process may have finished the same first-time import.
                if not folder.is_dir():
                    raise
    verify(folder, expected)
    os.environ.update(KK_GAME=str(folder / "game"), KK_PMX_EXPORT=str(folder / "pmx"))
    return folder

