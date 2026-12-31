"""The launcher owns one isolated Python worker per run."""
import json
import os
from pathlib import Path
import subprocess
import threading
import traceback
from uuid import uuid4

from fastapi import HTTPException
import psutil

WORKER = Path(__file__).with_name("worker.py")
REPO = WORKER.resolve().parents[3]


def environment(python):
    env = os.environ.copy()
    for key in ("PYTHONHOME", "UV_INTERNAL__PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "NODE_OPTIONS"):
        env.pop(key, None)
    env.update(PATH=str(Path(python).parent) + os.pathsep + env.get("PATH", ""),
               PYTHONIOENCODING="utf-8", KOI_FORGE_ROOT=str(REPO))
    return env


def start(cfg, error):
    return subprocess.Popen([cfg["python"], "-B", "-u", "-X", "utf8", str(WORKER)],
                            cwd=cfg["runtime"], env=environment(cfg["python"]),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=error,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def stop_tree(process):
    if process.poll() is not None:
        return
    try:
        parent = psutil.Process(process.pid)
        children = parent.children(recursive=True)
        parent.terminate()
    except psutil.NoSuchProcess:
        return
    for child in reversed(children):
        try:
            child.terminate()
        except psutil.NoSuchProcess:
            pass
    for child in psutil.wait_procs([parent, *children], timeout=3)[1]:
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass


def catalogue(cfg, params):
    with start(cfg, subprocess.PIPE) as process:
        try:
            reply, log = process.communicate(json.dumps(params).encode(), timeout=75)
        except subprocess.TimeoutExpired:
            stop_tree(process)
            raise HTTPException(504, "节点扫描超时，请检查启用的节点包") from None
        if not reply:
            raise ValueError("无法读取节点清单。" + log.decode("utf8", "replace")[-600:])
        data = json.loads(reply)
        if data.get("event") != "catalog":
            raise ValueError("节点扫描失败。" + data.get("message", ""))
        return data


class Job:
    def __init__(self, root, name, cfg, params):
        self.id = uuid4().hex
        self.root = root
        self.name = name
        self.temp = Path(params["temp"])
        self.events = []
        self.cancelled = False
        self.state = "running"
        self.log = self.temp / "head-task.log"
        with self.log.open("xb") as log:
            self.process = start(cfg, log)
        threading.Thread(target=self._read, args=(params,), daemon=True).start()

    def _read(self, params):
        end = None
        try:
            with self.process as process:
                try:
                    process.stdin.write(json.dumps(params, allow_nan=False).encode())
                    process.stdin.close()
                    for row in process.stdout:
                        msg = json.loads(row)
                        if msg["event"] in ("done", "error"):
                            end = msg
                        else:
                            self.events.append(msg)
                except Exception:
                    stop_tree(process)
                    raise
            if not end or (self.process.returncode and end["event"] == "done"):
                end = dict(event="error", message="节点进程意外退出，请查看运行日志")
        except Exception as exc:
            end = dict(event="error", message=str(exc))
            with self.log.open("a", encoding="utf-8") as log:
                traceback.print_exc(file=log)
        finally:
            if self.cancelled:
                end = dict(event="cancelled")
            self.events.append(end)
            self.state = end["event"]

    def cancel(self):
        if self.state == "running":
            self.cancelled = True
            stop_tree(self.process)

    def snapshot(self, offset=0):
        state = self.state
        events = self.events[max(offset, 0):]
        return dict(id=self.id, name=self.name, state=state, events=events)

    def asset(self, area, name, inside):
        if not any(view.get("area") == area and view.get("name") == name
                   for msg in self.events for view in msg.get("views", [])):
            raise HTTPException(404, "该文件不属于此次运行")
        if area == "temp":
            return inside(self.temp, name)
        if area in ("output", "input"):
            return inside(self.root, area + "/" + name)
        raise HTTPException(404, "没有此资源")
