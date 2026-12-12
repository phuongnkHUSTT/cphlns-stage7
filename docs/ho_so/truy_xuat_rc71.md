# Hồ sơ truy xuất commit RC7.1

| Mục | Giá trị |
|---|---|
| Bản bàn giao | `14ea2aae4def854378f39098b7852b320bd8e1c7` (tag `v1.1-rc7.1`), tree `4306e8fc3357d64fd132424109d5a44c6492614e`, 681 tệp |
| Commit ghi trong manifest các lần chạy GitHub | `63a68b76cbff…` (repo `phuongnkHUST/cphlns-rc71`) |
| Bằng chứng tương đương về hành vi | 72/72 lần validation trùng tuyệt đối (lợi nhuận, giá trị, chi phí, số đơn nhận/từ chối, số vòng, số ứng viên) giữa GitHub (`63a68b7`) và máy Claude (`14ea2aa`); checker cùng SHA-256 `b332aca6…2d7c` |
| Giả thuyết về khác biệt | 8 tệp có quyền thực thi (100755) ở `14ea2aa`: `regress/run_regress.sh`, `scripts/{check_solution,make_report,merge_results,pin_instances,run_scenario,test_checker,verify_results}.py`. GitHub Desktop trên Windows hiện chúng là "đổi quyền"; nếu bị commit, mã băm commit đổi nhưng nội dung không đổi |
| Bằng chứng tương đương về nội dung | **Chưa có**: cần tải ZIP của commit `63a68b7` (github.com → repo → Code → Download ZIP) và so SHA-256 từng tệp với `rc71_14ea2aa_SHA256SUMS.txt` (lệnh dưới) |
| Artifact `rc71-tests` | **Chưa lưu**: tải `logs-kiem-thu-…` và `regress-…` của lần chạy `rc71-tests` trên repo `cphlns-rc71`, lưu cùng bộ kết quả |

Kiểm tra nội dung (sau khi giải nén ZIP vào thư mục `X`):

```
cd X && sha256sum -c /đường/dẫn/docs/ho_so/rc71_14ea2aa_SHA256SUMS.txt | grep -v ': OK$'
```

Không in dòng nào (và số tệp bằng 681) nghĩa là nội dung trùng tuyệt đối với `14ea2aa`.
