# Đặc tả RC9.0 v1.0: Khảo sát cơ hội tái phân công cam kết

**Ngày:** 16/12/2026.
**Mã nguồn:** `v1.1-rc9.0`. Bản này cộng dồn trên Stage 6 v1.0. Đường mặc định của Stage 6 trùng từng bit với Stage 5, và RC9.0 không đổi gì trong tìm kiếm.

---

## 1. Mục đích và phạm vi

RC9.0 trả lời đúng một câu hỏi, **trước khi viết bất kỳ heuristic nào**:

> Trên quỹ đạo của ALNS-DAOB đóng băng (A0), có đủ trường hợp mà tái phân công một cam kết cộng với tiếp nhận một đơn mới làm tăng lợi nhuận, **sau khi đã trừ** phần mà Greedy và local search hiện có tự làm được, hay không?

**Ràng buộc:**
- Không đổi thuật toán, tham số hay kết quả Stage 5.
- Không triển khai heuristic RC9.1.
- Không chạy Stage 6.
- Không dùng 30 instance benchmark.
- Kết quả RC9.0 chỉ dùng để quyết định có đầu tư RC9.1 hay không. Đó không phải bằng chứng hiệu quả của thuật toán.

## 2. Trạng thái chụp

- **Thời điểm chụp:** ngay sau `solve_epoch` và **trước** `finalize_admissions`. Lời giải chụp là S0 = BEST mà thuật toán sắp công bố. Đơn mới chưa xếp vẫn thuộc lớp `New`.
- **Chỉ đọc:** khảo sát làm việc trên **bản sao** của S0. Kế hoạch công bố, trạng thái mô phỏng và bộ sinh số ngẫu nhiên của solver không bị đụng tới, nên quỹ đạo đúng là quỹ đạo của A0.
- **Ngoài hạn chót, không rút số ngẫu nhiên:** khảo sát chạy sau khi hạn chót của lần họp đã được gỡ (mã khẳng định điều này). Thời gian khảo sát không tính vào `seconds` của lần họp và được trừ khỏi `sim_seconds`.
- **Đếm đơn:** mỗi đơn mới bị từ chối đúng một lần, ở đúng một epoch. Vì vậy cộng **số đơn** cứu được qua các epoch không đếm trùng. Cộng **lợi nhuận** qua các epoch thì chỉ là lợi ích tiềm năng tích luỹ. Lý do là trạng thái chụp ở epoch sau vẫn đi theo quỹ đạo A0, không biết các đơn giả định đã được nhận ở epoch trước, nên nhiều đơn có thể cùng tranh một nguồn lực xe.

## 3. Bốn lời giải trên mỗi trạng thái chụp

| Ký hiệu | Cách dựng | Ghi chú |
|---|---|---|
| **S0** | BEST nguyên bản | Mốc |
| **S1** | S0 cộng **một lượt Greedy ITSR-2** | Dùng đúng hàm sửa chữa của ALNS đóng băng: tham lam, RIPP-2, ITSR-2 |
| **S2** | Từ S0, lặp {Greedy ITSR-2; `local_improve` (3 lượt dời, đổi, gộp, đúng mã đóng băng)} cho tới khi lợi nhuận tăng ≤ ε_P | Tối đa 50 vòng |
| **S3** | Từ S2, lặp {áp dụng **phép CRA tốt nhất**; rồi chạy lại vòng S2} cho tới khi không còn phép CRA nào tăng > ε_P | Tối đa 100 phép |
| **S3-FI** | Như S3, nhưng áp dụng phép CRA có lãi **đầu tiên** theo thứ tự duyệt cố định, có ghi mốc thời gian | Dùng cho đường cong lợi ích theo thời gian |

**Các đại lượng lợi ích:**
- G_direct = P(S1) − P(S0)
- G_ordinary = P(S2) − P(S0)
- **G_CRA = P(S3) − P(S2)**. Đây là đại lượng chính.
- G_CRA được tách thành hai phần: **trực tiếp** (tổng Δ_ij của các phép CRA) và **tiếp theo** (phần Greedy/local search làm thêm sau mỗi phép CRA).

## 4. Phép CRA (i, xe đích, j)

**Điều kiện:**
- i là cam kết lớp `Flexible`, đang được phục vụ và gỡ được (thuộc `removable_requests`).
- j là đơn mới chưa xếp.

**Các bước:**
1. Gỡ i (`detach`).
2. Chèn lại i vào **vị trí rẻ nhất trên một xe khác xe hiện tại**. Xe đích có thể cùng loại (T→T, D→D) hoặc khác loại (T→D, D→T). Chính sách cam kết được lọc qua `feasible_positions`. Thu được S_i, và Δ_i = P(S_i) − P(S).
3. Chèn j vào vị trí rẻ nhất trên S_i. Thu được Δ_ij = Δ_i + v_j − ΔC_j(S_i).

**Điều kiện hợp lệ** (kiểm đầy đủ trên mọi lời giải giả định được áp dụng):
- `is_complete` (đủ cam kết);
- `validate_global`;
- đúng chính sách cam kết;
- mọi chuyến, khi lập lịch lại độc lập (`eval_fixed_dep`), cho cùng giờ về và cùng quãng đường.

Lợi nhuận tính lại sau khi áp dụng phải khớp dự đoán trong 10⁻⁶; nếu lệch thì đếm vào `pred_mismatch`.

**Chọn phép:** phép có lãi khi Δ_ij > ε_P (ε_P đúng bằng giá trị của solver).
- S3 chọn Δ_ij lớn nhất; hoà thì lấy phép được duyệt trước.
- **Thứ tự duyệt:** j theo giá trị giảm dần (hoà: ID tăng); i theo ID tăng; xe đích truck trước drone, chỉ số tăng dần.

**Phân nhóm**, theo trạng thái của j trên lời giải trước phép:

| Nhóm | Điều kiện |
|---|---|
| Mở khoá khả thi | j không chèn trực tiếp được |
| Mở khoá kinh tế | j chèn được nhưng lợi nhuận biên ≤ ε_P |
| Tăng lợi nhuận | j đã có lãi trực tiếp (ở S2 nhóm này rỗng theo cách dựng; vẫn ghi lại) |

**Cộng hưởng:** Syn(i, j) = Δ_ij − max(0, Δ_i) − max(0, Δ_j). Δ_j = 0 khi j không chèn riêng được. Đếm thêm riêng số phép mà **dời riêng i không lãi VÀ chèn riêng j không lãi hoặc không khả thi**: đây là trường hợp đặc trưng cho giả thuyết. Cộng hưởng dương **không** phải điều kiện để áp dụng phép.

**Giới hạn đã biết:**
- Mỗi phép chỉ tái phân công **một** cam kết.
- Chỉ xét vị trí rẻ nhất trên mỗi xe đích.
- Chỉ khảo sát trạng thái cuối mỗi lần họp, không khảo sát giữa lúc tìm kiếm.

## 5. Thực nghiệm

| Mục | Giá trị |
|---|---|
| Dữ liệu | 12 instance calibration Solomon V3 (manifest 48 instance đóng băng, `06cf9edb…`) |
| Thuật toán | A0 = ALNS-DAOB đóng băng, cấu hình `DAOB_FF_<ngân sách>` của Stage 5, thêm `audit=1` |
| Ngân sách | Short τ = 0,2 s (η 0,2, meta-destroy tắt); Standard τ = 1,0 s (η 0,8, meta-destroy bật); ρ 0,3, phân đoạn 100, δ 100 |
| Seed | 1–3 |
| Số lần chạy | 12 × 3 × 2 = **72**; 24 phần, mỗi phần một instance và một ngân sách |
| Thời gian máy | Khoảng 35 phút ngân sách solver danh nghĩa, cộng checker và thời gian khảo sát (đo ở `check`) |
| Nghiệm thu | Như Stage 5 (checker đóng băng, overrun, SHA, kịch bản trùng bộ chuẩn). Thêm: mọi lần chạy có `audit_invalid = 0`, `audit_pred_mismatch = 0`, và số trạng thái chụp bằng số lần họp |

## 6. Báo cáo (`scripts/rc9_audit_report.py`)

**Đơn vị:**
- Với mỗi lần chạy: Σ_epoch G / lợi nhuận cuối của lần chạy.
- Lấy trung bình 3 seed cho mỗi instance.
- Rồi lấy trung bình 12 instance, **trọng số bằng nhau**.
- Tiêu đề mọi bảng lợi ích đều ghi: "lợi ích tiềm năng tích luỹ trên trạng thái chụp của quỹ đạo A0, KHÔNG phải lợi nhuận cuối ngày đạt được".

**Các bảng:**
1. **Bảng 1. Cơ hội tiếp nhận đơn mới:**
   - đơn bị từ chối;
   - đơn chèn trực tiếp được;
   - đơn thêm nhờ greedy và local search;
   - số phép mở khoá khả thi / mở khoá kinh tế;
   - đơn thêm nhờ CRA;
   - G_direct, G_ordinary, G_CRA (trực tiếp / tiếp theo);
   - bảng phụ về cộng hưởng.
2. **Bảng 2. Nguồn gốc cơ hội:** T→D, D→T, T→T, D→D; số phép, lợi ích, số cặp dương.
3. **Bảng 3. Từng instance**, riêng Short và Standard.
4. **Bảng 4. Chi phí:**
   - số trạng thái chụp, số cặp đánh giá, cặp khả thi, cặp dương;
   - thời gian dời một cam kết, một cặp, và S3 trên một trạng thái chụp (trung bình, P95, P99);
   - tổng thời gian khảo sát.
5. **Đường cong lợi ích theo thời gian (S3-FI):** lợi ích tìm được trong 2, 5, 10, 20, 50 ms, so với S3-FI đầy đủ và S3; kèm phần thu được trong 5 % τ.

Thời gian của S3 vét cạn **không** dùng làm điều kiện loại RC9, vì nó không tương đương chi phí của một neighborhood có giới hạn thời gian.

## 7. Quy tắc quyết định (chốt trước khi chạy)

Các ngưỡng là tiêu chí quyết định đầu tư nghiên cứu, **không phải kiểm định ý nghĩa thống kê**.

**Cho từng ngân sách** (m = mức G_CRA tiềm năng theo Mục 6):

| m | Đánh giá |
|---|---|
| ≥ 0,30 % | KHẢ QUAN |
| < 0,15 % | KÉM |
| 0,15 % ≤ m < 0,30 % (REVIEW) | KHẢ QUAN khi đạt **cả hai**: (a) ít nhất 6/12 instance có G_CRA > 0; (b) không instance nào chiếm quá 50 % tổng G_CRA. Ngược lại là KÉM. Phần lợi ích S3-FI thu được trong 5 % τ (10 ms ở Short, 50 ms ở Standard) chỉ báo cáo để tham khảo |

**Kết hợp hai ngân sách:**

| Standard | Short | Quyết định |
|---|---|---|
| Khả quan | Khả quan | **GO**: phát triển CRA (RC9.1) |
| Khả quan | Kém | **GO**: phát triển, chú ý giới hạn chi phí ở ngân sách ngắn |
| Kém | Khả quan | **REVIEW**: không mặc định phát triển; quyết định bằng biên bản |
| Kém | Kém | **NO-GO**: dừng RC9, giữ ALNS-DAOB và kết quả Stage 5 |

Nếu bất kỳ lần chạy nào có lời giải giả định không hợp lệ hoặc lệch dự đoán, báo cáo ghi **KHÔNG HỢP LỆ** và không ra quyết định.

## 8. Kiểm thử và nghiệm thu kỹ thuật

| Kiểm thử | Nội dung |
|---|---|
| `audit::finds_the_feasibility_unlocking_move_with_positive_synergy` | Trạng thái dựng tay: dời riêng i sang drone thì lỗ, j không chèn được. Khảo sát phải tìm đúng một phép T→D, nhóm mở khoá khả thi, cộng hưởng dương, G_CRA khớp giá trị tính tay ≈ 88,9; BEST không bị sửa |
| `audit::finds_the_economic_unlocking_move` | j chèn được nhưng lỗ; sau phép CRA thì có lãi; giá trị khớp tính tay |
| `audit::mode_fixed_policy_forbids_the_cross_mode_move` | Với Mode-fixed, không có phép T→D |
| `audit::ordinary_stage_takes_direct_opportunities_before_cra` | Đơn có lãi trực tiếp thuộc G_direct, không ghi công cho CRA |
| `audit::audit_does_not_change_the_trajectory` | Pilot RC201, fixed-iteration: audit=0 và audit=1 cho cùng mọi kế hoạch công bố, cùng lời giải cuối và cùng bộ đếm; 49 trạng thái chụp, 0 lời giải không hợp lệ |
| `scripts/test_rc9_audit.py` (10 test) | Kịch bản trùng bộ chuẩn, chỉ dùng calibration, cấu hình = DAOB_FF của Stage 5 + audit=1, phát hiện đột biến, ba vùng và REVIEW, kết hợp hai ngân sách, trọng số bằng nhau, chặn khảo sát không hợp lệ, bảng trên dữ liệu giả |
| Hồi quy (workflow `rc9_audit / check`) | Bản RC9.0 so với bản Stage 5 dịch lại từ `8c5cbde` (SHA phải trùng `6fdfa2ff…`), fixed-iteration 300 vòng, 6 pilot × seed 1–3 × V0, V5: **audit=0 và audit=1 đều phải 36/36 trùng từng bit** |

Toàn bộ kiểm thử cũ (Rust, rc3, rc8, Stage 5, Stage 6, checker) vẫn chạy.

## 9. Quy trình

1. Chép gói cập nhật vào repo sinh viên, commit, đẩy lên. rc8-tests chạy tự động và phải xanh.
2. Chạy **`rc9_audit / check`**: kiểm thử, hồi quy audit=0/1, SHA bản dịch.
3. Chạy **`rc9_audit / run`**: 72 lần chạy, ghép, nghiệm thu, rồi lập bảng `bang_rc9_audit.md` kèm quyết định theo Mục 7.
4. Ghi kết luận vào biên bản. Nếu GO, mới viết đặc tả RC9.1 với bốn cấu hình A0, A0′, A1, A2. CRA phải nằm trong ngân sách τ.

## 10. Thay đổi mã

| Tệp | Thay đổi |
|---|---|
| `src/audit.rs` (mới) | S1/S2/S3/S3-FI, phép CRA, kiểm hợp lệ, bộ đếm, biểu đồ thời gian, nhật ký từng trạng thái chụp; kiểm thử |
| `src/simulator.rs` | Trường `audit: Option<Auditor>`; gọi khảo sát sau `solve_epoch`, trước `finalize_admissions`; trừ thời gian khảo sát khỏi `sim_seconds` |
| `src/main.rs` | Tham số `audit=0|1`; khoá `audit_*` trong summary và phần `audit` trong tệp lời giải, **chỉ khi audit=1** |
| `src/cphlns/alns.rs` | `greedy_itsr2`: lớp bọc gọi hàm sửa chữa có sẵn (tham lam, RIPP-2, ITSR-2); không đổi hàm sửa chữa |
| `scripts/rc9_audit.py`, `rc9_audit_report.py`, `test_rc9_audit.py`, `.github/workflows/rc9_audit.yml` | Mới |
| `scripts/run_scenario.py`, `verify_results.py`, `stage6_regress.py`, `Makefile` | Khoá `audit`, hook `rc9_audit`, tuỳ chọn `--new-args`, thêm test |

**Không đổi:**
- thuật toán, tham số, checker (SHA `b332aca6…`), dữ liệu;
- kịch bản và kết quả Stage 5;
- mã Stage 6.
