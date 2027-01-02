"""Export a KK Type 01 head handoff. All output is staged before publication."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile


def unpack_source(archive_path, directory):
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        if names.count("handoff.json") != 1:
            raise ValueError("建模交付包根目录应有一份 handoff.json")
        handoff = json.loads(archive.read("handoff.json"))
        model = handoff["model"]
        binding = handoff.get("mouth_binding")

        def copy_member(name, destination):
            if not isinstance(name, str) or names.count(name) != 1:
                raise ValueError(f"Missing or ambiguous archive member: {name}")
            with archive.open(name) as member, destination.open("wb") as output:
                shutil.copyfileobj(member, output)

        source = directory / "head.blend"
        copy_member(model, source)
        if digest(source) != handoff["model_sha256"]:
            raise ValueError("Head model fingerprint differs from handoff.json")
        if binding:
            copy_member(binding, directory / "bindings.json")
        return source, model, binding


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blend", required=True, type=Path, help="Head .blend or modeling handoff .zip")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--blender", required=True)
    parser.add_argument("--bindings", type=Path, help="Override the accompanying mouth bindings")
    args = parser.parse_args()
    original = args.blend.resolve(strict=True)
    destination = args.output.resolve()
    if destination.exists():
        parser.error("Choose a new output directory")
    resources = Path(__file__).resolve().with_name("kk_head_transfer")
    if args.bindings and not args.bindings.is_file():
        parser.error("Specified bindings file does not exist")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, ignore_cleanup_errors=True) as temp:
        source = original
        source_label = str(original)
        bindings_label = None
        if original.suffix.lower() == ".zip":
            source, model, binding = unpack_source(original, Path(temp))
            source_label = f"{original}!/{model}"
            if binding:
                bindings_label = f"{original}!/{binding}"
        bindings = args.bindings or source.with_name("bindings.json")
        if not args.bindings and not bindings.is_file():
            bindings = source.with_name("mouth_bindings.json")
        stage = Path(temp) / "handoff"
        stage.mkdir()
        source_hash = digest(source)
        shutil.copy2(resources / "native_type01.json", stage)
        if bindings.is_file():
            shutil.copy2(bindings, stage / "bindings.json")
            if args.bindings or not bindings_label:
                bindings_label = str(bindings.resolve())
        subprocess.run([args.blender, "-b", "--factory-startup", "--disable-autoexec", str(source),
                        "--python-exit-code", "1", "-P", str(resources / "export.py"), "--", str(stage)], check=True)
        if digest(source) != source_hash:
            raise ValueError("Source changed during export")
        from kk_head_transfer.atlas import flatten
        flatten(stage)
        if source != original:
            geometry = stage / "geometry.json"
            contract = json.loads(geometry.read_text(encoding="utf8"))
            contract["source"] = source_label
            geometry.write_text(json.dumps(contract), encoding="utf8")
        files = {p.relative_to(stage).as_posix(): digest(p) for p in sorted(stage.rglob("*")) if p.is_file()}
        report = dict(schema=1, source=source_label, source_sha256=source_hash, files_sha256=files,
                      bindings_source=bindings_label,
                      maker_visual_review="pending")
        (stage / "manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
        stage.rename(destination)
    print(destination)


if __name__ == "__main__":
    main()
