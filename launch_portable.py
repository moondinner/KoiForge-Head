from pathlib import Path
import os
import json
import sys
import webbrowser
import threading
import time
import urllib.request

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root))
import local_runtime
if __name__ == "__main__":
    local_runtime.prepare(root)
import start_head
import head_wizard
import uvicorn


def main():
    import private_template
    try:
        missing = private_template.needed(root)
    except (ValueError, OSError, private_template.BadZipFile) as error:
        from tkinter import messagebox
        messagebox.showerror("模板校验失败",str(error))
        return
    data = Path(os.environ["LOCALAPPDATA"]) / "KoiForgeHeadPortable"
    settings = data.parent / "KoiForgeHeadPortable.json"
    cfg = json.loads(settings.read_bytes()) if settings.exists() else {}
    wizard = missing or head_wizard.required(data.parent, "--setup" in sys.argv, root)
    if wizard and not head_wizard.run(root, data.parent, cfg):
        return
    url = "http://127.0.0.1:8768"
    shared = Path(cfg["characters"]) if cfg.get("characters") else None
    app = start_head.create(data, url, True, shared)

    def open_ui():
        for _ in range(50):
            try:
                with urllib.request.urlopen(url+"/api/library", timeout=1) as response:
                    if json.load(response)["home"] == str(app.state.head.home):
                        if wizard:
                            (head_wizard.resources.cache_base(root,data.parent) / "setup-v1.done").touch()
                        webbrowser.open(url)
                    return
            except OSError:
                time.sleep(.2)

    threading.Thread(target=open_ui, daemon=True).start()
    print("头壳制作工作台", url)
    uvicorn.run(app, host="127.0.0.1", port=8768, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()

