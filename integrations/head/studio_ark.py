"""Studio's per-user Windows credential. Shared by the launcher and image nodes."""
import ctypes as ct
from ctypes import wintypes as w
from functools import lru_cache
import json
import re
import sys


TARGET = "KoiForgeHeadPortable/Ark/v1"
ENDPOINT = "https://ark.cn-beijing.volces.com/api/v3"
# https://docs.volcengine.com/docs/ark/image-generation-tutorial?lang=zh
# Seedream 5.0 Flash's 2K portrait preset. Keep the sheet and its four crops at 3:4.
BODY_QUAD_SIZE = "1776x2368"
_GENERIC = 1
_PERSIST_LOCAL_MACHINE = 2
_NOT_FOUND = 1168
_UNAVAILABLE = "无法访问 Windows 凭据管理器，请检查当前用户的登录状态。"


def check_output_size(model, size):
    """Validate new M0 requests before reading a credential or taking a ticket."""
    if model != "doubao-seedream-5-0-flash-260915" or size in ("1K", "1.5K", "2K"):
        return
    if not isinstance(size, str) or not re.fullmatch(r"[0-9]{1,5}x[0-9]{1,5}", size):
        raise ValueError("方舟输出尺寸格式不支持，请选择 1K、1.5K、2K 或填写宽x高。未发送请求。")
    width, height = map(int, size.split("x"))
    if not (921600 <= width * height <= 4624220 and width <= 16 * height and height <= 16 * width):
        raise ValueError(f"方舟输出尺寸 {size} 超出模型范围，请使用 2K 或调整宽高比。未发送请求。")


def http_failure(error):
    """Translate a bounded error response. Never expose free text, headers or input data."""
    status = error.code
    hint = {401: "请检查方舟设置中的密钥。", 403: "请检查方舟设置和模型权限。",
            404: "请核对模型是否可用。", 429: "请核对方舟配额和调用频率。"}.get(status, "请核对方舟服务状态。")
    if status == 400:
        hint = "请求未通过，请核对模型参数与参考图。"
        try:
            detail = json.loads(error.read(16384)).get("error", {})
            code = str(detail.get("code", "")).split(".", 1)[0]
            param = detail.get("param")
            message = str(detail.get("message", "")).lower()
        except (OSError, ValueError, TypeError, AttributeError, RecursionError):
            code, param, message = "", None, ""
        hints = {
            "InputImageSensitiveContentDetected": "参考图未通过方舟内容审核。",
            "InputTextSensitiveContentDetected": "提示词未通过方舟内容审核。",
            "OutputImageSensitiveContentDetected": "生成结果未通过方舟内容审核。",
            "InvalidImageURL": "方舟无法读取参考图，请检查文件格式和大小。",
            "MissingParameter": "请求缺少必要参数。",
            "InvalidParameter": "请求参数不符合模型要求。",
        }
        if code == "InvalidParameter" and (param == "size" or re.search(r"\b(size|pixels?)\b", message)):
            hint = "输出尺寸不符合当前模型要求。"
        elif code in hints:
            hint = hints[code]
    return f"方舟返回 HTTP {status}。{hint}未自动重试。"


class _Credential(ct.Structure):
    # CREDENTIALW from wincred.h. A generic credential owns its blob format.
    _fields_ = [
        ("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR),
        ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME),
        ("CredentialBlobSize", w.DWORD), ("CredentialBlob", w.LPVOID),
        ("Persist", w.DWORD), ("AttributeCount", w.DWORD), ("Attributes", w.LPVOID),
        ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR),
    ]


@lru_cache(maxsize=1)
def _api():
    """Cache only the API handles. Each paid call sees the latest saved key."""
    if sys.platform != "win32":
        raise OSError(_UNAVAILABLE)
    api = ct.WinDLL("Advapi32.dll", use_last_error=True)
    ptr = ct.POINTER(_Credential)
    api.CredReadW.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, ct.POINTER(ptr))
    api.CredWriteW.argtypes = (ptr, w.DWORD)
    api.CredDeleteW.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD)
    api.CredReadW.restype = api.CredWriteW.restype = api.CredDeleteW.restype = w.BOOL
    api.CredFree.argtypes = (w.LPVOID,)
    api.CredFree.restype = None
    return api


def valid(key):
    """Check local format only. Only a provider response can establish access."""
    return (isinstance(key, str) and bool(re.fullmatch(r"[!-~]{8,1024}", key))
            and "://" not in key and not key.lower().startswith("bearer")
            and bool(re.search("[A-Za-z0-9]", key)) and "*" not in key)


def read():
    api = _api()
    ptr = ct.POINTER(_Credential)()
    if not api.CredReadW(TARGET, _GENERIC, 0, ct.byref(ptr)):
        if ct.get_last_error() == _NOT_FOUND:
            return None
        raise OSError(_UNAVAILABLE)
    try:
        item = ptr.contents
        if not item.CredentialBlob or not 0 < item.CredentialBlobSize <= 1024:
            raise ValueError("方舟密钥记录无效。")
        try:
            key = ct.string_at(item.CredentialBlob, item.CredentialBlobSize).decode("ascii")
        except UnicodeDecodeError:
            raise ValueError("方舟密钥记录无效。") from None
        if not valid(key):
            raise ValueError("方舟密钥记录无效。")
        return key
    finally:
        api.CredFree(ptr)


def save(key):
    if not valid(key):
        raise ValueError("请填写完整的方舟 API Key，不含空格、地址或 Bearer 前缀。")
    api = _api()
    blob = ct.create_string_buffer(key.encode("ascii"))
    try:
        record = _Credential(Type=_GENERIC, TargetName=TARGET, UserName="KoiForge Studio",
                             Persist=_PERSIST_LOCAL_MACHINE, CredentialBlobSize=len(key),
                             CredentialBlob=ct.addressof(blob))
        if not api.CredWriteW(ct.byref(record), 0):
            raise OSError(_UNAVAILABLE)
    finally:
        ct.memset(blob, 0, ct.sizeof(blob))


def clear():
    if not _api().CredDeleteW(TARGET, _GENERIC, 0) and ct.get_last_error() != _NOT_FOUND:
        raise OSError(_UNAVAILABLE)


def require_key():
    """Call after a cache miss and before reserving a paid request ticket."""
    try:
        key = read()
    except (OSError, ValueError):
        raise ValueError("无法读取方舟密钥，请在正式工作台右上角「方舟设置」中重新保存。未发起生成请求。") from None
    if not key:
        raise ValueError("请先在正式工作台右上角「方舟设置」中保存 API Key。未发起生成请求。")
    return key
