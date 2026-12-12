# Chạy trên GitHub (v1.1-rc7)

Không cần sửa gì. Đẩy mã lên repo private là workflow **cphlns-rc7** (tab **Actions**) tự chạy. Muốn chạy lại: Actions →
cphlns-rc7 → **Run workflow**. Các workflow cũ (calibration-nhomB, cphlns-rc6) chỉ chạy tay nên không chạy lại.

## Đưa mã lên repo đang dùng (đã có rc5, rc6)

Giải nén gói cập nhật `rc7_cap_nhat.zip`, chép đè toàn bộ nội dung thư mục bên trong vào thư mục repo trên máy (chọn Replace), rồi
trong GitHub Desktop: Summary `v1.1-rc7` → Commit to master → Push origin.

## Workflow làm gì (chỉ 12 instance calibration)

1. **test** (khoảng 6 phút): checksum dữ liệu, `make test`, `make regress`.
2. Chạy song song:
   - **regress**: chạy lại 120 lần Full gốc của nhóm B và 48 lần M2, M3 của rc6; phải trùng từng lần (in `PASS: 168/168`);
   - **jcarpar**: M5 (120 lần) và PAR-SP-All (60 lần);
   - **alns** (bốn máy): hiệu chỉnh ALNS-DAOB, 720 lần.
3. **alns-select**: ghép, nghiệm thu, chọn cấu hình ALNS theo quy tắc định trước, sinh kịch bản quyết định.
4. Chạy song song: **decision-fi** (fixed-iteration, 240 lần) và **decision-ft** (fixed-time 0,5 s mỗi lần họp, bốn máy, 600 lần;
   mọi phương pháp của một instance chạy lần lượt trên cùng một máy).
5. **decision**: ghép, nghiệm thu, sinh hai bảng quyết định.

Tổng cộng khoảng 3–3,5 giờ; dùng khoảng 650 phút trong hạn mức GitHub Actions.

## Lấy kết quả

Khi lần chạy có dấu ✓ xanh, tải ở mục **Artifacts**: `rc7-final-<số>` (bảng quyết định, cấu hình ALNS được chọn, hồi quy), và gửi
thêm `calibration-alns`, `calibration-rc7`, `decision-fi`, `decision-fixed-time-<số>`, `regress-rc7-<số>`, `logs-kiem-thu-<số>`.
Nếu bước nào báo đỏ, gửi nguyên artifact và log của lần chạy đó; không tự sửa mã hay kịch bản.
