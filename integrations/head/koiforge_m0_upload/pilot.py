"""Pure checks shared by the launcher and the M0 publication node."""

LABELS = {
    "face": "正面头像", "body": "全身 T-Pose", "bald": "成品光头", "mask": "五官分区",
    "baldBase": "基础光头", "maskBase": "基础分区", "baldV2": "V2 参考图",
    "iris": "单虹膜", "irisCalibration": "双眼校准", "ear": "侧耳", "eyelidL": "左下眼睑",
    "eyelidR": "右下眼睑", "closed": "闭眼图", "marks": "标点引导图", "marks.points": "身体标点",
    "bodyQuad": "身体四视图", "bodyQuad.aligned": "对齐四视图", "shoe": "鞋子", "sock": "袜子",
    **{p + ".quad": "灰模四视图" for p in ("hair", "top", "bottom")},
    **{p + ".color": "彩色四视图" for p in ("hair", "top", "bottom")},
}
REQUIRED = {
    "原图": ("face", "body"), "光头分区": ("bald", "mask"),
    "五官": ("ear", "eyelidL", "eyelidR"), "身体": ("marks", "marks.points", "bodyQuad"),
    "头发": ("hair.quad", "hair.color"), "上装": ("top.quad", "top.color"),
    "下装": ("bottom.quad", "bottom.color"), "鞋袜": ("shoe", "sock"),
}


def missing(info):
    part = info["part"]
    files = info["files"]
    keys = ("face",) if part == "原图" and info.get("version", "").startswith("h") else REQUIRED[part]
    absent = [LABELS[k] for k in keys if k not in files]
    if part == "五官" and not ("iris" in files or "irisCalibration" in files):
        absent.append("单虹膜或双眼校准")
    if part == "光头分区" and len(absent) == 2:
        steps = [LABELS[k] for k in ("baldBase", "maskBase", "baldV2") if k not in files]
        if steps:
            return "融合还缺" + "、".join(steps) + "，也可直接上传成品光头和五官分区"
    return "缺少" + "、".join(absent) if absent else ""


def conflict(info, selected):
    part = info["part"]
    if part == "原图":
        return ""
    if "原图" not in selected:
        return "请先采用原图"
    if selected["原图"]["pair"] != info["pair"]:
        return "与采用的原图不一致"
    if part == "五官" and "光头分区" not in selected:
        return "请先采用完整的光头分区"
    for name, version in info["module_refs"].items():
        if name not in selected or selected[name]["version"] != version:
            return f"依赖{name} {version}，请采用匹配版本"
    for ref in info["inputs"]:
        parent = selected.get(ref["part"])
        if not parent:
            if ref["version_id"]:
                return "缺少已引用的" + ref["part"]
            continue
        if ref["version_id"] and ref["version_id"] != parent["version_id"]:
            return "上游版本标识不一致，请检查" + ref["part"]
        slot = ref["slot"]
        if parent["files"].get(slot, {}).get("sha256") != ref["sha256"]:
            return ref["part"] + "的" + LABELS.get(slot, slot) + "已变化"
    return ""


def check(selected):
    hashes = {}
    for name, info in selected.items():
        error = missing(info) or conflict(info, selected)
        if error:
            raise ValueError(f"{name} {info['version']} · {error}")
        for key, item in info["files"].items():
            if hashes.setdefault(key, item["sha256"]) != item["sha256"]:
                raise ValueError("所选模块存在冲突，请核对" + LABELS.get(key, key))
