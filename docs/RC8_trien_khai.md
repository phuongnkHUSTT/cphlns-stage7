# RC8: đối chiếu đặc tả v1.2.1 với mã

Mã làm mốc: rc7.1 `14ea2aa`. Đặc tả: `Dac_ta_RC8_v1.2.1.md` (bản hợp nhất đã nghiệm thu). Khi mô tả và mã khác nhau, mã rc7.1 được
viện dẫn là chuẩn; mục này ghi các điểm triển khai cần biết khi đọc kết quả.

## 1. Vị trí trong mã

| Mục đặc tả | Mã |
|---|---|
| 3.2 kích hoạt, b/m | `src/cphlns/alns.rs`, `solve_epoch_alns`: biến `b_stall` (b) và `no_improve` (m); điều kiện `branch` đặt ngay sau `stats.iterations += 1`, trước khi rút chính sách DAOB |
| 4.1 chọn `j*` | `jcar::select_target` (giữ nguyên logic rc7.1 dòng 77–89) |
| 4.2 tập gỡ | `jcar::removal_set` (rc7.1 dòng 95–112); detach ở `alns::run_branch` (`work.reuse_from(current)` rồi `detach`) |
| 5, 6 lõi | `jcar::repair_core` với `JcarVariant` từ `AlnsBranchMode::jcar_variant()` (B6/B7/B8 tắt): M5 = `EqualPriority`, M2 = `NoForwardCheck`, M4 = `Full` |
| 6.3 nhánh | `alns::run_branch` |
| 7.1 completion | `alns::greedy_completion` = `repair(W, greedy, RIPP-2, ITSR-2)` |
| 7.2 SA, best | khối chung của `solve_epoch_alns`; `new_best` tính trước `best.reuse_from` |
| 10 thống kê | `cphlns::BranchStats`, `EconGroup`; xuất ở `main.rs` với tiền tố `br_` |
| 12 thực nghiệm | `scripts/rc8_stage.py`, `make_schedule.py`, `select_h.py`, `select_architecture.py`, `rerun_blocks.py`, `rc8_report.py`, `.github/workflows/rc8_stage.yml` |

CP-HLNS gọi `jcar::jcar_traced` = `select_target` + `removal_set` + `state.clone()` + `detach` + `repair_core` + PAR, đúng thứ tự
và số lần rút RNG như rc7.1 (hồi quy: dấu vân tay rc5 36/36, rc6 27/27, CP-HLNS M2/M4/M5 và policy trùng rc7.1, 168 lần tham chiếu).

## 2. Quy ước triển khai

1. **Kết cục của một lần gọi nhánh** (`br_outcomes = br_attempts`): `completed`, `target_failed`, `destroy_failed`,
   `repair_failed` (ngõ cụt của lõi), `timeout_target`, `timeout_destroy`, `timeout_repair`, `timeout_before_completion`,
   `completion_timeout`, `invariant_failed` (gồm `completion_failed`). `completed` = completion xong và đủ cam kết. Sau đó, giống
   vòng thường, ứng viên còn có thể bị bỏ vì hết giờ trước local search (`timeout_before_ls`) hoặc vi phạm chính sách
   (`policy_violations`, phải bằng 0); vì vậy `br_candidates = br_completed − br_timeout_before_ls − br_policy_violations`.
2. **`br_ineligible`** đếm mọi vòng có `b ≥ H` nhưng nhánh không áp dụng được (không còn đơn mới chưa xếp, hoặc không có cam kết
   Flexible gỡ được). Một giai đoạn dài không có đơn mới sẽ làm số này lớn; đây không phải lỗi.
3. **Hạn chót khi chọn mục tiêu**: kiểm trước và sau `select_target` (không chèn kiểm tra vào giữa hàm, để giữ nguyên hàm dùng chung
   với CP-HLNS). Các bước sau kiểm như đặc tả; lõi kiểm ở đầu mỗi bước như rc7.1; completion kiểm giữa các lần đánh giá ứng viên.
4. **Lợi nhuận biên của mục tiêu khi được chèn** (`br_target_margin_*`) chỉ ghi khi `j*` được chèn **trong lõi** (kể cả lần về sau
   bị quay lui). Việc `j*` được nhận ở completion thể hiện qua `br_target_kept_after_completion`.
5. **Tỉ lệ thời gian nhánh** `br_time_share = (br_seconds + br_seconds_ls) / search_seconds`, `search_seconds = Σ_epoch (seconds − init_seconds)`.
   `br_seconds` tính từ lúc vào nhánh tới khi có ứng viên (chưa gồm local search).
6. **Kinh tế** (Mục 10.3): so với `current` ngay trước vòng nhánh; doanh thu = tổng `v_i` các đơn mới đang được xếp; `Δprofit = Δrevenue − Δcost`.
   Ba nhóm lồng nhau `cand ⊇ acc ⊇ best`, mỗi nhóm tách `tk` (giữ `j*`) / `nt`.
7. **Overrun** (Mục 12.5): `o = seconds − τ` của từng epoch (seconds gồm khởi tạo và tìm kiếm). `verify_results.py` in tỉ lệ
   `o > 1 ms`, P99 và max theo (cấu hình, phương pháp, τ) trên toàn bộ epoch, và áp ngưỡng khi kịch bản có bảng `[overrun]`.
8. **Nghiệm thu kết quả** (`verify_results.py`): ngoài đủ lưới, checker và SHA-256, còn đối chiếu từng ô CSV với JSONL, từng số đo
   CSV với `summary` trong lời giải (đã khoá SHA-256), profit/value/cost với giá trị checker tính lại, tham số với kịch bản, và đủ
   bộ đếm bắt buộc. Mọi bộ chọn (`rc8_stage.py`, `select_h.py`, `select_architecture.py`) chỉ chạy trên kết quả đã PASS.
9. **Tham chiếu hồi quy ALNS** `regress/rc71_alns_reference.csv`: 36 lần chạy bằng bản dịch rc7.1 `14ea2aa` trên máy Claude
   (kết quả tất định nên dùng được trên mọi máy); so sánh bằng `compare_reference.py`.

## 3. Kiểm thử T01–T32

| ID | Kiểm thử |
|---|---|
| T01 | `alns::off_mode_never_calls_the_branch_and_ignores_h`; hồi quy ALNS Off 36 lần |
| T02 | `alns::branch_triggers_only_when_stalled_and_applicable` |
| T03, T04 | logic dùng chung với CP-HLNS, giữ nguyên rc7.1; `jcar::jcar_admits_the_target_and_keeps_every_commitment`, `competing_targets_state` |
| T05 | `alns::three_cores_share_target_and_removal_set` |
| T06 | `jcar::equal_priority_never_rolls_back_and_keeps_commitments` |
| T07–T10 | `jcar::jcar_rolls_back_*`, `jcar_returns_none_when_no_checkpoint_is_left`, `trace_reports_target_insertion`, `every_variant_keeps_every_commitment` |
| T11 | `alns::failed_branch_leaves_current_untouched` |
| T12, T28 | `alns::branch_counter_is_independent_of_meta_counter` |
| T13–T15 | cấu trúc vòng lặp (đặt lại b, m khi best mới, kể cả selective LS; segment xử lý trước nhánh); bộ đếm kiểm ở T20 |
| T16 | `alns::branch_respects_the_deadline`; `jcar::jcar_returns_none_when_the_deadline_has_passed` |
| T17 | `alns::every_mode_is_deterministic` |
| T18 | `alns::every_policy_and_core_keeps_commitment_rights` |
| T19 | kiểm thử khoá thực thi và `departure_shift` sẵn có (không đổi) |
| T20, T31 | `check_branch_counters` (gọi trong T02, T12, T18) |
| T21 | `test_rc8.py: Cli` |
| T22 | `test_rc8.py: SelectArchitecture.test_refuses_incomplete_or_invalid_data`, `SelectH.test_missing_seed_is_rejected`, `SelectorsRequireVerifiedData`, `VerifierMutations` (5 đột biến) |
| T23 | `alns::counters_account_for_every_iteration` (meta tắt) cùng T01 |
| T24 | `alns::unprotected_cores_have_no_protection_activity` |
| T25 | `alns::m2_and_m4_coincide_before_protection_is_needed` |
| T26, T27 | `alns::completion_is_greedy_without_par` |
| T29 | `alns::completion_failure_is_an_invariant_failure` (hook `FORCE_COMPLETION_FAIL`, chỉ trong bản build test, sau khi W đã đủ cam kết) |
| T30 | `alns::completion_timeout_discards_the_candidate` |
| T32 | `test_rc8.py: SelectH`, `SelectArchitecture.test_rule` |

## 4. Trình tự thực nghiệm

1. `rc8_tests` (tự chạy khi đẩy mã) phải xanh; chạy tay `rc8_smoke`.
2. Khi có `pilot-ft-final` (rc7.1): chốt τ_short, τ_standard và ngưỡng overrun; Claude sinh `rc8_stage.py stage2 <calibration_alns> τ_short τ_standard`,
   thêm bảng `[overrun]` vào kịch bản, commit thư mục `scenarios/rc8/`, rồi chạy `rc8_stage` → `rc8_stage2`.
3. `rc8_stage.py stage3 <rc8_stage2>` → commit → `rc8_stage` → `rc8_stage3` → `select_h.py`.
4. `rc8_stage.py stage4 <H>` → commit → `rc8_stage` → `rc8_stage4`.
5. `select_architecture.py <H> <rc8_stage3> <rc8_stage4>` → quyết định theo Mục 12.4. Chưa mở 30 instance test.
