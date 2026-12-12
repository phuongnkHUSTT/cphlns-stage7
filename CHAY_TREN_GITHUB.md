# Chạy kịch bản calibration nhóm B trên GitHub

Không cần sửa gì. Chỉ cần đưa nguyên thư mục này lên một repo GitHub mới (để trống, không tạo README):

```
cd cphlns-v1.1
git remote add origin https://github.com/<tài-khoản>/<repo-mới>.git
git push -u origin master --tags
```

Đẩy lên là workflow `calibration-nhomB` (tab **Actions**) tự chạy. Muốn chạy lại thì vào Actions → calibration-nhomB →
**Run workflow**.

Workflow làm lần lượt:

1. **test** (khoảng 5 phút): kiểm tra checksum 12 instance calibration, `make test` (test Python, test Rust debug và release,
   test đột biến của checker), `make regress` (hồi quy với v1.0).
2. **run** (khoảng 2 giờ, hai máy song song): phần 1 gồm `full_goc, B6, B8, B6_B8`; phần 2 gồm `B6_B7_B8, khong_JCAR, khong_SA`.
   Mỗi phần chạy bộ kiểm tra độc lập trên từng lời giải rồi tự nghiệm thu.
3. **merge**: ghép hai phần thành 840 lần chạy, sinh `report.md`, nghiệm thu lần cuối (phải in `PASS: 840/840 ...`).

Khi xong, tải artifact **calibration-nhomB-final-<số>** (và **logs-kiem-thu-<số>**) ở cuối trang của lần chạy và gửi
nguyên cho thầy. Nếu bước nào báo đỏ, gửi nguyên artifact và log của lần chạy đó; không tự sửa mã hay kịch bản.
