# Changelog

## v1.1-stage7.2 — 17/12/2026 (sửa 1: workflow overhead chạy được nhánh đo lại dưới bash -eo pipefail; sửa 2: frozen_rev mặc định c263c1e, rc9_audit.yml đúng cú pháp YAML)

Theo nghiệm thu của đồng nghiệp (đặc tả Stage 7 v1.2). Thiết kế khoa học, thuật toán và `src/` không đổi.

- Bất biến phân rã dùng chung `stage6.rejection_errors` cho S7-A và S7-C: `audit_rejected = rejected`; bộ đếm nguyên, không âm;
  giá trị hữu hạn, không âm; bộ đếm phụ không vượt nhóm; `depot_profit` nhất quán với `depot_profitable`. 16 đột biến kiểm thử.
- Sửa chú thích Bảng B2: mỗi đơn bị từ chối vĩnh viễn đúng một lần; "chèn được" = có vị trí chèn đơn lẻ; cột phụ đổi tên thành
  "có lãi khi mọi xe rảnh tại kho".
- Thêm chế độ `short_pilot` (36 lần, Short) cho S7-A.
- `stage6_overhead.py --pool`: quy tắc đo lại gộp chốt trước; workflow `stage6 / check` tự áp dụng và giữ mọi log.

## v1.1-stage7.1 — 17/12/2026

Stage 7 (đặc tả Stage 7 v1.1): đánh giá bổ sung cho bản thảo ASOC. Không đổi tìm kiếm, tham số hay checker.

- `audit=2`: chỉ phân rã đơn bị từ chối thành năm nhóm (`audit_rej_*`): chèn được vào kế hoạch (lợi nhuận dương / không dương),
  bị kế hoạch chặn, bị phần đang thực thi chặn (giữ chuyến đã khởi hành và phần dư của xe tải đang chạy), không khả thi kể cả khi
  xe rảnh tại kho. Chỉ đọc, ngoài hạn chót; quỹ đạo trùng từng bit với audit=0.
- S7-A = Stage 6 v1.1: còn V0–V2, cả ba `audit=2`; chế độ `production` (Standard 900), `short` (Short 900, kiểm tra độ vững),
  `pilot` (36). Báo cáo: kiểm định chính V1–V2 giữ nguyên, kiểm định phụ V0–V1 một phép, Bảng B2 phân rã.
- S7-C: biến thể đội xe REF/D-/T- của 30 benchmark và 2 pilot (`scripts/stage7_data.py`, `dataset/stage7_fleet/`, chỉ đổi số xe
  và instance_id); kịch bản `scenarios/stage7/` (2.700 lần) và `scenarios/stage7_pilot/` (18 lần); khối = (instance gốc, seed)
  qua `block_with`; báo cáo `stage7_report.py` (họ H1 6 phép, họ H2 tương tác 2 phép, Holm); workflow `stage7`.
- `stage6_regress.py --grid stage7`; `stage6.py pin` sinh lại kịch bản cả S7-A và S7-C.

## v1.1-rc9.0 — 16/12/2026

RC9.0 (đặc tả RC9.0 v1.0): khảo sát cơ hội tái phân công cam kết trước khi viết heuristic RC9.1. Không đổi tìm kiếm.

- `audit=1`: sau mỗi `solve_epoch`, trước `finalize_admissions`, khảo sát trên bản sao của BEST: S1 (Greedy ITSR-2), S2 (lặp
  Greedy ITSR-2 + `local_improve`), S3 (phép CRA tốt nhất: dời một cam kết sang xe khác rồi chèn một đơn mới, lặp với S2), S3-FI
  (phép CRA đầu tiên, có mốc thời gian). Khoá `audit_*` và phần `audit` trong lời giải chỉ có khi audit=1.
- Kịch bản `scenarios/rc9_audit/` (12 calibration × seed 1–3 × Short/Standard = 72 lần), báo cáo `rc9_audit_report.py` với quy
  tắc GO / REVIEW / NO-GO chốt trước, workflow `rc9_audit` (check / run).
- Hồi quy: audit=0 và audit=1 trùng từng bit với bản Stage 5 đóng băng ở fixed-iteration.

## v1.1-stage6.0 — 16/12/2026

Stage 6 (đặc tả Stage 6 v1.0): phân tích cơ chế tái thiết sau Stage 5. Sáu cấu hình V0–V5 từ ALNS-DAOB gốc tới CP-HLNS gốc;
không thêm toán tử hay heuristic, không đổi tham số, không đổi kết quả hay kết luận Stage 5.

- `alns_repair=0…4` (V0 DAOB gốc, V1 chèn tích hợp RRP-1/RIPP-1/ITSR-2, V2 chèn cam kết trước RRP-1/RIPP-2/ITSR-2, V3 Greedy/Regret
  khôi phục cam kết rồi PAR, V4 R1/R2/R3 rồi PAR). Mặc định `0` = ALNS-DAOB đóng băng; V1–V4 vẫn rút đủ ba số chính sách rồi ghi đè.
- Bộ đếm cơ chế chỉ đọc `s6_reconstructions`, `s6_new_admitted`, `s6_new_before_com`, `s6_reconstruct_seconds`, `s6_rule_calls`
  (ALNS và CP-HLNS).
- Hồi quy fixed-iteration: V0 và V5 trùng từng bit với bản Stage 5 đóng băng (36/36 trên máy Claude; chính thức trên GitHub ở
  workflow `stage6 / check`). Kiểm thử suy biến T1 (V1 = V2) và T2 (V2 = V3) trên trạng thái thật của pilot.
- `scripts/stage6.py`, `stage6_regress.py`, `stage6_overhead.py`, `stage6_report.py`, `test_stage6.py`; workflow `stage6`
  (check / run / report); kịch bản `scenarios/stage6/` (1.800 lần) và `scenarios/stage6_pilot/` (72 lần), chưa ghim SHA bản dịch.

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

### Sửa sau đợt kiểm tra độc lập (08/12/2026, v1.1-rc2)

Đồng nghiệp tái hiện được hai lời giải sai mà bộ kiểm tra cũ vẫn cho qua: mô phỏng dừng trước T (bỏ sót đơn xuất hiện sau
lần họp cuối được xuất ra), và một xe tải vật lý khai báo thành hai làn cùng chỉ số chạy hai chuyến đồng thời.

- **A6:** bộ kiểm tra tự dựng lưới quyết định kỳ vọng từ T và Δ (hoặc H của lưới cũ; Δ ghi đè truyền bằng `--delta`) và đối
  chiếu từng mốc; mọi đơn có `t^rel <= T` phải được quyết định đúng ở mốc kỳ vọng đầu tiên. Mỗi (loại xe, chỉ số) phải hợp lệ
  và xuất hiện đúng một lần trong mỗi kế hoạch. Giờ đến = giờ rời điểm trước + d/v; phần dư của chuyến bị tách không rời
  điểm tách trước khi phục vụ xong; giờ về kho = giờ rời điểm cuối + d/v; chuyến drone không được tách. Phần đã khoá tại
  lần họp kế tiếp (điểm dừng, giờ khởi hành, giờ đến, giờ phục vụ, giờ về kho nếu cả chuyến đã khoá) phải giữ nguyên ở
  **kế hoạch lần họp kế tiếp** và ở lời giải cuối; lời giải cuối phải trùng kế hoạch lần họp cuối. Bắt buộc có đủ
  value/cost/profit; `source_ids` phải khớp ID trong tệp gốc. Thêm 11 ca đột biến (tổng 23); đạt 23/23 trên cả 6 pilot V3
  và 21/21 trên một instance RawInput cũ.
- **A7:** test JCAR quay lui nhiều lần (≥ 2, 10 seed), hết điểm quay lui (trả `None`), hết hạn chót (trả `None`, ghi
  `jcar`), và giữ nguyên lời giải đầu vào khi thất bại; test một chuyến xe tải bị tách qua ít nhất 4 lần họp (mảnh nối liền,
  giờ đã thực thi giữ nguyên, mỗi khách phục vụ đúng một lần). `cargo test --locked`: 126/126 ở cả debug và release.
- **A8:** `--resume` chỉ dùng lại kết quả khi khoá khớp (git revision, SHA-256 của `vrp` và của bộ kiểm tra, checksum
  instance, tham số, ngân sách, phương pháp, seed); kết quả lệch khoá bị bỏ và chạy lại. Ngân sách ghi đè được theo từng
  cấu hình. Hồi quy đối chiếu theo danh tính lần chạy (instance, phương pháp, seed, iters, H) và báo lần chạy thiếu/thừa.
  Kịch bản `pilot_v3_nsweep.toml` (N = 500, 1 000, 2 000, 5 000).
- **Đối chiếu:** bộ kiểm tra mới chấp nhận cả 54 lời giải của lần pilot trước; chạy lại pilot N = 1 000 cho 54/54 lần chạy
  trùng lợi nhuận và số vòng với lần trước (mã thuật toán không đổi).

## Nhóm B (10/12/2026) — biến thể JCAR, mặc định tắt

`AlgoParams::jcar_variant` (dòng lệnh: `jcar_target=1`, `jcar_topk=K`, `jcar_pairs=1`); mặc định đúng Algorithm 4 (đã xác
minh: dấu vân tay trùng `v1.1-rc2` trên 12/12 lần chạy, hồi quy với v1.0 không đổi). Thêm ablation `jcar=0` (bỏ JCAR),
`sa=0` (bỏ SA). Mọi lần chèn đơn mới trong JCAR (kể cả `j*` và cặp) kèm điểm quay lui; quay lui cấm cả nhóm.

- **B6** ưu tiên `j*`: thử chèn `j*` ngay sau bước gỡ và ở mỗi bước không gấp, trước mọi đơn mới khác.
- **B7** thử top-k: `par::ranked_admissions` trả `k` ứng viên theo đúng thứ tự PAR.
- **B8** cặp: ứng viên chèn xen kẽ gồm cả cặp của PAR-SP-R.

Đánh giá trên 6 pilot V3, N = 1 000, 5 seed (`scenarios/pilot_v3_nhomB.toml`, 180/180 lần chạy qua bộ kiểm tra):

| Cấu hình | Lợi nhuận TB | so với Full gốc | thắng / hoà / thua (30 lần chạy) |
|---|---|---|---|
| Full gốc | 636 432 | 0 | |
| B6 | 636 486 | +0,05% | 8 / 19 / 3 |
| B6 + B7 | 636 486 | +0,05% | trùng B6 ở mọi lần chạy |
| B6 + B7 + B8 | 638 439 | +0,32% | 8 / 20 / 2 |
| Bỏ JCAR | 627 303 | −1,59% | 5 / 6 / 19 (p = 0,001 theo lần chạy) |
| Bỏ SA | 634 488 | −0,33% | 8 / 5 / 17 |

## Bản thống nhất v1.1-rc4 (12/12/2026) — nhóm B hoàn thiện, mặc định chưa đổi

- **Tích hợp patch RC3 của đồng nghiệp** (A6: kiểm chiều ngược, kế hoạch mới không được tự tạo hoạt động trong quá khứ;
  A8: `--resume` chỉ dùng kết quả `ok` có lời giải và báo cáo checker nguyên vẹn theo SHA-256; `scripts/test_rc3.py`).
  Bổ sung: với kịch bản `keep_solutions = false`, `--resume` chỉ đòi báo cáo checker nguyên vẹn (lời giải đã bị xoá theo
  chủ ý), lời giải còn tồn tại thì vẫn phải khớp mã băm; thêm 2 test (14/14).
- **Bộ đếm chi tiết của JCAR** (`--run` và CSV): `jcar_target_inserted` (đơn mục tiêu từng được chèn), `jcar_target_kept`
  (JCAR trả lời giải có đơn mục tiêu), `jcar_target_accepted` (ứng viên có đơn mục tiêu được SA chấp nhận),
  `jcar_pair_insertions`, `jcar_net_served(_accepted)`, `jcar_profit_gain(_accepted)`, `jcar_seconds`.
- **Hạn chót trong `try_insert_target`** (B6 + Fixed-Time): kiểm ở từng vị trí thử; có test.
- **`make_report.py`:** kiểm định Wilcoxon giữa các cấu hình của cùng một phương pháp, trên trung bình theo seed của mỗi
  instance (báo cáo: so với cấu hình đầu tiên; `table_wilcoxon_configs.csv`: mọi cặp).
- **Dữ liệu:** 12 instance calibration Solomon V3 (`dataset/solomon_v3/calibration`, checksum khớp tệp bàn giao) và kịch
  bản `scenarios/calibration_nhomB.toml` (7 cấu hình × 12 instance × 10 seed = 840 lần chạy). Benchmark chính thức không
  dùng để chọn thuật toán.
- **Kiểm thử:** `make test` đạt (14 test Python, 133 test Rust ở cả debug và release, 21/21 ca đột biến); hồi quy với v1.0
  không đổi; mặc định (Algorithm 4 nguyên bản) trùng `v1.1-rc2` trên 24/24 lần chạy; checker mới chấp nhận cả 234 lời giải
  pilot cũ; chạy thử kịch bản calibration với 1 seed: 84/84 lần chạy `ok` (chỉ để kiểm tra quy trình, không dùng để chọn).

## v1.1-rc5 (12/12/2026) — chạy một chạm trên GitHub Actions

- `.github/workflows/calibration_nhomB.yml`: đẩy mã lên là tự chạy kiểm thử (`make test`, `make regress`, checksum dữ
  liệu), hai phần kịch bản song song trên hai máy, ghép, sinh báo cáo và nghiệm thu; kết quả ở artifact
  `calibration-nhomB-final-<số>`. Hướng dẫn: `CHAY_TREN_GITHUB.md`.
- `scenarios/calibration_nhomB_part1.toml`, `part2.toml`: chia 7 cấu hình thành 4 + 3, cùng instance, seed, ngân sách
  và tham số với `calibration_nhomB.toml` (đã kiểm tra khớp).
- `scripts/merge_results.py` (ghép các phần, từ chối trùng lần chạy) và `scripts/verify_results.py` (đủ đúng từng lần chạy,
  mọi lần chạy `ok`, checker đạt, lời giải và báo cáo khớp SHA-256, một git revision không `+dirty`, đúng checker).
- `VERSION`. Đã thử: `verify_results.py` cho PASS 360/360 trên kết quả nhóm A của sinh viên, bắt được lời giải bị xoá và
  báo cáo checker bị sửa; mô phỏng hai phần thu nhỏ (14 lần chạy) → ghép → báo cáo → PASS.
- Thuật toán không đổi so với v1.1-rc4.

## v1.1-stage5.2 (14/12/2026) — Stage 5 v1.1.2: hoàn thiện quy trình đánh giá chính thức (không chạm `src/` và checker)

Theo 8 đề nghị và 6 lưu ý của đồng nghiệp. SHA-256 bản dịch `vrp` (`6fdfa2ff…`, rustc 1.100.1) và checker (`b332aca6…`) giữ nguyên.

| Mục | Nội dung |
|---|---|
| Dữ liệu | `dataset/solomon_v3/goc_48/`: manifest, SHA256SUMS, README của bộ 48 instance gốc (nguyên byte; SHA manifest ghim trong `stage5.py`); tập chính thức là `split = "benchmark"` ở `dataset/solomon_v3/benchmark/` (chỉ đưa vào sau khi ký) |
| `stage5.py` | kiểm manifest (48 dòng, không trùng, chia tập 6/12/30, họ rời nhau), pilot/calibration trùng byte, benchmark đúng 30 tệp, tham số sinh chung giống calibration; chế độ smoke/production; `check`, `pins`, `parts`; `scenario_errors` cho nghiệm thu |
| `run_scenario.py` | `--vrp-bin` (dùng bản dịch có sẵn, không gọi Cargo); kiểm SHA ghim (`expect_*`) ngay trước lần chạy đầu |
| `verify_results.py` | `commitment_violations = 0`; số đọc nghiêm ngặt; từ chối bản ghi trùng/hỏng trong JSONL; nguồn gốc từng dòng; đối chiếu kịch bản Stage 5 với manifest |
| `stage5_report.py` | cổng production (30 instance, 10 seed, 3.930 lần), nhãn SMOKE, lợi nhuận mốc dương, RQ1 `plan_*` + `final_*`, bảng cơ chế JCAR, Phụ lục A (Δ tuyệt đối), B (từng instance), C (runner) |
| `stage5.yml` | `mode`; preflight biên dịch một lần và kiểm SHA; chạy theo nhóm phần; ghép nhiều lần bấm; chạy lại khối; `report` |
| Kiểm thử | `test_stage5.py` (57 test), thêm vào `make test` |
| Kịch bản | `scenarios/stage5_smoke/` (81 lần) |
| Sau smoke trên GitHub | sửa bước `report` của `stage5.yml` (`|| true` khi dò thư mục kết quả); dòng chú thích đăng ký workflow; ghim scipy 1.14.1 (bảng production từ chối phiên bản khác: p-value khi có hoà/0 phụ thuộc phiên bản); 26 test |
| Nghiệm thu của đồng nghiệp | (1) `stage5.py`: kịch bản Stage 5 phải TRÙNG bản chuẩn sinh lại từ tham số đóng băng (mọi khoá: τ, chính sách, H, ALNS, `[overrun]`, params, cấu hình, lịch); `check` so từng byte thư mục kịch bản trong preflight; `run_scenario.py` từ chối kịch bản Stage 5 sai trước khi chạy; `verify_results.py` đối chiếu cả `scenario.toml` lưu cùng kết quả. (2) `stage5_report.py`: Std, Short, Greedy cùng một commit; production phải đúng commit đang lập bảng, không có thay đổi chưa commit. (3) `stage5_collect.py`: gom nhiều lần bấm, kiểm chuỗi chạy lại (bản gốc bắt buộc, mỗi lần chạy lại dẫn xuất từ artifact ngay trước, mỗi khối tối đa một lần, khối khác giữ nguyên từng dòng/tệp, kết quả gốc lưu nguyên vẹn, lý do hợp lệ); `verify_results.py` kiểm nhật ký chạy lại. 40 test |
| GitHub gián đoạn | `stage5_collect.py`, `verify_results.py`: khối gốc thiếu một hoặc nhiều lần chạy (kể cả cả khối) được bù bằng chạy lại TOÀN BỘ khối với lý do `ha_tang:` (kết quả gốc là các lần chạy đã có); `overrun:` vẫn cần đủ kết quả gốc; lần chạy mới ngoài khối khai báo, lần chạy bị mất, khối chạy lại vẫn thiếu, phần cuối chưa đủ lịch → dừng. 57 test (thêm 8) |

## v1.1-rc8 (12/12/2026) — nhánh bổ sung trong ALNS-DAOB: ALNS-M5, ALNS-M2, ALNS-JCAR (đặc tả RC8 v1.2.1)

Thực hiện đặc tả RC8 v1.2.1 (bản hợp nhất đã nghiệm thu). Mã làm mốc rc7.1 `14ea2aa`. CP-HLNS và ALNS-DAOB (mode Off) không đổi
hành vi; xem `docs/RC8_trien_khai.md` để đối chiếu từng mục đặc tả với mã.

| Mục đặc tả | Nội dung |
|---|---|
| 4, 6.1 | `jcar.rs`: tách `select_target`, `removal_set`, `repair_core` (M1–M5, trả `Done`/`Failed`/`TimedOut`, không gọi bước hoàn thiện); `jcar_traced` = ba hàm này + PAR như rc7.1. `JcarTrace` thêm bộ đếm chỉ đọc (forward check, từ chối, tới hạn, checkpoint, độ sâu, veto, rollback, `g(j*)`, lợi nhuận biên mục tiêu) |
| 3, 7, 8 | `alns.rs`: nhánh "stagnation-triggered targeted reconstruction": kích hoạt khi `alns_branch ≠ 0`, `b ≥ H`, `jcar::applicable`; `b` độc lập với `m` (`no_improve`); nhánh chiếm một vòng, luôn đặt lại `b`; greedy completion = `repair(RIPP-2, ITSR-2)` xử lý Done/TimedOut/Failed; local search một lần ở caller; `new_best` tính trước khi cập nhật `S^best` |
| 9 | `AlnsBranchMode {Off, EqualPriority, Unprotected, ProtectedJcar}`; CLI `alns_branch=0\|5\|2\|4`, `alns_h=H` (mặc định 27); giá trị sai, `alns_h=0`, hoặc `alns_branch ≠ 0` với phương pháp khác `alns` bị từ chối |
| 10 | `BranchStats` (tiền tố `br_` trong kết quả): kết cục từng lần gọi, lân cận, bảo vệ cam kết, mục tiêu, completion, ứng viên, tái phân công, thời gian, kinh tế 3 nhóm × giữ/không giữ mục tiêu; `br_rate`, `br_time_share`, `regular_*`; `overrun_epochs_1ms`. CP-HLNS: tập gỡ của JCAR (`jcar_pool`, `jcar_removed*`) |
| 7.5, 12 | `make_schedule.py` (lịch khối xoay vòng định trước), `run_scenario.py` chạy theo lịch (`schedule`, 1 tiến trình, ghi runner/job), `rc8_stage.py` (sinh kịch bản giai đoạn 2–4, 12 phần theo instance), `select_h.py`, `select_architecture.py`, `rerun_blocks.py`, `rc8_report.py`; `verify_results.py` kiểm bất biến nhánh, lịch khối, overrun (bảng `[overrun]`); `merge_results.py` ghép lịch và nhật ký chạy lại; `decision_table.py` gán nhãn ALNS-* từ `alns_branch` |
| 11 | Kiểm thử mới (Rust): T01, T02, T05, T11, T12/T28, T16, T17, T18, T20/T31, T24, T25, T26/T27, T29, T30; Python `test_rc8.py`: T21, T22, T32, lịch khối |
| CI | `rc8_tests.yml` (khi đẩy mã: test + hồi quy CP-HLNS 168 lần + ALNS Off 36 lần), `rc8_smoke.yml`, `rc8_stage.yml` (giai đoạn 2–4); `rc71_tests.yml` chỉ chạy tay |

**Kịch bản giai đoạn 2** (commit sau tag `v1.1-rc8`, chỉ thêm kịch bản và ngưỡng): `scenarios/rc8/rc8_stage2*.toml` + lịch khối,
sinh bằng `rc8_stage.py stage2` từ calibration ALNS rc7.1 (top-3: ρ 0,2/η 0,2/meta bật; ρ 0,3/η 0,2/meta tắt; ρ 0,3/η 0,8/meta bật),
τ_short = 0,2 s, τ_standard = 1,0 s (pilot rc7.1, quy tắc định trước); bảng `[overrun]` chính thức: tỉ lệ lần họp vượt 1 ms ≤ 1%,
P99 ≤ 0,05·τ (theo cấu hình–phương pháp), max ≤ 0,25·τ (theo lần chạy). Hồ sơ truy xuất rc7.1: `docs/ho_so/`.

**Gia cố theo nghiệm thu mã RC8** (chỉ script và workflow; mã Rust không đổi):
1. Bộ chọn (`rc8_stage.py stage2/stage3`, `select_h.py`, `select_architecture.py`) chỉ chạy trên kết quả đã nghiệm thu với đúng
   kịch bản (`require_verified` gọi `verify_results.py`), và kiểm đúng 12 instance × đúng tập seed × đủ cấu hình (`require_grid`;
   `select_h` đòi đúng seed 1–5). Dữ liệu một instance hoặc một seed bị từ chối.
2. `verify_results.py` thêm kiểm tra toàn vẹn: CSV ↔ JSONL từng ô; CSV ↔ `summary` của lời giải (đã khoá SHA-256) từng số đo;
   profit/value/cost ↔ giá trị checker tính lại; tham số (`cfg_*`, lệnh chạy, tham số in lại trong lời giải) ↔ kịch bản; đủ bộ đếm
   bắt buộc (mọi `br_` với ALNS). Test đột biến trong `test_rc8.py`: lợi nhuận +100 000 (sửa nhất quán CSV và JSONL), đổi ρ, xoá
   bộ đếm, CSV lệch JSONL, thiếu dòng JSONL: đều bị bắt.
3. Ngưỡng overrun tổng hợp (tỉ lệ > 1 ms, P99) chỉ áp dụng khi ghép đủ 12 phần; kịch bản phần có `part_of` và chỉ bị kiểm max(o)
   cùng mọi điều kiện khả thi. `smoke_rc8_ft` có bảng `[overrun]` chính thức.
4. `rc8_stage.yml`: bước chọn cấu hình ALNS / H chỉ chạy khi nghiệm thu thành công (bỏ `if: always()`); log vẫn luôn được lưu.

Kiểm tra trên máy Claude: 168 test Rust (debug và release), `test_rc3.py`, `test_rc8.py` (13), đột biến checker. Hồi quy:
ALNS Off trùng rc7.1 36/36 (N = 1 000, tham số Li; so tóm tắt, mọi epoch, mọi kế hoạch công bố, lời giải cuối); cấu hình ALNS khác
(ρ = 0,3, η = 0,2, meta tắt, N = 300) trùng 36/36; dấu vân tay rc5 36/36; rc6 27/27; CP-HLNS M2/M4/M5 và policy trùng rc7.1.

## v1.1-rc7.1 (12/12/2026) — sửa lỗi kỹ thuật, bộ đếm, chuẩn hoá thí nghiệm (không đổi kiến trúc thuật toán)

Theo danh sách A1–A7, B1–B4 đã thống nhất. CP-HLNS (mọi cấu hình M1–M5, chính sách cam kết, PAR) ở fixed-iteration trùng rc7 / rc6 /
rc5: 27/27 lần chạy so với rc6 (mọi số đo trừ thời gian), 36/36 dấu vân tay so với rc5, và chạy lại thật trên calibration trùng
`regress/rc7_reference.csv` từng bit. Kết quả ALNS thay đổi do sửa A1 (đúng như dự kiến).

- **A1** meta-destroy: toán tử thứ hai chỉ gọi khi còn yêu cầu để gỡ; trước đây toán tử thứ nhất gỡ hết thì toán tử thứ hai "thất bại"
  và cả ứng viên bị huỷ (nguồn chính của 15,7% vòng không sinh ứng viên ở rc7). Lần gọi không thực hiện không được đếm.
- **A2** hạn chót: ALNS kiểm giữa các lần gỡ, giữa các lần đánh giá ứng viên chèn, sau tìm kiếm cục bộ chọn lọc; cả CP-HLNS và ALNS
  không bắt đầu bước hoàn thiện ứng viên (PAR, tìm kiếm cục bộ) khi đã hết ngân sách (chỉ ảnh hưởng fixed-time).
- **A3** bộ đếm: `destroy_attempts`, `destroy_failures`, `destroy_timeout`, `repair_attempts`, `repair_infeasible`, `repair_timeout`,
  `candidate_timeout`, `feasible_candidates`, `accepted_candidates`, `new_best_candidates` (cả hai thuật toán); hết giờ không tính là
  không khả thi; lần gọi sửa chữa chỉ đếm khi thực sự gọi.
- **A4** công tắc `alns_meta` (`ameta=0|1`); lưới hiệu chỉnh ALNS: ρ × η × meta-destroy {tắt; bật, δ = 100}, vẫn 720 lần chạy.
- **A5** kích thước lân cận (cả hai): `nb_removable`, `nb_removed`, `nb_removed_commit`, `nb_removed_new`; ALNS thêm
  `alns_meta_two_ops`, `alns_rrp1_effective`.
- **A6** `alns_segments` (tổng và từng lần họp); `budget_pilot.py` báo tỉ lệ lần họp chưa xong phân đoạn đầu.
- **A7** thêm `search_iterations` (vòng thực sự tìm kiếm) cho cả hai thuật toán; giữ nguyên `iterations` để hồi quy vẫn đòi trùng tuyệt đối.
- **B1** `compare_reference.py` nhận kịch bản, đối chiếu đủ khoá (cấu hình, instance, phương pháp, seed) và ngân sách, báo thiếu / thừa /
  trùng ở cả hai phía; chỉ tiêu nguyên giống hệt, chỉ tiêu thực lệch ≤ 1e-9; thiếu chỉ tiêu là lỗi.
- **B2** `decision_table.py` nhận cặp `kịch_bản=kết_quả`, đòi đủ mọi lần chạy của thiết kế (trạng thái ok, checker đạt), cùng tập seed;
  nhãn kèm ngân sách nên không gộp ngân sách khác nhau; Wilcoxon trên trung bình theo seed, Holm trong nhóm.
- **B3** ghi `init_seconds` (khởi tạo) và `sim_seconds` (cả lần họp của bộ mô phỏng) theo từng lần họp; ngân sách fixed-time của solver
  gồm khởi tạo và tìm kiếm, không gồm checker.
- **B4** workflow: `rc71_tests.yml` (tự chạy khi đẩy mã: kiểm thử, hồi quy 168 lần); chạy tay: `rc71_validation.yml` (72 lần),
  `rc71_time_pilot.yml` (144 lần, 6 máy, mỗi máy một instance, tuần tự), `rc71_alns_calibration.yml` (720 lần), `rc71_m5_par.yml`
  (180 lần). Bỏ `rc7.yml`.
- **Pilot fixed-time**: `pilot_fixed_time.toml` (+6 phần) và `scripts/budget_pilot.py` (số vòng TB, P10/P50/P90, tỉ lệ đạt ≥ 1 000 vòng,
  dừng sớm, phân đoạn ALNS, vượt ngân sách, thời gian khởi tạo / tìm kiếm / bộ mô phỏng; chọn Standard và Short budget theo quy tắc ghi
  trước, chỉ dựa trên số vòng của Full CP-HLNS; lợi nhuận in sau, không tham gia quy tắc).
- `select_alns.py` ghi thêm ba cấu hình tốt nhất (`top3.txt`).
- Bản vá sau kiểm tra độc lập (12/12/2026): `budget_pilot.py` đòi Short < Standard; mức τ không có lần họp không dừng sớm nào thì tỉ lệ
  "không tính được" (không coi là 0%); có bất kỳ vấn đề nào thì in "KHÔNG CHỐT NGÂN SÁCH" kèm lý do, không tự chọn.
- Kiểm thử: 155 test Rust (debug và release), 14 test Python, 28/28 ca đột biến checker.

## v1.1-rc7 (12/12/2026) — ALNS-DAOB-inspired, M5, thống kê cơ chế JCAR, so sánh quyết định trên calibration

Theo bản chốt ngày 12/12/2026. Mặc định của CP-HLNS giữ nguyên: M1–M4 và mọi cấu hình cũ trùng `v1.1-rc6` trên 27/27 lần chạy so
sánh (mọi số đo trừ thời gian); workflow chạy lại 120 lần `full_goc` của nhóm B và 48 lần M2/M3 của rc6, so từng lần.

- **ALNS-DAOB-inspired** (`method=alns`, `src/cphlns/alns.rs`, đặc tả `docs/ALNS_DAOB_rc7.md`): sáu toán tử phá huỷ, hai toán tử
  sửa chữa, ba nhóm chính sách RRP/RIPP/ITSR theo DAOB, chọn toán tử thích nghi theo phân đoạn, meta-destroy, tìm kiếm cục bộ chọn
  lọc; cùng khởi tạo, quyền tái phân công, tìm kiếm cục bộ, SA, ngân sách và checker với CP-HLNS. Tham số `arho= aseg= aeta= adelta=`.
- **M5 Equal-priority repair** (`jcar_mode=5`, thích nghi từ RIPP-1 + ITSR-2): cam kết và đơn mới chung tập ứng viên, cùng điểm
  `v_i − ΔC_i`; cam kết xét bất kể dấu, đơn mới chỉ khi vượt `ε_P`; không ưu tiên cam kết tới hạn, không forward checking, không quay
  lui, không veto; cam kết hết vị trí thì huỷ; chèn hết cam kết thì PAR. M2 đổi tên Unprotected interleaved repair.
- **M2, M3 không lưu điểm quay lui** (chỉ M4 lưu); M2 chèn thẳng không qua bản sao. Fixed-iteration trùng rc6.
- **Thống kê cơ chế JCAR** (chỉ đọc), tách theo ứng viên giữ (`tk`) / không giữ (`nt`) đơn mục tiêu: số ứng viên, được chấp nhận,
  tạo `S^best`; tổng thay đổi doanh thu và chi phí của ứng viên được chấp nhận và của ứng viên tạo `S^best`; số đơn mới khác được
  xếp thêm (`jcar_{tk,nt}_{cand,acc,best,drev_acc,dcost_acc,drev_best,dcost_best,other_new_acc}`).
- **Chính sách cam kết**: `validate_commitment_policy` trong solver (ứng viên vi phạm bị loại, đếm `policy_violations`; kế hoạch
  công bố vi phạm là bất biến vỡ). Checker nhận `--expect-policy` từ kịch bản (bộ chạy truyền tự động) và kiểm theo chính sách kỳ
  vọng; lời giải định dạng `cphlns-solution-2` bắt buộc có trường chính sách và bộ đếm; tính lại độc lập cả bộ đếm `final_*`.
  `test_checker.py` 28/28 ca.
- **Bộ chạy kịch bản**: phương pháp `alns`; mỗi cấu hình có thể khai `methods`, `seeds` riêng.
- **Kịch bản và công cụ**: `regress_rc7.toml` + `scripts/compare_reference.py` + `regress/rc7_reference.csv`; `calibration_rc7.toml`
  (M5 10 seed, PAR-SP-All seed 1–5); `calibration_alns.toml` (+4 phần; ρ × η × δ, 720 lần chạy); `scripts/select_alns.py` (chọn ALNS theo
  MeanRPD nhỏ nhất, quy tắc định trước, sinh kịch bản quyết định từ hai khuôn `decision_fixed_*.template.toml`);
  `scripts/decision_table.py` (bảng quyết định, Wilcoxon so với Full M4 và với ALNS, Holm); `trial_rc7_alns_vs_full.toml` (thử nghiệm
  sơ bộ, dữ liệu thô gửi kiểm tra độc lập).
- **Workflow** `.github/workflows/rc7.yml` (`cphlns-rc7`): kiểm thử → hồi quy, M5 + PAR-SP-All, hiệu chỉnh ALNS (song song, bốn phần) → chọn
  ALNS → fixed-iteration và fixed-time 0,5 s mỗi lần họp (mọi phương pháp của một instance chạy tuần tự trên cùng máy, không giới hạn
  N) → bảng quyết định. `rc6.yml` từ nay chỉ chạy tay. Chỉ dùng 12 instance calibration.

## v1.1-rc6 (12/12/2026) — RQ1, C1, C2: chính sách cam kết, JCAR M1–M4, PAR-S-EXP

Theo bản chốt ngày 12/12/2026. Mọi mặc định giữ nguyên: dấu vân tay trùng `v1.1-rc5` trên 36/36 lần chạy (6 pilot × 3
phương pháp × 2 seed) và 18/18 lần chạy biến thể nhóm B (so mọi số đo trừ thời gian).

- **Chính sách cam kết** (`policy=0|1|2`, `AlgoParams::commitment_policy`, áp cho mọi phương pháp). Phương tiện được gán =
  xe phục vụ đơn trong kế hoạch công bố cuối epoch đơn được nhận chính thức (`VRPState::home`, ghi trong `Simulator::optimize`
  sau `finalize_admissions`). `0` Fully-flexible (như v1.1); `1` Mode-fixed: được đổi xe cùng loại, không đổi phương thức;
  `2` Vehicle-fixed: chỉ đổi thứ tự và đổi chuyến trên chính xe đó. Thực thi ở mọi nơi có thể đổi xe: `feasible_positions`,
  `joint_positions` (cả sửa chữa, PAR, JCAR, relocate), swap và merge của tìm kiếm cục bộ. Quy tắc khoá trạng thái thực thi không đổi.
- **JCAR M1–M4** (`jcar_mode=1..4`, mặc định 4 = Algorithm 4). Cùng đơn mục tiêu, cùng tập bị gỡ, cùng luật R3 cho cam kết và
  luật PAR cho đơn mới. M1 mandatory-first: chèn hết cam kết theo R3 rồi PAR. M2 Li-inspired: chèn xen kẽ, không forward checking
  (không kiểm cam kết còn chỗ, không ưu tiên cam kết tới hạn), không quay lui. M3: forward checking, không quay lui. M4: đủ cả ba.
  Lần tái thiết không phủ đủ cam kết thì bị huỷ (đếm `jcar_dead_end`). Kết hợp được với B6–B8.
- **PAR-S-EXP** (`par_exp=E`; dùng với `nanc=0`). Sau khi PAR dừng, chèn thử lần lượt các đơn mới còn chèn được (lợi nhuận biên
  đơn lẻ tốt nhất trước) rồi chạy lại PAR trên bản sao; chỉ giữ khi `Σ v (đơn mới) − C` tăng vượt `ε_P`. Tối đa `E` lần thử mỗi lần
  gọi PAR; không bao giờ giữ lời giải kém hơn. Đơn được nhận theo cách này mang nhãn `Admission::Exploratory`.
- **Bộ đếm mới** (chỉ đọc, không đổi lựa chọn), ghi trong JSON số đo và CSV:
  - tái phân công **thực sự giữa hai kế hoạch công bố liên tiếp**: `plan_reassign_vehicle`, `plan_truck_to_drone`,
    `plan_drone_to_truck` (cộng dồn theo epoch); **kế hoạch cuối so với lúc nhận**: `final_reassign_vehicle`,
    `final_truck_to_drone`, `final_drone_to_truck` (số cam kết);
  - tái phân công **trong tìm kiếm** (ở mỗi ứng viên được SA chấp nhận, so với lời giải hiện tại ngay trước đó):
    `search_reassign_vehicle`, `search_truck_to_drone`, `search_drone_to_truck`; riêng ứng viên JCAR: `jcar_reassign_vehicle`,
    `jcar_reassign_mode`;
  - `jcar_dead_end`; `par_pair_evals`, `par_pair_insertions` (cặp được đánh giá / được chèn, mọi lời giải trung gian; số cặp có
    trong kế hoạch công bố vẫn là `pair_accepted`, `pair_econ_accepted`, `pair_feas_accepted`); `exp_trials`, `exp_success`,
    `exp_accepted`; `served_truck`, `served_drone`.
- **Checker** (`check_solution.py`): kiểm chính sách cam kết trên mọi kế hoạch công bố và lời giải cuối; tính lại độc lập ba bộ
  đếm `plan_*` và so với số solver báo. `test_checker.py` thêm 3 ca đột biến (24/24 đạt).
- **Kịch bản**: `pilot_rq1.toml` (6 pilot × 3 chính sách × 5 seed = 90 lần chạy); `calibration_c1c2.toml` (12 calibration ×
  10 seed × {M1, M2, M3, PAR_S, PAR_S_EXP} = 600 lần chạy) và ba phần `calibration_c1c2_part1..3.toml`. Tham chiếu M4 (JCAR gốc,
  cũng là PAR-SP-R mặc định) không chạy lại: dùng `full_goc` của `calibration_nhomB` (cùng instance, seed, tham số, ngân sách; mã
  mặc định rc6 trùng rc5 từng lần chạy) để khỏi tốn 120 lần chạy trên GitHub.
- **Workflow** `.github/workflows/rc6.yml` (tên `cphlns-rc6`): đẩy mã là chạy kiểm thử, rồi song song pilot RQ1, C1+C2 (ba phần)
  và calibration nhóm B (hai phần) nếu repo chưa có lần chạy nào của workflow `calibration-nhomB` đang chạy hoặc đã thành công;
  ghép, báo cáo, nghiệm thu từng kịch bản. `calibration_nhomB.yml` từ nay chỉ chạy tay, để đẩy rc6 lên repo đã chạy rc5 không chạy lại 840 lần.
- **Kiểm thử:** `make test` đạt (14 test Python, 142 test Rust ở debug và release, 24/24 ca đột biến); hồi quy với v1.0 không
  đổi (Greedy-PAR 18/18, Std 16/18, Full 16/18 như rc5). Test mới: chính sách lọc vị trí chỉ của cam kết; Vehicle-fixed giữ mọi
  cam kết trên xe được gán qua relocate/swap/merge; Mode-fixed vẫn chuyển giữa hai xe tải nhưng chặn swap đổi phương thức; chạy
  trọn chân trời một pilot với ba chính sách (Vehicle-fixed: 0 tái phân công; Mode-fixed: 0 đổi phương thức); M1–M3 không quay
  lui, có ca M4 cứu được nhờ quay lui mà M3 phải huỷ; M1 không chèn xen kẽ; mọi tổ hợp B6–B8 × M1–M4 phủ đủ cam kết; PAR-S-EXP
  nhận được cặp lỗ-khi-đi-riêng mà PAR-S bỏ, và không giữ lời giải kém hơn. Mô phỏng thu nhỏ quy trình workflow (RQ1 6 lần chạy;
  C1+C2 ba phần → ghép → báo cáo → nghiệm thu): PASS.

### Đã bỏ

- `src/experiment.rs`, `scripts/run_experiments.py`, `scripts/make_tables.py` (giao thức cũ theo đồng hồ, quét α).
  Còn nguyên ở tag `v1.0`. Số liệu cũ trong `experiments/` giữ lại để đối chiếu, không trộn với v1.1.
