# Đặc tả Stage 7 v1.2: Đánh giá bổ sung cho bản thảo ASOC

Ngày 17/12/2026. Bản này thay v1.1. Thiết kế khoa học giữ nguyên (đồng nghiệp đã đồng ý chốt); v1.2 chỉ sửa bộ nghiệm thu, câu chữ, thêm pilot Short và quy tắc đo lại overhead.

## Thay đổi so với v1.1 (theo nhận xét của đồng nghiệp ngày 17/12)

| Điểm | v1.1 | v1.2 |
|---|---|---|
| Bộ nghiệm thu phân rã | Năm nhóm cộng đủ `audit_rejected` | Thêm: `audit_rejected = rejected`; mọi bộ đếm nguyên, không âm; giá trị hữu hạn, không âm; bộ đếm phụ không vượt nhóm; 16 đột biến kiểm thử (Mục S7-B2) |
| Đếm đơn bị từ chối | "Một đơn bị từ chối ở nhiều epoch được đếm ở mỗi epoch" (**sai**) | Mỗi đơn bị từ chối vĩnh viễn đúng một lần (`finalize_admissions`), nên được đếm đúng một lần |
| Câu kết luận về đơn bị từ chối | Viết sẵn câu "không đơn nào chèn trực tiếp có lãi" | **Không chốt trước.** Chờ Bảng B2 chính thức. Phân biệt "không có vị trí chèn đơn lẻ" với "không tồn tại phương án phục vụ có lãi" |
| Cột phụ của B2 | "có lãi nếu có xe dành riêng" (mơ hồ) | "có lãi khi mọi xe rảnh tại kho" (định nghĩa chính xác) |
| Pilot | Standard 36, S7-C 18 | Thêm **pilot Short 36** (`short_pilot`), chỉ kiểm tra kỹ thuật |
| Overhead | Ngưỡng 2 %, không có quy tắc đo lại | Quy tắc gộp chốt trước, giữ mọi log (Mục "Kiểm tra trước khi chạy") |

## Thay đổi của v1.1 so với dự thảo v1.0

| Điểm | v1.0 (dự thảo) | v1.1 |
|---|---|---|
| B1 (mốc thông tin đầy đủ) | Có | **Bỏ** (theo đồng nghiệp: FI dồn mọi quyết định nhận đơn về epoch 0 với 1 s, nên lẫn ba yếu tố thông tin, ngân sách và thời điểm quyết định) |
| B2 (phân rã đơn bị từ chối) | Chạy riêng 90 lần | **Không chạy riêng.** Lấy từ chính các lần chạy S7-A (bật `audit=2` cho cả V0, V1, V2) |
| Định nghĩa "thực thi" trong B2 | Bỏ mọi chuyến chưa khởi hành | **Sửa:** giữ chuyến đã khởi hành **và phần còn lại của xe tải đang chạy** (bỏ điểm dừng chưa phục vụ, xe vẫn nhận được đơn mới trên đường về) |
| S7-A | Standard 900 lần | Standard 900 lần (**chính**) + **Short 900 lần** (kiểm tra độ vững) |
| S7-C | 12 instance × 5 seed = 540 lần | **30 instance × 10 seed = 2.700 lần**, khối 9 tổ hợp |
| Tổng | 1.566 lần | **4.554 lần** (kể cả pilot) |

Lý do mở rộng: cô còn một tài khoản GitHub chưa dùng, nên không cần cắt cỡ mẫu vì ngân sách. Cỡ mẫu đầy đủ (n = 30 instance) giữ đúng đơn vị phân tích của Stage 5 và tăng lực của phép thử tương tác ở S7-C.

---

## 0. Nguyên tắc chung (giữ nguyên)

- **Thuật toán, tham số, checker đóng băng như Stage 5.** Stage 7 chỉ:
  - đổi dữ liệu đầu vào bằng phép biến đổi xác định, chốt trước (S7-C);
  - bật chế độ chỉ đọc `audit=2` (quỹ đạo trùng từng bit với `audit=0`, đã có hồi quy chứng minh).
- **Không chọn hay chỉnh gì theo kết quả.** Mọi thực nghiệm là phân tích **hậu kiểm** trên benchmark đã mở ở Stage 5 và phải ghi rõ như vậy trong bài.
- **Vận hành như Stage 5/6:** khối chạy liền nhau trên cùng runner, thứ tự xoay vòng; cùng một commit cho mọi lần chạy; quy tắc overrun và chạy lại giữ nguyên; scipy 1.14.1; một biên bản đóng băng trước khi chạy production.
- **Một bản dịch duy nhất** cho cả S7-A và S7-C, ghim một lần bằng workflow `stage6 / check`.

| Mã | Nội dung | Lần chạy | Phút máy (ước tính) |
|---|---|---|---|
| check | Kiểm thử, 3 hồi quy, overhead, ghim | — | ~90 |
| S7-A pilot | 6 pilot × 2 seed × 3 cấu hình, Standard | 36 | ~40 |
| S7-A pilot Short | 6 pilot × 2 seed × 3 cấu hình, Short | 36 | ~12 |
| S7-A Standard | 30 × 10 × 3 | 900 | ~950 |
| S7-A Short | 30 × 10 × 3 | 900 | ~250 |
| S7-B2 | Lấy từ S7-A (`audit=2`) | 0 | 0 |
| S7-C pilot | C101, RC101 × seed 1 × 9 | 18 | ~20 |
| S7-C | 30 × 10 × 9 | 2.700 | ~2.850 |
| **Tổng** | | **4.590** | **~4.200** |

---

## S7-A. DAOB và cách chèn (Stage 6 rút gọn)

Đây là đặc tả Stage 6 v1.0, giữ mọi điều khoản trừ các điểm sau.

| Mục | Stage 6 v1.0 | S7-A (v1.1) |
|---|---|---|
| Cấu hình | V0–V5 | **V0** ALNS-DAOB gốc; **V1** chèn tích hợp (Greedy/Regret, RRP-1, RIPP-1, ITSR-2); **V2** chèn cam kết trước (như V1 nhưng RIPP-2). Cả ba bật `audit=2` |
| Ngân sách | Standard | **Standard** (kết quả chính) và **Short** τ = 0,2 s (kiểm tra độ vững; tham số ALNS đúng `DAOB_FF_short` của Stage 5) |
| Số lần chạy | 1.800 | 900 Standard + 900 Short + 36 pilot Standard + 36 pilot Short |
| Kiểm định chính | V1–V2 | **Giữ nguyên**: Wilcoxon hai phía mức 0,05; TOST signed-rank biên ±0,3 %; Hodges–Lehmann, khoảng tin cậy 90 % chính xác; bốn trường hợp kết luận |
| Kiểm định phụ | 4 phép, Holm | **V0–V1**: một phép Wilcoxon hai phía mức 0,05, kèm Hodges–Lehmann |
| Đối chiếu V0–V5, V3, V4 | Có | Bỏ |
| Short | — | Cùng các phép như Standard, báo cáo là **kiểm tra độ vững**; không thay kết luận của Standard |

**Kiểm dòng kết quả:** mọi bất biến phân rã ở Mục S7-B2. Thiếu hoặc sai thì nghiệm thu không đạt.

## S7-B2. Phân rã đơn bị từ chối (mô tả, lấy từ S7-A)

Mỗi epoch, trên lời giải cuối của epoch (bản sao, trước khi chốt nhận đơn, ngoài hạn chót), mỗi đơn bị từ chối được xếp vào **đúng một** nhóm, xét theo thứ tự:

| Nhóm | Điều kiện |
|---|---|
| `plan_profitable` | Có vị trí chèn đơn lẻ vào kế hoạch hiện tại, lợi nhuận chèn dương |
| `plan_unprofitable` | Có vị trí chèn đơn lẻ vào kế hoạch hiện tại, lợi nhuận chèn ≤ 0 |
| `blocked_by_plan` | Không chèn được vào kế hoạch, nhưng chèn được khi chỉ giữ **phần đang thực thi** |
| `blocked_by_exec` | Không chèn được khi giữ phần đang thực thi, nhưng chèn được khi **mọi xe rảnh tại kho** |
| `depot_infeasible` | Không chèn được kể cả khi mọi xe rảnh tại kho |

"Phần đang thực thi" = các chuyến đã khởi hành, cộng phần còn lại của xe tải đang chạy với điểm dừng chưa phục vụ bị bỏ (xe vẫn nhận đơn mới trên đường). Chuyến drone đang bay giữ nguyên, không sửa.

"Chèn được" nghĩa là có **vị trí chèn đơn lẻ** (chèn rẻ nhất một đơn vào trạng thái có sẵn, không xếp lại tuyến). Vì vậy "không có vị trí chèn đơn lẻ có lãi" **không** có nghĩa là "không tồn tại phương án phục vụ có lãi".

Với mỗi nhóm, báo thêm số đơn **có lãi khi mọi xe rảnh tại kho**: lợi nhuận chèn đơn lẻ dương trên trạng thái mọi xe rảnh tại kho tại thời điểm quyết định. Đây là con số trên giấy, không cộng thành mức đạt được.

**Đếm:** chỉ đơn mới của epoch mới bị từ chối; `finalize_admissions` chuyển đơn đó sang lớp Rejected vĩnh viễn. Mỗi đơn bị từ chối được đếm **đúng một lần**, nên tổng năm nhóm = `rejected` của lần chạy.

**Bất biến nghiệm thu** (`stage6.rejection_errors`, dùng chung cho S7-A và S7-C):

| Bất biến | Nội dung |
|---|---|
| Định dạng | Mọi bộ đếm có mặt, nguyên, không âm; giá trị và lợi nhuận hữu hạn, không âm. Thiếu không coi là 0 |
| Chế độ | `audit = 2`; số trạng thái chụp = số epoch; `audit_rej_exec_fail = 0` |
| Cộng đủ | Tổng năm nhóm = `audit_rejected` = `rejected` |
| Bộ đếm phụ | `<nhóm>_depot_profitable` ≤ `<nhóm>`; `depot_infeasible_truck_ok` ≤ `depot_infeasible`; `depot_infeasible_depot_profitable` = 0 |
| Nhất quán | `<nhóm>_depot_profit` = 0 khi và chỉ khi `<nhóm>_depot_profitable` = 0 |

Kiểm thử đột biến: 16 dòng sai (mỗi dòng vi phạm một bất biến) đều phải bị bắt; thiếu bất kỳ trường nào cũng bị bắt. Đã kiểm thêm trên 54 lần chạy pilot cục bộ: mọi dòng thoả.

**Báo cáo:** Bảng B2 cho V0, V1, V2, cả Standard và Short. Tỉ lệ tính theo từng instance (gộp seed) rồi lấy trung bình đều 30 instance.

**Câu chữ trong bài:** **không chốt trước** câu kết luận. Câu kết luận chỉ viết sau khi có Bảng B2 chính thức, theo đúng số liệu, và phải dùng cách nói "không có vị trí chèn đơn lẻ …", không nói "không tồn tại phương án phục vụ có lãi". Không viết "dư địa là tranh chấp năng lực, không phải thuật toán kém". Số đo trên 12 instance calibration (tài liệu đối chiếu "xe rảnh") chỉ là số sơ bộ, không đưa vào bài.

---

## S7-C. Giá trị tái phân công khi nguồn lực khan hiếm

**Câu hỏi:** lợi ích của quyền tái phân công (FF so với VF, FF so với MF) thay đổi thế nào khi thiếu drone hoặc thiếu xe tải?

**Dữ liệu:** cả **30 instance benchmark** của Stage 5. Pilot kỹ thuật dùng C101, RC101 (bộ pilot, không thuộc benchmark).

**Phép biến đổi đội xe** (`scripts/stage7_data.py`, chốt trước):

| Đội xe | Xe tải | Drone | Tệp |
|---|---|---|---|
| REF | 2 | 2 | Tệp gốc của Stage 5, không sao chép |
| D− | 2 | 1 | `dataset/stage7_fleet/…_t2_d1_…json` |
| T− | 1 | 2 | `dataset/stage7_fleet/…_t1_d2_…json` |

- Chỉ đổi `fleets.truck.count`, `fleets.drone.count` và token đội xe trong `instance_id`; thêm khối `derived_from` (ID, đường dẫn, SHA-256 của tệp gốc, mô tả phép biến đổi).
- Mọi trường khác giữ nguyên giá trị. `stage7_data.py check` kiểm từng trường độc lập với hàm sinh, cộng manifest và SHA256SUMS.
- Không ghi đè dữ liệu Stage 5.

**Cấu hình:** ALNS-DAOB, đúng `DAOB_VF_std`, `DAOB_MF_std`, `DAOB_FF_std` của Stage 5, cộng `audit=2`. Standard τ = 1,0 s.

**Quy mô:** 30 instance gốc × 3 đội xe × 3 chính sách × seed 1–10 = **2.700 lần chạy**.
- **Khối = (instance gốc, seed):** cả 9 tổ hợp chạy liền nhau trên cùng runner, thứ tự xoay vòng (biến thể khai `block_with` trỏ về instance gốc).
- Mỗi phần = một instance gốc (90 lần chạy), 30 phần.
- REF chạy lại trong cùng đợt, không lấy số Stage 5.

**Thống kê (chốt trước):** đơn vị = instance gốc (n = 30), trung bình 10 seed. g_FF/q(f) = (P̄_FF − P̄_q)/P̄_q với đội xe f.

| Họ | Phép | Hiệu chỉnh |
|---|---|---|
| H1 (6 phép) | Với mỗi f ∈ {REF, D−, T−} và q ∈ {VF, MF}: Wilcoxon hai phía trên g_FF/q(f) | Holm họ 6 |
| H2 (2 phép, tương tác) | g_FF/VF(D−) − g_FF/VF(REF) và g_FF/VF(T−) − g_FF/VF(REF): Wilcoxon hai phía | Holm họ 2 |
| Mô tả | Lợi nhuận, số đơn nhận, Δ tuyệt đối; phân rã đơn bị từ chối theo đội xe × chính sách | — |

**Lưu ý diễn giải (chốt trước):**
- Ở D− chỉ có một drone, ở T− chỉ có một xe tải. Khi đó MF không còn tái phân công trong cùng loại cho loại xe đó, nên g_FF/MF ở D− và T− đo chủ yếu giá trị của tái phân công **khác loại**.
- Bảng F báo cả mức tuyệt đối (Δ lợi nhuận, Δ đơn nhận), để tránh hiểu sai do mẫu số P̄_VF nhỏ đi khi đội xe nhỏ.
- Kết quả H2 không có ý nghĩa thống kê được báo là "chưa đủ bằng chứng về tương tác", không phải "không có tương tác".

**Kiểm dòng kết quả:** đội xe trong lời giải phải khớp biến thể (`trucks`, `drones`); phân rã đơn bị từ chối như S7-A.

---

## Kiểm tra trước khi chạy (workflow `stage6 / check`, một runner)

1. Biên dịch bản mới (rustc 1.100.1) và bản Stage 5 đóng băng (commit `8c5cbde`, phải ra SHA `6fdfa2…`).
2. `make test`: Rust debug + release; script rc3, rc8, Stage 5, 6, 7, RC9; kiểm dữ liệu Stage 7; checker.
3. Ba hồi quy fixed-iteration, **trùng từng bit** với bản đóng băng:
   - V0 ALNS-DAOB và V5 CP-HLNS, mặc định;
   - V0 và V5, bản mới bật `audit=2`;
   - ALNS-DAOB VF/MF/FF × đội xe REF/D−/T− (C101, RC101), bản mới bật `audit=2`.
4. Overhead (ABBA, ngưỡng 2 %), **quy tắc chốt trước**:
   - Lần đo đầu: 5 lần lặp. Đạt nếu overhead tổng của cả V0 và V5 ≤ 2 %.
   - Nếu không đạt: đo lại **đúng một lần**, 10 lần lặp, cùng runner (`--pool`). Kết luận tính trên **mọi cặp của hai lần gộp lại** (15 lần lặp), không chọn lần đo thuận lợi hơn.
   - Lần gộp vẫn không đạt thì dừng, gửi log, không ghim.
   - Giữ và báo cáo mọi log, cả lần không đạt. Số đo trên máy Claude cũng báo cáo đủ cả hai lần.
5. Ghim SHA, sinh lại **mọi** kịch bản S7-A và S7-C, tạo artifact `stage6-ghim` để commit.

## Phân công tài khoản GitHub (đề xuất)

Mỗi thực nghiệm phải chạy trọn trong **một** repo (lệnh ghép chỉ lấy artifact trong cùng repo). Hai repo phải chứa **cùng một commit** (đẩy cùng lịch sử git, không commit thêm).

| Tài khoản | Tháng 12 | Tháng 1 |
|---|---|---|
| Dương (Pro, còn khoảng $7 ≈ 1.150 phút; tháng 1 có $18 ≈ 3.000 phút) | check, ba pilot (S7-A Standard, S7-A Short, S7-C), S7-A Short | S7-A Standard |
| Sinh viên thứ hai (Free, 2.000 phút/tháng với repo riêng tư) | S7-C phần 1–20 | S7-C phần 21–30 |

Tài khoản thứ hai phải do chính sinh viên đó sở hữu và bấm chạy (điều khoản GitHub: mỗi người một tài khoản).

## Mã đã viết

| Tệp | Nội dung |
|---|---|
| `src/audit.rs`, `src/main.rs` | `audit=2`: chỉ phân rã đơn bị từ chối (nhẹ hơn khảo sát RC9.0 đầy đủ của `audit=1`) |
| `scripts/run_scenario.py` | Khoá khối dùng `block_with` nếu có; kịch bản cũ không đổi (đã kiểm) |
| `scripts/stage6.py`, `stage6_report.py`, `test_stage6.py` | S7-A: V0–V2, `audit=2`, bốn chế độ (production, short, pilot, short_pilot); bất biến phân rã dùng chung; Bảng B2; ghim sinh lại cả kịch bản Stage 7 |
| `scripts/stage6_overhead.py` | Thêm `--pool` (quy tắc đo lại gộp) |
| `scripts/stage6_regress.py` | Thêm lưới `--grid stage7` |
| `scripts/stage7_data.py` | Sinh và kiểm dữ liệu đội xe |
| `scripts/stage7.py`, `stage7_report.py`, `test_stage7.py` | Kịch bản, kiểm dòng, Bảng E–H |
| `scripts/verify_results.py` | Móc kiểm Stage 7 |
| `.github/workflows/stage6.yml`, `stage7.yml` | S7-A (check/run/report, thêm `short`); S7-C (run/report) |

Stage 8 (giải chính xác trạng thái chụp nhỏ; mở rộng 200 khách) có đặc tả riêng.
