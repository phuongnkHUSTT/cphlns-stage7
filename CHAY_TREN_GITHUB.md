# Chạy trên GitHub (v1.1-rc8)

## Đưa mã lên (repo mới, không ghi đè repo rc7.1)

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
| rc8_stage | các giai đoạn thí nghiệm RC8 (chọn `rc8_stage2`, `rc8_stage3`, `rc8_stage4`) | — | `rc8_stageN-final-…` |

Thứ tự: đợi **rc8-tests** có ✓ xanh, rồi chạy **rc8_smoke**, gửi artifact cho thầy.

**rc8_stage chưa chạy được ngay.** Kịch bản của từng giai đoạn chỉ được sinh sau khi có kết quả giai đoạn trước (giai đoạn 2 cần
`pilot-ft-final` và `alns-calib-final` của rc7.1). Claude sẽ gửi gói kịch bản cho từng giai đoạn; chép vào thư mục `scenarios/rc8/`
của repo, Commit, Push, rồi mới bấm **rc8_stage** và chọn đúng giai đoạn. Nếu bước nào báo đỏ, gửi nguyên artifact và log; không tự
sửa mã hay kịch bản; không chạy lại khi chưa có hướng dẫn.

Không đưa vào commit thư mục `dataset/_review_p1/` hay các tệp chỉ đổi quyền (mode) mà GitHub Desktop có thể hiện.
