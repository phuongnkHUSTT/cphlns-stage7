# vrp

Bộ giải **CP-HLNS** viết bằng Rust cho bài toán lấy hàng động về kho theo lợi nhuận với đội xe tải và đội drone độc lập.

Yêu cầu môi trường: Rust (`cargo`) và Python 3. Danh sách lệnh: `make help`.

```
make build        # biên dịch bản release
make test         # chạy toàn bộ unit test (cargo test --release)
make dataset      # sinh bộ Calibration (X1–X5) và Benchmark từ dữ liệu gốc
make experiments  # chạy giao thức thực nghiệm
```

Giải một instance bằng Greedy-PAR, CP-HLNS-Std và Full CP-HLNS:

```
cargo run --release -- --solve dataset/Benchmark/10.10.1_r0.json
```

Các chế độ khác (`--experiment …`, `--gen-calibration`): `cargo run --release -- --help`.

## Cấu trúc thư mục

| Thư mục / tệp | Nội dung |
|---|---|
| `src/` | Mã nguồn bộ giải CP-HLNS viết bằng Rust |
| `dataset/` | Bộ dữ liệu gốc (`WithTimeWindows`, `WithTimeWindows3`), `Calibration` và `Benchmark` |
| `experiments/` | Số liệu thực nghiệm thô (`*.csv`) |
| `scripts/` | Script điều phối thực nghiệm (`run_experiments.py`) và xử lý bảng/tham số (`make_tables.py`) |
