"""Native material, mesh and expression helpers."""
import copy,hashlib,io,json,struct
from collections import Counter
from pathlib import Path
import numpy as np
import UnityPy
from PIL import Image

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def ptr(pid):
    return {"m_FileID": 0, "m_PathID": pid}

def eye_image(folder, entry):
    image = Image.open(folder / entry["image"]).convert("RGBA")
    if entry["color"] is not None:
        rgb = np.array(entry["color"][:3])
        srgb = np.where(rgb <= .0031308, 12.92*rgb, 1.055*rgb**(1/2.4)-.055)
        solid = Image.new("RGBA", image.size, tuple(np.rint(255*srgb).astype(int)) + (255,))
        solid.putalpha(image.getchannel("A"))
        return solid
    return image

def clone(template, unique_name):
    obj = copy.copy(template)
    pid = int.from_bytes(hashlib.sha256(unique_name.encode()).digest()[:8], "little", signed=True)
    if not pid or pid in template.assets_file.objects:
        raise ValueError("Asset ID collision: " + unique_name)
    obj.path_id = pid
    template.assets_file.objects[pid] = obj
    return obj

def create_layer(template_mat, template_tex, name, image):
    tex_obj = clone(template_tex, name + "_texture")
    tex = tex_obj.read()
    tex.set_image(image, target_format=4, mipmap_count=8)
    tex.m_Name = name + "_texture"
    tex.m_TextureSettings.m_WrapMode = 1
    tex.m_TextureSettings.m_FilterMode = 2
    tex.save()
    mat_obj = clone(template_mat, name)
    mat = mat_obj.read_typetree()
    mat["m_Name"] = name
    props = mat["m_SavedProperties"]
    slot = dict(props["m_TexEnvs"])["_MainTex"]
    slot.update(m_Texture=ptr(tex_obj.path_id), m_Scale={"x": 1., "y": 1.}, m_Offset={"x": 0., "y": 0.})
    dict(props["m_Colors"])["_Color"].update(dict.fromkeys("rgba", 1.))
    mat_obj.save_typetree(mat)
    return mat_obj, tex_obj

def uv_view(mesh, buf):
    data = mesh["m_VertexData"]
    channels = [c for c in data["m_Channels"] if c["dimension"]]
    uv = data["m_Channels"][3]
    if uv != dict(stream=1, offset=0, format=0, dimension=2) or any(c["format"] for c in channels):
        raise ValueError("Unsupported KK UV layout")
    stride = [max(c["offset"] + 4*c["dimension"] for c in channels if c["stream"] == s) for s in (0, 1)]
    n = data["m_VertexCount"]
    return np.ndarray((n, 2), dtype="<f4", buffer=buf, offset=(n*stride[0]+15)//16*16,
                      strides=(stride[1], 4))

def indices(mesh):
    return np.frombuffer(bytes(mesh["m_IndexBuffer"]), dtype="<u2").reshape(-1, 3)

def tri_key(triangle):
    return tuple(sorted(map(int, triangle)))

def repack_mesh(mesh, entries, reserved_slots):
    original = indices(mesh)
    slots = {tri_key(tri): i for i, item in enumerate(entries) for tri in item["triangles"]}
    if len(slots) != len(original) or set(slots) != set(map(tri_key, original)):
        raise ValueError("Source and native triangles differ: " + mesh["m_Name"])
    buf = bytearray(mesh["m_VertexData"]["m_DataSize"])
    uv = uv_view(mesh, buf)
    assignments = {}
    for item in entries:
        for vertex, coords in item["uv"].items():
            if assignments.setdefault(int(vertex), coords) != coords:
                raise ValueError("Conflicting UVs at a material boundary")
    if len(assignments) != len(uv):
        raise ValueError("Unassigned UV vertices")
    for vertex, coords in assignments.items():
        uv[vertex] = coords
    mesh["m_VertexData"]["m_DataSize"] = bytes(buf)
    sub, = mesh["m_SubMeshes"]
    # KK writes eyeliner slots 0/1, and eyebrow/lower slot 0. Leave those slots
    # addressable, with all visible triangles assigned to the following slots.
    mesh["m_SubMeshes"] = [dict(sub, firstByte=0, indexCount=0, firstVertex=0, vertexCount=0)
                           for _ in range(reserved_slots)]
    out = bytearray()
    for slot in range(len(entries)):
        tris = np.array([tri for tri in original if slots[tri_key(tri)] == slot], dtype="<u2")
        mesh["m_SubMeshes"].append(dict(sub, firstByte=len(out), indexCount=tris.size,
                                        firstVertex=int(tris.min()), vertexCount=int(tris.max()-tris.min())+1,
                                        localAABB=mesh["m_LocalAABB"]))
        out.extend(tris.tobytes())
    mesh["m_IndexBuffer"] = bytes(out)

def add_preloads(bundle_object, relations):
    tree = bundle_object.read_typetree()
    table = tree["m_PreloadTable"]
    seen = set()
    for key, item in tree["m_Container"]:
        start = item["preloadIndex"]
        deps = table[start:start+item["preloadSize"]]
        local = {p["m_PathID"] for p in deps if p["m_FileID"] == 0}
        extra = {pid for renderer, ids in relations.items() if renderer in local for pid in ids}
        if extra:
            item.update(preloadIndex=len(table), preloadSize=len(deps)+len(extra))
            table.extend(deps + [ptr(i) for i in sorted(extra)])
            if key.endswith("/p_cf_head_00.prefab"):
                seen.update(extra)
    if seen != set().union(*relations.values()):
        raise ValueError("Head prefab does not preload all eye materials and images")
    bundle_object.save_typetree(tree)

def read_parts(env):
    objects = {o.path_id: o for o in env.objects}
    renderers = {}
    for obj in objects.values():
        if obj.type.name == "SkinnedMeshRenderer":
            r = obj.read_typetree()
            mesh = objects[r["m_Mesh"]["m_PathID"]]
            renderers[objects[r["m_GameObject"]["m_PathID"]].read_typetree()["m_Name"]] = (obj, mesh)
    return objects, renderers

def local_matrix(transform):
    x, y, z, w = (transform["m_LocalRotation"][axis] for axis in "xyzw")
    rotation = np.array([
        [1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
        [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
        [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)],
    ])
    matrix = np.eye(4)
    matrix[:3, :3] = rotation @ np.diag([transform["m_LocalScale"][axis] for axis in "xyz"])
    matrix[:3, 3] = [transform["m_LocalPosition"][axis] for axis in "xyz"]
    return matrix

def hierarchy(objects, game_id, parent=None):
    game_object = objects[game_id].read_typetree()
    components = [objects[p["component"]["m_PathID"]] for p in game_object["m_Component"]]
    transform = next(c for c in components if c.type.name == "Transform").read_typetree()
    matrix = local_matrix(transform)
    if parent is not None:
        matrix = parent @ matrix
    yield game_object["m_Name"], matrix, components
    for child in transform["m_Children"]:
        child_transform = objects[child["m_PathID"]].read_typetree()
        yield from hierarchy(objects, child_transform["m_GameObject"]["m_PathID"], matrix)

def local_trs(transform):
    position = [transform["m_LocalPosition"][k] for k in "xyz"]
    scale = [transform["m_LocalScale"][k] for k in "xyz"]
    rotation = local_matrix(transform)[:3,:3] / np.array(scale)[None,:]
    # Unity Quaternion.Euler applies Z, X, Y in that order.
    x = np.arcsin(np.clip(-rotation[1,2], -1., 1.))
    if abs(np.cos(x)) > 1e-7:
        y = np.arctan2(rotation[0,2], rotation[2,2])
        z = np.arctan2(rotation[1,0], rotation[1,1])
    else:
        y, z = np.arctan2(-rotation[2,0], rotation[0,0]), 0.
    return [*position, *np.rad2deg([x,y,z]), *scale]

def freeze(env):
    objects = {obj.path_id:obj for obj in env.objects}
    prefab, = (ptr for name,ptr in env.container.items() if name.endswith("/p_cf_head_00.prefab"))
    rest = {}
    for name,_,components in hierarchy(objects,prefab.path_id):
        node, = (o for o in components if o.type.name=="Transform")
        rest[name] = local_trs(node.read_typetree())
    text, = (o for o in objects.values() if o.type.name=="TextAsset" and o.peek_name()=="cf_anmShapeHead_00")
    original = text.read_typetree()["m_Script"].encode("utf8","surrogateescape")
    stream = io.BytesIO(original)
    changed = bytearray(original)
    count, = struct.unpack("<i",stream.read(4))
    for _ in range(count):
        name = stream.read(stream.read(1)[0]).decode()
        frames, = struct.unpack("<i",stream.read(4))
        if name not in rest and name != "cf_head_shapeanime":
            raise ValueError("Unrecognized face-shape track: "+name)
        for _ in range(frames):
            start = stream.tell()
            stream.read(40)
            if name in rest:
                struct.pack_into("<9f",changed,start+4,*rest[name])
    raw = text.get_raw_data()
    if stream.tell()!=len(original) or raw.count(original)!=1:
        raise ValueError("Unexpected native shape-track format")
    text.set_raw_data(raw.replace(original,changed))
    return bytes(changed)
