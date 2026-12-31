"""Resolve input paths for the head production workers."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def configured(key):
    value = os.environ.get(key)
    if not value:
        data = json.loads((ROOT / 'config/paths.json').read_text(encoding='utf-8-sig'))
        value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'请在 config/paths.json 中配置 {key}')
    path = Path(os.path.expandvars(value.strip()))
    if path.is_absolute():
        return path
    base = configured('KK_GAME') if key == 'KK_PMX_EXPORT' else ROOT
    return (base / path).resolve()
