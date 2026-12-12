# Chạy trên GitHub (v1.1-rc7.1)

## Đưa mã lên

Giải nén gói cập nhật, chép đè toàn bộ nội dung thư mục bên trong vào thư mục repo trên máy (chọn Replace). Nếu trước đó đã đẩy rc7,
xoá thêm tệp `.github/workflows/rc7.yml` trong thư mục repo. Trong GitHub Desktop: Summary `v1.1-rc7.1` → Commit to master → Push origin.

Đẩy lên chỉ tự chạy **rc71-tests** (kiểm thử và hồi quy, khoảng 45 phút). Các thí nghiệm chạy tay.

## Các workflow (tab Actions → chọn tên ở cột trái → Run workflow)

| Workflow | Nội dung | Thời gian | Artifact cần gửi |
|---|---|---|---|
| rc71-tests (tự chạy) | kiểm thử; chạy lại 168 lần rc5/rc6, phải trùng từng lần | ~45 phút | `logs-kiem-thu-…`, `regress-…` |
| rc71_validation | 72 lần xác nhận ALNS và Full CP-HLNS | ~25 phút | `validation-72-…` |
| rc71_time_pilot | pilot ngân sách fixed-time, 144 lần (6 máy) | ~25 phút | `pilot-ft-final-…` |
| rc71_alns_calibration | hiệu chỉnh ALNS, 720 lần (4 máy) | ~50 phút | `alns-calib-final-…` |
| rc71_m5_par | M5 và PAR-SP-All, 180 lần | ~50 phút | `m5-par-…` |

Thứ tự: đợi **rc71-tests** có dấu ✓ xanh, rồi bấm chạy bốn workflow còn lại (chạy song song được). Mỗi workflow xong (✓ xanh) thì tải
artifact ở cuối trang lần chạy và gửi cho thầy. Nếu bước nào báo đỏ, gửi nguyên artifact và log; không tự sửa mã hay kịch bản.
Tổng cộng khoảng 600 phút trong hạn mức GitHub Actions.
