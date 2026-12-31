"""Native head operation catalog. Descriptors contain UI data, never import paths."""
import json
from pathlib import Path
import sys


def configure(root):
    import head_context
    runtime = str(Path(__file__).resolve().parents[3] / "runtime")
    if runtime not in sys.path:
        sys.path.insert(0, runtime)
    head_context.configure(root)


def builtins(images):
    specs = json.loads(Path(__file__).with_name("builtins.json").read_bytes())
    specs["LoadImage"]["inputs"]["image"].update(choices=images, default=images[0] if images else "")
    return specs


def choices(source):
    if source == "published":
        from custom_nodes.koiforge_kkm_v2.sources import choices as versions
        return versions()
    if source == "characters":
        from custom_nodes.koiforge_character import source_dir, DIRECT
        base = source_dir()
        names = sorted(p.name for p in base.iterdir() if p.is_dir()) if base.exists() else []
        return names + [DIRECT]
    if source == "legacy":
        from custom_nodes.koiforge_kkm import inputs
        base = inputs()
        names = sorted(p.name for p in base.iterdir() if p.is_dir()) if base.exists() else []
        return names or ["请准备角色素材目录"]
    raise ValueError("未知的素材来源 " + source)


def prompt(key):
    if key == "v2":
        from custom_nodes.koiforge_combo import PROMPT
        return PROMPT
    from custom_nodes.koiforge_character.library import PROMPTS
    return PROMPTS[key]


def load(names, images):
    from operations import handlers
    specs = builtins(images)
    definitions = json.loads(Path(__file__).with_name("head_operations.json").read_bytes())
    functions = {}
    warnings = []
    for name in names:
        try:
            actions = handlers(name)
            group = {k: v for k, v in definitions.items() if v["package"] == name}
            if group.keys() != actions.keys() or specs.keys() & group.keys():
                raise ValueError("制作操作与参数清单不一致")
            for info in group.values():
                for field in info["inputs"].values():
                    if "optionsFrom" in field:
                        items = choices(field.pop("optionsFrom"))
                        field.update(choices=items, default=items[0])
                    if "prompt" in field:
                        field["default"] = prompt(field.pop("prompt"))
            specs.update(group)
            functions.update(actions)
        except Exception as exc:
            warnings.append(f"{name} · {exc}")
    return specs, functions, warnings
