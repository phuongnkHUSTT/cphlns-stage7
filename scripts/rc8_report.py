#!/usr/bin/env python3
"""rc8: bảng thống kê cơ chế của nhánh bổ sung (đặc tả RC8 v1.2.1, Mục 10 và 12.6) từ một thư mục kết quả.

Dùng:  python3 scripts/rc8_report.py <thư_mục_kết_quả>

Mỗi dòng = một (cấu hình, phương pháp); số liệu cộng trên mọi lần chạy rồi chia đúng mẫu số (ghi trong tên cột). Chỉ để giải
thích cơ chế; không dùng để chọn cấu hình.
"""
import csv
import os
import sys
from collections import defaultdict


def f(r, k):
    try:
        return float(r.get(k) or 0)
    except ValueError:
        return 0.0


def ratio(a, b):
    return f"{a / b:.3f}" if b else "—"


def main(res):
    rows = [r for r in csv.DictReader(open(os.path.join(res, "results.csv"))) if r.get("status") == "ok"]
    groups = defaultdict(list)
    for r in rows:
        groups[(r["config"], r["method"])].append(r)
    S = lambda rs, k: sum(f(r, k) for r in rs)
    out = ["# Thống kê nhánh bổ sung (rc8)", "",
           "| Cấu hình | Lần chạy | Lợi nhuận TB | Vòng TB | Nhánh / vòng | Thời gian nhánh / tìm kiếm | Thời gian / lần gọi (ms) "
           "| Hoàn chỉnh / gọi | Ngõ cụt / gọi | Hết giờ / gọi | Ứng viên | SA nhận / ứng viên | Best mới / gọi |",
           "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for (cfg, m), rs in sorted(groups.items()):
        att = S(rs, "br_attempts")
        to = sum(S(rs, k) for k in ("br_timeout_target", "br_timeout_destroy", "br_timeout_repair", "br_timeout_before_completion",
                                        "br_completion_timeout"))
        out.append(f"| {cfg}/{m} | {len(rs)} | {S(rs, 'profit') / len(rs):.1f} | {S(rs, 'search_iterations') / len(rs):.0f} "
                   f"| {ratio(att, S(rs, 'search_iterations'))} | {ratio(S(rs, 'br_seconds') + S(rs, 'br_seconds_ls'), S(rs, 'search_seconds'))} "
                   f"| {(1e3 * S(rs, 'br_seconds') / att) if att else 0:.2f} | {ratio(S(rs, 'br_completed'), att)} | {ratio(S(rs, 'br_repair_failed'), att)} "
                   f"| {ratio(to, att)} | {S(rs, 'br_candidates'):.0f} | {ratio(S(rs, 'br_accepted'), S(rs, 'br_candidates'))} "
                   f"| {ratio(S(rs, 'br_new_best'), att)} |")
    out += ["", "## Bảo vệ cam kết, mục tiêu, completion", "",
            "| Cấu hình | FC / gọi | FC từ chối / FC | Tới hạn / gọi | Rollback / gọi | Checkpoint / gọi | Độ sâu TB | Độ sâu max "
            "| Mục tiêu bị chặn / gọi | g(j*) TB | Mục tiêu chèn trong lõi / gọi | Giữ mục tiêu / ứng viên | Đơn nhận ở completion / hoàn chỉnh "
            "| completion_failed | Bị gỡ TB (cam kết / mới) |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for (cfg, m), rs in sorted(groups.items()):
        att = S(rs, "br_attempts")
        if not att:
            continue
        ok_destroy = att - S(rs, "br_target_failed") - S(rs, "br_destroy_failed") - S(rs, "br_timeout_target")
        out.append(f"| {cfg}/{m} | {ratio(S(rs, 'br_forward_checks'), att)} | {ratio(S(rs, 'br_forward_rejects'), S(rs, 'br_forward_checks'))} "
                   f"| {ratio(S(rs, 'br_critical_insertions'), att)} | {ratio(S(rs, 'br_rollbacks'), att)} | {ratio(S(rs, 'br_checkpoints_saved'), att)} "
                   f"| {ratio(S(rs, 'br_depth_sum'), S(rs, 'br_checkpoints_saved'))} | {max(f(r, 'br_depth_max') for r in rs):.0f} "
                   f"| {ratio(S(rs, 'br_target_blocked'), att)} | {ratio(S(rs, 'br_target_g_sum'), S(rs, 'br_target_g_n'))} "
                   f"| {ratio(S(rs, 'br_target_inserted_core'), att)} | {ratio(S(rs, 'br_target_kept_candidate'), S(rs, 'br_candidates'))} "
                   f"| {ratio(S(rs, 'br_completion_inserted'), S(rs, 'br_completion_done'))} | {S(rs, 'br_completion_failed'):.0f} "
                   f"| {ratio(S(rs, 'br_removed_commit'), ok_destroy)} / {ratio(S(rs, 'br_removed_new'), ok_destroy)} |")
    out += ["", "## Kinh tế theo ba nhóm (TB mỗi ứng viên; tk = giữ mục tiêu, nt = không giữ)", "",
            "| Cấu hình | Nhóm | n | ΔDoanh thu | ΔChi phí | ΔLợi nhuận | ΔĐơn mới ròng | Đơn mới khác thêm | Đơn mới mất |",
            "|---|---|---|---|---|---|---|---|---|"]
    for (cfg, m), rs in sorted(groups.items()):
        if not S(rs, "br_attempts"):
            continue
        for g in ("cand", "acc", "best"):
            for k in ("tk", "nt"):
                p = f"br_{g}_{k}"
                n = S(rs, f"{p}_n")
                out.append(f"| {cfg}/{m} | {g}/{k} | {n:.0f} | {ratio(S(rs, p + '_drev'), n)} | {ratio(S(rs, p + '_dcost'), n)} "
                           f"| {ratio(S(rs, p + '_dprofit'), n)} | {ratio(S(rs, p + '_new_net'), n)} | {ratio(S(rs, p + '_other_new'), n)} "
                           f"| {ratio(S(rs, p + '_new_lost'), n)} |")
    full = [(c, m, rs) for (c, m), rs in sorted(groups.items()) if m == "full"]
    if full:
        out += ["", "## CP-HLNS: tập gỡ của JCAR (rc8, thiếu ở rc7.1)", "",
                "| Cấu hình | Gọi JCAR | Cỡ Q(S) TB | Bị gỡ TB | Cam kết TB | Đơn mới TB |", "|---|---|---|---|---|---|"]
        for c, m, rs in full:
            d = S(rs, "jcar_destroyed")
            out.append(f"| {c}/{m} | {S(rs, 'jcar'):.0f} | {ratio(S(rs, 'jcar_pool'), S(rs, 'jcar'))} | {ratio(S(rs, 'jcar_removed'), d)} "
                       f"| {ratio(S(rs, 'jcar_removed_commit'), d)} | {ratio(S(rs, 'jcar_removed_new'), d)} |")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
