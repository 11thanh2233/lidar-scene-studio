
# Nhật ký tuần 03 · 23/11 – 29/11/2026

**Lead tuần này:** @T001-LÊ VĨNH KHẢI-03322

**Dữ liệu / task CVAT:** [Tuần 3 – 3D Cuboid (CUBOID3D)](https://cvat.edufun.ai/tasks/600)

- Tổng số thành viên: 5
- Tổng số job: 5
- Tổng số frame: 200
- Mỗi thành viên phụ trách 40 frame (2 đoạn 20 frame liền mạch).
- Phương thức gán nhãn: 3D Cuboid theo Track ID.

## Thành viên và phân công

| Thành viên | Vị trí | Phân công tuần này |
|---|---|---|
| LÊ VĨNH KHẢI | Lead / Annotator | Job 2496 – Gán nhãn, theo dõi tiến độ và hỗ trợ thành viên |
| BÙI ANH DŨNG | Annotator | Job 2492 – Gán nhãn 40 frame |
| TRẦN QUANG NAM | Annotator | Job 2493 – Gán nhãn 40 frame |
| NGUYỄN MINH HIẾU | Annotator | Job 2494 – Gán nhãn 40 frame |
| VÕ DUY THÀNH | Annotator | Job 2495 – Gán nhãn 40 frame |

## Công việc

| # | Nội dung công việc | Annotator | Reviewer | Hoàn thành | Ghi chú |
|---|---|---|---|---|---|
| 1 | [3D Cuboid – Job 2492](https://cvat.edufun.ai/tasks/600/jobs/2492) | BÙI ANH DŨNG | Không áp dụng | ✅ 100% | Đã hoàn thành gán nhãn |
| 2 | [3D Cuboid – Job 2493](https://cvat.edufun.ai/tasks/600/jobs/2493) | TRẦN QUANG NAM | Không áp dụng | ✅ 100% | Đã hoàn thành gán nhãn |
| 3 | [3D Cuboid – Job 2494](https://cvat.edufun.ai/tasks/600/jobs/2494) | NGUYỄN MINH HIẾU | Không áp dụng | ✅ 100% | Đã hoàn thành gán nhãn |
| 4 | [3D Cuboid – Job 2495](https://cvat.edufun.ai/tasks/600/jobs/2495) | VÕ DUY THÀNH | Không áp dụng | ✅ 100% | Đã hoàn thành gán nhãn |
| 5 | [3D Cuboid – Job 2496](https://cvat.edufun.ai/tasks/600/jobs/2496) | LÊ VĨNH KHẢI | Không áp dụng | ✅ 100% | Đã hoàn thành gán nhãn |

Mức hoàn thành: ✅ hoàn thành gán nhãn · 🟡 đang làm (ghi %) · ⛔ bị chặn (ghi lý do) · ⬜ chưa bắt đầu.

## Tổng kết

- Đã gán: 200/200 frame (5/5 job).
- Tiến độ hoàn thành của nhóm: 100%.
- Qua review lần đầu: Không áp dụng do tuần 03 không tổ chức review.
- Edge case mới / đã chốt:
  - Xác định thời điểm bắt đầu track khi dữ liệu LiDAR thưa.
  - Gán nhãn đối tượng bị che khuất hoặc chỉ xuất hiện một phần.
  - Đảm bảo tính nhất quán về kích thước L/W/H giữa các keyframe.
  - Xác định hướng và vị trí cuboid thông qua LiDAR kết hợp với camera.
  - Phân biệt các trường hợp sử dụng Occluded và Outside.

## Vướng mắc
- Dữ liệu LiDAR của các phương tiện ở xa thường thưa điểm, gây khó khăn trong việc xác định vị trí, kích thước và hướng của cuboid.
- Khó phân biệt Barrier thuộc phạm vi gán nhãn với các vật thể tương tự như dải phân cách cố định, lan can và hàng rào ven đường.

## Kế hoạch tuần 04

- Bắt đầu triển khai dự án Build Phase của nhóm.
- Thống nhất phạm vi dự án, phân công nhiệm vụ và xác định các mốc tiến độ.
- Hoàn thành các công việc theo mục tiêu tiến độ do nhóm đề ra.
