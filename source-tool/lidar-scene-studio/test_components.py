"""test_components.py — gói bộ dữ liệu giải nén đúng chỗ, đổi @SRC@ thành đường dẫn thật, không ghi đè bộ đã có."""
import io
import json
import tempfile
import zipfile
from pathlib import Path

import components
import core

with tempfile.TemporaryDirectory() as tmp:
    data = Path(tmp) / "data"
    data.mkdir()
    (data / "mine.json").write_text("của người dùng")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("demo.json", json.dumps({"name": "demo", "map_root": "@SRC@/maps", "frames": {"f": {"bin": "@SRC@/lidar/a.bin"}}}))
        z.writestr("mine.json", "{}")
        z.writestr("sources/lidar/a.bin", b"\0" * 20)
        z.writestr("sources/maps/expansion/x.json", "{}")
    with zipfile.ZipFile(buf) as z:
        kept = components._unpack_datasets(z, data)
    assert kept == ["mine.json"] and (data / "mine.json").read_text() == "của người dùng", kept
    ds = core.load_ds(data / "demo.json")
    b = Path(ds["frames"]["f"]["bin"])
    assert b.is_absolute() and b.is_file() and b.stat().st_size == 20, b
    assert (Path(ds["map_root"]) / "expansion" / "x.json").is_file()
    assert "@SRC@" not in (data / "demo.json").read_text()
    assert not components.scan({}, Path(tmp))["datasets"]["ok"]   # dấu cài xong chỉ ghi khi cả hai gói đã giải nén
    for n in components.SETS:   # đủ 7 bộ trên máy (thêm tay, không có dấu cài) cũng là đã có
        (data / f"{n}.json").write_text("{}")
        d = components.scan({}, Path(tmp))["datasets"]
        assert d["ok"] == (n == components.SETS[-1]) and d["have"][-1] == n, d

    # install(): file đã nằm sẵn trong downloads thì không tải lại; lần hai giữ nguyên bộ đã có
    import hashlib
    import shutil
    import time
    home, raw = Path(tmp) / "home", buf.getvalue()
    (home / "downloads").mkdir(parents=True)
    (home / "downloads" / "pack.zip").write_bytes(raw)
    components.DATA["datasets"] = [("pack.zip", hashlib.sha256(raw).hexdigest(), len(raw))]
    components.DRIVE["pack.zip"] = "không-dùng-tới"

    def run():
        job = components.install("datasets", "", home)
        while job["busy"]:
            time.sleep(.02)
        return job
    job = run()
    assert job["ok"] and not job["error"] and job["kept"] == [], job
    assert components.scan({}, home)["datasets"]["ok"] and not (home / "downloads" / "pack.zip").exists()
    (home / "downloads" / "pack.zip").write_bytes(raw)
    assert run()["kept"] == ["demo.json", "mine.json"]

    # gói cảnh 3D dựng sẵn: tên gói mang đúng VERSION của worldbake; các khúc nối lại thành một zip rồi giải nén, không để lại file
    import worldbake
    assert f"-b{worldbake.VERSION}." in components.WORLDCACHE, "đổi worldbake.VERSION thì phải dựng lại cache và đóng gói lại (pack_data.py worldcache)"
    assert len(components.DATA["worldcache"]) == 57 and all(f in components.DRIVE for f, *_ in components.DATA["worldcache"])
    wc = io.BytesIO()
    with zipfile.ZipFile(wc, "w") as z:
        for i in range(components.WORLDCACHE_SCENES):
            z.writestr(f"nusc_plus/scene-{i:04d}/meta.json", "{}")
    cut = [wc.getvalue()[i:i + 700] for i in range(0, len(wc.getvalue()), 700)]
    components.DATA["worldcache"] = [(f"wc.zip.{i:03d}", hashlib.sha256(c).hexdigest(), len(c)) for i, c in enumerate(cut)]
    for (f, *_), c in zip(components.DATA["worldcache"], cut):
        components.DRIVE[f] = "không-dùng-tới"
        (home / "downloads" / f).write_bytes(c)
    assert len(cut) > 1 and not components.scan({}, home)["worldcache"]["ok"]
    job = components.install("worldcache", "", home)
    while job["busy"]:
        time.sleep(.02)
    assert job["ok"] and components.scan({}, home)["worldcache"]["ok"] and not list((home / "downloads").iterdir()), job

    # file tải về sai mã kiểm tra: báo lỗi, không để lại file
    try:
        components._fetch(io.BytesIO(b"bad"), home / "downloads" / "bad.zip", "0" * 64, {"done": 0})
        raise SystemExit("phải báo lỗi SHA")
    except components.Oops:
        assert not list((home / "downloads").glob("bad.*"))

    # ổ đĩa không đủ chỗ: từ chối trước khi tải
    usage = shutil.disk_usage
    shutil.disk_usage = lambda p: usage(p)._replace(free=1)
    try:
        components.install("datasets", "", home)
        raise SystemExit("phải báo thiếu chỗ")
    except components.Oops as e:
        assert "GB" in str(e)
    finally:
        shutil.disk_usage = usage
print("components ok")
