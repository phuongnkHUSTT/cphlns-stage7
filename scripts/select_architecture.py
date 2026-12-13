#!/usr/bin/env python3
"""rc8: quy tắc chọn kiến trúc định trước (đặc tả RC8 v1.2.1, Mục 12.4), trên kết quả ĐÃ NGHIỆM THU của rc8_stage3 (Standard
seed 1–5, chỉ lấy H đã chọn) và rc8_stage4 (Standard seed 6–10, Short seed 1–10).

Dùng:  python3 scripts/select_architecture.py <H> <kết_quả_rc8_stage3> <kết_quả_rc8_stage4> [tệp_ra.md]

Định nghĩa: P̄_X,k = lợi nhuận trung bình theo seed (1–10) của X trên instance k. P̄_B,k ≤ 0 ở bất kỳ k: "KHÔNG CHỐT KIẾN TRÚC".
d_k = (P̄_A,k − P̄_B,k) / P̄_B,k; Δ(A, B) = trung bình d_k trên 12 instance. Dung sai chung τ = 1e-9 (phân số): thắng d_k > τ,
hoà |d_k| ≤ τ, thua d_k < −τ; "Δ > 0" là Δ > τ; "không thấp hơn" là Δ ≥ −τ.

ALNS-JCAR được chọn khi và chỉ khi:
  Standard: (1) Δ(JCAR, DAOB) > 0 và thắng ≥ 8/12; (2) Δ(JCAR, M5) > 0 và thắng ≥ 8/12; (3) Δ(JCAR, M2) ≥ 0.
  Short:    (4) Δ(JCAR, DAOB) ≥ 0 và Δ(JCAR, M5) ≥ 0.
  và mọi lần chạy đạt checker, 0 vi phạm chính sách, completion_failed = 0, 0 vi phạm bất biến của nhánh.
Không đạt: ALNS-DAOB là phương pháp chính; M5, M2, JCAR chỉ dùng trong ablation. Kết quả tách seed 1–5 / 6–10 được in để tham
khảo, không đổi quyết định. Dung sai overrun kiểm bằng verify_results.py (điều kiện tiên quyết, không lặp lại ở đây).
"""
import csv
import json
import os
import statistics
import sys
from collections import defaultdict

TOL = 1e-9
WIN_MIN = 8


def load(dirs):
    rows = []
    for d in dirs:
        with open(os.path.join(d, "results.csv")) as f:
            rows += list(csv.DictReader(f))
    return rows


def table(rows, labels, seeds, errors):
    prof = defaultdict(dict)
    for r in rows:
        if r["config"] not in labels:
            continue
        if int(r["seed"]) not in seeds:
            continue
        key = (labels[r["config"]], r["instance"])
        if r["seed"] in prof[key]:
            errors.append(f"trùng {r['config']} {r['instance']} s{r['seed']}")
        bad = [f for f in ("policy_violations", "br_completion_failed", "br_invariant_failed", "br_policy_violations",
                           "commitment_violations") if str(r.get(f, "0") or "0") not in ("0", "0.0")]
        if r["status"] != "ok" or str(r.get("check_errors", "0")) not in ("0", "0.0") or bad:
            errors.append(f"{r['config']} {r['instance']} s{r['seed']} chưa đạt (status={r['status']}, {bad})")
        prof[key][r["seed"]] = float(r["profit"])
    return prof


def compare(mean, a, b, insts):
    d = [(mean[(a, i)] - mean[(b, i)]) / mean[(b, i)] for i in insts]
    w = sum(x > TOL for x in d)
    t = sum(abs(x) <= TOL for x in d)
    return statistics.mean(d), w, t, len(d) - w - t


def budget_means(rows, budget, h, seeds, methods, errors):
    labels = {}
    for m in methods:
        if m in ("DAOB", "FULL"):
            labels[f"{m}_{budget}"] = m
        else:
            labels[f"{m}_H{h}_{budget}"] = m
    prof = table(rows, labels, set(seeds), errors)
    insts = sorted({i for _, i in prof})
    if len(insts) != 12:
        errors.append(f"{budget}: cần 12 instance, có {len(insts)}")
    for m in methods:
        for i in insts:
            got = sorted(map(int, prof.get((m, i), {})))
            if got != sorted(seeds):
                errors.append(f"{budget} {m} {i}: seed {got} ≠ {sorted(seeds)}")
    if errors:
        return None, insts
    mean = {(m, i): statistics.mean(prof[(m, i)].values()) for m in methods for i in insts}
    for i in insts:
        for m in methods:
            if mean[(m, i)] <= 0:
                errors.append(f"KHÔNG CHỐT KIẾN TRÚC: lợi nhuận trung bình ≤ 0 ({budget} {m} {i})")
    return mean, insts


def main(h, st3, st4, out=None, verify=True):
    h = int(h)
    if verify:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import rc8_stage
        rc8_stage.require_verified(os.path.join(rc8_stage.OUT, "rc8_stage3.toml"), st3)
        rc8_stage.require_verified(os.path.join(rc8_stage.OUT, "rc8_stage4.toml"), st4)
    rows = load([st3, st4])
    errors = []
    std_methods = ["FULL", "DAOB", "M5", "M2", "M4"]
    short_methods = ["FULL", "DAOB", "M5", "M4"]
    std, insts = budget_means(rows, "std", h, list(range(1, 11)), std_methods, errors)
    short, insts_s = budget_means(rows, "short", h, list(range(1, 11)), short_methods, errors)
    if errors:
        print("\n".join(errors[:80]))
        print(f"LỖI / KHÔNG CHỐT: {len(errors)} vấn đề; không đưa ra quyết định")
        return 1
    c = {}
    c["std_vs_DAOB"] = compare(std, "M4", "DAOB", insts)
    c["std_vs_M5"] = compare(std, "M4", "M5", insts)
    c["std_vs_M2"] = compare(std, "M4", "M2", insts)
    c["short_vs_DAOB"] = compare(short, "M4", "DAOB", insts_s)
    c["short_vs_M5"] = compare(short, "M4", "M5", insts_s)
    cond = [
        ("(1) Standard: Δ(JCAR, DAOB) > 0 và thắng ≥ 8/12", c["std_vs_DAOB"][0] > TOL and c["std_vs_DAOB"][1] >= WIN_MIN),
        ("(2) Standard: Δ(JCAR, M5) > 0 và thắng ≥ 8/12", c["std_vs_M5"][0] > TOL and c["std_vs_M5"][1] >= WIN_MIN),
        ("(3) Standard: Δ(JCAR, M2) ≥ 0", c["std_vs_M2"][0] >= -TOL),
        ("(4) Short: Δ(JCAR, DAOB) ≥ 0 và Δ(JCAR, M5) ≥ 0", c["short_vs_DAOB"][0] >= -TOL and c["short_vs_M5"][0] >= -TOL),
    ]
    chosen = all(ok for _, ok in cond)
    lines = [f"# RC8: quyết định kiến trúc (quy tắc định trước, Mục 12.4), H = {h}", "",
             "Δ = trung bình trên 12 instance của (P̄_A − P̄_B) / P̄_B, P̄ = trung bình seed 1–10. Thắng/hoà/thua với dung sai 1e-9.", "",
             "| So sánh | Δ (%) | Thắng / hoà / thua |", "|---|---|---|"]
    names = {"std_vs_DAOB": "Standard: JCAR vs ALNS-DAOB", "std_vs_M5": "Standard: JCAR vs ALNS-M5", "std_vs_M2": "Standard: JCAR vs ALNS-M2",
             "short_vs_DAOB": "Short: JCAR vs ALNS-DAOB", "short_vs_M5": "Short: JCAR vs ALNS-M5"}
    for k, (d, w, t, l) in c.items():
        lines.append(f"| {names[k]} | {100 * d:+.4f} | {w} / {t} / {l} |")
    lines += ["", "| Điều kiện | Kết quả |", "|---|---|"] + [f"| {n} | {'ĐẠT' if ok else 'KHÔNG ĐẠT'} |" for n, ok in cond]
    lines += ["", ("**Quyết định: ALNS-JCAR là phương pháp chính.**" if chosen else
                   "**Quyết định: ALNS-DAOB là phương pháp chính** (ALNS-JCAR không đạt điều kiện); ALNS-M5, ALNS-M2, ALNS-JCAR chỉ dùng "
                   "trong ablation / phân tích cơ chế. Không tinh chỉnh thêm.")]
    # tham khảo: tách seed 1–5 và 6–10 (Standard), không đổi quyết định
    ref = []
    for seeds, tag in ((range(1, 6), "seed 1–5"), (range(6, 11), "seed 6–10")):
        e2 = []
        m2, i2 = budget_means(rows, "std", h, list(seeds), std_methods, e2)
        if m2 is None:
            continue
        for b in ("DAOB", "M5", "M2"):
            d, w, t, l = compare(m2, "M4", b, i2)
            ref.append(f"| {tag} | JCAR vs {b} | {100 * d:+.4f} | {w} / {t} / {l} |")
    if ref:
        lines += ["", "Tham khảo (không đổi quyết định; seed 6–10 không dùng để hiệu chỉnh nhưng có tham gia quyết định):", "",
                  "| Seed | So sánh | Δ (%) | Thắng / hoà / thua |", "|---|---|---|---|"] + ref
    text = "\n".join(lines) + "\n"
    print(text)
    if out:
        open(out, "w").write(text)
        json.dump({"H": h, "chosen": "ALNS-JCAR" if chosen else "ALNS-DAOB", "conditions": {n: ok for n, ok in cond},
                   "comparisons": {k: {"delta": v[0], "win": v[1], "tie": v[2], "loss": v[3]} for k, v in c.items()}},
                  open(os.path.splitext(out)[0] + ".json", "w"), ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    if len(sys.argv) not in (4, 5):
        print(__doc__)
        sys.exit(2)
    sys.exit(main(*sys.argv[1:]))
