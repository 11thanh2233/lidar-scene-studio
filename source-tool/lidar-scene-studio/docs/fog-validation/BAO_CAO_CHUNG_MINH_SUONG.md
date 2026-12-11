# Đối chiếu sương mô phỏng của tool với sương thật (Seeing Through Fog)

*Báo cáo ngày 12/12/2026. Tiêu chí chốt trước khi chạy: [00_TIEU_CHI.md](00_TIEU_CHI.md). Điều chỉnh thiết kế (trước mọi phép mô phỏng): [01_DIEU_CHINH.md](01_DIEU_CHINH.md). Số liệu: `data/`. Script: `scripts/`.*

## Kết luận ngắn

**Mô hình sương hiện tại chưa qua được phép thử với sương thật: đạt 3/5 tiêu chí đặt trước, trượt hai tiêu chí chính K1 và K4.**

- **Đúng:** sương của tool làm mất điểm ở xa giống sương thật. So với không làm gì, nó khớp sương thật tốt hơn rõ (khoảng tin cậy không chứa 0). Tham số cũng nhất quán: sương dày cho V nhỏ hơn sương nhẹ, và hai LiDAR cho V gần nhau.
- **Sai 1, mất điểm trên vật:** trong 50 m, sương thật làm xe con mất khoảng 20–50% điểm (HDL-64, càng xa càng mất nhiều). Sương của tool gần như không làm mất điểm nào trên vật trong 50 m. Baseline "bỏ điểm ngẫu nhiên" khớp phần này tốt hơn tool, và khoảng cách đó có ý nghĩa thống kê.
- **Sai 2, tán xạ ngược:** tool **thêm** điểm ở 3–5 m (khoảng +7% so với trời quang), trong khi sương thật **bớt** điểm ở đó (khoảng −21%). K5 vẫn "đạt" chỉ vì ngưỡng ×2 quá rộng; hướng tác động là sai.
- **Sai 3, đuôi xa:** tool làm điểm tụt như vách đá ở 55–80 m. Sương thật giảm dần, bắt đầu từ khoảng 25 m.
- **Không chứng minh được V đúng theo mét:** STF không đo tầm nhìn từng frame. V khớp ra khoảng 100–125 m chỉ là giá trị tương đối trong mô hình của tool.

Dùng sương của tool lúc này: **được** cho bài toán "mất điểm ở xa"; **chưa nên** coi là mô phỏng thực tế của số điểm trên vật hay của nhiễu gần cảm biến. Phần sửa mô hình đề xuất ở mục 7 là việc của một PR riêng, phải kiểm lại trên nửa kiểm tra.

## 1. Dữ liệu và cách làm

- **Dữ liệu:** Seeing Through Fog (Bijelic et al., CVPR 2020), giấy phép học thuật, tải sau khi được trường cấp phép.
  - Chỉ giữ trên máy (`D:/stf`); không có trong repo hay bản phát hành.
  - Gồm 12.997 frame HDL-64 S3D và 12.843 frame VLP-32, cùng xe và cùng thời điểm; dùng tiếng vọng mạnh nhất.
- **Nhãn điều kiện:** `splits/` của repo STF (dense_fog_day, light_fog_day, *_clear_day). Nhãn vật lấy từ `cam_left_labels_TMP`, đưa sang hệ LiDAR bằng `calib_tf_tree_full.json`.
- **Chia khớp / kiểm tra:** theo chuỗi ghi, cố định bằng mã băm (`crc32 % 2`).
  - Mọi tham số chỉ chọn trên nửa khớp; mọi số dưới đây là của nửa kiểm tra.
  - Khoảng tin cậy: bootstrap 2.000 lần theo chuỗi ghi.
- **Các nhánh** (áp lên frame trời quang):
  - `none`: trời quang nguyên;
  - `naive`: bỏ đều p% điểm;
  - `tool`: `weather.simulate(model="fog")`, đã kiểm là trùng từng điểm với `fogval.py check`;
  - `tool_att`: như `tool` nhưng tắt tán xạ ngược;
  - `stf`: mô hình sương của chính nhóm STF, chép lại bằng numpy.
- **Nhiễu do cấu hình ghi** (phát hiện và chốt trước khi mô phỏng, xem 01_DIEU_CHINH.md):
  - HDL-64 được ghi với ít nhất 3 cấu hình. Số điểm mỗi frame khoảng 110k, 55k hoặc 40k, và cấu hình 40k không có điểm nào ở 1–1,5 m.
  - 552/572 frame sương dày thuộc cấu hình 40k, nên phía HDL-64 chỉ dùng frame cùng cấu hình đó.
  - Không có bước này, "sương thật làm mất 60% điểm" sẽ là kết luận sai.

## 2. Kết quả theo tiêu chí đặt trước (nửa kiểm tra)

HDL-64, sương dày: 209 frame sương thật, 366 frame trời quang.

| Nhánh | Tham số (khớp trên nửa khớp) | M1, đường cong theo khoảng cách | M2, điểm trên vật | Điểm 0–5 m / frame | Điểm / frame |
|---|---|---|---|---|---|
| Sương thật | – | 0 | 0 | 4.786 | 33.745 |
| none | – | 0,747 | 0,472 | 6.280 | 43.451 |
| naive | bỏ 15% | 0,586 | **0,311** | 5.337 | 36.940 |
| tool | V = 100 m | 0,545 | 0,451 | 6.694 | 43.360 |
| tool_att | V = 100 m | 0,524 | 0,451 | 6.280 | 42.674 |
| stf | β = 0,01 | **0,459** | 0,436 | 6.403 | 42.935 |

| Tiêu chí | Kết quả | Số |
|---|---|---|
| K1: M1 tool < naive và < none, CI(naive − tool) > 0 | **không đạt** | tool tốt hơn none rõ (CI none − tool 0,13–0,33); hơn naive chưa chắc (CI −0,015–0,182, chứa 0) |
| K2: V dày < V nhẹ, cả hai LiDAR | đạt | HDL-64 100 < 125 m; VLP-32 100 < 1.000 m (xem mục 4, VLP-32 sương nhẹ không có tín hiệu) |
| K3: V VLP-32 / V HDL-64 trong ×1,5 | đạt | 100 / 100 = 1,0 (xem mục 4: phía VLP-32 bị nhiễu, kiểm lại ở mục 5 vẫn đạt) |
| K4: M2 tool < naive, CI > 0 | **không đạt** | naive tốt hơn tool rõ (CI naive − tool −0,146 đến −0,068) |
| K5: điểm 0–5 m tool / thật trong ×2 | đạt (yếu) | 1,40 (CI 0,99–1,85); hướng tác động sai, xem mục 3 |

Bảng đầy đủ (cả sương nhẹ, VLP-32, nhánh clearC): `data/prereg/02_test_summary.csv`. Tham số khớp và bootstrap của V: `data/prereg/01_fit_params.csv`, `05_V_bootstrap.npz`. Khoảng 95% của V: HDL-64 sương dày 100–125 m, sương nhẹ 125–200 m.

## 3. Vì sao trượt: đọc đường cong

![Đường cong số điểm theo khoảng cách](img/h1_duong_cong_khoang_cach.png)

Hình trái là HDL-64:

- **Xa (> 40 m):** sương thật giảm dần từ khoảng 25 m. Tool giữ nguyên đến 40 m rồi tụt như vách đá; ở 60–80 m nó cắt quá tay (13 điểm so với 31 thật).
  - Mô hình STF cho đuôi mềm hơn và khớp đuôi tốt hơn tool.
  - Lý do: tool dùng ngưỡng cứng (`margin · e^(−2αR) < 1`) trên một phân bố biên độ rất hẹp. STF lấy β ngẫu nhiên theo không gian, nên đuôi mềm hơn.
- **Gần (3–5 m):** tool thêm khoảng 400 điểm mỗi frame. Đó là các điểm "tán xạ ngược" mà nó dời về khoảng 4,6 m. Sương thật lại bớt khoảng 1.500 điểm ở 0–5 m.
  - Với cấu hình ghi này, HDL-64 trong sương **không** trả về đám điểm sương gần xe như mô hình giả định.
  - Bằng chứng: tắt tán xạ ngược (`tool_att`) làm M1 tốt lên một chút (CI −0,028–0,003, chưa chắc).
- **Trên vật trong 50 m:** xem hình dưới.

![Điểm trên xe con](img/h2_diem_tren_xe.png)

- Với HDL-64, xe con ở 10–20 m có trung bình 193 điểm trong sương thật, so với 255 điểm trời quang. Tool cho 255, tức không đổi; naive cho 218.
- Tool chỉ bỏ những điểm có `margin · e^(−2αR) < 1`. Với V = 100 m, gần như mọi điểm trên xe trong 50 m đều qua ngưỡng.
- Sương thật làm mất điểm trên vật ngay cả ở gần. Có thể do tiếng vọng yếu đi, do bề mặt ướt, hoặc do ngưỡng phát hiện của máy tăng khi nền sương sáng lên. Mô hình của tool không có cơ chế nào như vậy.

## 4. Phát hiện về VLP-32: không dùng được cho sương khí quyển nếu không tách hướng

*Phân tích này làm sau khi xem kết quả, không có trong tiêu chí đặt trước.*

- **Số liệu:** trong sương dày, VLP-32 mất 85–89% điểm ở cung phía trước xe (±30°) nhưng giữ 72–97% ở hai bên. HDL-64 cùng frame mất ít hơn nhiều và không tập trung ở phía trước (0–28% tuỳ hướng, phía sau mất nhiều hơn phía trước).
  - Số đo: điểm 5–40 m trong mỗi ô 30° quanh xe; script `sector.py`, hình 3.
- **Diễn giải:** sương khí quyển là đẳng hướng, nên kiểu mất theo hướng này nhiều khả năng do **hơi nước đọng trên kính phía trước của VLP-32** khi xe chạy vào sương. Đây là suy luận từ hình dạng dữ liệu; STF không ghi nguyên nhân.
- **Hệ quả:**
  - Các số VLP-32 ở mục 2 phản ánh chủ yếu hiện tượng kính bẩn, không phải sương. Ví dụ: xe con 10–20 m chỉ còn 17 điểm so với 409 trời quang; mặt đường phía trước 4–8 m mất gần hết.
  - Không mô hình nào (tool, STF, naive) khớp được phần này.
  - K3 "đạt" ở mục 2 vì thế không đáng tin. Mục 5 kiểm lại K3 chỉ trên cung hai bên.
  - V khớp cho VLP-32 sương nhẹ là 1.000 m, tức mép trên của lưới: không có tín hiệu. K2 ở phía VLP-32 vì thế cũng chỉ đạt hình thức.

![Theo hướng quanh xe](img/h3_theo_huong.png)

## 5. Kiểm tra có kiểm soát nhiễu (sau khi xem dữ liệu)

Bộ frame chặt hơn, theo nhãn từng frame của STF (`labeltool_labels_refined`):

- ban ngày, không mưa hay tuyết, mặt đường khô, ngoại ô hoặc cao tốc;
- trời quang được gán trọng số để có cùng tỉ lệ ngoại ô/cao tốc như tập sương;
- HDL-64: chỉ cấu hình 40k (400 frame sương dày, 117 frame trời quang); VLP-32: 432 và 197 frame.

**Vì sao cần:** bộ trời quang ở mục 2 gồm 83% cảnh trong phố, còn sương dày 84% ở ngoại ô. Một phần chênh lệch "sương thật vs trời quang" ở mục 2 là do khác cảnh, không phải do sương.

**Theo hướng** (`sector.py`, `data/sector/`; tham số khớp trên nửa khớp, kiểm tra trên nửa kiểm tra):

| LiDAR | Cung | V khớp (tool) | M1 none | M1 tool | CI (none − tool) |
|---|---|---|---|---|---|
| HDL-64 | trước ±30° | 125 m | 0,371 | 0,244 | 0,079–0,151 (tool tốt hơn rõ) |
| HDL-64 | hai bên | 125 m | 0,542 | 0,430 | −0,175–0,121 (chưa chắc) |
| VLP-32 | trước ±30° | 100 m | 2,086 | 2,019 | −0,081–0,104 (không khớp được: kính bẩn) |
| VLP-32 | hai bên | 125 m | 0,429 | 0,421 | −0,013–0,038 (chưa chắc) |

- **K3 kiểm lại trên cung hai bên:** V VLP-32 / V HDL-64 = 125 / 125 = 1,0, vẫn đạt. Đây là bằng chứng tham số nhất quán giữa hai cảm biến; nó không bị nhiễu bởi kính VLP-32.
- **Bộ frame chặt** (`robust.py`, `data/robust/`): thêm thước đo "tỉ lệ tia chạm mặt đường phía trước theo khoảng cách dự kiến của từng vòng tia". Thước đo này ít phụ thuộc cảnh vì chỉ dùng mặt đường.
  - HDL-64: tool 0,073, none 0,083, naive 0,084, stf 0,065; khác biệt chưa có ý nghĩa thống kê (bộ trời quang khớp chỉ 18 frame ở nửa kiểm tra).
  - Đường cong số điểm khớp cảnh cho thấy ở 10–30 m sương thật **gần như không mất điểm** (tỉ lệ 0,97–1,16). Mất điểm tập trung ở > 40 m và < 5 m.
- **Hiệu chỉnh RHO_MIN** (núm độ nhạy, thử 0,05–0,5) không cải thiện gì trên HDL-64: giá trị tốt nhất vẫn là 0,05. Riêng việc chỉnh núm này không sửa được lỗi số điểm trên vật.

## 6. Giới hạn

- **V không đo được theo mét:** STF không có tầm nhìn từng frame; trạm thời tiết trên xe không đo tầm nhìn. Nhãn "dày" và "nhẹ" là nhãn người gán, không có ngưỡng mét công bố.
- **Cảm biến khác nuScenes:** cả hai LiDAR khác HDL-32E của nuScenes. Kết luận về *dạng* hiệu ứng chuyển được; con số V thì không.
- **Không có thử nghiệm ở mức detector:** máy không có GPU. Phép thử "detector train trên sương mô phỏng chạy tốt hơn trên sương thật" chưa làm.
- **Bộ có kiểm soát nhiễu nhỏ:** 117 frame trời quang HDL-64 cùng cấu hình và cùng loại đường, nên khoảng tin cậy ở mục 5 rộng.
- **Phân tích sau khi xem dữ liệu:** mục 4–5 là hậu kiểm. Chúng giải thích và soát lại kết quả, không thay kết quả đặt trước.
- **Không chạy mô phỏng ban đêm:** các tập đêm có trong dữ liệu, nhưng không làm.

## 7. Đề xuất sửa mô hình (PR riêng, chưa làm)

Theo thứ tự ảnh hưởng, mỗi bước chọn tham số trên nửa khớp và báo lại trên nửa kiểm tra bằng đúng các script này:

1. **Thêm mất điểm không phụ thuộc khoảng cách cho tiếng vọng yếu** (giảm biên độ theo α). Đây là phần sửa lỗi K4.
2. **Làm mềm đuôi xa:** thêm nhiễu ngẫu nhiên vào ngưỡng, giống cách STF làm β ngẫu nhiên theo không gian.
3. **Tán xạ ngược:** với LiDAR loại HDL, mặc định tắt việc dời điểm về khoảng 4,6 m, hoặc giảm mạnh; dữ liệu thật không cho thấy đám điểm đó.

Cả ba đều sửa `weather.py` (dùng chung với web), nên cần nhánh riêng, `sh web/sync.sh` và chạy lại phần kiểm chứng mưa để chắc không ảnh hưởng mưa.

## 8. Chạy lại

Cần dữ liệu STF trên máy (giấy phép học thuật). Biến môi trường: `STF_DATA` (mặc định `D:/stf/data`) và `STF_REPO` (repo SeeingThroughFog, để lấy `splits/`). Chạy trong `docs/fog-validation/scripts`:

```powershell
python -X utf8 fogval.py check
```

```powershell
python -X utf8 fogval.py measure --sensor hdl64 --out D:/stf/feat/feat_hdl64.pkl
```

```powershell
python -X utf8 fogval.py measure --sensor vlp32 --out D:/stf/feat/feat_vlp32.pkl
```

```powershell
python -X utf8 report.py --feat D:/stf/feat --out ../data/prereg
```

```powershell
python -X utf8 robust.py measure --sensor hdl64 --out D:/stf/feat/rob_hdl64.pkl
```

```powershell
python -X utf8 robust.py measure --sensor vlp32 --out D:/stf/feat/rob_vlp32.pkl
```

```powershell
python -X utf8 robust.py report --nb 1000 --out ../data/robust
```

```powershell
python -X utf8 sector.py --out ../data/sector
```

```powershell
python -X utf8 figures.py
```

Thời gian trên máy 4 nhân, không GPU: mỗi bước `measure` từ khoảng 8 đến 30 phút; phần báo cáo vài phút.
