"""Build a complete native head geometry zipmod with mandatory read-back checks."""
import argparse
import csv
import hashlib
import io
import json
import re
import struct
import subprocess
import tempfile
import zipfile
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import msgpack
import numpy as np
import UnityPy

def registration(game, bundle_path, args):
    table_bundle = game / "abdata/list/characustom/00.unity3d"
    for obj in UnityPy.load(str(table_bundle)).objects:
        if obj.type.name != "TextAsset":
            continue
        asset = obj.read()
        if asset.m_Name == "bo_head_00":
            table = msgpack.unpackb(asset.m_Script.encode("utf-8", "surrogateescape"), raw=False, strict_map_key=False)
            break
    else:
        raise ValueError("Native bo_head_00 list not found")
    fields = dict(zip(table["lstKey"], table["dictList"][0], strict=True))
    if table["categoryNo"] != 100 or fields["MainData"] != "p_cf_head_00":
        raise ValueError("Unexpected native head registration")
    fields.update(ID=str(args.id), Name=args.name, MainManifest="", MainAB=bundle_path)
    output = io.StringIO(newline="")
    csv.writer(output, lineterminator="\n").writerows([["100"], ["0"], ["0"], list(fields), list(fields.values())])
    return output.getvalue().encode("utf-8-sig")


def build(args,stage):
    from kk_native_head_contract import build as build_complete
    return build_complete(args,stage,registration)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("blend", "game", "blender", "output"):
        parser.add_argument("--" + key, required=True, type=lambda value: Path(value).resolve())
    parser.add_argument("--mouth-bindings", type=Path)
    parser.add_argument("--calibration", type=Path, required=True)
    for key in ("slug", "guid", "name", "version"):
        parser.add_argument("--" + key, required=True)
    parser.add_argument("--id", required=True, type=int)
    parser.add_argument('--transfer-dir', type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", args.slug) or not 0 < args.id < 2**31:
        parser.error("Provide a lowercase asset slug and a positive signed 32-bit ID")
    if args.output.exists():
        parser.error("Output directory already exists")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.output.parent, prefix=".native-head-") as temp:
        stage = Path(temp) / "build"
        stage.mkdir()
        build(args, stage)
        stage.rename(args.output)
    print(args.output / (args.slug + (".unity3d" if args.transfer_dir else ".zipmod")))


if __name__ == "__main__":
    main()
