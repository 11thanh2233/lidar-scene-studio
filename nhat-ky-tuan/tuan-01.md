# Nhật ký tuần 01 · 09/11 – 15/11/2026

**Lead tuần này:** BBox — `2A202603033` (Bùi Anh Dũng); Semantic Segmentation — `2A202603118` (Trần Quang Nam).

**Dữ liệu / task CVAT:** Ảnh giao thông đô thị — [Task 40](https://cvat.edufun.ai/tasks/40).

## Thành viên và phân công

### BBox

| Thành viên | Vị trí | Phân công tuần này |
|---|---|---|
| Bùi Anh Dũng `2A202603033` | Lead · Annotator | Điều phối nhóm; annotate Job #47 |
| Nguyễn Minh Hiếu `2A202603169` | Annotator · Reviewer | Annotate Job #49; review Job #50 |
| Võ Duy Thành `2A202603211` | Annotator · Reviewer | Annotate Job #50; review Job #48, #51 |
| Lê Vĩnh Khải `2A202603322` | Annotator · Reviewer | Annotate Job #51; review Job #49 |
| Trần Quang Nam `2A202603118` | Annotator · Reviewer | Annotate Job #48; review Job #47 |

### Semantic Segmentation

| Thành viên | Vị trí | Phân công tuần này |
|---|---|---|
| Trần Quang Nam `2A202603118` | Lead · Annotator | Điều phối nhóm; annotate Job #751; review Job #753 |
| Nguyễn Minh Hiếu `2A202603169` | Annotator · Reviewer | Annotate Job #753; review Job #755 |
| Võ Duy Thành `2A202603211` | Annotator · Reviewer | Annotate Job #755; review Job #757 |
| Lê Vĩnh Khải `2A202603322` | Annotator · Reviewer | Annotate Job #757; review Job #749 |
| Bùi Anh Dũng `2A202603033` | Annotator · Reviewer | Annotate Job #749; review Job #751 |

**Lưu ý phân công:** Job #741 được ghi nhận là nhiệm vụ review của Bùi Anh Dũng nhưng chưa có thông tin người annotate trong dữ liệu được cung cấp. Job #751 được phân công annotate cho Trần Quang Nam nhưng chưa có reviewer được chỉ định trong bảng. Cần xác nhận hai đầu việc này với nhóm.

## Công việc

### 1. Bounding Box (BBox)

| # | Nội dung công việc | Annotator | Reviewer | Trạng thái được báo cáo | Ghi chú |
|---|---|---|---|---|---|
| 1 | [Job #47](https://cvat.edufun.ai/tasks/40/jobs/47) — gán bounding box | Bùi Anh Dũng | Trần Quang Nam | ✅ PASS | Hoàn thành theo cập nhật mới |
| 2 | [Job #48](https://cvat.edufun.ai/tasks/40/jobs/48) — gán bounding box | Trần Quang Nam | Võ Duy Thành | ✅ PASS | Đã review và chỉnh sửa theo nhật ký gốc |
| 3 | [Job #49](https://cvat.edufun.ai/tasks/40/jobs/49) — gán bounding box | Nguyễn Minh Hiếu | Lê Vĩnh Khải | ✅ PASS (cần xác nhận) | Nhật ký gốc ghi REJECT do nhiều lỗi annotation; cập nhật mới ghi PASS |
| 4 | [Job #50](https://cvat.edufun.ai/tasks/40/jobs/50) — gán bounding box | Võ Duy Thành | Nguyễn Minh Hiếu | ✅ PASS (cần xác nhận) | Nhật ký gốc ghi REJECT do thiếu object/`area/direct`; cập nhật mới ghi PASS |
| 5 | [Job #51](https://cvat.edufun.ai/tasks/40/jobs/51) — gán bounding box | Lê Vĩnh Khải | Võ Duy Thành | ✅ PASS | Hoàn thành theo cập nhật mới |

### 2. Semantic Segmentation

| # | Nội dung công việc | Annotator | Reviewer | Trạng thái | Ghi chú |
|---|---|---|---|---|---|
| 1 | [Job #749](https://cvat.edufun.ai/tasks/181/jobs/749) — gán vùng segmentation | Bùi Anh Dũng | Lê Vĩnh Khải |✅ PASS | Kiểm tra mask, class, boundary và vùng chưa gán |
| 2 | [Job #751](https://cvat.edufun.ai/jobs/751) — gán vùng segmentation | Trần Quang Nam | Bùi Anh Dũng |✅ PASS | Kiểm tra đánh nhãn cho một dãy xe khi mà các xe không liền nhau về mặt pixel   |
| 3 | [Job #753](https://cvat.edufun.ai/jobs/753) — gán vùng segmentation | Nguyễn Minh Hiếu | Trần Quang Nam |✅ PASS | Kiểm tra coverage và sai label |
| 4 | [Job #755](https://cvat.edufun.ai/jobs/755) — gán vùng segmentation | Võ Duy Thành | Nguyễn Minh Hiếu |✅ PASS | Kiểm tra polygon/mask và vùng chồng lấn |
| 5 | [Job #757](https://cvat.edufun.ai/jobs/757) — gán vùng segmentation | Lê Vĩnh Khải | Võ Duy Thành |✅ PASS | Kiểm tra boundary và đối tượng nhỏ |


### 3. Review chéo và kiểm tra chất lượng

| # | Công việc | Người phụ trách | Kết quả / đầu ra |
|---|---|---|---|
| 1 | Review chéo 5 Job BBox | Theo bảng BBox | 5 Job được báo PASS trong bản cập nhật; #49 và #50 cần đối chiếu lịch sử duyệt |
| 2 | Review chéo các Job Semantic Segmentation | Theo bảng segmentation | Chưa có biên bản kết quả cụ thể |
| 3 | Rà soát object nhỏ, bị che khuất, nhãn `car/truck`, thuộc tính `area/direct` | Annotator và reviewer từng Job | Danh sách lỗi cần kiểm tra theo nhật ký gốc |
| 4 | Rà soát polygon/mask, class `terrain/road curb/sidewalk`, vùng chưa được annotate | Annotator và reviewer segmentation | Checklist kiểm tra; chưa có số liệu đo |
| 5 | Sử dụng `cvat-seg-sheet.js` để xem toàn bộ frame segmentation | Người review từng Job | Công cụ hiển thị màu theo lớp, ranh giới mask, số shape và tỷ lệ pixel chưa gán trên từng frame; chưa có kết quả chạy đính kèm |

**Quy ước:** PASS là trạng thái được người dùng cập nhật; “chưa có kết quả review” không đồng nghĩa với chưa hoàn thành annotation. Không tự suy ra số ảnh, tỷ lệ hoàn thành hay số lỗi.

## Tổng kết

- **BBox:** 5 Job (#47–#51) được báo PASS trong bản cập nhật mới. Riêng #49 và #50 cần đối chiếu xác nhận duyệt lại vì nhật ký trước đó ghi REJECT.
- **Semantic Segmentation:** đã xác định 5 Job annotate (#749, #751, #753, #755, #757) ; chưa có trạng thái PASS/REJECT đáng tin cậy cho từng Job.
- Nhóm có phân công review chéo cụ thể theo từng mảng.
- Các nhóm lỗi được ghi nhận trong nhật ký gồm thiếu object, thiếu `area/direct`, sai class, boundary chưa sát và gộp nhiều đối tượng thành một annotation.
- Chưa có số liệu chính xác về số ảnh, tỷ lệ pixel chưa gán hoặc tỷ lệ qua review lần đầu.

### Kết quả review và các trường hợp cần lưu ý

| Nhóm lỗi | Biểu hiện ghi nhận | Hướng xử lý |
|---|---|---|
| Thiếu object | Bỏ sót object nhỏ, ở xa hoặc bị che khuất | Rà lại từng frame và đối tượng theo guideline |
| Sai label | Nhầm `car`/`truck`; nhầm `terrain`, `road curb`, `sidewalk` | Kiểm tra class theo ngữ cảnh ảnh |
| Sai boundary | Polygon/mask lấn sang class khác hoặc chưa phủ đủ | Chỉnh sát ranh giới thực tế |
| Gộp object | Nhiều xe riêng biệt bị gộp chung với road/background | Tách từng object theo guideline |
| Thiếu thuộc tính | Thiếu `area/direct` | Kiểm tra attribute trước khi submit |
| Vùng chưa gán | Pixel không thuộc mask/shape nào | Dùng contact sheet để định vị, sau đó xác minh có thực sự cần gán hay không |

**Ảnh cần kiểm tra theo nhật ký:** `B021`, `B022`, `B027`, `B028`, `B032`, `B033`.

### Công cụ hỗ trợ kiểm tra Semantic Segmentation

File `cvat-seg-sheet.js` là script chạy trong Console trình duyệt khi đã đăng nhập và mở một Job CVAT. Công cụ **chỉ đọc**, không sửa annotation trên server. Nó hiển thị các frame với màu theo class, viền trắng phân cách mask và màu cyan cho pixel chưa gán; chú thích từng frame có số shape và tỷ lệ pixel chưa gán.

**Cách sử dụng:** Mở Job CVAT → nhấn `F12` → chọn **Console** → dán nội dung file `cvat-seg-sheet.js` → Enter → xem các frame. Đóng bằng `Esc` hoặc nút **Đóng**. Chỉ dùng khi được phép chạy script trong phiên CVAT của nhóm.

**Lưu ý kỹ thuật:** Phần tính coverage trong script dựa trên `ann.shapes`, không chứng minh rằng mọi vùng cyan đều là lỗi. Script cũng giả định bước frame bằng 1 và cần kiểm tra kỹ nếu job có frame filter hoặc annotation dạng track.

## Vướng mắc

- Chưa thống nhất tiêu chí annotate phương tiện bị che khuất một phần.
- Object nhỏ hoặc ở xa dễ bỏ sót; chưa rõ ngưỡng kích thước tối thiểu.
- Khó phân biệt `terrain`, `road curb` và `sidewalk`.
- Cần thống nhất việc tách annotation khi nhiều xe gần nhau.
- Cần làm rõ mức độ lỗi thiếu `area/direct`.
- Cần xác nhận trạng thái duyệt lại của BBox #49 và #50, cùng phân công còn thiếu của Segmentation #749 và #751.

### Câu hỏi gửi mentor

1. Với xe bị che khuất một phần, tiêu chí nào để quyết định annotate hay bỏ qua?
2. Nhiều xe gần nhau nhưng có road/background ở giữa có bắt buộc tách annotation không?
3. Object rất nhỏ ở xa có ngưỡng kích thước tối thiểu cần annotate không?
4. Khi khó phân biệt `terrain`, `road curb`, `sidewalk`, ưu tiên đặc điểm nào?
5. Thiếu `area/direct` được đánh giá Minor, Major hay Critical?
6. Với Semantic Segmentation, những vùng cyan chưa gán trong công cụ kiểm tra có cần phủ kín hoàn toàn hay phụ thuộc taxonomy/guideline?

## Kế hoạch tuần 02

*Đây là đề xuất dựa trên nhật ký và phân công; chưa phải cam kết đã được nhóm xác nhận.*

- Đối chiếu trạng thái review cuối của BBox #49 và #50.
- Hoàn thiện bảng trạng thái và biên bản review cho các Job Semantic Segmentation.
- Xác nhận reviewer Job #751 và annotator Job #749.
- Rà soát ảnh `B021`, `B022`, `B027`, `B028`, `B032`, `B033` và các lỗi lặp lại.
- Sử dụng công cụ contact sheet để tìm vùng chưa gán, kiểm tra lại bằng mắt theo guideline trước khi chỉnh sửa.
- Tổng hợp câu trả lời mentor và cập nhật guideline nội bộ.

## Link CVAT

**BBox — Task 40:** [Job #47](https://cvat.edufun.ai/tasks/40/jobs/47) · [Job #48](https://cvat.edufun.ai/tasks/40/jobs/48) · [Job #49](https://cvat.edufun.ai/tasks/40/jobs/49) · [Job #50](https://cvat.edufun.ai/tasks/40/jobs/50) · [Job #51](https://cvat.edufun.ai/tasks/40/jobs/51).

**Semantic Segmentation:** [Job #749](https://cvat.edufun.ai/tasks/181/jobs/749) · [Job #751](https://cvat.edufun.ai/jobs/751) · [Job #753](https://cvat.edufun.ai/jobs/753) · [Job #755](https://cvat.edufun.ai/jobs/755) · [Job #757](https://cvat.edufun.ai/jobs/757) 