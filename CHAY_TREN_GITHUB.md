# Chạy trên GitHub (v1.1-rc8 … v1.1-stage7.1)

## Đưa mã lên (repo mới, không ghi đè repo rc7.1)

Cách khác (nếu muốn cập nhật repo rc7.1 thay vì tạo repo mới): giải nén `rc8_cap_nhat.zip` đè lên thư mục repo rc7.1 (chỉ thêm và
sửa tệp, không xoá tệp nào), Commit, Push. Khuyến nghị dùng repo mới để không lẫn kết quả hai phiên bản.

1. Trên github.com: **New** → tên `cphlns-rc8` → **Private** → không tick README → **Create repository**.
2. Giải nén `cphlns-v1.1-rc8.zip`. Trong GitHub Desktop: **File → Add local repository** → chọn thư mục vừa giải nén
   (thư mục có sẵn lịch sử Git, nhánh `master`).
3. **Repository → Repository settings → Remote**: dán `https://github.com/<tài-khoản>/cphlns-rc8.git` → Save.
4. Bấm **Publish branch** (hoặc **Push origin**).

Đẩy lên chỉ tự chạy **rc8-tests**. Các thí nghiệm chạy tay. Repo rc7.1 (`cphlns-rc71`) vẫn tiếp tục chạy các workflow rc7.1 như cũ.

## Các workflow (tab Actions → chọn tên ở cột trái → Run workflow)

| Workflow | Nội dung | Thời gian | Artifact cần gửi |
|---|---|---|---|
| rc8-tests (tự chạy) | kiểm thử; chạy lại CP-HLNS 168 lần (rc5/rc6) và ALNS-DAOB 36 lần (rc7.1), phải trùng từng lần | ~50 phút | `rc8-logs-kiem-thu-…`, `rc8-regress_rc7-…`, `rc8-regress_rc8_alns_off-…` |
| rc8_smoke | smoke run 5 phương pháp × 6 pilot (fixed-iteration và fixed-time 0,5 s) | ~25 phút | `rc8-smoke_rc8_fi-…`, `rc8-smoke_rc8_ft-…` |
| rc8_stage | các giai đoạn thí nghiệm RC8 (chọn `rc8_stage2`, `rc8_stage3`, `rc8_stage4`) | 2: ~20 phút; 3: ~40 phút; 4: ~35 phút | `rc8_stageN-final-…` |

Thứ tự: đợi **rc8-tests** có ✓ xanh, rồi chạy **rc8_smoke**, gửi artifact cho thầy.

**Giai đoạn 2 đã có sẵn kịch bản** (`scenarios/rc8/rc8_stage2*`). Sau khi rc8-tests xanh và rc8_smoke được nghiệm thu: Actions →
**rc8_stage** → Run workflow → chọn `rc8_stage2` → Run. 12 phần chạy song song, mỗi phần khoảng 15–20 phút, rồi tự ghép; gửi artifact
`rc8_stage2-final-…`. Kịch bản giai đoạn 3 và 4 chỉ được sinh sau khi giai đoạn trước được nghiệm thu: Claude gửi gói, chép vào
thư mục `scenarios/rc8/` của repo, Commit, Push, rồi mới chạy. Nếu bước nào báo đỏ, gửi nguyên artifact và log; không tự
sửa mã hay kịch bản; không chạy lại khi chưa có hướng dẫn.

Không đưa vào commit thư mục `dataset/_review_p1/` hay các tệp chỉ đổi quyền (mode) mà GitHub Desktop có thể hiện.

## Stage 5 (v1.1.2): workflow `stage5`

Actions → **stage5** → Run workflow. Các ô:

| Ô | Giá trị |
|---|---|
| Chế độ | `smoke` (chạy thử, 3 instance calibration) hoặc `production` (chính thức, chỉ sau khi ký biên bản) |
| Thí nghiệm | `greedy`, `short`, `std`, `report` — chạy đúng thứ tự này |
| Phần cần chạy | `all` (mặc định); hoặc `1-15` rồi `16-30` nếu cần chia theo hạn mức phút |
| Run ID các lần bấm trước | để trống; điền khi ghép nhóm phần (`16-30` điền run ID của lần `1-15`) hoặc khi `report` (`<greedy>,<short>,<std>`) |
| Chạy lại khối / run gốc / lý do | để trống; chỉ điền khi Claude hướng dẫn (overrun hoặc lỗi hạ tầng) |

Run ID là dãy số cuối đường dẫn của lần chạy (`…/actions/runs/<run ID>`).

**Smoke (tài khoản thầy):** greedy → short → std → report (mỗi lần chọn `smoke`); report điền `<run ID greedy>,<run ID short>,<run ID std>`.
Gửi artifact `stage5_smoke_greedy`, `stage5_smoke_short-final-…`, `stage5_smoke_std-final-…`, `stage5_smoke-report-…` và `vrp-frozen`.

**Production (tài khoản học viên, sau khi ký biên bản):**
1. Đẩy đúng commit đã ký; đợi rc8-tests xanh.
2. Chép 30 tệp JSON benchmark (nguyên byte) vào `dataset/solomon_v3/benchmark/`; chạy `python3 scripts/stage5.py production`
   (phải in `production: 30 instance; … tổng 3930`); commit `dataset/solomon_v3/benchmark/` và `scenarios/stage5/` một lần,
   lời commit kết thúc bằng `[skip ci]`; đẩy lên.
3. **Từ đây đến khi xong không commit thêm gì** (mọi lần chạy, kể cả chạy lại, phải cùng một commit).
4. greedy → (gửi artifact để Claude ước lượng phút) → short → std → report.

Bước preflight dừng ngay nếu SHA-256 bản dịch hoặc checker khác giá trị đóng băng, hoặc dữ liệu không khớp manifest 48 instance:
gửi nguyên log, không sửa gì.

**Khi GitHub gián đoạn** (một phần ✗ đỏ hoặc bị huỷ giữa chừng): không bấm "Re-run". Gửi Claude log và artifact của phần đó.
- Artifact phần đó vẫn có (thiếu một số lần chạy): chạy lại TOÀN BỘ các khối có lần chạy bị thiếu, lý do `ha_tang: …`
  (ô `rerun` = `<phần>:<khối>,<khối>`, `rerun_from` = run ID gốc), rồi ghép với `merge_runs` = run ID gốc.
- Không có artifact nào của phần đó (runner mất hẳn): chạy riêng phần đó bằng `parts = <phần>` ở một lần bấm mới, rồi ghép với
  `merge_runs` = run ID gốc (không ghi run có artifact dở dang).


## Stage 6 (v1.0): workflow `stage6`

Actions → **stage6** → Run workflow. Ba thí nghiệm, chạy đúng thứ tự:

| Bước | Thí nghiệm | Chế độ | Ô khác | Kết quả cần gửi Claude |
|---|---|---|---|---|
| 1 | `check` | (bỏ qua) | `frozen_rev` = `8c5cbde` (commit Stage 5 đóng băng) | artifact `stage6-check-…` và `stage6-ghim-…` |
| 2 | — | — | chép nội dung `stage6-ghim-…` vào repo (đè `scripts/stage6.py`, `scenarios/stage6/`, `scenarios/stage6_pilot/`), commit `[skip ci]`, đẩy lên | mã commit |
| 3 | `run` | `pilot` | `parts` = `all` | artifact `stage6_pilot-final-…` |
| 4 | `report` | `pilot` | `merge_runs` = run ID bước 3 | artifact `stage6_pilot-report-…` |
| 5 | — | — | ký biên bản đóng băng Stage 6 trên commit bước 2; **từ đây không commit thêm gì** | — |
| 6 | `run` | `production` | `parts` = `1-15`, rồi lần bấm thứ hai `16-30` với `merge_runs` = run ID lần đầu | artifact `stage6-final-…` |
| 7 | `report` | `production` | `merge_runs` = run ID của lần có artifact final | artifact `stage6-report-…` |

Bước `check` dừng nếu bản Stage 5 dịch lại từ `frozen_rev` không ra đúng SHA-256 đóng băng, nếu một kiểm thử hỏng, nếu hồi quy
V0/V5 không trùng từng bit, hoặc overhead vượt 2 %: gửi nguyên log, không sửa gì. Chưa làm bước 2 thì `run` dừng ở preflight
("chưa ghim"). Chạy lại khối và xử lý gián đoạn: như Stage 5.

## RC9.0: workflow `rc9_audit` (khảo sát cơ hội tái phân công)

Actions → **rc9_audit** → Run workflow.

| Bước | Thí nghiệm | Ô khác | Kết quả cần gửi Claude |
|---|---|---|---|
| 1 | `check` | `frozen_rev` = `8c5cbde` | artifact `rc9-check-…` |
| 2 | `run` | — | artifact `rc9-audit-final-…` (có `bang_rc9_audit.md` và quyết định) |

Bước `run` chỉ dùng 12 instance calibration (72 lần chạy, khoảng 40–50 phút máy). Không chạm tập benchmark.

## Stage 7 (v1.1): workflow `stage6` (S7-A) và `stage7` (S7-C)

Thay mục Stage 6 ở trên (Stage 6 v1.0 không chạy production nữa). Một lần ghim dùng cho cả hai workflow.

Bước `check` đo overhead theo quy tắc chốt trước: nếu lần đầu (5 lần lặp) không đạt, workflow tự đo lại đúng một lần (10 lần lặp) và kết luận trên 15 lần gộp; gửi cả hai log `log_overhead.txt` và `log_overhead_gop.txt`.

**Tài khoản của Dương:**

| Bước | Workflow | Thí nghiệm | Chế độ | Ô khác | Kết quả cần gửi Claude |
|---|---|---|---|---|---|
| 1 | stage6 | `check` | (bỏ qua) | `frozen_rev` = `8c5cbde` | artifact `stage6-check-…` và `stage6-ghim-…` |
| 2 | — | — | — | chép nội dung `stage6-ghim-…` vào repo (đè `scripts/stage6.py`, `scenarios/stage6*/` (gồm `stage6_short_pilot/`), `scenarios/stage7*/`), commit `[skip ci]`, đẩy lên | mã commit |
| 3 | stage6 | `run` | `pilot` | `parts` = `all` | artifact `stage6_pilot-final-…` |
| 4 | stage6 | `report` | `pilot` | `merge_runs` = run ID bước 3 | artifact `stage6_pilot-report-…` |
| 4b | stage6 | `run` | `short_pilot` | `parts` = `all` | artifact `stage6_short_pilot-final-…` |
| 4c | stage6 | `report` | `short_pilot` | `merge_runs` = run ID bước 4b | artifact `stage6_short_pilot-report-…` |
| 5 | stage7 | `run` | `pilot` | `parts` = `all` | artifact `stage7_pilot-final-…` |
| 6 | stage7 | `report` | `pilot` | `merge_runs` = run ID bước 5 | artifact `stage7_pilot-report-…` |
| 6b | — | — | — | gửi Claude và đồng nghiệp MỌI artifact bước 1–6 để nghiệm thu | — |
| 7 | — | — | — | ký biên bản đóng băng Stage 7 trên commit bước 2 (chỉ sau khi nghiệm thu bước 6b); **từ đây không commit thêm gì** | — |
| 8 | stage6 | `run` | `short` | `parts` = `all` | artifact `stage6_short-final-…` |
| 9 | stage6 | `report` | `short` | `merge_runs` = run ID bước 8 | artifact `stage6_short-report-…` |
| 10 | stage6 | `run` | `production` | `parts` = `1-15`, rồi `16-30` với `merge_runs` = run ID lần đầu (có thể sang tháng 1) | artifact `stage6-final-…` |
| 11 | stage6 | `report` | `production` | `merge_runs` = run ID của lần có artifact final | artifact `stage6-report-…` |

**Tài khoản thứ hai (do chính sinh viên đó sở hữu và bấm chạy):** đẩy **đúng commit bước 2** lên một repo riêng tư mới (`git push` cả lịch sử, không commit thêm).

| Bước | Workflow | Thí nghiệm | Chế độ | Ô khác | Kết quả cần gửi Claude |
|---|---|---|---|---|---|
| C1 | stage7 | `run` | `production` | `parts` = `1-10` | — |
| C2 | stage7 | `run` | `production` | `parts` = `11-20`, `merge_runs` = run ID C1 | — |
| C3 | stage7 | `run` | `production` | `parts` = `21-30` (tháng 1), `merge_runs` = run ID C1,C2 | artifact `stage7-final-…` |
| C4 | stage7 | `report` | `production` | `merge_runs` = run ID C3 | artifact `stage7-report-…` |

Mỗi phần S7-C là một instance gốc (90 lần chạy, khoảng 95 phút). `stage7 / run` dừng ở preflight nếu bản dịch không trùng SHA đã
ghim ở bước 1. Chạy lại khối và xử lý gián đoạn: như Stage 5.
