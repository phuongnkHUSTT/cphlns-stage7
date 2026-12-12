# Chạy trên GitHub (v1.1-rc6)

Không cần sửa gì. Chỉ cần đưa nguyên thư mục này lên một repo GitHub private. Đẩy lên là workflow **cphlns-rc6**
(tab **Actions**) tự chạy. Muốn chạy lại thì vào Actions → cphlns-rc6 → **Run workflow**.

## Đưa mã lên

**Repo mới (chưa đẩy bản nào):** tạo repo trống (không tạo README), rồi

```
cd cphlns-v1.1
git remote add origin https://github.com/<tài-khoản>/<repo-mới>.git
git push -u origin master --tags
```

Hoặc dùng GitHub Desktop: File → Add local repository → chọn thư mục `cphlns-v1.1` → Publish repository (giữ dấu tick
"Keep this code private").

**Repo đã đẩy bản rc5 trước đó:** thư mục này chứa nguyên lịch sử rc5 cộng các commit rc6, nên chỉ cần đẩy tiếp lên repo cũ:

```
cd cphlns-v1.1
git remote add origin https://github.com/<tài-khoản>/<repo-cũ>.git
git push origin master --tags
```

(GitHub Desktop: File → Add local repository → chọn thư mục này → Repository → Repository settings → Remote: dán địa chỉ
repo cũ → Save → Push origin.) Không cần đợi lần chạy rc5 xong.

## Workflow làm gì

1. **test** (khoảng 5 phút): kiểm tra checksum 12 instance calibration, `make test`, `make regress`. Đồng thời xem repo đã có
   lần chạy calibration nhóm B nào chưa (đang chạy hoặc đã thành công).
2. Chạy song song:
   - **rq1** (khoảng 30 phút): pilot RQ1, 6 pilot × 3 chính sách cam kết × 5 seed = 90 lần chạy;
   - **c1c2** (khoảng 1 giờ 15 phút, ba máy): calibration C1 + C2, 600 lần chạy (tham chiếu M4 lấy từ kết quả nhóm B, không chạy lại);
   - **nhomB** (khoảng 2 giờ, hai máy): calibration nhóm B, 840 lần chạy — **chỉ chạy nếu repo chưa có** lần chạy nhóm B nào
     đang chạy hoặc đã thành công (tức là repo mới). Repo đã đẩy rc5 thì bước này được bỏ qua.
3. Ghép các phần, sinh `report.md`, nghiệm thu từng kịch bản (phải in `PASS: 90/90`, `PASS: 600/600`, `PASS: 840/840`).

## Lấy kết quả

Khi lần chạy hiện dấu ✓ xanh, bấm vào nó, kéo xuống mục **Artifacts** và tải:

- `pilot-rq1-final-<số>`
- `calibration-c1c2-final-<số>`
- `calibration-nhomB-final-<số>` (nếu có; repo đã đẩy rc5 thì lấy artifact này ở lần chạy calibration-nhomB)
- `logs-kiem-thu-<số>`

Gửi nguyên các tệp này cho thầy. Nếu bước nào báo đỏ, gửi nguyên artifact và log của lần chạy đó; không tự sửa mã hay kịch bản.

Thời gian chạy dùng khoảng 220 phút trong hạn mức miễn phí 2 000 phút mỗi tháng cho repo private (khoảng 470 phút nếu chạy
cả nhóm B).
