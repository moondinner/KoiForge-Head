"""First-run setup for the private Windows edition."""
import os
import zipfile
import hashlib
from pathlib import Path
from queue import Empty, Queue
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import portable_resources as resources
import private_template

INK, MUTED, TEAL, NAVY, PAPER = "#163443", "#526a76", "#076b65", "#143241", "#ffffff"
FONT = "Microsoft YaHei UI"
LABELS = ("环境检查", "导入模板", "配置方舟")
TARGET = "KoiForgeHeadPortable/Ark/v1"


def check_environment(root, local):
    from start_head import M0, K0
    nodes = root / "runtime/custom_nodes"
    if Path(sys.executable) != root / "python/python.exe":
        raise ValueError("请通过便携目录中的 Head.cmd 启动。")
    with TemporaryDirectory(dir=local):
        pass
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", 8768))
        except OSError:
            raise ValueError("端口 8768 已占用，请先关闭正在运行的工作台。") from None
    for path in (root / "apps/head/frontend/dist/index.html", root / "apps/head/tasks/head_operations.json",
                 root / "make_template.py",
                 nodes / "koiforge_kkm/engine/tools/extract_kk_face_sliders.py",
                 *(nodes / n / "__init__.py" for n in M0 + K0)):
        if not path.is_file():
            raise ValueError("请补齐便携组件 " + str(path.relative_to(root)))
    from blender_path import blender_path
    versions = []
    for name, exe, args in (
        ("Blender", str(blender_path(root)), ["--version"]),
        ("原生组件", "native/python.exe", ["-I", "-B", "-c",
            "import cv2, scipy, UnityPy, PIL;print('就绪')"])):
        try:
            result = subprocess.run([root / exe, *args], capture_output=True, check=True,
                                    timeout=40, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            versions.append(result.stdout.decode("utf8", "replace").splitlines()[0])
        except (subprocess.SubprocessError, OSError, IndexError):
            raise ValueError(name + " 无法启动，请检查 " + exe) from None
    return f"Python {sys.version.split()[0]}    /    {versions[0]}"


def import_package(root, local, archive):
    """Use only known source files. Rebuild locally instead of trusting cached data."""
    required = set(resources.FILES) | {
        "game/abdata/chara/bo_head_50.unity3d", "pmx/KK_BlendShapeInfo.json",
        "pmx/KK_ChaFileCustomFace.json"}
    optional = {"pmx/cf_m_" + part + "_MT_CT.png"
                for part in ("face_00", "tooth", "eyeline_kage", "sirome_00", "body")}
    with TemporaryDirectory(prefix="kk-import-") as tmp:
        base = Path(tmp).resolve()
        try:
            with zipfile.ZipFile(archive) as z:
                names = set(z.namelist())
                stock = not any(n.startswith('pmx/') for n in names)
                if stock:
                    required = set(resources.STOCK)
                    optional = set()
                if len(names) != len(z.infolist()) or len(names) > 256:
                    raise ValueError("资源包包含重复或过多文件，请重新选择。")
                missing = (required | {"SHA256SUMS.txt"}) - names
                if missing:
                    raise ValueError("资源包缺少 " + sorted(missing)[0] + "，请选择完整资源包 ZIP。")
                if z.getinfo("SHA256SUMS.txt").file_size > 65536:
                    raise ValueError("资源包校验清单过大。")
                hashes = {}
                for line in z.read("SHA256SUMS.txt").decode("utf-8-sig").splitlines():
                    digest, sep, name = line.partition("  ")
                    if not sep or name in hashes:
                        raise ValueError("资源包校验清单格式错误。")
                    hashes[name] = digest
                files = required | (optional & names)
                if sum(z.getinfo(n).file_size for n in files) > 512 * 1024**2:
                    raise ValueError("资源包解压数据超过 512 MB。")
                for name in sorted(files):
                    target = base / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    h = hashlib.sha256()
                    with z.open(name) as src, target.open("xb") as dst:
                        while block := src.read(1024**2):
                            h.update(block)
                            dst.write(block)
                    if h.hexdigest() != hashes.get(name):
                        raise ValueError("资源校验失败，请重新复制原包：" + name)
        except (zipfile.BadZipFile, UnicodeError, RuntimeError, EOFError) as exc:
            raise ValueError("无法读取资源包，请选择完整、未加密的 ZIP。") from exc
        if stock:
            return import_templates(root, local, {"KK_GAME": str(base / "game")})
        return import_templates(root, local, {"KK_GAME": str(base / "game"),
                                             "KK_PMX_EXPORT": str(base / "pmx")})


def import_templates(root, local, paths):
    cache = resources.cache_base(root,local)
    if not paths.get('KK_PMX_EXPORT') and (private_template.needed(root) or not (cache/'v1').exists()):
        from tempfile import TemporaryDirectory
        game = Path(paths.get('KK_GAME') or '')
        if not game.is_absolute() or not (game/'abdata').is_dir():
            raise ValueError('请选择包含 abdata 的游戏根目录')
        with TemporaryDirectory(prefix='head-native-') as temp:
            assets = Path(temp)/'textures'
            private_template.generate(root,paths,native_assets=assets)
            return resources.install(root,resources.cache_base(root,local),
                                     dict(KK_GAME=str(game),KK_PMX_EXPORT=str(assets)))
    if private_template.needed(root) or not (cache / "v1").exists():
        for key, label in (("KK_GAME", "游戏根目录"), ("KK_PMX_EXPORT", "PMX 导出目录")):
            p = Path(paths[key])
            if not p.is_absolute() or not p.is_dir():
                raise ValueError("请选择有效的" + label)
    private_template.generate(root,paths)
    try:
        return resources.install(root, resources.cache_base(root,local), paths)
    except subprocess.SubprocessError:
        raise ValueError("无法提取头部滑杆，请检查游戏资源版本。") from None


def migrate(root, local, previous):
    """Reuse verified character data from a trusted local installation, never its code."""
    import json
    from zipfile import ZipFile
    core = root/'runtime/custom_nodes/koiforge_kkm'
    old = previous/'runtime/custom_nodes/koiforge_kkm'
    if not private_template.needed(root):
        raise ValueError('已有模板，请用新解压的工作台迁移')
    origin = json.loads((core/'origin.json').read_bytes())['workers']
    pins = {k:v for k,v in origin.items() if k.startswith(('resources/','cache/'))}
    marker = old/'generated-data.json'
    if marker.is_file():
        saved = json.loads(marker.read_bytes())
        if set(saved) != set(pins):
            raise ValueError('旧版模板文件清单不完整')
        for k in pins:
            if k.endswith(('weights.json','mouth_catalog.json')) and saved[k]!=pins[k]:
                raise ValueError('仅支持兼容的旧角色模板')
        pins = saved
    src = resources.cache_base(previous,local)/'v1'
    checks = json.loads((src/'checksums.json').read_bytes())
    if set(checks) != set(resources.FILES):
        raise ValueError('请选择本机已完成初始化的旧版工作台 Head 目录')
    cache = 'cache/kk_neutral_template_v01/'
    name = cache+'manifest.json'
    with TemporaryDirectory(prefix='head-migrate-') as tmp:
        work = Path(tmp)
        bundle = work/'profile.zip'
        payload = {}
        for key, expected in pins.items():
            path = old/'engine'/key
            if path.resolve()!=path or path.stat().st_size>32*1024*1024 or resources.digest(path)!=expected:
                raise ValueError('旧模板文件校验失败 '+key)
            payload[key] = path.read_bytes()
        manifest = json.loads(payload[name])
        inputs = manifest['inputs']
        for key in resources.GAME + resources.PMX[1:]:
            path = src/key
            if path.resolve()!=path or resources.digest(path)!=checks[key]:
                raise ValueError('旧资源校验失败 '+key)
            if key in resources.PMX and inputs.get(key)!=checks[key]:
                raise ValueError('旧版贴图与模板不匹配 '+key)
        for key in ('crown.json','masks.npz','weights.json','landmarks.json'):
            if manifest['outputs'].get(key)!=pins[cache+key]:
                raise ValueError('旧模板内部校验失败 '+key)
        for key in pins:
            if key.startswith('resources/') and not key.endswith('mouth_catalog.json') and inputs.get(key)!=pins[key]:
                raise ValueError('旧版几何与缓存不匹配 '+key)
        if 'pmx/model.pmx' not in inputs:
            raise ValueError('旧版角色模板缺少模型校验记录')
        inputs.pop('pmx/model.pmx')
        inputs['pmx/skin.json'] = pins[cache+'weights.json']
        inputs['tools/kk_neutral_template.py'] = origin['tools/kk_neutral_template.py']
        payload[name] = json.dumps(manifest,ensure_ascii=False,indent=2).encode()
        pins[name] = private_template.digest(payload[name])
        with ZipFile(bundle,'x',8) as z:
            for key,data in payload.items():
                z.writestr(key,data)
        assets = work/'materials'
        assets.mkdir()
        (assets/'skin.json').write_bytes(payload[cache+'weights.json'])
        for key in resources.PMX[1:]:
            (assets/Path(key).name).write_bytes((src/key).read_bytes())
        with (core/'generated-data.json').open('x',encoding='utf8') as stream:
            json.dump(pins,stream,sort_keys=True)
        private_template.ensure(root,source=bundle)
        return resources.install(root,resources.cache_base(root,local),
                                 dict(KK_GAME=str(src/'game'),KK_PMX_EXPORT=str(assets)))



def required(local, force=False,root=None):
    if root is not None:
        base=resources.cache_base(root,local)
        return force or not (base/"v1/checksums.json").is_file() or not (base/"setup-v1.done").is_file()
    return force or not (local / "KoiForgeHeadPortableResources/v1/checksums.json").is_file() or not (
        local / "KoiForgeHeadPortableResources/setup-v1.done").is_file()


class Wizard:
    def __init__(self, window, root, local, cfg, ark):
        self.win, self.root, self.local, self.ark = window, root, local, ark
        self.done = self.busy = False
        self.paths = {k: tk.StringVar(window, "" if k == "KK_PMX_EXPORT" else cfg.get(k) or os.getenv(k, ""))
                      for k in ("KK_GAME", "KK_PMX_EXPORT")}
        window.title("KoiForge  头壳制作工作台  /  启动向导")
        window.configure(bg=PAPER)
        w, h = 850, 524
        window.geometry(f"{w}x{h}+{max(0,(window.winfo_screenwidth()-w)//2)}+{max(0,(window.winfo_screenheight()-h)//2)}")
        window.minsize(820, 510)
        window.protocol("WM_DELETE_WINDOW", self.close)
        window.bind("<Escape>", lambda _: self.close())
        self.sidebar = tk.Canvas(window, width=225, bg=NAVY, highlightthickness=0)
        self.sidebar.pack(side="left", fill="y")
        self.page = tk.Frame(window, bg=PAPER)
        self.page.pack(fill="both", expand=True, padx=34, pady=30)
        self.environment()

    def close(self):
        if self.busy:
            self.note("请等待当前检查或导入完成。")
            return
        self.win.destroy()

    def draw(self, step):
        c = self.sidebar
        c.delete("all")
        c.create_text(28, 37, text="KoiForge", anchor="w", fill=PAPER, font=("Segoe UI", -25, "bold"))
        c.create_text(29, 71, text="头壳制作工作台", anchor="w", fill="#b6d6dc", font=(FONT,-15))
        # Frontal construction lines and the editable jaw contour.
        for y in (154, 187, 212, 245):
            c.create_line(33, y, 192, y, fill="#315363", dash=(3, 4))
        c.create_line(112, 102, 112, 279, fill="#497783", dash=(3, 4))
        for sign in (-1, 1):
            for points, color in (
                ([(0,116),(36,120),(59,150),(53,203),(43,235),(10,263),(0,263)],"#a7eee0"),
                ([(0,117),(19,130),(36,163),(35,213),(0,262)],"#437382"),
                ([(50,189),(68,177),(62,212),(48,216)],"#73a6ae"),
                ([(10,185),(25,176),(43,181)],"#a7eee0"),
                ([(10,193),(26,185),(41,189),(31,200),(16,197)],"#a7eee0"),
                ([(0,233),(10,231),(15,232)],"#a7eee0")):
                c.create_line(*[v for x,y in points for v in (112+sign*x,y)], smooth=True, fill=color, width=2)
            for x,y in ((52,207),(40,235),(24,249)):
                x = 112+sign*x
                c.create_oval(x-3,y-3,x+3,y+3,fill="#8ddfd0",outline=NAVY)
        for i, label in enumerate(LABELS):
            y = 328 + 55*i
            color = "#9ce7d6" if i <= step else "#91a9b2"
            c.create_oval(29,y-13,55,y+13, outline=color, fill=color if i==step else NAVY)
            c.create_text(42,y,text="✓" if i<step else str(i+1), fill=NAVY if i==step else color,font=("Segoe UI",-14))
            c.create_text(70,y,text=label,anchor="w",fill=PAPER if i==step else color,font=(FONT,-16))

    def label(self, text, size=15, color=MUTED, bold=False, top=8):
        item = tk.Label(self.page,text=text,fg=color,bg=PAPER,anchor="w",justify="left",
                        wraplength=530,font=(FONT,-size,"bold" if bold else "normal"))
        item.pack(fill="x", pady=(top,0))
        return item

    def screen(self, step, title, hint):
        self.step = step
        for item in self.page.winfo_children():
            item.destroy()
        self.draw(step)
        self.label(title,26,INK,True,0)
        self.label(hint)
        self.actions = tk.Frame(self.page,bg=PAPER)
        self.actions.pack(side="bottom",fill="x")
        self.status = tk.Label(self.page,fg=TEAL,bg=PAPER,anchor="w",justify="left",
                               wraplength=520,font=(FONT,-14))
        self.status.pack(side="bottom",fill="x",pady=12)

    def button(self, text, command, primary=False, parent=None):
        b = tk.Button(parent or self.actions,text=text,command=command,relief="flat",bd=0,
                      font=(FONT,-15,"bold" if primary else "normal"),cursor="hand2",
                      bg=TEAL if primary else "#eaf1f3",fg=PAPER if primary else INK,
                      activebackground="#bcdfd8",activeforeground=INK,padx=17,pady=9)
        b.pack(side="right" if primary or parent else "left")
        return b

    def note(self, text, error=False):
        self.status.config(text=text,fg="#b03630" if error else TEAL)

    def task(self, fn, success, retry, text):
        if self.busy:
            return
        self.busy = True
        self.note(text)
        for item in self.actions.winfo_children():
            item.configure(state="disabled")
        bar = ttk.Progressbar(self.page,mode="indeterminate",length=400)
        bar.pack(fill="x",pady=15)
        bar.start(14)
        queue = Queue()

        def work():
            try:
                queue.put((True, fn()))
            except Exception as exc:
                queue.put((False, str(exc)[:155] or "检查失败，请核对便携组件。"))

        def poll():
            try:
                ok, result = queue.get_nowait()
            except Empty:
                self.win.after(60, poll)
                return
            self.busy = False
            bar.stop()
            bar.destroy()
            if ok:
                success(result)
            else:
                retry(result)

        threading.Thread(target=work,daemon=True).start()
        poll()

    def environment(self):
        self.screen(0,"检查制作环境","启动器已检查运行库与 Blender。正在验证本机组件和服务端口。")
        self.label("本机运行组件",16,INK,True,34)
        self.label("Python、Blender 与头部制作模块")
        self.label("工作区",16,INK,True,22)
        self.label(str(self.local / "KoiForgeHeadPortable"),14)
        def success(versions):
            self.note(versions)
            self.button("下一步", self.templates, True).focus_set()
        def failed(error):
            self.note(error, True)
            self.button("重新检查", self.environment, True)
        self.task(lambda: check_environment(self.root,self.local),success,failed,"正在检查本机环境…")

    def templates(self, manual=False):
        cached = not private_template.needed(self.root) and (resources.cache_base(self.root,self.local) / "v1").exists()
        self.screen(1, "核对本机模板" if cached else ("选择模板目录" if manual else "导入头模资源包"),
                    "已找到本机模板。校验通过后可继续，不会覆盖原件。" if cached else
                    ("仅选择游戏目录即可生成原生模板。旧角色可选填 PMX。" if manual else
                     "推荐从游戏目录直接生成，也可导入已有私有资源包。"))
        if cached:
            self.label("本机已导入",16,INK,True,34)
            self.label("游戏原生资源、头部模板和 6 张贴图")
            self.label(str(resources.cache_base(self.root,self.local) / "v1"),14)
        elif not manual:
            self.label("KK 原生头模  ·  无需导出插件",16,INK,True,30)
            self.label("选择含 abdata 的游戏目录或原生 ZIP，无需启动游戏。")
            self.label("保留原角色外观可迁移本机旧模板，或导入旧资源包。")
            self.button("上一步", self.environment)
            self.button("选择游戏目录", lambda: self.templates(True), True).focus_set()
            self.button("导入 ZIP", self.choose_package)
            self.button("迁移旧模板", self.choose_previous)
            return
        else:
            for key, label in (("KK_GAME","游戏根目录（包含 abdata）"),("KK_PMX_EXPORT","旧版 PMX 目录（选填，留空使用原生头模）")):
                self.label(label,15,INK,True,19)
                row=tk.Frame(self.page,bg=PAPER)
                row.pack(fill="x",pady=(5,0))
                var=self.paths[key]
                def browse(v=var,title=label):
                    path=filedialog.askdirectory(parent=self.win,title=title,mustexist=True)
                    if path:
                        v.set(path)
                self.button("浏览…",browse,parent=row)
                tk.Entry(row,textvariable=var,font=(FONT,-14),relief="solid",bd=1).pack(
                    side="left",fill="both",expand=True,padx=(0,10))
        self.button("上一步",self.environment if cached else self.templates)
        self.button("校验并继续" if cached else "导入并校验",self.load,True)

    def choose_previous(self):
        path = filedialog.askdirectory(parent=self.win, title="选择本机可信的旧工作台 Head 目录", mustexist=True)
        if path:
            def failed(error):
                self.templates()
                self.note(error, True)
            self.task(lambda: migrate(self.root,self.local,Path(path).resolve()),
                      lambda _: self.credentials(), failed, "正在校验旧角色模板和本机缓存…")

    def choose_package(self):
        path = filedialog.askopenfilename(parent=self.win, title="选择 KK 头模资源包",
                                          filetypes=[("ZIP 资源包", "*.zip")])
        if not path:
            return
        def failed(error):
            self.templates()
            self.note(error, True)
        self.task(lambda: import_package(self.root, self.local, path),
                  lambda _: self.credentials(), failed, "正在校验并导入 " + Path(path).name[:50] + "…")

    def load(self):
        paths={k:v.get().strip().strip('"') for k,v in self.paths.items()}
        def failed(error):
            self.templates(True)
            if not private_template.needed(self.root) and (resources.cache_base(self.root,self.local) / "v1").exists():
                self.button("打开缓存目录",lambda:os.startfile(resources.cache_base(self.root,self.local)))
                error = "请先备份并移出 v1 目录，再重开向导。\n" + error
            self.note(error,True)
        self.task(lambda: import_templates(self.root,self.local,paths),lambda _:self.credentials(),
                  failed,"正在本机生成或校验模板，请稍候…")

    def credentials(self):
        self.screen(2,"设置火山方舟","模板校验通过。用现有素材制作可跳过此步，之后可在工作台中配置。")
        try:
            if self.ark.TARGET != TARGET:
                raise ValueError()
            self.saved=bool(self.ark.read())
        except (ValueError,OSError):
            self.note("凭据管理器不可用，请稍后在工作台中配置。",True)
            self.button("跳过并进入",self.finish,True)
            return
        self.label("已保存密钥，填写新值将替换原密钥" if self.saved else "方舟 API Key",16,INK,True,32)
        self.key=tk.Entry(self.page,show="●",font=(FONT,-16),relief="solid",bd=1,exportselection=False)
        self.key.pack(fill="x",ipady=8,pady=10)
        self.label("密钥将保存在 Windows 凭据管理器。\n此处仅检查格式，不验证在线权限。在线生成可能产生费用。",14)
        self.button("直接进入" if self.saved else "跳过并进入",self.finish)
        self.button("保存并进入",self.save,True)

    def save(self):
        key=self.key.get().strip()
        if not self.ark.valid(key):
            self.note("请填写完整密钥，不要添加地址、空格或 Bearer 前缀。",True)
            return
        if self.saved and not messagebox.askyesno("替换密钥","确认替换便携版已经保存的方舟密钥？",parent=self.win):
            return
        try:
            self.ark.save(key)
        except (ValueError,OSError):
            self.note("保存失败，请检查 Windows 凭据管理器，或跳过此步。",True)
            return
        self.key.delete(0,"end")
        self.finish()

    def finish(self):
        self.done=True
        self.win.destroy()


def run(root, local, cfg):
    from integrations.head import studio_ark
    win=tk.Tk()
    wizard=Wizard(win,root,local,cfg,studio_ark)
    win.mainloop()
    return wizard.done
