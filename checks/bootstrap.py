"""Download only pinned upstream archives; never run wheel or npm installers."""
import concurrent.futures as cf
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import urlsplit
import zipfile

ROOT=Path(__file__).resolve().parents[1]
CACHE=ROOT/'.head-cache'
LOCK_FILE=ROOT/'downloads.lock.json'
LOCK_DIGEST='90b8c325bda9c898c09ed0d9fc5eb2054eee007f8eba0b4c562da4c51072e4de'
if hashlib.sha256(LOCK_FILE.read_bytes()).hexdigest()!=LOCK_DIGEST:
    raise ValueError('Unexpected downloads.lock.json revision')
LOCK=json.loads(LOCK_FILE.read_bytes())
HOSTS={'www.python.org','nodejs.org','files.pythonhosted.org','registry.npmjs.org'}
CURL=Path(os.environ['SystemRoot'])/'System32/curl.exe'

def digest(path,kind='sha256'):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,kind).hexdigest()

def fetch(entry):
    url=entry['url']
    parsed=urlsplit(url)
    if parsed.scheme!='https' or parsed.netloc not in HOSTS:
        raise ValueError(url)
    kind='sha512' if entry['layer']=='ui' else 'sha256'
    expected=entry[kind]
    if len(bytes.fromhex(expected))!=hashlib.new(kind).digest_size:
        raise ValueError(entry['name'])
    target=CACHE/expected
    if target.exists() and target.resolve()!=target:
        raise ValueError('Unexpected cache link')
    if target.is_file() and digest(target,kind)==expected:
        return target
    print('Download',entry['name'],entry['version'],flush=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
        part=Path(tmp)/'download'
        subprocess.run([CURL,'-q','--proto','=https','--proto-redir','=https','-fLsS',
            '--retry','3','--retry-all-errors','--connect-timeout','20','--speed-time','60','--speed-limit','100','--max-time','360','-o',part,url],check=True)
        if digest(part,kind)!=expected:
            raise ValueError('Digest mismatch: '+url)
        part.replace(target)
    return target

def acquire():
    CACHE.mkdir(exist_ok=True)
    if CACHE.resolve()!=CACHE:raise ValueError('Invalid cache')
    with cf.ThreadPoolExecutor(5) as pool:
        return list(pool.map(fetch,LOCK))

def file_path(root,name):
    parts=name.split('/')
    if any(p in ('','.','..') or ':' in p or '\\' in p for p in parts):
        raise ValueError(name)
    path=root.joinpath(*parts)
    if not path.resolve().is_relative_to(root):
        raise ValueError(name)
    return path

def copy_entry(folder,name,stream):
    dest=file_path(folder,name)
    dest.parent.mkdir(exist_ok=True,parents=True)
    with dest.open('xb') as out:
        shutil.copyfileobj(stream,out)

def install_archive(entry,archive,work):
    from email.parser import BytesParser
    name,version,layer=entry['name'],entry['version'],entry['layer']
    if layer=='runtime' and name=='node':
        with zipfile.ZipFile(archive) as z:
            with z.open(f'node-v{version}-win-x64/node.exe') as stream:
                copy_entry(work,'node.exe',stream)
        if digest(work/'node.exe')!=entry['exe_sha256']:raise ValueError('Invalid Node executable')
        return
    if layer=='ui' or name=='tpk_ar':
        if layer=='ui':
            folder=file_path(work,'ui/node_modules/'+name)
            prefix=name.split('/')[-1]+'/' if name.startswith('@types/') else 'package/'
        else:
            folder=work/'native/Lib/site-packages'
            prefix=name+'-'+version+'/'
        with tarfile.open(archive,'r:gz') as z:
            for item in z:
                if item.isdir():continue
                if not item.isfile() or not item.name.startswith(prefix):
                    raise ValueError(item.name)
                n=item.name[len(prefix):]
                if layer!='ui':
                    if n in ('PKG-INFO','LICENSE'):
                        n=prefix[:-1]+'.dist-info/'+('METADATA' if n=='PKG-INFO' else 'LICENSE')
                    elif not (n.startswith('tpk_ar/') and n.endswith('.py')):
                        continue
                with z.extractfile(item) as stream:
                    copy_entry(folder,n,stream)
        if layer=='ui':
            m=json.loads((folder/'package.json').read_bytes())
            if (m['name'],m['version'])!=(name,version):raise ValueError(name)
            return
        raw=(folder/(prefix[:-1]+'.dist-info')/'METADATA').read_bytes()
    else:
        folder=work/name if layer=='runtime' else work/layer/'Lib/site-packages'
        with zipfile.ZipFile(archive) as z:
            for item in z.infolist():
                if item.is_dir():continue
                n=item.filename
                if layer=='runtime' and n.startswith(('Doc/','libs/','include/','Lib/test/','Lib/ensurepip/')):
                    continue
                if layer=='runtime' and name=='native' and n.startswith(('tcl/', 'Lib/tkinter/', 'Lib/idlelib/', 'DLLs/tcl', 'DLLs/_tkinter.')):
                    continue
                if n.lower().startswith('cv2/opencv_videoio_ffmpeg'):continue
                if '.data/' in n:raise ValueError('Wheel needs explicit relocation: '+n)
                with z.open(item) as stream:copy_entry(folder,n,stream)
            if layer=='runtime':return
            meta,=[n for n in z.namelist() if n.endswith('.dist-info/METADATA')]
            raw=z.read(meta)
    m=BytesParser().parsebytes(raw,headersonly=True)
    norm=lambda v:v.lower().replace('_','-')
    if norm(m['Name'])!=norm(name) or m['Version']!=version:raise ValueError(name)

def prepare_vendor(stage,blobs):
    folder=stage/'vendor'
    folder.mkdir()
    entries=list(zip(LOCK,blobs,strict=True))
    for entry,path in sorted(entries,key=lambda x:x[0]['layer']!='runtime'):
        install_archive(entry,path,folder)
    for entry,_ in entries:
        if entry['layer']!='runtime':continue
        name=entry['name']
        args=[folder/'node.exe','-p','process.versions.node'] if name=='node' else [
            folder/name/'python.exe','-I','-B','-c','import platform;print(platform.python_version())']
        env={k:v for k,v in os.environ.items() if not k.upper().startswith(('NODE_','PYTHON'))}
        if subprocess.check_output(args,env=env,text=True).strip()!=entry['version']:
            raise RuntimeError('Unexpected runtime: '+name)
    for name in ('native','ui'):
        layer=folder/name
        with zipfile.ZipFile(folder/(name+'.zip'),'x') as z:
            for f in layer.rglob('*'):
                if f.is_file():z.write(f,f.relative_to(folder if name=='native' else layer).as_posix())
    files=[folder/n for n in ['node.exe','ui.zip','native.zip']]
    files.extend(f for f in (folder/'python').rglob('*') if f.is_file())
    manifest={p.relative_to(folder).as_posix():digest(p) for p in files}
    (stage/'dependencies.json').write_text(json.dumps(manifest,indent=2),'utf8')

def adapter(tmp):
    pins=json.loads((ROOT/'checks/adapter-files.json').read_bytes())
    if all((ROOT/n).is_file() for n in pins):return ROOT
    for parent in (ROOT.parent,ROOT):
        for suffix in ('','-main','-RC2'):
            candidate=parent/('KoiForge-Head-Blender'+suffix)
            if candidate.is_dir():return candidate.resolve()
        for name in ('Blender-GPL-source.zip','KoiForge-Head-Blender-RC2.zip','KoiForge-Head-Blender-main.zip'):
            candidate=parent/name
            if not candidate.is_file():continue
            with zipfile.ZipFile(candidate) as z:
                for prefix in ('HeadBuild/','KoiForge-Head-Blender/','KoiForge-Head-Blender-main/',''):
                    if not all(prefix+n in z.namelist() for n in pins):continue
                    folder=tmp/'adapter'
                    for n,h in pins.items():
                        info=z.getinfo(prefix+n)
                        if info.file_size>2000000:raise ValueError(n)
                        with z.open(info) as stream:copy_entry(folder,n,stream)
                    return folder
    raise FileNotFoundError('请将 KoiForge-Head-Blender 目录或配套适配 ZIP 放在工作台源码旁')

def main():
    sys.path.insert(0,str(ROOT/'checks'))
    from assemble import assemble
    if sys.argv[1:]==['--check']:
        with tempfile.TemporaryDirectory(prefix='kfh-') as d:
            tmp=Path(d).resolve()
            assemble(adapter(tmp),tmp/'build')
        return
    if sys.argv[1:] not in ([],['--folder-only']):raise ValueError('Use --folder-only or --check')
    with tempfile.TemporaryDirectory(prefix='kfh-') as d:
        tmp=Path(d).resolve()
        stage=tmp/'build'
        assemble(adapter(tmp),stage)
        print('Verifying',len(LOCK),'pinned downloads...',flush=True)
        blobs=acquire()
        for d,path in zip(LOCK,blobs,strict=True):
            kind='sha512' if d['layer']=='ui' else 'sha256'
            if digest(path,kind)!=d[kind]:raise ValueError(d['name'])
        shutil.copyfile(LOCK_FILE,stage/'notices/downloads.lock.json')
        index=stage/'sources.txt'
        index.write_bytes(index.read_bytes().rstrip()+b'\nnotices/downloads.lock.json\n')
        print('Preparing runtimes and packages...',flush=True)
        prepare_vendor(stage,blobs)
        subprocess.run([stage/'vendor/python/python.exe','-I','-B','-X','utf8','build.py',*sys.argv[1:]],cwd=stage,check=True)
        out=ROOT/'dist'
        out.mkdir(exist_ok=True)
        if out.resolve()!=out:raise ValueError(out)
        for p in (stage/'dist').iterdir():
            dest=out/p.name.replace('Head-','Head-OnlineBuild-',1)
            if dest.exists():raise FileExistsError(dest)
            if p.suffix=='.zip':
                with zipfile.ZipFile(p) as z:
                    bad=z.testzip()
                    if bad:raise ValueError(bad)
                    if z.read('Head/notices/downloads.lock.json')!=LOCK_FILE.read_bytes():
                        raise ValueError('Wrong build manifest')
                    for n in z.namelist():
                        lower=n.lower()
                        if ('/engine/cache/' in lower or '/engine/resources/' in lower or
                            lower.endswith(('.pmx','.blend','.unity3d','generated-data.json','blender.exe')) or
                            Path(n).name.lower().startswith(('msvcp','vcruntime','fmod','opencv_videoio_ffmpeg'))):
                            raise ValueError(n)
            shutil.move(str(p),str(dest))
            if dest.is_file():
                dest.with_suffix('.zip.sha256').write_text(digest(dest)+'  '+dest.name+'\n','ascii')
            print('Output:',dest,flush=True)

if __name__=='__main__':
    main()
