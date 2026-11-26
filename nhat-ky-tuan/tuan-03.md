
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
| 1 | [3D Cuboid – Job 2492](https://cvat.edufun.ai/tasks/600/jobs/2492) | BÙI ANH DŨNG | Chưa phân công | 🟡 45% | Đang gán nhãn |
| 2 | [3D Cuboid – Job 2493](https://cvat.edufun.ai/tasks/600/jobs/2493) | TRẦN QUANG NAM | Chưa phân công | 🟡 50% | Đang gán nhãn |
| 3 | [3D Cuboid – Job 2494](https://cvat.edufun.ai/tasks/600/jobs/2494) | NGUYỄN MINH HIẾU | Chưa phân công | 🟡 35% | Đang gán nhãn |
| 4 | [3D Cuboid – Job 2495](https://cvat.edufun.ai/tasks/600/jobs/2495) | VÕ DUY THÀNH | Chưa phân công | 🟡 40% | Đang gán nhãn |
| 5 | [3D Cuboid – Job 2496](https://cvat.edufun.ai/tasks/600/jobs/2496) | LÊ VĨNH KHẢI | Chưa phân công | 🟡 40% | Đang gán nhãn |

Mức hoàn thành: ✅ xong **và đã qua review** · 🟡 đang làm (ghi %) · ⛔ bị chặn (ghi lý do) · ⬜ chưa bắt đầu

## Tổng kết

- Đã gán: Đang thực hiện, chưa chốt số lượng frame và cuboid.
- Tiến độ trung bình dự kiến của nhóm: 46%.
- Qua review lần đầu: Chưa thực hiện.
- Edge case mới / đã chốt:
  - Xác định thời điểm bắt đầu track khi dữ liệu LiDAR thưa.
  - Gán nhãn đối tượng bị che khuất hoặc chỉ xuất hiện một phần.
  - Đảm bảo tính nhất quán về kích thước L/W/H giữa các keyframe.
  - Xác định hướng và vị trí cuboid thông qua LiDAR kết hợp với camera.

## Vướng mắc

- Một số đối tượng có ít điểm LiDAR, gây khó khăn trong việc xác định vị trí và kích thước cuboid.
- Khó xác định thời điểm đánh dấu Outside đối với các đối tượng di chuyển ra xa.
- Cần đối chiếu nhiều góc camera để xác định chính xác class và hướng của đối tượng.
- Việc duy trì kích thước cuboid nhất quán giữa các keyframe cần nhiều thao tác điều chỉnh thủ công.
- Các edge case cần tiếp tục được trao đổi và thống nhất trong nhóm.
