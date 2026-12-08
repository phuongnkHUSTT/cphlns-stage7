# Changelog

## v1.1 (nhóm A) — 08/12/2026

Thực hiện đặc tả "CP-HLNS: đặc tả sửa mã nhóm A (bản thống nhất)". Không thay đổi quy tắc chọn cặp của PAR-SP-R hay
cơ chế tái thiết JCAR. Bản gốc v1.0 (zip của sinh viên, tương ứng commit 16fe4c1) được gắn tag `v1.0`.

Kiểm tra hồi quy (`make regress`): sau mỗi bước A0–A8 và A2, dấu vân tay của 54 lần chạy (18 instance Benchmark × 3
phương pháp, iters=200, lưới cũ H = 40) **giống hệt v1.0**: cùng lợi nhuận, cùng lớp từng yêu cầu, cùng mọi lộ trình và
mốc giờ. Chỉ A1 (nhiệt SA mới) được phép làm Std và Full khác v1.0; Greedy-PAR vẫn giống hệt.

| Mục | Commit | Nội dung |
|---|---|---|
| A0 | `ada98cc` | Chế độ `--fingerprint` (chỉ đo) để tạo đáp án hồi quy từ v1.0 |
| A3 | `1f62739` | Lưới quyết định `decision_times(T, Δ)`: `0, Δ, 2Δ, …, T`, luôn có mốc `T`. Ưu tiên: `delta=` dòng lệnh > Δ trong tệp > lưới cũ `hT/H` |
| A4 | `1f62739` | `RawInput` thêm `decision_interval` (Δ) và `max_wait` (L^W); `RawInput::validate` kiểm dữ liệu, báo lỗi kèm tên trường |
| A5 | `1f62739` | `convert.rs`: đọc JSON của bộ sinh Solomon (dịch toạ độ về kho, giữ ánh xạ ID gốc) và `RawInput` cũ |
| A7 | `9fefe53` | Bỏ giới hạn ngầm 64 điểm dừng: bộ đệm stack cho chuyến ngắn, bộ đệm động tái sử dụng cho chuyến dài; sửa test JCAR rỗng; thêm test |
| A8 | `b933bb9` | Lý do dừng và bản ghi từng lần họp; tách hai loại cặp PAR-SP-R; chế độ `--run` xuất lời giải JSON |
| A6 | `8fd4c42` | Bộ kiểm tra lời giải độc lập `check_solution.py` và test đột biến `test_checker.py` |
| A2 | `a01481f` | Hạn chót Fixed-Time (`deadline.rs`) trong PAR (kể cả khởi tạo), sửa chữa, tìm kiếm cục bộ, JCAR |
| A1 | `3c3091d` | Nhiệt SA `θ = θ_0 · 0,01^p`; bỏ α, Bảng 3 và chế độ `--experiment` của v1.0 |
| A8 | `ecbb4d5`, `e5f8d32` | Bộ chạy kịch bản, ghim checksum, sinh bảng và Wilcoxon; các tệp kịch bản |

### Chi tiết

**A1 – Nhiệt SA.** `θ = θ_0 · 0,01^p`, `p = min{1, max(t/N, thời gian đã chạy / giới hạn)}`, mỗi tỉ lệ chỉ tính khi giới
hạn tương ứng hữu hạn. Nhiệt bằng `θ_0`, `0,1 θ_0`, `0,01 θ_0` ở đầu, giữa và cuối ngân sách; không đứng yên khi `N` vô
hạn. `θ_0` và luật chấp nhận giữ nguyên. Bộ `CALIBRATED_*` của v1.0 được hiệu chỉnh khi SA gần như tắt, nên **phải chạy
lại Bảng 1 và Bảng 2**; các kịch bản luôn ghi rõ tham số.

**A2 – Ngân sách.** `iters=N` là số vòng lặp tối đa mỗi lần họp; `time=` là giới hạn thời gian mỗi lần họp. Ở Fixed-Time,
hạn chót được kiểm sau mỗi lần đánh giá một yêu cầu hoặc một cặp trong: PAR-SP-R (kể cả lần gọi khởi tạo), vòng chèn của
sửa chữa, các lượt tìm kiếm cục bộ, vòng chèn xen kẽ của JCAR và `best_single_admission`. Khi hết giờ:

| Thành phần | Xử lý |
|---|---|
| PAR-SP-R | dừng vòng tái thiết; giữ các đơn hoặc cặp đã chèn xong |
| Sửa chữa R1–R3 | trả `TimedOut`, bỏ ứng viên, giữ lời giải hiện tại và `S^best` |
| Tìm kiếm cục bộ | dừng sau nước đi vừa áp dụng |
| JCAR | trả `None` |

`S^best` chỉ cập nhật bằng lời giải hoàn chỉnh, khả thi. Ở Fixed-Iteration không có hạn chót: không đọc đồng hồ để
quyết định, không rút số ngẫu nhiên, không đổi thứ tự duyệt (đã xác minh bằng hồi quy). Mỗi lần họp ghi thời gian thực,
mức vượt ngân sách và thành phần đang chạy khi hết giờ. Đo thử: giới hạn 0,01 s và 0,05 s, mức vượt lớn nhất 76 µs.

**A3–A5.** `T = 14 400, Δ = 600` → 25 mốc; `Δ = 300` → 49 mốc; `T = 1 000, Δ = 300` → `[0, 300, 600, 900, 1 000]`
(có test). Đơn xuất hiện trong (lần họp cuối trước `T`, `T`] được quyết định (và bị từ chối) tại `T`. Mọi tệp trong
`dataset/` và 6 pilot của bộ sinh đều đọc được.

**A6 – Bộ kiểm tra.** Viết bằng Python, đọc tệp instance gốc, tự tính lại toàn bộ lịch từ toạ độ và tốc độ. Kiểm:
khả thi từng chuyến vật lý (ghép phần đã thực thi với phần dư), quyết định nhận/từ chối đúng lần họp, phủ cam kết ở mọi
kế hoạch, không sửa quá khứ, doanh thu/chi phí/lợi nhuận. `test_checker.py` cố ý đưa 11 loại lỗi vào một lời giải đúng;
bộ kiểm tra bắt được cả 11 và không báo lỗi trên lời giải gốc. Quy ước biên: xe vừa phục vụ xong đúng lúc họp thì đang
đứng tại điểm đó, chưa đi vào cung kế tiếp (giống solver).

**A7.** Test JCAR mới thật sự gọi JCAR: một ca nhận được đơn mục tiêu; một ca quay lui đúng một lần, cấm đơn mới và vẫn
phủ đủ cam kết; một ca lặp 20 seed. Test PAR: bỏ qua đơn chưa xuất hiện / đã từ chối, ngưỡng `ε_P`, lợi nhuận biên khớp
chi phí tính lại. Test chuyến 80 điểm dừng.

**A8.** Bộ đếm cặp tách *cộng hưởng kinh tế* (`pair_econ_accepted`) và *mở khả thi* (`pair_feas_accepted`); cột cũ
`pair_neg_accepted` giữ cách đếm v1.0 (tổng hai loại). Mỗi lần họp ghi: số đơn mới, số cam kết linh hoạt, `|Q|`, số vòng,
lý do dừng (`iterations`, `time`, `no_destroy`, `greedy`), thời gian, số lần cải thiện, vòng của lần cải thiện cuối, số ứng
viên, JCAR, danh sách nhận/từ chối. Bộ chạy kịch bản từ chối chạy khi mã nguồn có thay đổi chưa commit hoặc instance
sai checksum, ghi mọi lần chạy kể cả lần lỗi, và `make_report.py` không cho công bố khi có lần chạy lỗi.

### Nghiệm thu A5 và pilot V3 (08/12/2026)

- **Chuyển đổi:** `vrp --convert` trên 6 tệp `v3_original` cho `RawInput` trùng từng giá trị với 6 tệp `converted` của
  adapter cũ, cộng thêm hai trường `decision_interval = 300` và `max_wait = 3 600` mà adapter cũ không xuất.
- **Hành vi:** v1.0 chạy trên tệp `converted` với lưới cũ H = 48 và v1.1 (trước A1) chạy trên tệp `v3_original` với
  Δ = 300 cho kết quả giống hệt trên 18/18 lần chạy (6 instance × 3 phương pháp, iters=200): cùng lợi nhuận, cùng lớp
  từng yêu cầu, cùng mọi lộ trình.
- **Nhiệt SA:** ở N = 1 000, v1.1 trùng từng chữ số với v1.0 dùng `α = 0,01^(1/1000)` (cấu hình của 72 lần chạy pilot
  ngân sách) trên 6/6 instance (Full, seed 1). Lịch mới chính là `θ_0 · α^t` của cấu hình đó khi chạy theo số vòng.
- **Kho khác gốc, Δ và L^W khác mặc định, ID không liên tiếp:** biến thể R101 dịch toàn bộ toạ độ và kho (+1000,5; −500,25),
  Δ = 600, L^W = 1 800, ID = 7·id + 3 cho cùng lợi nhuận với bản không dịch; ID gốc được giữ trong lời giải xuất ra;
  bộ kiểm tra đọc tệp gốc (có kho khác gốc) không báo lỗi.
- **Pilot V3, N = 1 000, 3 seed (`scenarios/pilot_v3_n1000.toml`):** 54/54 lần chạy `ok`, bộ kiểm tra đọc trực tiếp
  `dataset/pilot_v3` (bản sao của `v3_original`, checksum khớp tệp bàn giao).

### Đã bỏ

- `src/experiment.rs`, `scripts/run_experiments.py`, `scripts/make_tables.py` (giao thức cũ theo đồng hồ, quét α).
  Còn nguyên ở tag `v1.0`. Số liệu cũ trong `experiments/` giữ lại để đối chiếu, không trộn với v1.1.
