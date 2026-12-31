"""Local M0 file uploads and portrait preparation."""
from pathlib import Path

from PIL import Image


from .. import koiforge_character as core, koiforge_combo as combo
prepare = core.prepare


def image_file(value):
    root = core.paths()[0]
    if not value or Path(value).name != value or ":" in value or "\\" in value:
        raise ValueError("请重新上传项目图片")
    path = root / value
    if (path.resolve().parent != root or path.is_symlink() or not path.is_file()
            or path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}):
        raise ValueError("找不到已上传的图片，请重新上传 " + value)
    with Image.open(path) as im:
        if getattr(im, "is_animated", False) or im.width * im.height > 80_000_000:
            raise ValueError("请上传单张静态图片 " + value)
        im.verify()
    return path


# Only this private copy of the M0 preparation module calls the draft adapter.
_original_drafts = prepare.local_drafts


def missing_drafts(p, want_ear):
    lids = p.hash("eyelidL") and p.hash("eyelidR")
    if not lids or (want_ear and not p.hash("ear")):
        _original_drafts(p, want_ear and not p.hash("ear"))


prepare.local_drafts = missing_drafts


class Slots:
    slots = {}


    def execute(self, **kwargs):
        files = {}
        for label, key in self.slots.items():
            value = kwargs.pop(label, "")
            if value:
                files[key] = image_file(value)
        return self.process(files, **kwargs)


def attach(packet, files, deps):
    for key, path in files.items():
        packet.put(key, path, [k for k in deps[key] if packet.hash(k)], "节点上传原图")


class Pair(Slots, core.Pair):
    slots = {"正面头像": "face", "全身 T-Pose": "body"}

    def process(self, files, character, new_name, mode, model, max_requests, batch, include_history):
        if (character == core.DIRECT and files.keys() == {"face"}
                and modules.asset_store.head_workspace(core.paths()[1].parents[3])):
            if not new_name.strip() or mode == "付费补齐缺图":
                raise ValueError("请填写角色名称并离线保存头像")
            p = core.Packet(new_name, images=(core.rgb(files["face"]),))
            attach(p, files, {"face": []})
            p.pair = modules.asset_store.original_key(p.name, p.assets, portrait=True)
            return p, core.tensor(p.picture("face", cols=1, size=(420, 490)))
        if not files:
            return super().run(character, new_name, mode, model, max_requests, batch,
                               include_history=include_history)
        online = mode == "付费补齐缺图"
        if online and (not batch.strip() or not 1 <= max_requests <= 24):
            raise ValueError("请设置付费批次名和 1 至 24 次请求上限")
        if character == core.DIRECT:
            if not new_name.strip() or len(files) != 2:
                raise ValueError("新角色请填写名称并上传头像与全身图")
            role = new_name
        else:
            role = character
            original = core.inventory(core.role_path(role))
            if all(k in original and core.sha(v) == core.sha(original[k]) for k, v in files.items()):
                return super().run(character, new_name, mode, model, max_requests, batch,
                                   include_history=include_history)
            files = {key: files.get(key) or original[key] for key in ("face", "body")}
        cfg = dict(generate=online, model=model, cap=max_requests, batch=batch.strip())
        p = core.Packet(role, images=tuple(core.rgb(files[k]) for k in ("face", "body")), settings=cfg)
        attach(p, files, {"face": [], "body": []})
        p.pair = core.fingerprint([p.name, p.hash("face"), p.hash("body")])
        p.notes.append("输入双图已自定义，未混用旧角色的衍生图")
        return p, core.tensor(p.picture("face", "body", size=(420, 490)))


class Head(Slots, core.Head):
    slots = {"成品光头": "bald", "五官分区": "mask"}


    def process(self, files, role, bald_prompt, mask_prompt, 续作版本="最新未完成"):
        p = role.branch()
        keep = False
        if getattr(role, "module_source", False) and 续作版本.strip() != "关闭" and len(files) < 2:
            keep = modules.resume_head(p, 续作版本.strip(), files)
        attach(p, files, {"bald": ["face"], "mask": ["face", "bald"]})
        supplied_mask = p.hash("mask") or "mask" in p.inbox
        p = prepare.head(p, bald_prompt, mask_prompt)
        p.keep_head = bool(files) or keep
        if p.keep_head:
            # Only the generated half of a mixed upload. Manual masks pass through unchanged.
            if not supplied_mask and p.hash("mask") and hasattr(combo, "check_generated_mask"):
                combo.check_generated_mask(p)
            p.notes.append("使用上传的头部成品，跳过 V2 生成、融合与重分区")
        return p, core.tensor(p.picture("bald", "mask", size=(500, 500)))


class V2(Slots, combo.V2):
    slots = {"V2 参考图": "baldV2"}

    def process(self, files, base, v2_prompt, size):
        p = base.branch()
        attach(p, files, {"baldV2": ["face"]})
        if not files and not getattr(p, "keep_head", False):
            return super().run(p, v2_prompt, size)
        return p, combo.preview(p, "bald", "baldV2")


class Fusion(combo.Fusion):
    def run(self, references, **kwargs):
        if getattr(references, "keep_head", False):
            return (references, None), combo.preview(references, "bald", "mask")
        return super().run(references, **kwargs)


class Labels(combo.Labels):
    def run(self, shape, reuse_details):
        p = shape[0]
        if getattr(p, "keep_head", False):
            if not reuse_details:
                p = p.branch()
                p.inbox = {k: v for k, v in p.inbox.items() if k not in Detail.slots.values()}
            return p, core.tensor(p.picture("mask")), combo.preview(p, "bald", "mask")
        return super().run(shape, reuse_details)


class Detail(Slots, core.Detail):
    slots = {"单虹膜": "iris", "双眼校准": "irisCalibration", "侧耳": "ear",
             "左下眼睑": "eyelidL", "右下眼睑": "eyelidR", "闭眼图": "closed"}

    def process(self, files, head, iris_type, prepare_closed, ear_draft, **prompts):
        p = head.branch()
        deps = {k: ["face", "bald", "mask"] if k in ("ear", "eyelidL", "eyelidR")
                else ["bald"] for k in self.slots.values()}
        attach(p, files, deps)
        if ("iris" in files) != ("irisCalibration" in files):
            iris_type = "单虹膜" if "iris" in files else "双眼校准"
        iris = "iris" if iris_type == "单虹膜" else "irisCalibration"
        for key in (iris, "ear", "eyelidL", "eyelidR", "closed"):
            p.use(key, deps[key])
        if p.hash("ear"):
            ear = core.rgb(p.path("ear"))
            if ear.width != ear.height or ear.width < 480:
                raise ValueError("侧耳请上传至少 480 像素的方图")
        if iris == "irisCalibration" and p.hash(iris):
            if not p.hash("bald"):
                raise ValueError("双眼校准需要先提供光头图")
            a, b = core.rgb(p.path("bald")), core.rgb(p.path(iris))
            if abs(a.width*b.height/a.height/b.width-1) > .01:
                raise ValueError("双眼校准图与光头图画幅不一致")
        if not all(p.hash(k) for k in (iris, "ear", "eyelidL", "eyelidR")):
            return super().run(p, iris_type, prepare_closed, ear_draft and not p.hash("ear"), **prompts)
        if prepare_closed and not p.hash("closed"):
            size = prepare.edit_size(core.rgb(p.path("bald"))) if p.hash("bald") else "2048x2048"
            p.produce("closed", ["bald"], prompts["closed_prompt"], size)
        return (p, core.tensor(p.picture("bald", "mask", "closed")),
                core.tensor(p.picture(iris, "ear", "eyelidL", "eyelidR")))


class Body(Slots, core.Body):
    slots = {"全身四视图": "bodyQuad"}

    def process(self, files, role, **kwargs):
        p = role.branch()
        attach(p, files, {"bodyQuad": ["body"]})
        return super().run(p, **kwargs)


class Part(Slots, core.Part):
    slots = {"灰模四视图": "quad", "彩色四视图": "color"}

    def process(self, files, base, include, gray_prompt, color_prompt):
        p = base.branch()
        ref = "face" if self.part == "hair" else "body"
        for suffix, path in files.items():
            p.put(self.part + "." + suffix, path, [ref], "节点上传原图")
        return super().run(p, include, gray_prompt, color_prompt)


class Hair(Part):
    part = "hair"


class Top(Part):
    part = "top"


class Bottom(Part):
    part = "bottom"


class Footwear(Slots, core.Footwear):
    slots = {"鞋子": "shoe", "袜子": "sock"}

    def process(self, files, role, shoe_pct, sock_pct):
        p = role.branch()
        attach(p, files, {"shoe": ["body"], "sock": ["body"]})
        if len(files) == 2:
            p.use("footwear.recipe", ["body"])
            return p, core.tensor(p.picture("shoe", "sock", size=(560, 385)))
        return super().run(p, shoe_pct, sock_pct)


from . import modules
