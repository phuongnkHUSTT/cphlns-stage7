# Kịch bản thực nghiệm (v1.1)

Sinh viên **chỉ** chạy:

```
python3 scripts/run_scenario.py scenarios/<tên>.toml
python3 scripts/make_report.py results/<tên>
```

rồi gửi nguyên thư mục `results/<tên>/` (CSV thô, lời giải, báo cáo của bộ kiểm tra, `report.md`, `manifest.json`).
Không sửa mã, không sửa kịch bản, không tự tính thống kê. Bộ chạy từ chối chạy nếu mã nguồn có thay đổi chưa commit
hoặc tệp instance sai checksum. Lần chạy nào lỗi (chạy hỏng, bộ kiểm tra báo vi phạm, bất biến vỡ) đều có dòng trong
`results.csv` với `status` khác `ok`; khi đó kết quả **không** được dùng để công bố.

## Định dạng tệp kịch bản

```toml
name = "pilot_v3_n1000"            # tên, cũng là thư mục kết quả mặc định results/<name>
description = "..."
budget_mode = "fixed_iteration"    # hoặc "fixed_time"
max_iterations = 1000              # fixed_iteration: ngân sách số vòng lặp TỐI ĐA mỗi lần họp
# time_limit = 0.2                 # fixed_time: giây mỗi lần họp (một lần chạy trên một lõi vật lý)
methods = ["greedy", "std", "full"]
seeds = [1, 2, 3]                  # seed của solver (khác seed sinh dữ liệu)
# jobs = 2                         # số lần chạy song song; mặc định = số lõi vật lý
# keep_solutions = true            # giữ tệp lời giải của lần chạy ok

[params]                           # tham số chung; [[configs]] ghi đè từng cấu hình
gamma = 0.25
n_jcar = 27
n_anc = 8
k = 4
# delta = 600                      # ghi đè Δ (giây) của tệp instance

[[configs]]                        # tuỳ chọn: lưới cấu hình (Bảng 1, Bảng 2, khảo sát N)
label = "g0.10_j18"                # max_iterations / time_limit cũng ghi đè được theo từng cấu hình
gamma = 0.10
n_jcar = 18

[[instances]]                      # sinh bằng: python3 scripts/pin_instances.py <thư mục hoặc tệp>
path = "dataset/pilot_v3/R101.json"
sha256 = "..."
```

## Các kịch bản có sẵn

| Tệp | Mục đích | Cần điền trước khi giao |
|---|---|---|
| `pilot_v3_n1000.toml` | 6 pilot V3, Greedy-PAR / Std / Full, N = 1 000 | đã ghim |
| `pilot_v3_nsweep.toml` | khảo sát N = 500, 1 000, 2 000, 5 000 sau A1 (Std, Full) | đã ghim |
| `calibration_nhomB.toml` | nhóm B: 7 cấu hình JCAR/SA × 12 instance calibration × 10 seed (840 lần chạy) | đã ghim |
| `pilot_rq1.toml` | rc6 RQ1: 3 chính sách cam kết × 6 pilot × 5 seed (90 lần chạy) | đã ghim |
| `calibration_c1c2.toml` | rc6 C1 + C2: M1, M2, M3, PAR-S, PAR-S-EXP × 12 calibration × 10 seed (600 lần chạy; ba phần `_part1..3`); tham chiếu M4 = `full_goc` của nhóm B | đã ghim |
| `regress_rc7.toml` | rc7: chạy lại full_goc (120) và M2, M3 (48), so từng lần với `regress/rc7_reference.csv` | đã ghim |
| `calibration_rc7.toml` | rc7: M5 (10 seed), PAR-SP-All (seed 1–5) | đã ghim |
| `calibration_alns.toml` | rc7: hiệu chỉnh ALNS-DAOB-inspired, ρ × η × meta-destroy, 720 lần chạy (bốn phần `_part1..4`) | đã ghim |
| `decision_fixed_*.template.toml` | rc7: khuôn bảng quyết định; `scripts/select_alns.py` điền cấu hình ALNS đã chọn | sinh tự động |
| `pilot_fixed_time.toml` | rc7.1: pilot ngân sách fixed-time, Full và ALNS × τ ∈ {0,2; 0,5; 1,0; 2,0} × 6 pilot × 3 seed (144; sáu phần theo instance) | đã ghim |
| `trial_rc7_alns_vs_full.toml` | rc7: thử nghiệm sơ bộ Full và ALNS (tham số mặc định của Li), 3 seed | đã ghim |
| `table1_gamma_njcar.toml` | Bảng 1: γ × n_JCAR (Full, 10 seed) | ghim bộ hiệu chỉnh |
| `table2_nanc_k.toml` | Bảng 2: n_anc × K (Full, 10 seed) | γ, n_JCAR chốt từ Bảng 1; ghim bộ hiệu chỉnh |
| `table4_methods.toml` | Bảng 4: Greedy-PAR, Std, Full | tham số chốt từ Bảng 1–2; ghim benchmark |
| `realtime_fixed_time.toml` | so sánh theo thời gian thực (Fixed-Time) | như Bảng 4 |

Kịch bản thiếu instance hoặc còn tham số chưa điền số sẽ bị bộ chạy từ chối.

`--resume` chỉ dùng lại một kết quả khi khoá của nó khớp: git revision, mã băm của bản dịch `vrp` và của bộ kiểm tra,
checksum instance, tham số, ngân sách, phương pháp và seed. Khác bất kỳ thứ gì thì lần chạy đó được chạy lại.
