"""Read KK head renderers and Unity local transforms for slider and mouth extraction."""
import numpy as np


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
