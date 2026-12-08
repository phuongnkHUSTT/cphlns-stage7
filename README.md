# vrp — CP-HLNS v1.1

Bộ giải **CP-HLNS** viết bằng Rust cho bài toán lấy hàng động về kho theo lợi nhuận với đội xe tải và đội drone độc lập.
Bản v1.1 thực hiện đặc tả sửa mã nhóm A (xem `CHANGELOG.md`); thuật toán (PAR-SP-R, JCAR, CP-HLNS) giữ nguyên như v1.0.

Yêu cầu: Rust (`cargo`), Python ≥ 3.11 (chỉ thư viện chuẩn).

## Sinh viên chạy thực nghiệm

```
python3 scripts/run_scenario.py scenarios/<tên>.toml     # chạy, kiểm tra từng lời giải, ghi results/<tên>/
python3 scripts/make_report.py results/<tên>             # sinh bảng RPD, Wilcoxon, thời gian, bộ đếm
```

Gửi nguyên thư mục `results/<tên>/`. Không sửa mã, không sửa kịch bản. Chi tiết: `scenarios/README.md`.

## Các lệnh

```
make build        # cargo build --release --locked
make test         # unit test Rust + test đột biến của bộ kiểm tra
make regress      # so dấu vân tay hồi quy với bản v1.0 (chế độ tương thích)
```

Một lần chạy đơn lẻ (xem nhanh hoặc gỡ lỗi):

```
target/release/vrp --run <instance.json> method=full seed=1 iters=1000 out=sol.json
python3 scripts/check_solution.py <instance.json> sol.json
```

`--run` đọc cả JSON của bộ sinh Solomon (`requests` dạng đối tượng, `fleets`, `decision_interval_s`,
`pickup_to_depot_limit_s`) lẫn định dạng `RawInput` cũ. Danh sách khoá: `target/release/vrp --help`.

## Quy ước

- Lưới quyết định: `0, Δ, 2Δ, …, T`, luôn có mốc `T` (Δ đọc từ tệp, `delta=` ghi đè); tệp cũ không có Δ dùng `t_h = hT/H`.
- Ngân sách: `iters=N` là số vòng lặp **tối đa** mỗi lần họp (một lần họp có thể dừng sớm khi không còn phá huỷ nào áp
  dụng được; lý do dừng được ghi lại); `time=` là giới hạn thời gian mỗi lần họp, cắt ngang cả PAR khởi tạo.
- Nhiệt SA: `θ = θ_0 · 0,01^p`, `p` là tỉ lệ ngân sách đã dùng; không còn tham số α.
- Thời gian di chuyển `d_ij / v_m` (số thực) ở cả solver lẫn bộ kiểm tra; bộ sinh dùng `⌈d_ij / v_m⌉` khi kiểm khả thi
  ban đầu (chặt hơn nên không mâu thuẫn). Chi phí theo khoảng cách Euclid thực.
- Khoá xe tải đang chạy: cung đang đi `(u, v)` **và việc phục vụ tại `v`** (kể cả giờ phục vụ xong). Xe vừa phục vụ xong
  đúng lúc họp thì đang đứng tại điểm đó, chưa đi vào cung kế tiếp. Drone đã cất cánh khoá cả chuyến.

## Cấu trúc thư mục

| Thư mục / tệp | Nội dung |
|---|---|
| `src/` | Mã nguồn Rust (`convert.rs` đọc instance, `deadline.rs` hạn chót Fixed-Time, `cphlns/` thuật toán) |
| `scripts/check_solution.py` | Bộ kiểm tra lời giải độc lập (A6) |
| `scripts/test_checker.py` | Test đột biến: bộ kiểm tra phải bắt được từng loại lỗi cố ý |
| `scripts/run_scenario.py`, `make_report.py`, `pin_instances.py` | Bộ chạy kịch bản, sinh bảng, ghim checksum (A8) |
| `scenarios/` | Kịch bản thực nghiệm |
| `regress/` | Dấu vân tay hồi quy của v1.0 và script so sánh |
| `dataset/` | Bộ dữ liệu cũ của v1.0 |
| `experiments/` | Số liệu thô của v1.0 (git_rev 16fe4c1); không trộn với kết quả v1.1 |
