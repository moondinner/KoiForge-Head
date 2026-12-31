"""Read-only M0 and KKM inputs. Never copy, rewrite or infer a different version."""
import hashlib
import io
import json
import re
from pathlib import Path

from PIL import Image


DIRECT = '直接接图'
SEP = ' · '
REQUIRED = ('face', 'body', 'bald', 'mask')
PORTRAIT = ('face', 'bald', 'mask')
SLOTS = REQUIRED + ('iris', 'irisCalibration', 'ear', 'eyelidL', 'eyelidR')
FORMATS = {'.png', '.jpg', '.jpeg', '.webp'}
PARENTS = {'bald': ('face',), 'mask': ('bald',), 'iris': ('bald',), 'irisCalibration': ('bald',),
           **{slot: ('face', 'bald', 'mask') for slot in ('ear', 'eyelidL', 'eyelidR')}}
_LOCAL_ERRORS = (ValueError, OSError, RuntimeError, TypeError, KeyError)


from .m0_source import material_root


def _roots():
    from head_context import project
    return (material_root(project().outputs.resolve()),
            project().inputs.resolve() / 'KKM-Slider')


def _digest(data):
    # Same JSON canonicalization as koiforge_character.library.fingerprint.
    blob = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False)
    return hashlib.sha256(blob.encode('utf-8')).hexdigest()


def _read(path):
    result = json.loads(path.read_text('utf-8-sig'))
    if not isinstance(result, dict):
        raise ValueError('清单格式异常 ' + path.name)
    return result


def _local(path):
    # Reject junctions/symlinks, including aliases into a different role or version.
    if path.resolve(strict=True) != path:
        raise ValueError('素材路径指向其他目录 ' + path.name)
    return path


def _check_slots(paths, required=REQUIRED):
    missing = [key for key in required if key not in paths]
    if missing:
        raise ValueError('缺少头部拟合输入 ' + '、'.join(missing))
    for path in paths.values():
        if not _local(path).is_file():
            raise ValueError('缺少素材 ' + path.name)


def _hash_images(paths):
    hashes = {}
    for slot, path in paths.items():
        if path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError('KKM 输入超过 16 MB ' + slot)
        data = path.read_bytes()
        with Image.open(io.BytesIO(data)) as image:
            if image.format not in {'PNG', 'JPEG', 'WEBP'}:
                raise ValueError('素材格式异常 ' + slot)
            image.verify()
        hashes[slot] = hashlib.sha256(data).hexdigest()
    if hashes['face'] == hashes.get('body'):
        raise ValueError('头像与全身图必须不同')
    return hashes


def _pair(role, hashes):
    originals = [role, hashes['face']]
    if 'body' in hashes:
        originals.append(hashes['body'])
    return _digest(originals)


def core_slots(src):
    """Only an M0 manifest bound to one original can omit the full-body reference."""
    if src['kind'] != 'M0':
        return REQUIRED
    hashes = src['hashes']
    if (('body' in src['paths']) != ('body' in hashes)
            or _pair(src['role'], hashes) != src['pair']):
        raise ValueError('M0 原图组合指纹不一致')
    return REQUIRED if 'body' in hashes else PORTRAIT


def check_branches(left, right):
    """Ear removal may replace only the region mask, never the source identity."""
    slots = core_slots(left)
    if (slots != core_slots(right) or left['role'] != right['role']
            or any(left['hashes'][k] != right['hashes'][k] for k in slots if k != 'mask')):
        raise ValueError('两条支路的角色不一致')


def _head_id(role, hashes):
    return 'CM-' + role + '-' + _digest(hashes)[:12]


def _m0(root, path, *, verify=True):
    try:
        role, short, name = path.relative_to(root).parts
    except ValueError:
        raise ValueError('仅支持已登记素材项目 output/character-materials 下的 M0 清单') from None
    if (name != 'manifest.json' or not re.fullmatch(r'[0-9a-f]{16}', short)
            or not re.fullmatch(r'[\w一-鿿（）() -]{1,48}', role)):
        raise ValueError('请选择已登记素材项目内有效的角色版本和 manifest.json')
    info = _read(_local(path))
    version = info.pop('version', None)
    if (info.get('schema') != 'KoiForge.character-materials/1' or info.get('role') != role
            or version != _digest(info) or version[:16] != short):
        raise ValueError('M0 清单的角色或版本指纹不一致')

    files = info.get('files')
    if not isinstance(files, dict):
        raise ValueError('M0 清单缺少 files')
    paths, expected = {}, {}
    for slot in SLOTS:
        if slot not in files:
            continue
        record = files[slot]
        if (not isinstance(record, dict) or not isinstance(record.get('parents'), dict)
                or not re.fullmatch(r'[a-f0-9]{64}', record.get('sha256', ''))):
            raise ValueError('M0 素材记录异常 ' + slot)
        rel = record.get('file', '')
        ext = Path(rel).suffix
        if ext not in FORMATS or rel != 'assets/' + slot + ext:
            raise ValueError('M0 素材路径与槽位不符 ' + slot)
        if any(key not in record['parents'] for key in PARENTS.get(slot, ())):
            raise ValueError('M0 缺少上游记录 ' + slot)
        for parent, fingerprint in record['parents'].items():
            upstream = files.get(parent)
            if not isinstance(upstream, dict) or not fingerprint or upstream.get('sha256') != fingerprint:
                raise ValueError('M0 上游素材版本冲突 ' + slot + ' ← ' + parent)
        paths[slot] = path.parent / rel
        expected[slot] = record['sha256']

    _check_slots(paths, PORTRAIT)
    pair = _pair(role, expected)
    if pair != info.get('pair') or info.get('head_folder') != _head_id(role, expected):
        raise ValueError('M0 原图组合或头部交接指纹不一致')
    complete = bool({'iris', 'irisCalibration'} & paths.keys()) and {'ear', 'eyelidL', 'eyelidR'} <= paths.keys()
    if info.get('head_complete') is not complete:
        raise ValueError('M0 贴图齐备状态与文件列表不一致')
    if verify:
        actual = _hash_images(paths)
        for slot, h in expected.items():
            if actual[slot] != h:
                raise ValueError('M0 原件指纹不一致，请重新准备 ' + slot)
    return dict(role=role, version=version, paths=paths, hashes=expected, pair=pair, kind='M0')


def _legacy_paths(root, name):
    if not name or name in ('.', '..') or any(c in name for c in '/\\:'):
        raise ValueError('KKM 素材必须位于当前项目 input/KKM-Slider 的角色目录内')
    directory = _local(root / name)
    paths = {}
    for file in directory.iterdir():
        slot = file.stem
        if slot not in SLOTS or file.suffix.lower() not in FORMATS:
            continue
        if slot in paths:
            raise ValueError('KKM 素材槽位重复 ' + slot)
        paths[slot] = file
    _check_slots(paths)
    return paths


def _legacy(root, name):
    paths = _legacy_paths(root, name)
    hashes = _hash_images(paths)
    role = re.sub(r'^[AB]-(?=.)', '', name)
    meta = root / name / 'role-source.json'
    if meta.exists() or re.fullmatch(r'CM-.+-[a-f0-9]{12}', name):
        info = _read(_local(meta))
        role = info['role']
        if (info.get('inputs') != hashes or info.get('pair') != _pair(role, hashes)
                or name != _head_id(role, hashes)):
            raise ValueError('KKM 交接文件或角色已变化，请从 M0 重新发布')
    return dict(role=role, version=_digest(hashes), paths=paths, hashes=hashes,
                pair=_pair(role, hashes), kind='KKM')


def _directories(root):
    if root.is_dir() and root.resolve() == root:
        for folder in root.iterdir():
            if folder.is_dir() and folder.resolve() == folder:
                yield folder


def choices():
    """Lightweight discovery. Hash selected images at load time and on cache checks."""
    m0, legacy = _roots()
    versions = []
    for role in _directories(m0):
        if role.name in {'_drafts', '_objects', '_requests'}:
            continue
        for folder in _directories(role):
            manifest = folder / 'manifest.json'
            try:
                _m0(m0, manifest, verify=False)
                versions.append((role.name, -manifest.stat().st_mtime_ns, folder.name))
            except _LOCAL_ERRORS:
                continue
    labels = [SEP.join(('M0', role, v)) for role, _, v in sorted(versions)]
    for folder in sorted(_directories(legacy), key=lambda d: d.name):
        try:
            _legacy_paths(legacy, folder.name)
            labels.append('KKM' + SEP + folder.name)
        except _LOCAL_ERRORS:
            continue
    return labels + [DIRECT]


def load(selection, manifest=''):
    """Prefer a connected M0 manifest, then a pinned selection. No silent fallback."""
    explicit = str(manifest or '').strip()
    if not explicit and selection == DIRECT:
        return dict(role=DIRECT, version='direct', paths={}, hashes={}, pair='direct', kind='direct')
    m0, legacy = _roots()
    try:
        if explicit:
            return _m0(m0, Path(explicit))
        if selection.startswith('M0' + SEP):
            _, role, version = selection.split(SEP)
            return _m0(m0, m0 / role / version / 'manifest.json')
        return _legacy(legacy, selection.removeprefix('KKM' + SEP))
    except (OSError, KeyError, RuntimeError, TypeError) as exc:
        raise ValueError('无法读取当前角色素材，请检查文件和版本 ' + str(exc)) from exc


def changed(selection, manifest=''):
    item = load(selection, manifest)
    return _digest([item['kind'], item['role'], item['version'], item['pair'], item['hashes']])
