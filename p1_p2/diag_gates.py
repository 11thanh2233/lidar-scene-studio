"""Đo luật nào chặn số vật chèn được: chạy Studio P1–P2 thật nhưng tắt một số luật mặt đất/làn (chỉ để đo, không dùng để xuất).
--skip CODE...  bỏ qua các require() của p2_ground có mã này (vd GROUND_SLOPE_REQUIRES_TILT)
--no-lane       bỏ luật làn (p2_lane_unverified, p2_wrong_lane_heading)
Các tham số còn lại chuyển nguyên cho p1p2.py. Ví dụ (từ thư mục repo):
python p1_p2/diag_gates.py --skip GROUND_SLOPE_REQUIRES_TILT -- --project source-tool/lidar-scene-studio --bank-dir <trống> --ai-python <python> --port 8942"""
import argparse, sys
import p2_ground, p1p2

p = argparse.ArgumentParser()
p.add_argument('--skip', nargs='*', default=[])
p.add_argument('--no-lane', action='store_true')
a, rest = p.parse_known_args()
skip, original = set(a.skip), p2_ground.require


def require(ok, msg):
    if msg not in skip:
        original(ok, msg)


p2_ground.require = require
if a.no_lane:
    init = p2_ground.LaneHeadings.__init__

    def no_lane(self, *args):
        init(self, *args)
        self.required = False
    p2_ground.LaneHeadings.__init__ = no_lane
print('diag_gates: skip', sorted(skip), 'no_lane', a.no_lane, flush=True)
sys.argv = [sys.argv[0]] + [x for x in rest if x != '--']
p1p2.main()
