.PHONY: help build test regress clean

default: build

help:
	@echo "  build     biên dịch bản release (cargo build --release --locked)"
	@echo "  test      unit test Rust (debug và release), test script (rc3, rc8, Stage 5, Stage 6) + test đột biến của bộ kiểm tra lời giải"
	@echo "  regress   so dấu vân tay hồi quy với v1.0"
	@echo "  clean     xoá target/"
	@echo "Thực nghiệm: python3 scripts/run_scenario.py scenarios/<tên>.toml (xem scenarios/README.md)"

build:
	cargo build --release --locked

test: build
	python3 scripts/test_rc3.py
	python3 scripts/test_rc8.py
	python3 scripts/test_stage5.py
	python3 scripts/test_stage6.py
	python3 scripts/test_rc9_audit.py
	python3 scripts/test_stage7.py
	python3 scripts/stage7_data.py check
	cargo test --locked
	cargo test --release --locked
	target/release/vrp --run dataset/Benchmark/50.20.3_r0.json method=full seed=1 iters=100 out=/tmp/_vrp_test_sol.json > /dev/null
	python3 scripts/test_checker.py dataset/Benchmark/50.20.3_r0.json /tmp/_vrp_test_sol.json

regress:
	regress/run_regress.sh

clean:
	cargo clean
