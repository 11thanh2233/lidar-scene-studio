"""pack_data.py — đóng gói asset 3D và bộ dữ liệu đầu vào của máy này thành zip để components.py tải về máy khác.

Ghi zip ra stdout (nối thẳng vào `rclone rcat`, không tốn ổ đĩa); in tên, SHA-256, số byte ra stderr để chép vào components.DATA.
    python3 desktop/pack_data.py assets     | rclone rcat "lssdrive:LiDAR Scene Studio/lss-assets-v1.zip"
    python3 desktop/pack_data.py mini       | rclone rcat "lssdrive:LiDAR Scene Studio/lss-datasets-mini-v1.zip"
    python3 desktop/pack_data.py trainval06 | rclone rcat "lssdrive:LiDAR Scene Studio/lss-datasets-trainval06-v1.zip"
    python3 desktop/pack_data.py worldmodels --part=1/6 > lss-worldmodels-v1-1.zip     model nhẹ của màn "Cảnh 3D" (worldmodels.py dựng ra
                                                 data/worldmodels), chia 6 gói cỡ gần bằng nhau: connector Drive chỉ nhận file dưới khoảng 7 MB
    python3 desktop/pack_data.py worldcache | split -b 6700000 -a 3 - lss-worldcache-b8.zip.     cảnh 3D đã dựng sẵn (data/worldcache):
                                                 một zip cắt thành khúc dưới 7 MB (.aaa, .aab…), components.py nối lại rồi giải nén.
                                                 b8 = worldbake.VERSION lúc dựng; đổi VERSION thì phải dựng lại cache và đóng gói lại
    python3 desktop/pack_data.py mini --list     chỉ đếm file và byte, không ghi zip

Gói bộ dữ liệu: <tên>.json ở gốc zip, file nguồn (lidar, lidarseg, ảnh camera, bản đồ) ở sources/<đường dẫn tương đối>.
Đường dẫn tuyệt đối trong json đổi thành "@SRC@/..."; components.py thay @SRC@ bằng <thư mục dữ liệu>/sources khi giải nén.
Chỉ gói file mà json trỏ tới, không gói cả thư mục nuScenes.
"""
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

DATA = Path(os.environ.get("STUDIO_HOME") or Path(__file__).resolve().parents[1]) / "data"
SETS = {"mini": ["nusc", "nusc_plus"], "trainval06": ["nusc_tv06", "nusc_tv06_extra", "nusc_tv06_map", "rare_test", "rare_train"]}


def refs(name: str) -> tuple[set, str]:
    """File nguồn mà một bộ dữ liệu trỏ tới, và thư mục bản đồ của nó."""
    ds, out = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8")), set()

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k != "boxes":
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and os.path.isabs(o):
            out.add(o)
    walk(ds["frames"])
    lost = [p for p in out if not os.path.isfile(p)]
    if lost:
        sys.exit(f"{name}: thiếu {len(lost)} file nguồn, ví dụ {lost[0]}")
    return out, ds.get("map_root", "")


class Out:
    """stdout kèm SHA-256 và đếm byte; không seek được nên zipfile ghi kiểu luồng."""
    def __init__(self, sink):
        self.sink, self.h, self.n = sink, hashlib.sha256(), 0

    def write(self, b):
        if self.sink:
            self.sink.write(b)
        self.h.update(b)
        self.n += len(b)
        return len(b)

    def flush(self):
        if self.sink:
            self.sink.flush()


def entries(what: str) -> list:
    """[(tên trong zip, đường dẫn file | bytes)]"""
    if what in ("assets", "worldmodels", "worldcache"):
        root = DATA / what
        return [(p.relative_to(root).as_posix(), p) for p in sorted(root.rglob("*")) if p.is_file() and p.name != ".DS_Store"]
    found = {n: refs(n) for names in SETS.values() for n in names}   # gốc chung tính trên mọi bộ: hai gói dùng chung sources/
    base = os.path.commonpath([p for files, m in found.values() for p in [*files, *([m] if m else [])]])
    out, files, maps = [], set(), set()
    for n in SETS[what]:
        text = (DATA / f"{n}.json").read_text(encoding="utf-8").replace(base + "/", "@SRC@/")
        if base in text or "/Users/" in text:
            sys.exit(f"{n}.json còn đường dẫn tuyệt đối ngoài {base}")
        out.append((f"{n}.json", text.encode("utf-8")))
        if (DATA / f"{n}.json.sources").is_file():
            out.append((f"{n}.json.sources", (DATA / f"{n}.json.sources").read_bytes()))
        files |= found[n][0]
        maps |= {found[n][1]} - {""}
    for m in maps:   # maps.py chỉ đọc expansion/<location>.json
        files |= {str(p) for p in Path(m, "expansion").glob("*.json")}
    return out + [("sources/" + os.path.relpath(p, base).replace(os.sep, "/"), Path(p)) for p in sorted(files)]


if __name__ == "__main__":
    what, dry = sys.argv[1], "--list" in sys.argv
    if what not in ("assets", "worldmodels", "worldcache", *SETS):
        sys.exit(__doc__)
    items = entries(what)
    size = lambda v: len(v) if isinstance(v, bytes) else v.stat().st_size
    part = next((a[7:] for a in sys.argv if a.startswith("--part=")), "")
    if part:   # --part=i/n: xếp file từ lớn tới nhỏ rồi lấy cách n, nên n gói nặng gần bằng nhau và ghép lại là đủ
        i, n = map(int, part.split("/"))
        items = sorted(items, key=lambda e: (-size(e[1]), e[0]))[i - 1::n]
    if dry:
        print(what, len(items), "file,", sum(size(v) for _, v in items), "byte chưa nén", file=sys.stderr)
        sys.exit(0)
    out = Out(sys.stdout.buffer)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name, v in items:
            z.writestr(name, v) if isinstance(v, bytes) else z.write(v, name)
    out.flush()
    print(what, out.h.hexdigest(), out.n, len(items), file=sys.stderr)
