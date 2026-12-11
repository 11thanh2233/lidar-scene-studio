"""Self-check for editor projects (app.project_*): python3 test_projects.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import app  # noqa: E402


def demo():
    app.get_ds = lambda name: {"frames": {"f1": {}, "f2": {}}}          # no dataset needed on disk
    app.picks_arg = lambda name, v: [{"x": float(p["x"]), "y": float(p["y"]), "label": p["label"]} for p in v]
    with tempfile.TemporaryDirectory() as tmp:
        app.PROJECTS = Path(tmp) / "projects"
        pick = {"id": "p1", "x": 1, "y": 2, "label": "car", "author": "ai", "pending": True, "asset": "BMW_E46_1998", "junk": "dropped"}
        body = {"name": "thu-1", "title": "Thử", "dataset": "d.json", "frames": {"f1": [pick], "f2": []}, "weather": {"model": "rain", "rate": 40}}
        assert app.project_save(body)["name"] == "thu-1"
        doc = app.project_get("thu-1")
        assert doc["weather"]["model"] == "rain" and doc["weather"]["rate"] == 40, doc["weather"]   # model must survive the round trip
        assert doc["frames"] == {"f1": [{"x": 1.0, "y": 2.0, "label": "car", "id": "p1", "author": "ai", "pending": True, "asset": "BMW_E46_1998"}]}, doc["frames"]
        assert [(p["name"], p["frames"], p["objects"]) for p in app.project_list()] == [("thu-1", 1, 1)]
        for bad in ({**body, "name": "../x"}, {**body, "frames": {"nope": [pick]}}):   # path escape, frame not in the dataset
            try:
                app.project_save(bad)
                raise AssertionError("accepted a bad project")
            except app.Oops:
                pass
        app.project_delete("thu-1")
        assert app.project_list() == []
    print("projects ok")


if __name__ == "__main__":
    demo()
