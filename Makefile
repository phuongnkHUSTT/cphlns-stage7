.PHONY: help build test clean dataset experiments

default: build

help:
	@echo "Mã nguồn"
	@echo "  build          biên dịch bản release"
	@echo "  test           chạy toàn bộ test"
	@echo "  clean          xoá target/ của cargo"
	@echo ""
	@echo "Dữ liệu và thực nghiệm"
	@echo "  dataset        sinh lại dataset/Calibration + dataset/Benchmark từ bộ nguồn"
	@echo "  experiments    chạy giao thức thực nghiệm"

build:
	cargo build --release

test:
	cargo test --release

clean:
	cargo clean

dataset:
	cargo run --release -- --gen-calibration benchreps=30

experiments:
	python3 scripts/run_experiments.py
