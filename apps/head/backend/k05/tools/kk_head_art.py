"""把几何 zipmod 换成带贴图的成品头（塔菲那条链路的第 4 段）。

输入是 build_kk_native_head.py 打出来的几何包、投影图集（projection.png/json）、
可选的眉毛/眼线/瞳位图清单（source_art.json），以及原版 bo_head_00 和不透明皮肤 shader。
输出是可直接放进 mods 的 zipmod。

几何段保持逐字节不变：只重建材质、贴图、形态键数据与挂点绑定。
"""
import argparse
import hashlib
import io
import json
import struct
import sys
import zipfile
from pathlib import Path

import numpy as np
import UnityPy
from PIL import Image

import layers as h
from layers import hierarchy, freeze
import os


MOUNT = "cf_J_FaceUp_ty"
ATLAS_SIZE = 2048
SHAPE_ASSET = "cf_anmShapeHead_00"
IRIS_GAZE_BUNDLE = Path(os.environ["K05_SHADERS"]) / "fixed_iris_gaze.bundle"


def srgb(x):
    value = np.clip(x, 0, 1)
    return np.rint(np.clip(np.where(value <= .0031308, 12.92 * value, 1.055 * value ** (1 / 2.4) - .055), 0, 1) * 255).astype("uint8")


def linear(x):
    return np.where(x <= .04045, x / 12.92, ((x + .055) / 1.055) ** 2.4)


def read_package(package):
    package = Path(package)
    if package.suffix=='.unity3d':
        path='abdata/chara/scripttoblender/'+package.name
        files={'manifest.xml':(package.parent/'manifest.xml').read_bytes(),path:package.read_bytes(),
               'abdata/list/characustom/scripttoblender/'+package.stem+'.csv':(package.parent/'registration.csv').read_bytes()}
        if hashlib.sha256(files[path]).hexdigest()!=json.loads((package.parent/'package_report.json').read_text(encoding='utf8'))['package_sha256']:
            raise ValueError('几何数据指纹不一致')
        return package,files,path
    with zipfile.ZipFile(package) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    path, = [name for name in files if name.endswith(".unity3d")]
    return package, files, path


def reload_env(env):
    return UnityPy.load(next(iter(env.files.values())).save(packer="lz4"))


def scale_shape_vertices(mesh, factor):
    """缩放形态帧里的顶点位移。

    m_VertexData 只决定静止姿态；表情写入权重后，引擎用的是 m_Shapes.vertices
    里的位移。只缩静止网格会让隐藏部件在眨眼/眉形到 100% 时按原尺寸长回来。
    这里把每个帧的位移按同一比例缩放，保证静止和表情状态尺寸一致。
    """
    shapes = mesh.get("m_Shapes") or {}
    frames = shapes.get("vertices") or []
    for frame in frames:
        vertex = frame.get("vertex")
        if not isinstance(vertex, dict):
            continue
        for axis in "xyz":
            if axis in vertex:
                vertex[axis] = float(vertex[axis]) * factor


def scale_local_bounds(mesh, centre, factor):
    """同步缩放 m_LocalAABB，避免 Unity 视野裁剪拿旧包围盒。"""
    bounds = mesh.get("m_LocalAABB")
    if not isinstance(bounds, dict):
        return
    center = bounds.get("m_Center")
    extent = bounds.get("m_Extent")
    if isinstance(center, dict):
        for axis, index in zip("xyz", range(3)):
            if axis in center:
                center[axis] = float(centre[index] + (float(center[axis]) - centre[index]) * factor)
    if isinstance(extent, dict):
        for axis in "xyz":
            if axis in extent:
                extent[axis] = float(extent[axis]) * factor


def scale_eye_meshes(renderers, names, factor):
    """按网格自身重心缩放指定部件。

    眼球用它让虹膜盖住原版眼白；眉毛/眼线用它缩到看不见，
    避免和画在皮肤上的五官叠成两层。静止网格、形态帧和包围盒必须一起缩。
    """
    if factor == 1.0:
        return {}
    scaled = {}
    for name in names:
        if name not in renderers:
            continue
        renderer_obj, mesh_obj = renderers[name]
        mesh = mesh_obj.read_typetree()
        data = mesh["m_VertexData"]
        raw = bytearray(data["m_DataSize"])
        channels = [channel for channel in data["m_Channels"] if channel["dimension"]]
        stride = max(channel["offset"] + 4 * channel["dimension"] for channel in channels if channel["stream"] == 0)
        view = np.ndarray((data["m_VertexCount"], 3), dtype="<f4", buffer=raw, strides=(stride, 4))
        centre = view.mean(axis=0)
        view[:] = centre + (view - centre) * factor
        data["m_DataSize"] = bytes(raw)
        scale_shape_vertices(mesh, factor)
        scale_local_bounds(mesh, centre, factor)
        mesh_obj.save_typetree(mesh)
        scaled[name] = float(factor)
    return scaled


def grade_skin(image, saturation=1.0, gain=1.0):
    """默认保留原图肤色，仅在显式指定调色参数时转换。"""
    if saturation == gain == 1.0:
        return image.convert("RGBA")
    data = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    grey = (data @ np.array([.299, .587, .114], dtype=np.float32))[..., None]
    data = np.clip((grey + (data - grey) * saturation) * gain, 0, 1)
    return Image.fromarray(np.rint(data * 255).astype("uint8")).convert("RGBA")


def iris_ball(image):
    rgba = image.convert("RGBA")
    pixels = np.asarray(rgba.convert("RGB")).astype(float)
    mask = (255.0 - pixels).max(axis=2) > 26
    if not mask.any():
        return rgba
    rows, columns = np.where(mask)
    top, bottom = int(rows.min()), int(rows.max()) + 1
    left, right = int(columns.min()), int(columns.max()) + 1
    side = max(bottom - top, right - left)
    centre_y, centre_x = (top + bottom) / 2, (left + right) / 2
    box = (int(round(centre_x - side / 2)), int(round(centre_y - side / 2)),
           int(round(centre_x + side / 2)), int(round(centre_y + side / 2)))
    cropped = rgba.crop(box)
    mask_pixels = np.asarray(cropped.convert("RGB")).astype(float).max(axis=2) < 246
    alpha = np.where(mask_pixels, 255, 0).astype("uint8")
    cropped.putalpha(Image.fromarray(alpha))
    return cropped


def iris_texture(image, mask):
    """Bake the Blender UV disk without moving or cropping its painted pixels."""
    if mask is None:
        return iris_ball(image)
    rgba = image.convert("RGBA")
    x, y = np.meshgrid((np.arange(rgba.width) + .5) / rgba.width,
                       1 - (np.arange(rgba.height) + .5) / rgba.height)
    cx, cy = mask["center"]
    inside = (x - cx)**2 + (y - cy)**2 < mask["radius"]**2
    rgba.putalpha(Image.fromarray(np.where(inside, 255, 0).astype("uint8")))
    return rgba


def art_pass(env, objects, renderers, art_folder, prefix):
    """把眉、眼线、瞳的位图做成各自独立的材质层。"""
    entries_by_part = json.loads((art_folder / "source_art.json").read_text(encoding="utf8"))
    template_tex, = [o for o in objects.values() if o.type.name == "Texture2D" and o.peek_name() == "cf_t_tooth_00"]
    relations = {}
    placed = {}
    expected = {}
    gaze_parts = {}
    donor = UnityPy.load(str(IRIS_GAZE_BUNDLE))
    source_shader, = (obj for obj in donor.objects if obj.type.name == "Shader")
    gaze_material, = (obj for obj in donor.objects if obj.type.name == "Material")
    gaze_shader = h.clone(next(obj for obj in objects.values() if obj.type.name == "Shader"), prefix + "FixedIrisGaze")
    gaze_shader.set_raw_data(source_shader.get_raw_data())
    for name, entries in entries_by_part.items():
        renderer_obj, mesh_obj = renderers[name]
        renderer, mesh = renderer_obj.read_typetree(), mesh_obj.read_typetree()
        original_slots = renderer["m_Materials"]
        iris = name.endswith("02")
        # KK writes gaze to the first material. The iris shader reads that
        # transform while sampling a separate, fixed texture.
        if iris:
            if len(entries) != 1:
                raise ValueError(f"{name}: expected a single iris material")
            native_uv = h.uv_view(mesh, bytes(mesh["m_VertexData"]["m_DataSize"])).astype(float)
        h.repack_mesh(mesh, entries, 0 if iris else len(original_slots))
        if iris:
            mesh["m_Name"] = prefix + name
        mesh_obj.save_typetree(mesh)
        slots = [] if iris else original_slots.copy()
        deps = set()
        for index, entry in enumerate(entries):
            picture = h.eye_image(art_folder, entry)
            if iris:
                picture = iris_texture(picture, entry.get("iris_mask"))
            template = objects[original_slots[0]["m_PathID"]]
            material, texture = h.create_layer(template, template_tex,
                                               f"{prefix}{name}_{index}", picture)
            if iris:
                properties = gaze_material.read_typetree()
                properties["m_Name"] = f"{prefix}{name}_{index}"
                properties["m_Shader"] = h.ptr(gaze_shader.path_id)
                saved = properties["m_SavedProperties"]
                iris_slot = dict(saved["m_TexEnvs"])["_STBIris"]
                iris_slot["m_Texture"] = h.ptr(texture.path_id)
                colours = dict(saved["m_Colors"])
                mapped_uv = h.uv_view(mesh, bytes(mesh["m_VertexData"]["m_DataSize"])).astype(float)
                native_centred = native_uv - native_uv.mean(axis=0)
                mapped_centred = mapped_uv - mapped_uv.mean(axis=0)
                gain = (native_centred * mapped_centred).sum(axis=0) / (native_centred**2).sum(axis=0)
                if not np.isfinite(gain).all() or np.any(gain == 0):
                    raise ValueError(f"{name}: invalid native gaze UV scale")
                colours["_STBGazeGain"].update(r=float(gain[0]), g=float(gain[1]))
                gaze_parts[name] = {"gain": gain.tolist(), "fixed_texture_sha256": hashlib.sha256(picture.tobytes()).hexdigest()}
                material.save_typetree(properties)
                expected[texture.path_id] = hashlib.sha256(picture.tobytes()).digest()
                deps.add(gaze_shader.path_id)
            slots.append(h.ptr(material.path_id))
            deps.update((texture.path_id, material.path_id))
        relations[renderer_obj.path_id] = deps
        renderer["m_Materials"] = slots
        renderer_obj.save_typetree(renderer)
        placed[name] = [f"{prefix}{name}_{i}" for i in range(len(entries))]
    h.add_preloads(next(o for o in objects.values() if o.type.name == "AssetBundle"), relations)
    return placed, expected, gaze_parts


def shape_rewrite(objects, env, renderers, stock_path):
    """把挂点祖先链的形态键数据按名字替换成原版，保证 KK 表情可用。"""
    prefab_key, = [key for key in env.container if key.endswith("/p_cf_head_00.prefab")]
    prefab = env.container[prefab_key]
    nodes = {name: (matrix, children) for name, matrix, children in hierarchy(objects, prefab.path_id)}
    mount = next(child for child in nodes[MOUNT][1] if child.type.name == "Transform")
    ancestors = set()
    transform = mount
    while transform:
        tree = transform.read_typetree()
        ancestors.add(objects[tree["m_GameObject"]["m_PathID"]].peek_name())
        transform = objects.get(tree["m_Father"]["m_PathID"])

    def asset(source):
        return next(o for o in source.objects if o.type.name == "TextAsset" and o.peek_name() == SHAPE_ASSET)

    def payload(obj):
        return obj.read_typetree()["m_Script"].encode("utf8", "surrogateescape")

    stock = UnityPy.load(str(stock_path))
    stock_data = payload(asset(stock))
    target = asset(env)
    old = payload(target)
    new = bytearray(old)
    cursor = io.BytesIO(old)
    replaced = []
    for _ in range(struct.unpack("<i", cursor.read(4))[0]):
        name = cursor.read(cursor.read(1)[0]).decode()
        length = struct.unpack("<i", cursor.read(4))[0] * 40
        position = cursor.tell()
        if name in ancestors:
            new[position:position + length] = stock_data[position:position + length]
            replaced.append(name)
        cursor.read(length)
    if len(old) != len(stock_data):
        raise ValueError(f"形态数据长度不一致：几何包 {len(old)} / 原版 {len(stock_data)}")
    if new == old:
        raise ValueError("形态数据没有替换到任何通道，检查挂点祖先链")
    target.set_raw_data(target.get_raw_data().replace(old, bytes(new)))
    return nodes, mount, replaced


def bind_mount(objects, renderers, nodes, mount, names):
    """把作者部件重绑到挂点单骨骼；原版保留部件保持不动。"""
    face = renderers["cf_O_face"][1].read_typetree()
    face_renderer = renderers["cf_O_face"][0].read_typetree()
    index = face_renderer["m_Bones"].index(h.ptr(mount.path_id))
    bone_hash = face["m_BoneNameHashes"][index]
    bound = []
    for name in names:
        renderer_obj, mesh_obj = renderers[name]
        renderer, mesh = renderer_obj.read_typetree(), mesh_obj.read_typetree()
        if h.ptr(mount.path_id) not in renderer["m_Bones"]:
            renderer["m_Bones"].append(h.ptr(mount.path_id))
            mesh["m_BoneNameHashes"].append(bone_hash)
            bind = np.linalg.inv(nodes[MOUNT][0]) @ nodes[name][0]
            mesh["m_BindPose"].append({f"e{i}{j}": float(bind[i, j]) for i in range(4) for j in range(4)})
            renderer_obj.save_typetree(renderer)
        local = renderer["m_Bones"].index(h.ptr(mount.path_id))
        for vertex in mesh["m_Skin"]:
            for slot in range(4):
                vertex[f"boneIndex[{slot}]"] = local if not slot else 0
                vertex[f"weight[{slot}]"] = 0. if slot else 1.
        mesh_obj.save_typetree(mesh)
        bound.append(name)
    return bound


def sample_projection(pixels, uv):
    height, width = pixels.shape[:2]
    xy = uv * [width, -height] + [-.5, height - .5]
    xy = np.clip(xy, 0, [width - 1.001, height - 1.001])
    ij = xy.astype(int)
    fx, fy = (xy - ij).T
    x, y = ij.T
    top = (1 - fx)[:, None] * pixels[y, x] + fx[:, None] * pixels[y, x + 1]
    bottom = (1 - fx)[:, None] * pixels[y + 1, x] + fx[:, None] * pixels[y + 1, x + 1]
    return top * (1 - fy)[:, None] + bottom * fy[:, None]


def skin_pass(env, objects, renderers, folder, projection, prefix, shader_bundle,
              skin_sat=1.0, skin_gain=1.0):
    """按投影逐三角展开 2048 图集，换成不透明皮肤 shader。"""
    template = objects[renderers["cf_Ohitomi_L"][0].read_typetree()["m_Materials"][0]["m_PathID"]]
    template_tex, = [o for o in objects.values() if o.type.name == "Texture2D" and o.peek_name() == "cf_t_tooth_00"]
    donor = UnityPy.load(str(shader_bundle))
    source_shader = next(o for o in donor.objects if o.type.name == "Shader")
    shader = h.clone(next(o for o in objects.values() if o.type.name == "Shader"), prefix + "OpaqueSkin")
    shader.set_raw_data(source_shader.get_raw_data())

    relations, expected, built = {}, {}, []
    for name, info in projection.items():
        with Image.open(folder / info.get("image", "projection.png")) as image:
            proj = linear(np.asarray(image.convert("RGB")) / 255.)
        renderer_obj, mesh_obj = renderers[name]
        renderer, mesh = renderer_obj.read_typetree(), mesh_obj.read_typetree()
        uv = h.uv_view(mesh, bytes(mesh["m_VertexData"]["m_DataSize"]))
        original = h.indices(mesh)
        side = np.array(info["side"])
        weights = np.array(info["weight"])
        slot_sides = {
            slot: np.asarray(material.get("side", side))
            for slot, material in info.get("skin_materials", {}).items()
        }
        vertex_sides = {
            slot: np.asarray(material["side_vertex_rgb"])
            for slot, material in info.get("skin_materials", {}).items()
            if "side_vertex_rgb" in material
        }
        direct_slots = {
            slot for slot, material in info.get("skin_materials", {}).items() if material.get("direct")
        }
        overlays = {}
        for slot, material in info.get("skin_materials", {}).items():
            if "overlay" in material:
                with Image.open(folder / material["overlay"]) as image:
                    rgba = np.asarray(image.convert("RGBA")) / 255.
                rgba[..., :3] = linear(rgba[..., :3])
                overlays[slot] = rgba
        submesh, = mesh["m_SubMeshes"]
        slots = renderer["m_Materials"]
        submeshes = [dict(submesh, indexCount=0, vertexCount=0)]
        buffer = bytearray()
        relations[renderer_obj.path_id] = set()
        groups = {}
        atlases = {}
        coverage = {}
        triangles = 0
        for triangle in info["tris"]:
            ids = triangle["ids"]
            slot = triangle["slot"]
            groups.setdefault(slot, set()).add(h.tri_key(ids))
            if slot == 1:
                continue
            slot_side = slot_sides.get(slot, side)
            if slot not in atlases:
                atlases[slot] = np.full((ATLAS_SIZE, ATLAS_SIZE, 3), srgb(slot_side), dtype="uint8")
                coverage[slot] = np.full((ATLAS_SIZE, ATLAS_SIZE), -np.inf, dtype=np.float32)
            atlas = atlases[slot]
            destination = uv[ids].astype(float) * [ATLAS_SIZE, -ATLAS_SIZE] + [-.5, ATLAS_SIZE - .5]
            low = np.maximum(0, np.floor(destination.min(0) - 2).astype(int))
            high = np.minimum(ATLAS_SIZE - 1, np.ceil(destination.max(0) + 2).astype(int))
            basis = (destination[1:] - destination[0]).T
            if abs(np.linalg.det(basis)) < 1e-7:
                continue
            yy, xx = np.mgrid[low[1]:high[1] + 1, low[0]:high[0] + 1]
            points = np.stack([xx, yy], axis=-1)
            bary = (points - destination[0]) @ np.linalg.inv(basis).T
            bary = np.concatenate((1 - bary.sum(-1, keepdims=True), bary), axis=-1)
            margin = np.min(bary, axis=2)
            prior = coverage[slot][yy, xx]
            keep = (margin >= -.005) & (margin > prior)
            if not keep.any():
                continue
            coverage[slot][yy[keep], xx[keep]] = margin[keep]
            weights_at = bary[keep]
            colour = sample_projection(proj, weights_at @ np.array(triangle["uv"]))
            if slot not in direct_slots:
                base = weights_at @ vertex_sides[slot][ids] if slot in vertex_sides else slot_side
                colour = base + (colour - base) * (weights_at @ weights[ids])[:, None]
            if slot in overlays:
                overlay_uv = weights_at @ np.array(triangle["overlay_uv"])
                overlay = sample_projection(overlays[slot], overlay_uv)
                alpha = overlay[:, 3:4] * np.all((overlay_uv >= 0) & (overlay_uv <= 1), axis=1)[:, None]
                colour += (overlay[:, :3] - colour) * alpha
            atlas[yy[keep], xx[keep]] = srgb(colour)
        for slot, keys in sorted(groups.items()):
            tris = np.array([t for t in original if h.tri_key(t) in keys], dtype="<u2")
            if len(tris) != len(keys):
                raise ValueError(f"{name} 槽位 {slot} 三角数量不一致")
            # 各皮肤分区独立烘焙，避免原生 UV 重叠时脸与耳部互相覆盖。
            if slot == 1:
                image = Image.new("RGBA", (8, 8), tuple(srgb(np.array(info["oral"]))) + (255,))
            else:
                image = grade_skin(Image.fromarray(atlases[slot]), skin_sat, skin_gain)
            layer, art = h.create_layer(template, template_tex, f"{prefix}{name}{slot}", image)
            material = next(o.read_typetree() for o in donor.objects if o.type.name == "Material")
            material["m_Name"] = f"{prefix}fixed_{name}{slot}"
            material["m_Shader"] = h.ptr(shader.path_id)
            dict(material["m_SavedProperties"]["m_TexEnvs"])["_MainTex"]["m_Texture"] = h.ptr(art.path_id)
            layer.save_typetree(material)
            relations[renderer_obj.path_id].add(shader.path_id)
            expected[art.path_id] = hashlib.sha256(image.tobytes()).digest()
            slots.append(h.ptr(layer.path_id))
            relations[renderer_obj.path_id].update([layer.path_id, art.path_id])
            submeshes.append(dict(submesh, firstByte=len(buffer), firstVertex=int(tris.min()),
                                  vertexCount=int(tris.max() - tris.min()) + 1, indexCount=int(tris.size)))
            buffer.extend(tris.tobytes())
            triangles += len(tris)
        if len(buffer) != len(mesh["m_IndexBuffer"]):
            raise ValueError(f"{name} 索引长度不一致：{len(buffer)} / {len(mesh['m_IndexBuffer'])}")
        mesh.update(m_SubMeshes=submeshes, m_IndexBuffer=bytes(buffer))
        mesh_obj.save_typetree(mesh)
        renderer_obj.save_typetree(renderer)
        result = {"part": name, "materials": len(slots), "triangles": triangles}
        if vertex_sides or direct_slots or overlays:
            result["skin_domains"] = [
                {"slot": slot, "triangles": len(groups[slot]),
                 "vertex_side_color": slot in vertex_sides, "direct_texture": slot in direct_slots,
                 "alpha_overlay": slot in overlays, "covered_texels": int(np.isfinite(coverage[slot]).sum())}
                for slot in sorted(atlases)
            ]
        built.append(result)
    h.add_preloads(next(o for o in objects.values() if o.type.name == "AssetBundle"), relations)
    return expected, built


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--geometry", required=True, help="build_kk_native_head.py 打出来的几何 zipmod")
    parser.add_argument("--projection-dir", default=None, help="含 projection.png/json 的目录，默认几何包上一级")
    parser.add_argument("--art", default=None, help="source_art.json 路径，缺省表示不做眉睫毛位图")
    parser.add_argument("--policy", default=None, help="export_policy.json，默认取几何包同目录")
    parser.add_argument("--stock", required=True, help="原版 abdata/chara/bo_head_00.unity3d")
    parser.add_argument("--shader", required=True, help="不透明皮肤 shader 的 bundle")
    parser.add_argument("--prefix", default="STB_Art_", help="材质与贴图名前缀")
    parser.add_argument("--cab-seed", default=None, help="内部 CAB 名种子，默认取 prefix")
    parser.add_argument("--output", required=True, help="输出的 zipmod 路径")
    parser.add_argument("--eye-scale", type=float, default=1.0,
                        help="眼球网格缩放（1 保持原版；<1 缩小，用于让画在皮肤上的眼睛露出来）")
    parser.add_argument("--skin-sat", type=float, default=1.0, help="皮肤图集饱和度倍数")
    parser.add_argument("--skin-gain", type=float, default=1.0, help="皮肤图集亮度倍数")
    parser.add_argument("--hide-parts", default="",
                        help="缩到不可见的部件（默认空：保留可见眉/眼线；旧图集方案可传逗号分隔部件名）")
    parser.add_argument("--report", default=None, help="可选，写一份 json 报告")
    args = parser.parse_args()

    geometry, files, path = read_package(args.geometry)
    folder = Path(args.projection_dir) if args.projection_dir else geometry.parent
    policy = Path(args.policy) if args.policy else geometry.parent / "export_policy.json"
    authored = json.loads(policy.read_text(encoding="utf8"))["authored"]
    projection = json.loads((folder / "projection.json").read_text(encoding="utf8"))
    if (folder / "native_type01.json").is_file():
        source_projection = json.loads((folder / "projection_source.json").read_text(encoding="utf8"))
        for name, info in projection.items():
            materials = source_projection[name]["projection_materials"]
            info["skin_materials"] = {
                int(slot) + 1 if int(slot) else 0: material for slot, material in materials.items()
            }
            for triangle, source in zip(info["tris"], source_projection[name]["tris"], strict=True):
                if triangle["ids"] != source["ids"] or triangle["slot"] != source["slot"]:
                    raise ValueError(f"{name}: Type 01 投影与源分区的三角面不一致")
                if triangle["slot"] == 0:
                    # Reserve slot 1 for the oral colour even when the source
                    # material indices use a different order.
                    triangle["slot"] = int(source["source_slot"]) + 1 if source["source_slot"] else 0
    env = UnityPy.load(files[path])
    objects, renderers = h.read_parts(env)
    freeze(env)
    env = reload_env(env)
    objects, renderers = h.read_parts(env)

    placed, eye_textures, gaze_parts = {}, {}, {}
    if args.art:
        placed, eye_textures, gaze_parts = art_pass(env, objects, renderers, Path(args.art).parent, args.prefix)
        env = reload_env(env)
        objects, renderers = h.read_parts(env)

    nodes, mount, replaced = shape_rewrite(objects, env, renderers, args.stock)
    bound = bind_mount(objects, renderers, nodes, mount, authored)
    eyes = scale_eye_meshes(renderers, ["cf_Ohitomi_L", "cf_Ohitomi_R", "cf_Ohitomi_L02", "cf_Ohitomi_R02"], args.eye_scale)
    hidden = scale_eye_meshes(renderers, [item.strip() for item in args.hide_parts.split(",") if item.strip()], 0.01)
    env = reload_env(env)
    objects, renderers = h.read_parts(env)
    expected, built = skin_pass(env, objects, renderers, folder, projection, args.prefix, args.shader,
                               args.skin_sat, args.skin_gain)

    bundle, = env.files.values()
    stream, = bundle.files.values()
    seed = args.cab_seed or args.prefix
    bundle.files = {"CAB-" + hashlib.sha256(seed.encode()).hexdigest()[:32]: stream}
    files[path] = bundle.save(packer="lz4")

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError(output)
    with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    with zipfile.ZipFile(output) as archive:
        if archive.testzip():
            raise ValueError("zipmod CRC 校验失败")
        checked = {o.path_id: o for o in UnityPy.load(archive.read(path)).objects}
        for path_id, digest in (expected | eye_textures).items():
            actual = hashlib.sha256(checked[path_id].read().image.convert("RGBA").tobytes()).digest()
            if actual != digest:
                raise ValueError(f"贴图回读不一致：{path_id}")

    report = {
        "prefix": args.prefix,
        "skin_grade": {"saturation": args.skin_sat, "gain": args.skin_gain},
        "geometry": {"path": str(geometry), "sha256": h.sha(geometry)},
        "projection": {"folder": str(folder), "parts": sorted(projection),
                       "images_sha256": {name: h.sha(folder / info.get("image", "projection.png"))
                                         for name, info in projection.items()}},
        "art": {"source": args.art, "placed": placed, "native_gaze": gaze_parts},
        "stock": {"path": str(args.stock), "sha256": h.sha(Path(args.stock))},
        "shader": {"path": str(args.shader), "sha256": h.sha(Path(args.shader))},
        "shape_channels_replaced": replaced,
        "bound_parts": bound,
        "eye_scale": eyes,
        "hidden_parts": hidden,
        "materials": built,
        "output": {"path": str(output), "bytes": output.stat().st_size, "sha256": h.sha(output)},
    }
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")
    print(json.dumps({"output": str(output), "bytes": report["output"]["bytes"],
                      "materials": sum(item["materials"] for item in built)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
