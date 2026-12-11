"""night.py — bộ đặc trưng sương BAN ĐÊM cho report.py (kiểm tra ngoài mẫu, ../03_KIEM_TRA_DEM.md).

Sương thật đêm lấy từ feat_*.pkl (đã đo); trời quang đêm (tối đa 450 frame mỗi nửa) được mô phỏng bằng weather.py hiện hành.
Chạy SAU khi hằng số sương đã commit.

  python -X utf8 night.py --old D:/stf/feat --out D:/stf/feat_night
  python -X utf8 report.py --feat D:/stf/feat_night --out ../data/v3/night
"""
import argparse
import pickle
import sys
from multiprocessing import Pool
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fogval  # noqa: E402


def main(old, out, procs):
    Path(out).mkdir(parents=True, exist_ok=True)
    for sensor in ("hdl64", "vlp32"):
        d = pickle.load(open(Path(old) / f"feat_{sensor}.pkl", "rb"))
        clear = fogval.sample(d["sets"]["clear_night"], fogval.CLEAR_PER_HALF)
        with Pool(procs) as pool:
            sim = dict(pool.imap(fogval.job, [(f, sensor, True) for f in clear], chunksize=2))
        n = {"sensor": sensor, "hdl_config_c": d["hdl_config_c"], "bins": d["bins"], "obj_bins": d["obj_bins"],
             "grid": d["grid"], "sets": {"dense": d["sets"]["dense_night"], "light": d["sets"]["light_night"], "clear": clear},
             "feat": {"dense": d["feat"]["dense_night"], "light": d["feat"]["light_night"], "clear": sim},
             "note": "ban đêm: dense/light/clear = *_night"}
        pickle.dump(n, open(Path(out) / f"feat_{sensor}.pkl", "wb"))
        print(sensor, {k: len(v) for k, v in n["sets"].items()}, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--procs", type=int, default=4)
    a = ap.parse_args()
    main(a.old, a.out, a.procs)
