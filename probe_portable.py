from pathlib import Path
import sys
import time
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parent
import start_head


def probe():
    with TemporaryDirectory() as tmp:
        app = start_head.create(Path(tmp), "http://127.0.0.1:8768", True)
        head = app.state.head
        from apps.head.tasks.service import Draft
        from portable_engine import graph
        from PIL import Image
        count = 0
        try:
            for key in head.read():
                data = head.studio.index(key)
                if data.get("warnings"):
                    raise RuntimeError(data["warnings"])
                for entry in data["files"]:
                    head.studio.load(key, data["profile"], entry["name"])
                    count += 1
            if count != 5:
                raise RuntimeError(count)
            Image.new("RGB", (32, 32), "blue").save(head.directory(key) / "input/probe.png")
            data = head.studio.index(key, refresh=True)
            bp = graph("probe", {"1": "LoadImage", "2": "PreviewImage"}, [("1","0","2","images")])
            bp["nodes"][0]["data"]["image"] = "probe.png"
            result = head.studio.run(key, Draft(name="probe.json", profile=data["profile"], blueprint=bp))
            job = head.studio.job(key, result["id"])
            for _ in range(600):
                if job.state != "running":
                    break
                time.sleep(.1)
            if job.state != "done":
                raise RuntimeError(job.snapshot())
            print("Head portable OK", count, "workflows + offline scheduler")
        finally:
            head.studio.close()


if __name__ == "__main__":
    probe()
