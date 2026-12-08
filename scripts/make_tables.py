#!/usr/bin/env python3
# Created by Nguyễn Tùng Dương on 16/09/2026.
"""Tính lại mọi bảng từ experiments/*.csv và ghi các mảnh LaTeX (thân bảng + macro số liệu)
vào experiments/tex/ và thesis/so_lieu/.

Vị trí trong luồng số liệu (docs/CODE_GUIDE.md, mục 7.1): `make experiments` → experiments/*.csv → tệp này (`make tables`)
→ macro như `\\GammaStar` → `make thesis`. Luận văn không gõ tay con số nào; mọi số đi qua đây.

Cách đọc tệp: mỗi phần bên dưới ứng với một CSV (pilot, nhiễu, Bảng 1–4, độ nhạy, H) và vừa ghi thân bảng
(`write`) vừa đăng ký macro (`macro`). Cuối tệp là kiểm bất biến (dừng nếu CSV có vi phạm) và ghi so_lieu.tex.

Chế độ `--pick`: chỉ in các giá trị đã chọn dạng `TÊN=giá_trị` cho run_experiments.py, không ghi tệp nào.

Các phần của đợt sửa Stage 4 (lộ trình docs/pipeline/stage3/quyet_dinh_bien_tap.md) có nhãn REV-x ở tiêu đề: phép kiểm chính cho
JCAR (REV-1), lặp lại Bảng 4 (REV-2), bộ đếm hoạt động (REV-3, REV-12, REV-17), độ bất định của bước chọn (REV-4), điểm vận
hành thay thế (REV-5), giá của tính động (REV-6), ablation (REV-10), H theo tổng ngân sách (REV-11), phân phối (REV-13).

Chạy: python3 scripts/make_tables.py [--pick]   (cần numpy và scipy)
"""
import csv
import math
import re
import glob
import os
import statistics
import sys
from collections import Counter, defaultdict

import numpy as np
from scipy.stats import binomtest, spearmanr, ttest_1samp, wilcoxon
from scipy.stats import t as t_dist

# -----------------------------------------------------------------------------
# Cấu hình và hàm phụ trợ: đường dẫn, đọc CSV, MeanRPD, định dạng số kiểu Việt, ghi tệp, đặt tên macro
# -----------------------------------------------------------------------------

# --pick in các giá trị đã chọn dạng gán biến shell và không ghi gì; run_experiments.py đọc đầu ra này.
PICK = "--pick" in sys.argv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXP = os.path.join(ROOT, "experiments")
OUT = os.path.join(EXP, "tex")
# Bản sao trong cây luận văn để luận văn tự biên dịch được, không cần trỏ ra ngoài.
MIRRORS = [os.path.join(ROOT, "thesis", "so_lieu")]
for d in [OUT, *MIRRORS]:
    os.makedirs(d, exist_ok=True)

# Nhãn phương pháp đúng như cột `config` của table4*.csv (`Method::label` trong src/cphlns/mod.rs),
# và chín instance của bộ kiểm thử chia theo nhóm cỡ (khớp `size_group` trong src/experiment.rs).
METHODS = ["Greedy-PAR", "CP-HLNS-Std", "Full CP-HLNS"]
GROUPS = {"Small": ["10.10.1", "10.20.3", "12.5.2"], "Medium": ["20.10.2", "50.10.1", "50.20.3"],
          "Large": ["100.10.2", "100.20.1", "100.30.4"]}


def load(name):
    """Đọc experiments/<name>.csv thành danh sách dict; trả về danh sách rỗng nếu chưa có tệp (bảng chưa chạy)."""
    path = os.path.join(EXP, f"{name}.csv")
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return list(csv.DictReader(f))


def mean_profit(rows):
    """`P̄_{c,s}`: lợi nhuận trung bình theo (cấu hình, instance) trên mọi lần chạy."""
    acc = defaultdict(list)
    for r in rows:
        acc[(r["config"], r["instance"])].append(float(r["profit"]))
    return {k: sum(v) / len(v) for k, v in acc.items()}


def rpd_table(rows):
    """`MeanRPD` theo cấu hình, RPD theo (cấu hình, instance), và `P̄` theo (cấu hình, instance).

    Cùng công thức với `mean_rpd` trong src/experiment.rs (docs/CODE_GUIDE.md, mục 7.3): mốc `P^best_s` là cấu hình tốt nhất
    trong chính các dòng được đưa vào, mẫu số `max{1, P^best_s}`.
    """
    mean = mean_profit(rows)
    insts = sorted({s for _, s in mean})
    cfgs = sorted({c for c, _ in mean})
    best = {s: max(mean[(c, s)] for c in cfgs if (c, s) in mean) for s in insts}
    detail = {(c, s): 100 * (best[s] - mean[(c, s)]) / max(1.0, best[s]) for (c, s) in mean}
    meanrpd = {c: sum(detail[(c, s)] for s in insts if (c, s) in detail) / len(insts) for c in cfgs}
    return meanrpd, detail, mean


def vn(x, nd=3):
    """Định dạng số kiểu Việt cho LaTeX: dấu phẩy thập phân (`{,}`), `\\,` ngăn cách hàng nghìn; NaN in thành `---`."""
    if x != x:
        return "---"
    if round(x, nd) == 0:  # tránh "-0{,}00" khi một hiệu âm rất nhỏ làm tròn về không
        x = 0.0
    s = f"{x:,.{nd}f}".replace(",", "\u0001").replace(".", "{,}").replace("\u0001", "\\,")
    return s


def write(name, text):
    """Ghi một mảnh LaTeX vào experiments/tex/ và mọi bản sao; không làm gì ở chế độ `--pick`."""
    if PICK:
        return
    for d in [OUT, *MIRRORS]:
        with open(os.path.join(d, name), "w") as f:
            f.write(text)


# Mọi macro số liệu gom ở đây, cuối tệp ghi một lần ra so_lieu.tex (khoá → `\newcommand`).
macros = {}


DIGIT_WORDS = {"0": "Zero", "1": "One", "2": "Two", "3": "Three", "4": "Four",
               "5": "Five", "6": "Six", "7": "Seven", "8": "Eight", "9": "Nine"}


def macro(key, value):
    """Đăng ký một macro số liệu; giá trị đã được định dạng sẵn (thường qua `vn`)."""
    macros[key] = value


def so_voi_dung_sai(x):
    """So một khoảng cách (≥ 0) với dung sai chọn, cùng quy ước với vùng gần hoà `≤ min + TOL`."""
    return "lớn hơn" if x > TOL else "không vượt quá"


def vi_tri(v, grid):
    """Vị trí của giá trị được chọn trong lưới của nó (để câu "nằm ở biên" có macro đi kèm)."""
    if v == min(grid):
        return "nằm ở biên dưới của lưới"
    if v == max(grid):
        return "nằm ở biên trên của lưới"
    return "nằm trong lưới"


# Chỉ báo "giá trị chọn nằm ở biên lưới" cho từng tham số (`\GammaStarOBien`, …), gom lại ở cuối thành
# `\ThamSoOBienList`/`\ThamSoOBienSo`; thứ tự theo chuỗi Bảng 1 → 3.
o_bien = {}


def bien(key, ten, v, grid):
    """Đăng ký `\\<key>OBien` ("có"/"không") và ghi nhớ tham số `ten` (LaTeX) nếu `v` nằm ở một đầu của `grid`."""
    at_edge = v in (min(grid), max(grid))
    macro(f"{key}OBien", "có" if at_edge else "không")
    o_bien[key] = (ten, at_edge)


def tex_name(key):
    """Tên macro LaTeX không được chứa chữ số: đánh vần từng chữ số (05 -> ZeroFive)."""
    return re.sub(r"\d", lambda m: DIGIT_WORDS[m.group()], key)


def load_from(folder, name):
    """Đọc experiments/<folder>/<name>.csv (lần chạy cũ đã lưu lại); danh sách rỗng nếu không có."""
    path = os.path.join(EXP, folder, f"{name}.csv")
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return list(csv.DictReader(f))


def vp(p):
    """Giá trị p kiểu Việt: 3 chữ số thập phân, dưới 0,001 in thành `<0{,}001`; NaN (không xác định) in `---`."""
    if p != p:
        return "---"
    return "$<$0{,}001" if p < 0.001 else vn(p, 3)


# -----------------------------------------------------------------------------
# So sánh theo cặp hai phương pháp (REV-1): hiệu tương đối theo cặp, đơn vị suy rộng là instance
# -----------------------------------------------------------------------------
# Phép kiểm chính khai báo trước ở luận văn Mục `sec:kiem_dinh_chinh` (REV-1, quyết định biên tập D8), cài đặt đúng như khai báo:
# - đại lượng: Δ_{s,r} = 100·(P_A − P_B)/P_B trên mỗi cặp (instance s, hiện thực hoá r, cùng hạt giống); mẫu số chặn dưới bởi 1
#   như RPD (`max{1, P_B}`), chỉ có tác dụng nếu P_B < 1, điều không xảy ra trên bộ kiểm thử;
# - đơn vị suy rộng là instance: kiểm định t một mẫu, hai phía, trên các trung bình Δ̄_s, mức 0,05 (`P`);
# - hiệu trung bình (`Hieu`) kèm CI 95 % bootstrap phân tầng hai tầng: rút lại instance (có hoàn lại), rồi rút lại hiện thực
#   hoá độc lập cho từng instance được rút (mỗi lần rút trùng một instance có mẫu hiện thực hoá riêng); CI phân vị (`CiDuoi`,
#   `CiTren`, `CiChuaKhong`). Hạt giống cố định `PAIRED_SEED`. (Đến cfed414, mã dùng chung một mẫu hiện thực hoá cho các lần rút
#   trùng của cùng một instance, khác với mô tả; sửa ở Stage 4.5 để khớp mô tả, công bố ở cuối Mục `sec:kiem_dinh_chinh`
#   (Ch5); hệ quả của việc sửa được đếm bằng `cluster_cu` và macro `SuaBoot…`, xem `ghi_ci`.)
# - tập chính là các instance Medium + Large; nhóm Small báo cáo riêng ("không làm hại"); cả 9 instance là phân tích phụ.
# Phân tích phụ (không dùng để kết luận): CI theo t (`TCiDuoi`, `TCiTren`), CI bootstrap chỉ rút lại hiện thực hoá với instance
# cố định (`BootDuoi`, `BootTren`), số thắng / hoà / thua trên mọi cặp, sign test và Wilcoxon gộp.
PAIRED_B = 10000
PAIRED_SEED = 20261016
# Ba tập instance của phép kiểm: tập chính (Medium + Large), cả bộ kiểm thử, nhóm Small.
# Thứ tự cũng là thứ tự in: tập chính trước. `None` là mọi instance có trong dữ liệu.
SETS = {"VuaLon": GROUPS["Medium"] + GROUPS["Large"], "TatCa": None, "Nho": GROUPS["Small"]}


def paired_rel(rows, a, b):
    """{instance: [Δ_{s,r}]} với Δ = 100·(P_a − P_b)/max{1, P_b}, ghép cặp theo (hiện thực hoá, hạt giống); `rows` có thể gộp từ
    nhiều CSV (mọi CSV của bộ kiểm thử dùng cùng cặp (hiện thực hoá r, hạt giống 1000 + 7919·r))."""
    by = defaultdict(dict)
    for r in rows:
        by[(r["instance"], r["config"])][(r["realisation"], r["seed"])] = float(r["profit"])
    out = {}
    for s in sorted({r["instance"] for r in rows}, key=lambda s: [int(x) for x in s.split("/")[-1].split(".")]):
        pa, pb = by.get((s, a)), by.get((s, b))
        if pa and pb:
            keys = sorted(set(pa) & set(pb))
            out[s] = [100 * (pa[k] - pb[k]) / max(1.0, pb[k]) for k in keys]
    return out


def cluster_cu(d):
    """Bootstrap hai tầng CÀI SAI đến cfed414 (chỉ dùng để đếm hệ quả của việc sửa, không dùng cho số liệu báo cáo): các lần
    rút trùng của cùng một instance dùng chung một mẫu hiện thực hoá. Cùng hạt giống và cùng thứ tự rút như mã cũ."""
    n = len(d)
    if not n:
        return float("nan"), float("nan")
    rng = np.random.default_rng(PAIRED_SEED)
    boot = np.array([np.array(v)[rng.integers(0, len(v), size=(PAIRED_B, len(v)))].mean(axis=1) for v in d.values()])
    pick = rng.integers(0, n, size=(PAIRED_B, n))
    cluster = boot[pick, np.arange(PAIRED_B)[:, None]].mean(axis=1)
    return float(np.percentile(cluster, 2.5)), float(np.percentile(cluster, 97.5))


# CI hai tầng đã báo cáo (macro `CiDuoi`/`CiTren`), khoá theo giá trị (lo, hi, lo cũ, hi cũ) để một phép tính in dưới nhiều tên
# (ví dụ `JcarChinh` và `JcarVuaLon`, mức chuẩn ở mỗi nhóm độ nhạy) chỉ đếm một lần; giá trị là các tên macro.
ci_bao_cao = {}


def ghi_ci(name, res):
    """Ghi lại một CI hai tầng đã in dưới tiền tố `name` để so bản sửa với bản cài sai (`SuaBoot…`)."""
    ci_bao_cao.setdefault((res["lo"], res["hi"], res["lo_cu"], res["hi_cu"]), []).append(name)


def paired_test(d, stems=None):
    """Phép kiểm chính và các phân tích phụ trên `d` = {instance: [Δ]} (chỉ các instance có tên gốc trong `stems`, nếu có)."""
    d = {s: v for s, v in d.items() if stems is None or s.split("/")[-1] in stems}
    means = np.array([statistics.mean(v) for v in d.values()])
    n = len(means)
    est = float(means.mean()) if n else float("nan")
    t_lo = t_hi = p = float("nan")
    if n > 1 and means.std(ddof=1) > 0:
        se = means.std(ddof=1) / math.sqrt(n)
        q = t_dist.ppf(0.975, n - 1)
        t_lo, t_hi, p = est - q * se, est + q * se, float(ttest_1samp(means, 0.0).pvalue)
    elif n:  # mọi instance cùng một hiệu (thường là hoà toàn bộ): CI suy biến về một điểm
        t_lo = t_hi = est
        p = 1.0 if abs(est) < 1e-12 else float("nan")
    rng = np.random.default_rng(PAIRED_SEED)
    boot = []  # (B,) trung bình của từng instance trên các mẫu rút lại hiện thực hoá
    for v in d.values():
        v = np.array(v)
        boot.append(v[rng.integers(0, len(v), size=(PAIRED_B, len(v)))].mean(axis=1))
    boot = np.array(boot)
    strat = boot.mean(axis=0)
    # Bootstrap hai tầng (CI khai báo): mỗi mẫu rút lại n instance có hoàn lại; với MỖI instance được rút (kể cả các lần rút
    # trùng nhau), rút lại hiện thực hoá của nó một cách độc lập. Không dùng lại `boot` (một lần rút cho mỗi instance khác nhau),
    # vì như vậy các lần rút trùng của cùng một instance dùng chung một mẫu hiện thực hoá.
    pick = rng.integers(0, n, size=(PAIRED_B, n))
    vals = [np.array(v) for v in d.values()]
    cluster = np.zeros(PAIRED_B)
    for j in range(n):
        col = np.empty(PAIRED_B)
        for i, v in enumerate(vals):
            m = pick[:, j] == i
            k = int(m.sum())
            if k:
                col[m] = v[rng.integers(0, len(v), size=(k, len(v)))].mean(axis=1)
        cluster += col
    cluster = cluster / n if n else np.full(PAIRED_B, float("nan"))
    lo_cu, hi_cu = cluster_cu(d)
    pooled = [x for v in d.values() for x in v]
    w, tie, l = sum(x > 1e-9 for x in pooled), sum(abs(x) <= 1e-9 for x in pooled), sum(x < -1e-9 for x in pooled)
    return dict(est=est, p=p, n=n, lo_cu=lo_cu, hi_cu=hi_cu, pairs=len(pooled), w=w, t=tie, l=l, means=dict(zip(d, means)), t_lo=t_lo, t_hi=t_hi,
                lo=float(np.percentile(cluster, 2.5)), hi=float(np.percentile(cluster, 97.5)),  # CI khai báo: bootstrap hai tầng
                boot_lo=float(np.percentile(strat, 2.5)), boot_hi=float(np.percentile(strat, 97.5)),
                sign_p=binomtest(w, w + l).pvalue if w + l else 1.0,
                wilcoxon_p=wilcoxon(pooled, zero_method="zsplit").pvalue if w + l else 1.0)


def paired_macros(prefix, res):
    """Macro của một phép so sánh theo cặp: `<prefix>Hieu` (Δ̄ %, trung bình các instance), `CiDuoi`/`CiTren` (CI 95 % khai báo:
    bootstrap hai tầng), `CiChuaKhong` ("chứa"/"không chứa" 0), `P` (t một mẫu hai phía), `TCiDuoi`/`TCiTren` (CI theo t),
    `BootDuoi`/`BootTren` (bootstrap chỉ trong instance), `SoInst`, `SoCap`, `Thang`/`Hoa`/`Thua` (trên mọi cặp), `SignP`,
    `WilcoxonP` (gộp)."""
    ghi_ci(prefix, res)
    macro(f"{prefix}Hieu", vn(res["est"], 2))
    macro(f"{prefix}CiDuoi", vn_ci(res["lo"], 2))
    macro(f"{prefix}CiTren", vn_ci(res["hi"], 2))
    macro(f"{prefix}P", vp(res["p"]))
    macro(f"{prefix}CiChuaKhong", "chứa" if res["lo"] <= 0 <= res["hi"] else "không chứa")
    macro(f"{prefix}TCiDuoi", vn(res["t_lo"], 2))
    macro(f"{prefix}TCiTren", vn(res["t_hi"], 2))
    macro(f"{prefix}BootDuoi", vn(res["boot_lo"], 2))
    macro(f"{prefix}BootTren", vn(res["boot_hi"], 2))
    macro(f"{prefix}SoInst", str(res["n"]))
    macro(f"{prefix}SoCap", str(res["pairs"]))
    macro(f"{prefix}Thang", str(res["w"]))
    macro(f"{prefix}Hoa", str(res["t"]))
    macro(f"{prefix}Thua", str(res["l"]))
    macro(f"{prefix}SignP", vp(res["sign_p"]))
    macro(f"{prefix}WilcoxonP", vp(res["wilcoxon_p"]))


def ci_text(res):
    """`Δ̄ [lo; hi]` cho ô bảng (chế độ toán để dấu trừ hiển thị đúng)."""
    return f"${vn(res['est'], 2)}$ {ci_br(res['lo'], res['hi'])}"


def vn_ci(x, nd=2):
    """Cận của một CI: như `vn`, nhưng cận khác 0 mà làm tròn về 0 thì in thêm một chữ số (để dấu của nó hiện ra, ví dụ
    `-0{,}003` thay vì `0{,}00`); cận đúng bằng 0 vẫn in `0{,}00`."""
    if x == x and x != 0 and round(x, nd) == 0:
        return vn(x, nd + 1)
    return vn(x, nd)


def ci_br(lo, hi, nd=2):
    """Khoảng `[lo; hi]` trong chế độ toán."""
    return f"$[{vn_ci(lo, nd)};\\ {vn_ci(hi, nd)}]$"


def mth(x, nd=3):
    """Một số trong chế độ toán (dấu trừ hiển thị đúng)."""
    return f"${vn(x, nd)}$"


# -----------------------------------------------------------------------------
# Pilot: `N_ref` và `α` đề xuất, cùng các con số giải thích vì sao lưới α của Bảng 3 được chọn như vậy
# -----------------------------------------------------------------------------
# Lưới α của Bảng 3: lưới đặc tả 0,99–0,9995, mở rộng xuống 0,95 và 0,97 trong giao thức hiện hành (lệch có ghi chú so với
# Experiment.pdf, vì lần chạy trước cho α* ở biên dưới 0,99). Bảng 3 đọc lưới từ chính CSV; hằng này chỉ dùng cho pilot.
SPEC_ALPHAS = [0.990, 0.995, 0.999, 0.9995]
ALPHAS = [0.95, 0.97, *SPEC_ALPHAS]
pilot = load("pilot")
if pilot:
    per_epoch = sorted(int(r["iterations"]) / int(r["epochs"]) for r in pilot if int(r["epochs"]) > 0)
    # Experiment.pdf: N_ref là số bước lặp trung bình trong một epoch (gộp, như `n_ref` trong experiment.rs).
    n_ref = sum(int(r["iterations"]) for r in pilot) / sum(int(r["epochs"]) for r in pilot)
    alpha_pilot = 0.01 ** (1 / n_ref)
    macro("NrefVal", vn(n_ref, 1))
    macro("NrefMin", vn(min(per_epoch), 0))
    macro("NrefMax", vn(max(per_epoch), 0))
    macro("AlphaPilot", vn(alpha_pilot, 6))
    macro("AlphaPilotRaw", f"{alpha_pilot:.6f}")

    # Điểm lưới Bảng 3 (lưới mở rộng, xem ALPHAS bên dưới) gần α̂ nhất (so theo nhiệt độ còn lại sau N_ref bước, tức theo
    # log, không theo hiệu α)
    grid = ALPHAS
    nearest = min(grid, key=lambda a: abs(n_ref * math.log(a) - math.log(0.01)))
    macro("AlphaGanNhat", vn(nearest, 4))
    for a in grid:  # phần trăm θ_0 còn lại sau N_ref bước, và số bước để còn 1 %
        key = str(a).replace(".", "")
        macro(f"NhietDoConLai{key}", vn(100 * a ** n_ref, 1))
        macro(f"BuocMotPhanTram{key}", vn(math.log(0.01) / math.log(a), 0))
    macro("AlphaGanNhatRaw", f"{nearest}")

# -----------------------------------------------------------------------------
# Mô tả bộ hiệu chỉnh: đọc thẳng từ dataset/Calibration (không từ CSV), trung bình trên mười hiện thực hoá
# -----------------------------------------------------------------------------
import json
calib_dir = os.path.join(ROOT, "dataset", "Calibration")
if os.path.isdir(calib_dir):
    lines, statics = [], []
    for i in range(1, 6):
        files = sorted(glob.glob(os.path.join(calib_dir, f"X{i}_r*.json")))
        if not files:
            continue
        data = [json.load(open(f)) for f in files]
        # Cột của một yêu cầu: [x, y, q_i, drone được, t^rel, e_i, ℓ_i', v_i, s_i]. Số yêu cầu, T, tỉ lệ drone và
        # đội xe giống nhau giữa các hiện thực hoá nên đọc từ tệp đầu; max t^rel/T và tỉ lệ tĩnh lấy trung bình.
        d0 = data[0]
        T = d0["close"]
        n = len(d0["requests"])
        max_rel = statistics.mean(max(r[4] for r in d["requests"]) / d["close"] for d in data)
        static = statistics.mean(sum(r[4] == 0 for r in d["requests"]) / len(d["requests"]) for d in data)
        drone = sum(r[3] == 1 for r in d0["requests"]) / n
        statics.append(100 * static)
        lines.append(f"$X_{i}$ & {n} & {vn(T, 0)} & {vn(max_rel, 2)} & {vn(100 * static, 1)} & {vn(100 * drone, 0)} & {d0['truck_num']} / {d0['drone_num']}\\\\")
    write("bo_hieu_chinh.tex", "\n".join(lines) + "\n")
    if statics:  # khoảng tỉ lệ đơn tĩnh, được trích trong đoạn văn cạnh bảng
        macro("TiLeTinhMin", vn(min(statics), 1))
        macro("TiLeTinhMax", vn(max(statics), 1))

# -----------------------------------------------------------------------------
# Nhiễu lặp lại và dung sai gần hoà: TOL = max{0,10; nhiễu đo được}, dùng khi chọn tham số ở Bảng 1–2
# -----------------------------------------------------------------------------
# Experiment.pdf gợi ý 0,05–0,10 điểm; cùng một cấu hình chạy lặp lại (cùng hạt giống) vẫn khác nhau chỉ vì ngân sách
# tính theo đồng hồ, nên một chênh lệch nhỏ hơn mức nhiễu đó cũng không phải bằng chứng.
# noise.csv có K lần lặp `rep1…repK` của cấu hình tâm. Với mỗi cặp lần lặp i < j, thống kê là |MeanRPD_i − MeanRPD_j|, tính
# đúng như khi so hai ô của Bảng 1 (MeanRPD trên riêng hai lần lặp đó). Nhiễu dùng để chọn là phân vị 95 % của thống kê này
# trên C(K, 2) cặp: phân phối của nó lệch hẳn (đa số cặp gần 0, thỉnh thoảng một lần chạy lệch kéo cả cặp lên), nên trung
# bình đánh giá thấp còn giá trị lớn nhất phụ thuộc một biến cố hiếm; phân vị 95 % là ngưỡng mà hai cấu hình giống hệt
# chỉ vượt qua trong khoảng 5 % trường hợp.
SPEC_TOL = 0.10  # cận trên dải dung sai Experiment.pdf gợi ý; chỉ dùng để nêu lựa chọn "theo đúng đặc tả" ở Bảng 1
TOL = SPEC_TOL
noise = load("noise")
if noise:
    reps = sorted({r["config"] for r in noise}, key=lambda c: int(c[3:]))
    by_rep = defaultdict(list)
    for r in noise:
        by_rep[r["config"]].append(r)
    pair_d = []
    for i, a in enumerate(reps):
        for b in reps[i + 1:]:
            mr, _, _ = rpd_table(by_rep[a] + by_rep[b])
            pair_d.append(abs(mr[a] - mr[b]))
    q95 = statistics.quantiles(pair_d, n=20, method="inclusive")[18] if len(pair_d) > 1 else pair_d[0]
    TOL = max(TOL, q95)
    macro("NhieuLapLai", vn(statistics.mean(pair_d)))  # trung bình |ΔMeanRPD| trên các cặp lần lặp
    macro("NhieuLapLaiTrungVi", vn(statistics.median(pair_d)))
    macro("NhieuLapLaiPhanVi95", vn(q95))
    macro("NhieuLapLaiPhanVi95Raw", f"{q95:.3f}")
    macro("NhieuLapLaiMax", vn(max(pair_d)))
    # phân vị 95 % so với giá trị lớn nhất (câu "nhiều cặp cùng đạt giá trị lớn nhất nên phân vị trùng với giá trị lớn nhất")
    macro("NhieuLapLaiPhanViSoVoiMax", "trùng với" if abs(q95 - max(pair_d)) < 5e-4 else "nhỏ hơn")
    # câu "dung sai thu được … khoảng 0,05–0,10 mà tài liệu gợi ý": TOL = max{0,10; P95} nên chỉ có hai trường hợp
    macro("DungSaiChonSoVoiGoiY", "lớn hơn" if TOL > SPEC_TOL + 1e-12 else "bằng cận trên của")
    macro("NhieuSoLanLap", str(len(reps)))
    macro("NhieuSoCapLanLap", str(len(pair_d)))
    # Ở mức từng lần chạy: mỗi (instance, hiện thực hoá) có K lợi nhuận; đếm các cặp (ô, i < j) cho lợi nhuận khác nhau,
    # và số ô mà K lần lặp không trùng nhau hoàn toàn.
    cells = defaultdict(dict)
    for r in noise:
        cells[(r["instance"], r["realisation"])][r["config"]] = float(r["profit"])
    run_pairs, diff_pairs, diff_cells = 0, 0, 0
    for v in cells.values():
        ps = [v[c] for c in reps if c in v]
        d = sum(1 for i in range(len(ps)) for j in range(i + 1, len(ps)) if abs(ps[i] - ps[j]) > 1e-6)
        run_pairs += len(ps) * (len(ps) - 1) // 2
        diff_pairs += d
        diff_cells += d > 0
    macro("NhieuSoCap", vn(run_pairs, 0))
    macro("NhieuLanKhac", vn(diff_pairs, 0))
    macro("NhieuTiLeCapKhac", vn(100 * diff_pairs / max(1, run_pairs), 1))
    macro("NhieuSoO", str(len(cells)))
    macro("NhieuOKhac", str(diff_cells))
macro("DungSaiChon", vn(TOL))
macro("DungSaiChonRaw", f"{TOL:.3f}")

# -----------------------------------------------------------------------------
# Bảng 1: γ × n_JCAR → γ* (theo trung bình hàng) và n*_JCAR (theo trung bình cột)
# -----------------------------------------------------------------------------
# Lưới γ của Bảng 1 lấy từ chính CSV: lưới đặc tả 0,05–0,20, mở rộng tới 0,35 trong giao thức hiện hành (lệch có ghi chú so
# với Experiment.pdf). `GammaStarLuoiDacTa` là γ* mà bước chọn cho ra nếu chỉ xét lưới đặc tả (MeanRPD tính lại trên riêng
# các cấu hình ấy), để luận văn nêu được tác động của việc mở rộng lưới.
SPEC_GAMMAS = [0.05, 0.10, 0.15, 0.20]


def pick_table1(rows, tol=None):
    """MeanRPD theo ô, trung bình hàng/cột và lựa chọn (γ*, n*_JCAR) theo quy tắc dung sai trên các dòng `rows`.

    `tol` mặc định là dung sai chọn TOL; truyền giá trị khác để quét độ bền của lựa chọn theo dung sai."""
    tol = TOL if tol is None else tol
    meanrpd, _, _ = rpd_table(rows)
    gammas = sorted({round(float(r["gamma"]), 2) for r in rows})
    njs = [9, 18, 27]
    cell = lambda g, n: meanrpd[f"g{g:.2f}_j{n}"]
    rowm = {g: sum(cell(g, n) for n in njs) / len(njs) for g in gammas}
    colm = {n: sum(cell(g, n) for g in gammas) / len(gammas) for n in njs}
    # Trong vùng gần hoà (≤ min + TOL): γ nhỏ nhất, n_JCAR lớn nhất. Khoá sắp xếp đặt "nằm trong vùng" lên trước.
    best_g = min(rowm, key=lambda g: (rowm[g] > min(rowm.values()) + tol, g))
    best_n = max(njs, key=lambda n: (colm[n] <= min(colm.values()) + tol, n))
    return gammas, njs, cell, rowm, colm, best_g, best_n


t1 = load("table1")
if t1:
    gammas, njs, cell, rowm, colm, best_g, best_n = pick_table1(t1)
    macro("GammaArgmin", vn(min(rowm, key=rowm.get), 2))
    macro("NjcarArgmin", str(min(colm, key=colm.get)))
    spec_rows = [r for r in t1 if round(float(r["gamma"]), 2) in SPEC_GAMMAS]
    if spec_rows and len(gammas) > len(SPEC_GAMMAS):
        *_, g_spec, n_spec = pick_table1(spec_rows)
        macro("GammaStarLuoiDacTa", vn(g_spec, 2))
        macro("GammaStarLuoiDacTaViTri", vi_tri(g_spec, SPEC_GAMMAS))
        macro("NjcarStarLuoiDacTa", str(n_spec))
        # Theo đúng cả lưới lẫn dung sai của đặc tả (cận trên 0,10 của dải 0,05–0,10 gợi ý), thay cho dung sai đo được TOL.
        _, nj_s, _, _, colm_s, g_full, n_full = pick_table1(spec_rows, SPEC_TOL)
        macro("GammaStarDacTaDayDu", vn(g_full, 2))
        macro("NjcarStarDacTaDayDu", str(n_full))
        macro("NjcarDacTaDayDuSoMucTrongDungSai", str(sum(colm_s[n] <= min(colm_s.values()) + SPEC_TOL for n in nj_s)))
        macro("DungSaiDacTa", vn(SPEC_TOL, 2))
    macro("LuoiGamma", "; ".join(vn(g, 2) for g in gammas))
    macro("LuoiGammaMax", vn(max(gammas), 2))
    macro("BangMotSoCauHinh", str(len(gammas) * len(njs)))
    macro("GammaStarViTri", vi_tri(best_g, gammas))
    # REV-15 (PL-3): mệnh đề "γ* nằm trong lưới mở rộng chứ không bị biên chặn cụt" chỉ đúng khi γ* không ở biên.
    if vi_tri(best_g, gammas) == "nằm trong lưới":
        macro("GammaStarBienCau", "vì $\\LuoiGammaMax$ đã xấu đi nên $\\gamma^*$ nằm trong lưới mở rộng chứ không bị biên của lưới chặn cụt")
    else:
        macro("GammaStarBienCau", f"$\\gamma^*$ {vi_tri(best_g, gammas)} mở rộng, nên chưa loại trừ được khả năng tối ưu nằm ngoài lưới")
    macro("NjcarStarViTri", vi_tri(best_n, njs))
    bien("GammaStar", "$\\gamma^*$", best_g, gammas)
    bien("NjcarStar", "$n^*_{\\mathrm{JCAR}}$", best_n, njs)
    # Thân bảng: in đậm hàng của γ* và ô trung bình cột của n*_JCAR; kẻ ngang ngăn lưới đặc tả với phần mở rộng.
    lines = []
    first_extra = min((g for g in gammas if g > max(SPEC_GAMMAS)), default=None)
    for g in gammas:
        if g == first_extra and lines:
            lines.append("\\midrule")
        bold = g == best_g
        lab = f"\\textbf{{{vn(g, 2)}}}" if bold else vn(g, 2)
        cells = " & ".join(vn(cell(g, n)) for n in njs)
        rm = f"\\textbf{{{vn(rowm[g])}}}" if bold else vn(rowm[g])
        lines.append(f"{lab} & {cells} & {rm}\\\\")
    lines.append("\\midrule")
    cols = " & ".join((f"\\textbf{{{vn(colm[n])}}}" if n == best_n else vn(colm[n])) for n in njs)
    lines.append(f"Mean theo $n_{{\\mathrm{{JCAR}}}}$ & {cols} & \\\\")
    write("bang1.tex", "\n".join(lines) + "\n")
    macro("GammaStar", vn(best_g, 2))
    macro("GammaStarRaw", f"{best_g:.2f}")
    macro("NjcarStar", str(best_n))
    spread_nj = max(colm.values()) - min(colm.values())
    macro("BangMotSpreadNjcar", vn(spread_nj))
    macro("BangMotSpreadNjcarRaw", f"{spread_nj:.3f}")
    macro("BangMotSpreadNjcarSoVoiDungSai", so_voi_dung_sai(spread_nj))
    # REV-4: dung sai chỉ còn là căn cứ của quy tắc chọn (nhóm gần tốt nhất), không phải của "không phân biệt được".
    so_cot = {2: "hai", 3: "ba", 4: "bốn"}.get(len(njs), str(len(njs)))
    macro("BangMotNjcarNhomCau", f"chênh lệch ấy không vượt quá dung sai chọn, nên cả {so_cot} cột cùng thuộc nhóm gần tốt nhất"
          if spread_nj <= TOL else "chênh lệch ấy lớn hơn dung sai chọn, nên không phải mọi cột đều thuộc nhóm gần tốt nhất")
    # γ* so với hàng argmin (câu "hai mức tốt nhất ngang nhau trong nhiễu"), hàng γ lớn nhất so với hàng tốt nhất
    # ("xấu đi ở biên trên"), và khoảng cách từ hàng kém hơn trong hai hàng ấy tới hàng tốt nhất của lưới đặc tả.
    g_arg = min(rowm, key=rowm.get)
    star_gap = rowm[best_g] - rowm[g_arg]
    macro("GammaStarArgminGap", vn(star_gap))
    macro("GammaStarArgminSoVoiDungSai", so_voi_dung_sai(star_gap))
    edge_gap = rowm[max(gammas)] - rowm[g_arg]
    macro("GammaMoRongBienGap", vn(edge_gap))
    macro("GammaMoRongBienSoVoiDungSai", so_voi_dung_sai(edge_gap))
    spec_in = [g for g in gammas if g in SPEC_GAMMAS]
    if spec_in and len(gammas) > len(spec_in):
        spec_gap = min(rowm[g] for g in spec_in) - max(rowm[best_g], rowm[g_arg])
        macro("GammaLuoiDacTaGap", vn(spec_gap))
        macro("GammaLuoiDacTaGapBoiDungSai", vn(spec_gap / TOL, 1))
    for g in gammas:
        macro(f"BangMotRow{round(g*100):02d}", vn(rowm[g]))
    for n in njs:
        macro(f"BangMotCol{n}", vn(colm[n]))
    # Toạ độ (γ, MeanRPD) cho pgfplots (dấu chấm thập phân): lưới đặc tả, phần từ 0,20 trở lên, và cả lưới.
    coords = lambda gs: " ".join(f"({g},{rowm[g]:.3f})" for g in gs)
    macro("BangMotCoords", coords([g for g in gammas if g in SPEC_GAMMAS]))
    macro("BangMotCoordsDayDu", coords(gammas))
    # Lưới γ mở rộng (0,20–0,35): trước đây là một CSV riêng (table1_gamma_mo_rong.csv), nay là các hàng của Bảng 1, nên
    # MeanRPD của chúng dùng chung mốc P^best với lưới đặc tả.
    gx = [g for g in gammas if g >= 0.20]
    if len(gx) > 1:
        best = min(gx, key=rowm.get)
        write("gamma_mo_rong.tex", "MeanRPD (\\%) & " + " & ".join(
            (f"\\textbf{{{vn(rowm[g])}}}" if g == best else vn(rowm[g])) for g in gx) + "\\\\\n")
        for g in gx:
            macro(f"GammaMoRong{round(g*100)}", vn(rowm[g]))
        macro("GammaMoRongBest", vn(best, 2))
        macro("GammaMoRongGap", vn(abs(rowm[gx[0]] - rowm[gx[1]])))
        macro("GammaMoRongCoords", coords(gx))

# -----------------------------------------------------------------------------
# Bảng 2: n_anc × K → (n*_anc, K*): cặp nhỏ nhất theo thứ tự từ điển trong vùng gần hoà
# -----------------------------------------------------------------------------
# Lưới K đọc từ CSV: lưới đặc tả {2, 4, 6}, mở rộng xuống 1 trong giao thức hiện hành (lệch có ghi chú). `KStarLuoiDacTa`,
# `NancStarLuoiDacTa` là cặp mà bước chọn cho ra nếu chỉ xét lưới đặc tả (MeanRPD tính lại trên riêng các cấu hình ấy).
SPEC_KS = [2, 4, 6]


def table2_cells(rows):
    """Lưới (n_anc, K) có trong `rows` và MeanRPD theo ô, tính trên chính các dòng ấy."""
    meanrpd, _, _ = rpd_table(rows)
    ancs = sorted({int(r["n_anc"]) for r in rows})
    ks = sorted({int(r["k"]) for r in rows})
    return ancs, ks, {(a, k): meanrpd[f"a{a}_k{k}"] for a in ancs for k in ks}


def pick_pair(cells, tol):
    """Cặp nhỏ nhất theo thứ tự từ điển trong vùng `≤ min + tol`."""
    return min(p for p, v in cells.items() if v <= min(cells.values()) + tol)


t2 = load("table2")
if t2:
    ancs, ks, cells = table2_cells(t2)
    cell = lambda a, k: cells[(a, k)]
    # `chosen` là cặp được chọn (ưu tiên n_anc nhỏ rồi K nhỏ), `argmin` là ô nhỏ nhất tuyệt đối; bảng in đậm cả hai.
    pick_table2 = lambda tol: pick_pair(cells, tol)

    chosen = pick_table2(TOL)
    argmin = min(cells, key=cells.get)
    rowm = {a: sum(cell(a, k) for k in ks) / len(ks) for a in ancs}
    colm = {k: sum(cell(a, k) for a in ancs) / len(ancs) for k in ks}
    spec_rows = [r for r in t2 if int(r["k"]) in SPEC_KS]
    if spec_rows and len(ks) > len(SPEC_KS):
        a_spec, k_spec = pick_pair(table2_cells(spec_rows)[2], TOL)
        macro("NancStarLuoiDacTa", str(a_spec))
        macro("KStarLuoiDacTa", str(k_spec))
        macro("KStarLuoiDacTaViTri", vi_tri(k_spec, SPEC_KS))
        macro("BangHaiLuoiDacTaSoVoiChot", "trùng với" if (a_spec, k_spec) == chosen else "khác")
    # Cặp mà quy tắc chọn cho ra với dung sai của đặc tả (0,10) thay cho dung sai đo được, trên lưới hiện hành.
    a_tol, k_tol = pick_pair(cells, SPEC_TOL)
    macro("NancStarDungSaiDacTa", str(a_tol))
    macro("KStarDungSaiDacTa", str(k_tol))
    macro("BangHaiDungSaiDacTaSoVoiChot", "trùng với" if (a_tol, k_tol) == chosen else "khác")
    macro("PhienBanChay", f"\\code{{{t2[0]['git_rev']}}}")  # nhãn phiên bản ghi trong các tệp kết quả hiện hành
    macro("LuoiK", "; ".join(str(k) for k in ks))
    macro("BangHaiSoCauHinh", str(len(ancs) * len(ks)))
    # Dòng tiêu đề cột K cho Bảng 2 (số cột thay đổi theo lưới): `& \BangHaiTieuDe \\`.
    macro("BangHaiTieuDe", " & ".join(f"\\textbf{{{k}}}" for k in ks))
    lines = []
    for a in ancs:
        lab = f"\\textbf{{{a}}}" if a == chosen[0] else str(a)
        cs = " & ".join((f"\\textbf{{{vn(cell(a, k))}}}" if (a, k) in (chosen, argmin) else vn(cell(a, k))) for k in ks)
        lines.append(f"{lab} & {cs} & {vn(rowm[a])}\\\\")
    lines.append("\\midrule")
    bk = min(colm, key=colm.get)
    lines.append("Mean theo $K$ & " + " & ".join((f"\\textbf{{{vn(colm[k])}}}" if k == bk else vn(colm[k])) for k in ks) + " & \\\\")
    write("bang2.tex", "\n".join(lines) + "\n")
    macro("NancStar", str(chosen[0]))
    macro("KStar", str(chosen[1]))
    macro("BangHaiArgmin", f"({argmin[0]},{argmin[1]})")
    macro("BangHaiArgminVal", vn(cells[argmin]))
    macro("BangHaiChosenVal", vn(cells[chosen]))
    macro("BangHaiGap", vn(cells[chosen] - cells[argmin]))
    for k in ks:
        macro(f"BangHaiColK{k}", vn(colm[k]))
    if 2 in colm and 4 in colm:  # cột K = 2 so với K = 4, và số hàng mà K = 4 tốt hơn K = 2
        macro("BangHaiGapColKTwoFour", vn(colm[2] - colm[4]))
        macro("BangHaiGapColKTwoFourSoVoiDungSai", so_voi_dung_sai(colm[2] - colm[4]))
        macro("BangHaiSoHangKFourTotHon", str(sum(cell(a, 4) < cell(a, 2) for a in ancs)))
    if 4 in colm and 6 in colm:
        macro("BangHaiGapColKSixFour", vn(colm[6] - colm[4]))
        macro("BangHaiGapColKSixFourSoVoiDungSai", so_voi_dung_sai(abs(colm[6] - colm[4])))
    ties = sorted(p for p, v in cells.items() if abs(v - cells[argmin]) < 5e-7)
    macro("BangHaiSoOHoaMin", str(len(ties)))
    macro("BangHaiOHoaMinList", ", ".join(f"$({a},{k})$" for a, k in ties))
    for a in ancs:
        macro(f"BangHaiRowA{a}", vn(rowm[a]))
    macro("BangHaiCoords", "; ".join(" ".join(f"({k},{cell(a, k):.3f})" for k in ks) for a in ancs))
    for a in ancs:
        macro(f"BangHaiCoordsA{a}", " ".join(f"({k},{cell(a, k):.3f})" for k in ks))
    # số hàng (n_anc cố định) mà MeanRPD giảm ngặt khi K tăng
    mono = [a for a in ancs if all(cell(a, x) > cell(a, y) for x, y in zip(ks, ks[1:]))]
    macro("BangHaiSoHangDonDieu", str(len(mono)))
    macro("BangHaiSoHangTangDonDieu", str(sum(all(cell(a, x) < cell(a, y) for x, y in zip(ks, ks[1:])) for a in ancs)))

    def huong(seq):
        """Chiều đơn điệu ngặt của một dãy theo thứ tự lưới."""
        if all(x < y for x, y in zip(seq, seq[1:])):
            return "tăng đơn điệu"
        if all(x > y for x, y in zip(seq, seq[1:])):
            return "giảm đơn điệu"
        return "không đơn điệu"

    macro("BangHaiCotDonDieu", huong([colm[k] for k in ks]))
    macro("BangHaiHangDonDieu", huong([rowm[a] for a in ancs]))
    spread_r, spread_c = max(rowm.values()) - min(rowm.values()), max(colm.values()) - min(colm.values())
    macro("BangHaiSpreadHang", vn(spread_r))
    macro("BangHaiSpreadHangSoVoiDungSai", so_voi_dung_sai(spread_r))
    macro("BangHaiSpreadCot", vn(spread_c))
    macro("BangHaiSpreadCotSoVoiDungSai", so_voi_dung_sai(spread_c))
    second = sorted(cells.values())[1]
    macro("BangHaiGapKeTiep", vn(second - cells[argmin]))  # ô nhỏ nhất so với ô nhỏ thứ hai
    macro("BangHaiGapKeTiepSoVoiDungSai", so_voi_dung_sai(second - cells[argmin]))
    macro("NancStarViTri", vi_tri(chosen[0], ancs))
    macro("KStarViTri", vi_tri(chosen[1], ks))
    bien("NancStar", "$n^*_{\\mathrm{anc}}$", chosen[0], ancs)
    bien("KStar", "$K^*$", chosen[1], ks)

# Độ bền của lựa chọn Bảng 1–2 theo dung sai: chạy lại đúng hàm chọn trên mọi dung sai mà lựa chọn có thể đổi. Lựa
# chọn chỉ đổi khi dung sai đi qua một khoảng cách "giá trị − min" (hàng, cột của Bảng 1; ô của Bảng 2), nên quét các
# điểm gãy ấy là đủ: trên [b_i, b_{i+1}) lựa chọn không đổi. Kết quả là khoảng dung sai liên thông chứa TOL.
if t1 and t2:
    t1_rowm, t1_colm = pick_table1(t1)[3:5]
    breaks = {0.0, TOL}
    breaks |= {v - min(t1_rowm.values()) for v in t1_rowm.values()}
    breaks |= {v - min(t1_colm.values()) for v in t1_colm.values()}
    breaks |= {v - min(cells.values()) for v in cells.values()}
    breaks = sorted(breaks)
    eps = 1e-9  # đánh giá ngay sau điểm gãy để tránh so sánh bằng dấu phẩy động đúng tại điểm gãy
    picks = lambda tol: (pick_table1(t1, tol)[5:7], pick_table2(tol))
    ref = picks(TOL)
    i0 = max(i for i, b in enumerate(breaks) if b <= TOL)
    lo = i0
    while lo > 0 and picks(breaks[lo - 1] + eps) == ref:
        lo -= 1
    hi = i0 + 1
    while hi < len(breaks) and picks(breaks[hi] + eps) == ref:
        hi += 1
    tol_lo = breaks[lo]
    tol_hi = breaks[hi] if hi < len(breaks) else float("inf")
    macro("ChonBenVungDungSaiMin", vn(tol_lo))
    macro("ChonBenVungDungSaiMax", vn(tol_hi) if tol_hi != float("inf") else "$\\infty$")
    # khoảng ấy có chứa trọn dải 0,05–0,10 tài liệu gợi ý (và TOL, luôn đúng theo cách dựng) hay không
    macro("ChonBenVungChuaGoiY", "chứa trọn" if tol_lo <= 0.05 and tol_hi > 0.10 else "không chứa trọn")

    def doi(tol):
        """Mô tả lựa chọn nào đổi (và đổi thành gì) ở dung sai `tol` so với lựa chọn tại TOL."""
        (g, n), p = picks(tol)
        (g0, n0), p0 = ref
        out = []
        if g != g0:
            out.append(f"$\\gamma^*$ thành ${vn(g, 2)}$")
        if n != n0:
            out.append(f"$n^*_{{\\mathrm{{JCAR}}}}$ thành ${n}$")
        if p != p0:
            out.append(f"$(n^*_{{\\mathrm{{anc}}}}, K^*)$ thành $({p[0]},{p[1]})$")
        return ", ".join(out) if out else "không lựa chọn nào"

    macro("ChonBenVungDoiDuoi", doi(breaks[lo - 1] + eps) if lo > 0 else "không lựa chọn nào")
    macro("ChonBenVungDoiTren", doi(breaks[hi] + eps) if hi < len(breaks) else "không lựa chọn nào")
    # REV-15: mệnh đề kết của câu "Thứ ba" (Mục lệch giao thức) sinh trọn theo dữ liệu, không ghép "trùng với/khác" vào
    # một khuôn câu cố định "… nên Bảng 3 và Bảng 4 khi đó sẽ chạy ở một điểm vận hành khác".
    if tol_lo <= SPEC_TOL < tol_hi:
        macro("DungSaiDacTaCau", "khoảng này chứa dung sai $\\DungSaiDacTa$ của tài liệu, nên riêng dung sai ấy không làm "
              "đổi lựa chọn nào trên lưới hiện hành")
    else:
        macro("DungSaiDacTaCau", f"khoảng này không chứa dung sai $\\DungSaiDacTa$ của tài liệu: với dung sai ấy, "
              f"{doi(SPEC_TOL)}, nên Bảng 3 và Bảng 4 khi đó sẽ chạy ở một điểm vận hành khác")

# Nhiễu khi chạy lại Bảng 2: experiments/old_2026-10-15b/table2.csv là lần chạy đầu của Bảng 2 với cùng mã bộ giải, cùng
# dữ liệu, cùng (γ, n_JCAR, α̂) và cùng hạt giống/hiện thực hoá như table2.csv hiện hành, nhưng chỉ trên lưới K của đặc tả.
# Trên các cấu hình chung, |ΔMeanRPD| giữa hai lần chạy tính đúng như thống kê nhiễu ở trên (mốc P^best là cái tốt hơn
# của hai lần chạy), nên so được trực tiếp với dung sai TOL đo ở cấu hình tâm của Bảng 1.
RERUN_MAX = None
old2_path = os.path.join(EXP, "old_2026-10-15b", "table2.csv")
if t2 and os.path.exists(old2_path):
    with open(old2_path) as f:
        old2 = list(csv.DictReader(f))
    common = sorted({r["config"] for r in old2} & {r["config"] for r in t2})
    rr = {}
    for c in common:
        rows = ([dict(r, config="lan1") for r in old2 if r["config"] == c]
                + [dict(r, config="lan2") for r in t2 if r["config"] == c])
        mr, _, _ = rpd_table(rows)
        rr[c] = abs(mr["lan1"] - mr["lan2"])
    RERUN_MAX = max(rr.values())
    key = lambda r: (r["instance"], r["config"], r["seed"], r["realisation"])
    p_old = {key(r): float(r["profit"]) for r in old2}
    p_new = {key(r): float(r["profit"]) for r in t2 if key(r) in p_old}
    lech = [abs(p_new[k] - p_old[k]) / max(1.0, abs(p_old[k])) for k in p_new if abs(p_new[k] - p_old[k]) > 1e-6]
    macro("ChayLaiSoCauHinh", str(len(common)))
    macro("ChayLaiSoLanChay", vn(len(p_new), 0))
    macro("ChayLaiSoLanKhac", str(len(lech)))
    macro("ChayLaiLechLoiNhuanMax", vn(100 * max(lech), 1) if lech else "0")
    macro("ChayLaiMax", vn(RERUN_MAX))
    macro("ChayLaiTrungBinh", vn(statistics.mean(rr.values())))
    macro("ChayLaiSoVuotDungSai", str(sum(v > TOL for v in rr.values())))
    macro("ChayLaiMaxBoiDungSai", vn(RERUN_MAX / TOL, 1))
    a1, k1 = pick_pair(table2_cells(old2)[2], TOL)
    macro("ChayLaiChonLanMot", f"({a1}, {k1})")
    spec_now = pick_pair(table2_cells([r for r in t2 if int(r["k"]) in SPEC_KS])[2], TOL)
    macro("ChayLaiChonLanHai", f"({spec_now[0]}, {spec_now[1]})")
    macro("ChayLaiChonSoSanh", "trùng nhau" if (a1, k1) == spec_now else "khác nhau")
    # Trung bình cột K của lần chạy đầu (lưới K của đặc tả, mốc P^best trong chính lần chạy ấy), để đối chiếu thứ tự
    # giữa các cột K với lần chạy hiện hành.
    ancs1, ks1, cells1 = table2_cells(old2)
    colm1 = {k: sum(cells1[(a, k)] for a in ancs1) / len(ancs1) for k in ks1}
    for k in ks1:
        macro(f"ChayLaiColK{k}", vn(colm1[k]))
    if 2 in colm1 and 4 in colm1:
        macro("ChayLaiGapColKTwoFour", vn(colm1[2] - colm1[4]))  # có dấu: âm nghĩa là K = 2 tốt hơn K = 4
        macro("ChayLaiSoHangKFourTotHon", str(sum(cells1[(a, 4)] < cells1[(a, 2)] for a in ancs1)))
        macro("ChayLaiSoHang", str(len(ancs1)))
        macro("ChayLaiThuTuKTwoFour", "cùng chiều" if (colm1[2] - colm1[4]) * (colm[2] - colm[4]) > 0 else "ngược chiều")
    macro("ChayLaiCoKOne", "có" if 1 in ks1 else "không có")
    if 1 in colm:  # cột K = 1 của lần chạy hiện hành so với cột kém kế tiếp, đối chiếu dung sai và nhiễu khi chạy lại
        gap1 = colm[1] - max(v for k, v in colm.items() if k != 1)
        macro("BangHaiGapColKOneKeTiep", vn(gap1))
        macro("BangHaiGapColKOneKeTiepSoVoiDungSai", so_voi_dung_sai(gap1))
        macro("BangHaiGapColKOneKeTiepSoVoiChayLai", "lớn hơn" if gap1 > RERUN_MAX else "nhỏ hơn")
        macro("BangHaiSoHangKOneKemNhat", str(sum(all(cell(a, 1) > cell(a, k) for k in ks if k != 1) for a in ancs)))

# -----------------------------------------------------------------------------
# Bảng 3: α → α* = argmin MeanRPD (không dùng dung sai)
# -----------------------------------------------------------------------------
t3 = load("table3")
if t3:
    def table3_vals(rows):
        """MeanRPD theo α (tính trên chính `rows`). Đọc số từ nhãn thay vì dựng lại nhãn: chấp nhận cả `alpha0.9900` lẫn
        `alpha0.990000`. Lưới α là các giá trị có trong CSV."""
        meanrpd, _, _ = rpd_table(rows)
        return dict(sorted((float(c[len("alpha"):]), v) for c, v in meanrpd.items() if c.startswith("alpha")))

    vals = table3_vals(t3)
    alphas = list(vals)
    best = min(vals, key=vals.get)
    spec_rows = [r for r in t3 if any(abs(float(r["alpha"]) - a) < 1e-9 for a in SPEC_ALPHAS)]
    if spec_rows and len(alphas) > len(SPEC_ALPHAS):
        spec_vals = table3_vals(spec_rows)
        a_spec = min(spec_vals, key=spec_vals.get)
        macro("AlphaStarLuoiDacTa", vn(a_spec, 4))
        macro("AlphaStarLuoiDacTaViTri", vi_tri(a_spec, SPEC_ALPHAS))
        macro("AlphaStarLuoiDacTaSoVoiChot", "trùng với" if abs(a_spec - best) < 1e-9 else "khác")
    macro("LuoiAlpha", "; ".join(vn(a, 4) for a in alphas))
    macro("BangBaSoCauHinh", str(len(alphas)))
    # Dòng tiêu đề cột α cho Bảng 3 (số cột thay đổi theo lưới): `$\alpha$ & \BangBaTieuDe \\`.
    macro("BangBaTieuDe", " & ".join(vn(a, 4) for a in alphas))
    write("bang3.tex", "MeanRPD (\\%) & " + " & ".join(
        (f"\\textbf{{{vn(vals[a])}}}" if a == best else vn(vals[a])) for a in alphas) + "\\\\\n")
    macro("AlphaStar", vn(best, 4))
    macro("AlphaStarRaw", f"{best:.4f}")
    for a in alphas:
        macro(f"BangBa{str(a).replace('.', '')}", vn(vals[a]))
    worst = max(vals, key=vals.get)
    macro("BangBaWorst", vn(worst, 4))
    ordered = sorted(vals.values())
    macro("BangBaNhiNhat", vn(sorted(vals, key=vals.get)[1], 4))  # α cho MeanRPD tốt thứ hai
    if pilot:  # số bước để nhiệt độ còn 1 % θ_0 với α*, và tỉ lệ của nó so với N_ref
        macro("BuocMotPhanTramAlphaStar", vn(math.log(0.01) / math.log(best), 0))
        macro("BuocMotPhanTramAlphaStarTiLe", vn(100 * math.log(0.01) / math.log(best) / n_ref, 0))
    macro("BangBaGapNhiNhat", vn(ordered[1] - ordered[0]))  # α* so với giá trị tốt thứ hai
    macro("BangBaGapNhiNhatSoVoiDungSai", so_voi_dung_sai(ordered[1] - ordered[0]))
    slowest = max(alphas)  # lịch làm nguội chậm nhất của lưới so với α*
    macro("BangBaGapChamNhatSoVoiStar", vn(vals[slowest] - vals[best]))
    macro("BangBaGapChamNhatSoVoiStarSoVoiDungSai", so_voi_dung_sai(vals[slowest] - vals[best]))
    macro("BangBaAlphaChamNhat", vn(slowest, 4))
    macro("BangBaSoTrongDungSai", str(sum(vals[a] - vals[best] <= TOL for a in alphas)))
    macro("BangBaGapChamNhat", vn(abs(vals[0.999] - vals[0.9995])))  # hai lịch làm nguội chậm nhất
    macro("BangBaGapChamNhatSoVoiDungSai", so_voi_dung_sai(abs(vals[0.999] - vals[0.9995])))
    macro("AlphaStarViTri", vi_tri(best, alphas))
    bien("AlphaStar", "$\\alpha^*$", best, alphas)
    macro("AlphaStarLich", {"nằm ở biên dưới của lưới": "lịch làm nguội nhanh nhất trong lưới",
                            "nằm ở biên trên của lưới": "lịch làm nguội chậm nhất trong lưới"}.get(vi_tri(best, alphas),
                                                                                              "một lịch làm nguội ở giữa lưới"))
    seq = [vals[a] for a in alphas]
    macro("BangBaDonDieu", "giảm đơn điệu" if all(x > y for x, y in zip(seq, seq[1:]))
          else ("tăng đơn điệu" if all(x < y for x, y in zip(seq, seq[1:])) else "không đơn điệu"))
    rest = [vals[a] for a in alphas if a != best]  # các giá trị còn lại, theo thứ tự α tăng
    macro("BangBaConLaiDonDieu", "giảm đơn điệu" if all(x > y for x, y in zip(rest, rest[1:]))
          else ("tăng đơn điệu" if all(x < y for x, y in zip(rest, rest[1:])) else "không đơn điệu"))
    # Lần chạy giao thức với lưới γ của đặc tả (CSV lưu ở experiments/old_2026-10-15; không phải experiments/old_2026-10-15b,
    # là lần chạy lưới γ mở rộng nhưng lưới α, K của đặc tả): α kém nhất và điểm vận hành khi đó.
    old3_path = os.path.join(EXP, "old_2026-10-15", "table3.csv")
    if os.path.exists(old3_path):
        with open(old3_path) as f:
            old3 = list(csv.DictReader(f))
        mr_old, _, _ = rpd_table(old3)
        by_old = {float(c[len("alpha"):]): v for c, v in mr_old.items() if c.startswith("alpha")}
        macro("BangBaLanTruocWorst", vn(max(by_old, key=by_old.get), 4))
        macro("BangBaLanTruocBest", vn(min(by_old, key=by_old.get), 4))
        r0 = old3[0]
        macro("BangBaLanTruocThamSo", f"({vn(float(r0['gamma']), 2)}, {r0['n_anc']}, {r0['k']})")
        macro("BangBaLanTruocRev", f"\\code{{{r0['git_rev']}}}")
    # Lần chạy đầu của Bảng 3 cùng mã bộ giải với lần chạy hiện hành (experiments/old_2026-10-15b) nhưng ở điểm vận hành
    # (n_anc, K) khác và trên lưới α của đặc tả: α tốt nhất khi đó, để tách ảnh hưởng của điểm vận hành khỏi thay đổi mã.
    lan1_path = os.path.join(EXP, "old_2026-10-15b", "table3.csv")
    if os.path.exists(lan1_path):
        with open(lan1_path) as f:
            lan1 = list(csv.DictReader(f))
        mr1, _, _ = rpd_table(lan1)
        by1 = {float(c[len("alpha"):]): v for c, v in mr1.items() if c.startswith("alpha")}
        macro("BangBaLanMotBest", vn(min(by1, key=by1.get), 4))
        macro("BangBaLanMotThamSo", f"({lan1[0]['n_anc']}, {lan1[0]['k']})")
    if pilot:
        macro("AlphaStarSoVoiGanNhat", "trùng với" if best == nearest else "khác")
    # các instance mà các giá trị α không cho cùng một P̄ (tức là instance có phân biệt được α)
    _, _, mean3 = rpd_table(t3)
    insts3 = sorted({s for _, s in mean3})
    disc = [s for s in insts3 if len({round(mean3[(c, s)], 4) for c in {c for c, _ in mean3}}) > 1]
    macro("BangBaSoInstPhanBiet", str(len(disc)))
    # REV-7: α = 0,95 so với α* theo từng ô (instance, hiện thực hoá): số ô có lợi nhuận khác nhau, instance chiếm phần lớn
    # tổng chênh lệch (α* − 0,95), và các instance mà α = 0,95 tốt hơn trung bình (ngược chiều).
    lab = lambda a: next(c for c in {r["config"] for r in t3} if abs(float(c[len("alpha"):]) - a) < 1e-9)
    if any(abs(a - 0.95) < 1e-9 for a in alphas) and abs(best - 0.95) > 1e-9:
        cell3 = defaultdict(dict)
        for r in t3:
            cell3[(r["instance"], r["realisation"])][r["config"]] = float(r["profit"])
        lo_, st_ = lab(0.95), lab(best)
        diffs = {k: v[st_] - v[lo_] for k, v in cell3.items()}
        macro("BangBaAlphaNamChinLamSoOKhac", str(sum(abs(x) > 1e-6 for x in diffs.values())))
        macro("BangBaSoO", str(len(diffs)))
        by_inst = defaultdict(float)
        for (s_, _), x in diffs.items():
            by_inst[s_] += x
        top = max(by_inst, key=lambda s_: abs(by_inst[s_]))
        tot = sum(abs(x) for x in diffs.values())
        macro("BangBaAlphaNamChinLamInstLon", f"$X_{top[-1]}$")
        macro("BangBaAlphaNamChinLamInstLonTiLe", vn(100 * sum(abs(x) for (s_, _), x in diffs.items() if s_ == top) / tot, 0) if tot else "0")
        nguoc = [s_ for s_, x in sorted(by_inst.items()) if x < -1e-6]
        macro("BangBaAlphaNamChinLamInstNguoc", ", ".join(f"$X_{s_[-1]}$" for s_ in nguoc) if nguoc else "không có")

# -----------------------------------------------------------------------------
# REV-4: độ bất định của bước chọn: tần suất chọn bootstrap, CI theo cặp của các so sánh then chốt, đổi khi chạy lại
# -----------------------------------------------------------------------------
# Quy tắc chọn của đặc tả giữ nguyên (quyết định Q12); phần này chỉ BÁO CÁO độ bất định của nó, thay cho việc dùng dung sai TOL
# như ngưỡng phân biệt thống kê. Bootstrap phân tầng theo instance: mỗi mẫu rút lại (có hoàn lại) R hiện thực hoá của từng
# instance, dùng chung cho mọi cấu hình của bảng (giữ thiết kế theo cặp: cùng hiện thực hoá, cùng hạt giống), tính lại MeanRPD và
# áp đúng quy tắc chọn với cùng dung sai TOL. Bảng 2 và 3 được chạy ở lựa chọn của bảng trước, nên tần suất của chúng là có điều
# kiện theo lựa chọn ấy (không bootstrap cả chuỗi).
BOOT_B = 2000
BOOT_SEED = 20261016


def boot_meanrpd(rows, B=BOOT_B, seed=BOOT_SEED):
    """MeanRPD theo cấu hình ({nhãn: giá trị}) trên dữ liệu gốc (phần tử đầu) và trên B mẫu bootstrap phân tầng."""
    cfgs = sorted({r["config"] for r in rows})
    insts = sorted({r["instance"] for r in rows})
    reals = sorted({int(r["realisation"]) for r in rows})
    ci, si, ri = ({x: i for i, x in enumerate(xs)} for xs in (cfgs, insts, reals))
    P = np.full((len(cfgs), len(insts), len(reals)), np.nan)
    for r in rows:
        P[ci[r["config"]], si[r["instance"]], ri[int(r["realisation"])]] = float(r["profit"])
    if np.isnan(P).any():
        sys.exit("bootstrap: thiếu ô (cấu hình, instance, hiện thực hoá) — CSV chưa đủ")

    def mrpd(M):  # cùng công thức với rpd_table: mốc P^best_s trong chính các cấu hình, mẫu số max{1, ·}
        best = M.max(axis=0)
        return dict(zip(cfgs, (100 * (best - M) / np.maximum(1.0, best)).mean(axis=1)))

    rng = np.random.default_rng(seed)
    out = [mrpd(P.mean(axis=2))]
    S, R = P.shape[1:]
    for _ in range(B):
        idx = rng.integers(0, R, size=(S, R))
        out.append(mrpd(np.take_along_axis(P, idx[None, :, :], axis=2).mean(axis=2)))
    return out


# Các hàm chọn trên {nhãn: MeanRPD}, đúng quy tắc của pick_table1 / pick_pair / argmin Bảng 3; giá trị làm tròn 1e-9 để hai ô
# bằng nhau (cùng P̄ trên mọi instance) không bị tách ra do thứ tự cộng dấu phẩy động.
def select_t1(mr, tol):
    parse = {c: (round(float(c[1:].split("_j")[0]), 2), int(c.split("_j")[1])) for c in mr}
    gammas = sorted({g for g, _ in parse.values()})
    njs = sorted({n for _, n in parse.values()})
    v = {parse[c]: round(float(x), 9) for c, x in mr.items()}
    rowm = {g: sum(v[(g, n)] for n in njs) / len(njs) for g in gammas}
    colm = {n: sum(v[(g, n)] for g in gammas) / len(gammas) for n in njs}
    best_g = min(rowm, key=lambda g: (rowm[g] > min(rowm.values()) + tol, g))
    best_n = max(njs, key=lambda n: (colm[n] <= min(colm.values()) + tol, n))
    return best_g, best_n, rowm, colm


def select_t2(mr, tol):
    cells = {(int(c[1:].split("_k")[0]), int(c.split("_k")[1])): round(float(x), 9) for c, x in mr.items()}
    return pick_pair(cells, tol), cells


def select_t3(mr):
    vals = {float(c[len("alpha"):]): round(float(x), 9) for c, x in mr.items()}
    return min(vals, key=lambda a: (vals[a], a)), vals


def runner_up(metric, chosen):
    """Phương án kế tiếp: giá trị tốt nhất (MeanRPD nhỏ nhất) khác giá trị đã chọn, trên dữ liệu gốc."""
    return min((k for k in metric if k != chosen), key=lambda k: (metric[k], k))


def most_frequent_other(counts, chosen, metric):
    """Phương án thay thế cho REV-5: lựa chọn bootstrap thường gặp nhất khác giá trị đã chọn (hoà thì MeanRPD nhỏ hơn); nếu
    bootstrap luôn chọn lại đúng giá trị ấy thì lấy phương án kế tiếp theo MeanRPD."""
    others = [k for k in counts if k != chosen]
    if not others:
        return runner_up(metric, chosen)
    return min(others, key=lambda k: (-counts[k], metric[k], k))


def tol_of(noise_rows):
    """Dung sai chọn của một lần chạy, đúng cách tính TOL ở trên (max{0,10; phân vị 95 % của |ΔMeanRPD| giữa các lần lặp})."""
    by = defaultdict(list)
    for r in noise_rows:
        by[r["config"]].append(r)
    reps = sorted(by, key=lambda c: int(c[3:]))
    d = [abs((m := rpd_table(by[a] + by[b])[0])[a] - m[b]) for i, a in enumerate(reps) for b in reps[i + 1:]]
    return max(SPEC_TOL, statistics.quantiles(d, n=20, method="inclusive")[18] if len(d) > 1 else d[0])


def ci_of(xs):
    """CI 95 % phân vị của một mẫu bootstrap."""
    return float(np.percentile(xs, 2.5)), float(np.percentile(xs, 97.5))


fmt_pair = lambda p: f"({p[0]}, {p[1]})"
boot_rows = []  # dòng của bảng tóm tắt tham số (REV-4 + REV-15b)
ALT = {}  # điểm vận hành thay thế (REV-5) cho --pick
if t1:
    b1 = boot_meanrpd(t1)
    g0, n0, rowm0, colm0 = select_t1(b1[0], TOL)
    if (g0, n0) != pick_table1(t1)[5:7]:
        print("cảnh báo: bootstrap Bảng 1 không tái tạo lựa chọn gốc", file=sys.stderr)
    sel = [select_t1(mr, TOL) for mr in b1[1:]]
    cnt_g, cnt_n = Counter(x[0] for x in sel), Counter(x[1] for x in sel)
    macro("BootSoMau", vn(BOOT_B, 0))
    macro("BootGammaStarTanSuat", vn(100 * cnt_g[g0] / BOOT_B, 0))
    macro("BootNjcarStarTanSuat", vn(100 * cnt_n[n0] / BOOT_B, 0))
    macro("BootGammaPhanBo", "; ".join(f"{vn(g, 2)}: {vn(100 * c / BOOT_B, 0)}\\%" for g, c in sorted(cnt_g.items())))
    macro("BootNjcarPhanBo", "; ".join(f"{n}: {vn(100 * c / BOOT_B, 0)}\\%" for n, c in sorted(cnt_n.items())))
    g_alt = most_frequent_other(cnt_g, g0, rowm0)
    macro("BootGammaThayThe", vn(g_alt, 2))
    macro("BootGammaThayTheTanSuat", vn(100 * cnt_g[g_alt] / BOOT_B, 0))
    # CI của hiệu theo cặp (ΔMeanRPD = phương án so sánh − phương án chốt; dương nghĩa là phương án chốt tốt hơn).
    g_ru, n_ru = runner_up(rowm0, g0), runner_up(colm0, n0)
    dg = ci_of([x[2][g_ru] - x[2][g0] for x in sel])
    dn = ci_of([x[3][n_ru] - x[3][n0] for x in sel])
    macro("BootGammaKeTiep", vn(g_ru, 2))
    macro("BootGammaKeTiepHieu", vn(rowm0[g_ru] - rowm0[g0]))
    macro("BootGammaKeTiepCiDuoi", vn(dg[0]))
    macro("BootGammaKeTiepCiTren", vn(dg[1]))
    macro("BootNjcarKeTiep", str(n_ru))
    macro("BootNjcarKeTiepHieu", vn(colm0[n_ru] - colm0[n0]))
    macro("BootNjcarKeTiepCiDuoi", vn(dn[0]))
    macro("BootNjcarKeTiepCiTren", vn(dn[1]))
    macro("BootNjcarKeTiepCiChuaKhong", "chứa" if dn[0] <= 0 <= dn[1] else "không chứa")
    for g in [g for g in rowm0 if g <= 0.10 + 1e-9 and g != g0]:  # các hàng γ ≤ 0,10 so với γ*
        key = f"BootGammaHang{round(g * 100):02d}"
        lo, hi = ci_of([x[2][g] - x[2][g0] for x in sel])
        macro(f"{key}Hieu", vn(rowm0[g] - rowm0[g0]))
        macro(f"{key}CiDuoi", vn(lo))
        macro(f"{key}CiTren", vn(hi))
    # Số instance thực sự phân biệt các cấu hình (P̄ không như nhau ở mọi cấu hình của bảng).
    _, _, m1 = rpd_table(t1)
    insts1 = sorted({s for _, s in m1})
    macro("BangMotSoInstPhanBiet", str(sum(len({round(m1[(c, s)], 4) for c in {c for c, _ in m1}}) > 1 for s in insts1)))
    boot_rows.append(["$\\gamma$", vn(g0, 2), cnt_g[g0], vn(g_ru, 2), rowm0[g_ru] - rowm0[g0], dg, "gamma", g0])
    boot_rows.append(["$n_{\\mathrm{JCAR}}$", str(n0), cnt_n[n0], str(n_ru), colm0[n_ru] - colm0[n0], dn, "njcar", n0])
if t2:
    b2 = boot_meanrpd(t2)
    p0, cells0 = select_t2(b2[0], TOL)
    if p0 != pick_pair(table2_cells(t2)[2], TOL):
        print("cảnh báo: bootstrap Bảng 2 không tái tạo lựa chọn gốc", file=sys.stderr)
    sel2 = [select_t2(mr, TOL) for mr in b2[1:]]
    cnt_p = Counter(x[0] for x in sel2)
    macro("BootCapStarTanSuat", vn(100 * cnt_p[p0] / BOOT_B, 0))
    macro("BootNancStarTanSuat", vn(100 * sum(c for p, c in cnt_p.items() if p[0] == p0[0]) / BOOT_B, 0))
    macro("BootKStarTanSuat", vn(100 * sum(c for p, c in cnt_p.items() if p[1] == p0[1]) / BOOT_B, 0))
    macro("BootCapPhanBo", "; ".join(f"$({a},{k})$: {vn(100 * c / BOOT_B, 0)}\\%" for (a, k), c in cnt_p.most_common()))
    p_alt = most_frequent_other(cnt_p, p0, cells0)
    macro("BootCapThayThe", f"$({p_alt[0]},{p_alt[1]})$")
    macro("BootCapThayTheTanSuat", vn(100 * cnt_p[p_alt] / BOOT_B, 0))
    p_ru = runner_up(cells0, p0)
    dp = ci_of([x[1][p_ru] - x[1][p0] for x in sel2])
    macro("BootCapKeTiep", f"$({p_ru[0]},{p_ru[1]})$")
    macro("BootCapKeTiepHieu", vn(cells0[p_ru] - cells0[p0]))
    macro("BootCapKeTiepCiDuoi", vn(dp[0]))
    macro("BootCapKeTiepCiTren", vn(dp[1]))
    ks2 = sorted({k for _, k in cells0})
    ancs2 = sorted({a for a, _ in cells0})
    if 2 in ks2 and 4 in ks2:  # cột K = 4 so với cột K = 2 (dương nghĩa là K = 2 tốt hơn)
        colk = lambda c, k: sum(c[(a, k)] for a in ancs2) / len(ancs2)
        lo, hi = ci_of([colk(x[1], 4) - colk(x[1], 2) for x in sel2])
        macro("BootKFourTwoHieu", vn(colk(cells0, 4) - colk(cells0, 2)))
        macro("BootKFourTwoCiDuoi", vn(lo))
        macro("BootKFourTwoCiTren", vn(hi))
    _, _, m2 = rpd_table(t2)
    insts2 = sorted({s for _, s in m2})
    same2 = [s for s in insts2 if len({round(m2[(c, s)], 4) for c in {c for c, _ in m2}}) == 1]
    macro("BangHaiSoInstPhanBiet", str(len(insts2) - len(same2)))
    macro("BangHaiInstKhongPhanBietList", ", ".join(f"$X_{s[-1]}$" for s in same2) if same2 else "không có")
    # Từng tham số riêng (Bảng `tab:tin_cay_tham_so` có một dòng cho n_anc và một dòng cho K): phương án kế tiếp là ô tốt nhất
    # cùng cột K* (đổi n_anc) hoặc cùng hàng n*_anc (đổi K); tần suất bootstrap là tần suất biên của giá trị chốt.
    for name, idx, ten in [("Nanc", 0, "$n_{\\mathrm{anc}}$"), ("K", 1, "$K$")]:
        line = {c: v for c, v in cells0.items() if c[1 - idx] == p0[1 - idx]}
        ru = runner_up(line, p0)
        lo, hi = ci_of([x[1][ru] - x[1][p0] for x in sel2])
        macro(f"Boot{name}KeTiep", str(ru[idx]))
        macro(f"Boot{name}KeTiepHieu", vn(line[ru] - line[p0]))
        macro(f"Boot{name}KeTiepCiDuoi", vn(lo))
        macro(f"Boot{name}KeTiepCiTren", vn(hi))
        freq = sum(c for pp, c in cnt_p.items() if pp[idx] == p0[idx])
        boot_rows.append([ten, str(p0[idx]), freq, str(ru[idx]), line[ru] - line[p0], (lo, hi), name.lower(), p0[idx]])
if t3:
    b3 = boot_meanrpd(t3)
    a0, vals0 = select_t3(b3[0])
    sel3 = [select_t3(mr) for mr in b3[1:]]
    cnt_a = Counter(x[0] for x in sel3)
    macro("BootAlphaStarTanSuat", vn(100 * cnt_a[a0] / BOOT_B, 0))
    macro("BootAlphaPhanBo", "; ".join(f"{vn(a, 4)}: {vn(100 * c / BOOT_B, 0)}\\%" for a, c in sorted(cnt_a.items())))
    a_alt = most_frequent_other(cnt_a, a0, vals0)
    macro("BootAlphaThayThe", vn(a_alt, 4))
    macro("BootAlphaThayTheTanSuat", vn(100 * cnt_a[a_alt] / BOOT_B, 0))
    a_ru = runner_up(vals0, a0)
    da = ci_of([x[1][a_ru] - x[1][a0] for x in sel3])
    macro("BootAlphaKeTiep", vn(a_ru, 4))
    macro("BootAlphaKeTiepHieu", vn(vals0[a_ru] - vals0[a0]))
    macro("BootAlphaKeTiepCiDuoi", vn(da[0]))
    macro("BootAlphaKeTiepCiTren", vn(da[1]))
    if 0.95 in vals0 and a0 != 0.95:  # α = 0,95 (lịch nguội nhanh nhất) so với α*
        lo, hi = ci_of([x[1][0.95] - x[1][a0] for x in sel3])
        macro("BootAlphaNamChinLamHieu", vn(vals0[0.95] - vals0[a0]))
        macro("BootAlphaNamChinLamCiDuoi", vn(lo))
        macro("BootAlphaNamChinLamCiTren", vn(hi))
    boot_rows.append(["$\\alpha$", vn(a0, 4), cnt_a[a0], vn(a_ru, 4), vals0[a_ru] - vals0[a0], da, "alpha", a0])
    if t1 and t2:
        # REV-5: hai điểm vận hành thay thế; ALT1 đổi γ và (n_anc, K), ALT2 đổi (n_anc, K) và α (cùng cấu trúc với hai điểm
        # PP đề xuất), n_JCAR giữ n*_JCAR.
        ALT["ALT1"] = dict(gamma=f"{g_alt:.2f}", nanc=p_alt[0], k=p_alt[1], alpha=f"{a0:.4f}")
        ALT["ALT2"] = dict(gamma=f"{g0:.2f}", nanc=p_alt[0], k=p_alt[1], alpha=f"{a_alt}")
        for key, v in ALT.items():
            macro(f"DiemThayThe{key[-1]}ThamSo", f"$({vn(float(v['gamma']), 2)};\\ {v['nanc']};\\ {v['k']};\\ {vn(float(v['alpha']), 4)})$")

# "Đổi khi chạy lại?": lựa chọn của lần chạy trước (experiments/old_2026-10-16, cùng giao thức, cùng hành vi bộ giải — bộ đếm
# REV-3 không đổi quỹ đạo) so với lần chạy hiện hành; mỗi bảng tính với dung sai đo từ noise.csv của chính lần chạy ấy.
OLD_RUN = "old_2026-10-16"
old_t1, old_t2, old_t3, old_noise = (load_from(OLD_RUN, n) for n in ("table1", "table2", "table3", "noise"))
old_pick = {}
if old_t1 and old_noise:
    tol_old = tol_of(old_noise)
    macro("LanTruocDungSai", vn(tol_old))
    old_pick["gamma"], old_pick["njcar"] = pick_table1(old_t1, tol_old)[5:7]
    if old_t2:
        old_pick["nanc"], old_pick["k"] = pick_pair(table2_cells(old_t2)[2], tol_old)
    if old_t3:
        old_pick["alpha"] = select_t3(rpd_table(old_t3)[0])[0]
    show = {"gamma": lambda v: vn(v, 2), "njcar": str, "nanc": str, "k": str, "alpha": lambda v: vn(v, 4)}
    for k, v in old_pick.items():
        macro(f"LanTruocChon{k.capitalize()}", show[k](v))
if boot_rows:
    lines = []
    for ten, chot, cnt, ke, gap, (lo, hi), key, val in boot_rows:
        if key in old_pick:
            same = (old_pick[key] == val) if key != "gamma" else abs(old_pick[key] - val) < 1e-9
            doi = "không" if same else f"có ({show[key](old_pick[key])})"
            macro(f"ChonDoi{key.capitalize()}", "không" if same else "có")
        else:
            doi = "---"
        lines.append(f"{ten} & {chot} & {vn(100 * cnt / BOOT_B, 0)} & {ke} & {mth(gap)} {ci_br(lo, hi, 3)} & {doi}\\\\")
    write("tom_tat_tham_so.tex", "\n".join(lines) + "\n")

# REV-10 (iv): Std hiệu chỉnh riêng trên bộ hiệu chỉnh (lưới γ × α), chọn ô có MeanRPD nhỏ nhất (hoà thì γ nhỏ hơn, rồi α nhỏ hơn).
std_tune = load("std_tune")
STD_PICK = None
if std_tune:
    mr_st, _, _ = rpd_table(std_tune)
    parse = {c: (round(float(c[1:].split("_a")[0]), 2), float(c.split("_a")[1])) for c in mr_st}
    best_c = min(mr_st, key=lambda c: (round(mr_st[c], 9), parse[c]))
    STD_PICK = parse[best_c]
    macro("StdRiengGamma", vn(STD_PICK[0], 2))
    macro("StdRiengAlpha", vn(STD_PICK[1], 4))
    if t3:
        same = abs(STD_PICK[0] - g0) < 1e-9 and abs(STD_PICK[1] - a0) < 1e-9
        macro("StdRiengSoVoiChot", "trùng với" if same else "khác")
    st_g = sorted({g for g, _ in parse.values()})
    st_a = sorted({a for _, a in parse.values()})
    macro("StdRiengTieuDe", " & ".join(vn(a, 4) for a in st_a))
    inv = {v: c for c, v in parse.items()}
    write("std_rieng.tex", "\n".join(
        f"{vn(g, 2)} & " + " & ".join((f"\\textbf{{{vn(mr_st[inv[(g, a)]])}}}" if inv[(g, a)] == best_c else vn(mr_st[inv[(g, a)]]))
                                      for a in st_a) + "\\\\" for g in st_g) + "\n")

# -----------------------------------------------------------------------------
# Bảng 4 và độ nhạy theo bộ sinh: ba phương pháp theo nhóm cỡ, so sánh theo cặp Full–Std, các mức dod/tw/vscale
# -----------------------------------------------------------------------------
def table4_summary(rows):
    """Tóm tắt một CSV dạng Bảng 4 (bộ chuẩn hoặc một mức độ nhạy).

    Trả về (MeanRPD theo phương pháp, RPD theo (phương pháp, instance), P̄ theo (phương pháp, instance),
    số liệu theo nhóm cỡ, tỉ lệ nhận đơn của Full, tổng P̄ của Full trên mọi instance). Theo nhóm: lợi nhuận và RPD
    lấy trung bình theo instance; giá trị nhận và chi phí lấy trung bình theo lần chạy.
    """
    meanrpd, detail, mean = rpd_table(rows)
    inst_of = lambda s: s.split("/")[-1]
    groups = {}
    for gname, stems in GROUPS.items():
        insts = [s for s in {i for _, i in mean} if inst_of(s) in stems]
        out = {}
        for m in METHODS:
            rs = [r for r in rows if r["config"] == m and r["instance"] in insts]
            out[m] = dict(
                profit=sum(mean[(m, s)] for s in insts) / len(insts),
                rpd=sum(detail[(m, s)] for s in insts) / len(insts),
                value=sum(float(r["value"]) for r in rs) / len(rs),
                cost=sum(float(r["cost"]) for r in rs) / len(rs),
            )
        groups[gname] = out
    full = [r for r in rows if r["config"] == "Full CP-HLNS"]
    acc = sum(int(r["accepted"]) for r in full)
    rej = sum(int(r["rejected"]) for r in full)
    profit_full = sum(mean[("Full CP-HLNS", s)] for s in {i for _, i in mean})
    return meanrpd, detail, mean, groups, acc / (acc + rej), profit_full


t4 = load("table4")
if t4:
    meanrpd, detail, mean, groups, accept_rate, profit_full = table4_summary(t4)
    lines = []
    for g, out in groups.items():
        best_m = min(METHODS, key=lambda m: out[m]["rpd"])  # in đậm phương pháp tốt nhất của nhóm, không mặc định là Full
        for i, m in enumerate(METHODS):
            o = out[m]
            lab = f"\\multirow{{3}}{{*}}{{{g}}}" if i == 0 else ""
            name = f"\\textbf{{{m}}}" if m == best_m else m
            p = f"\\textbf{{{vn(o['profit'], 0)}}}" if m == best_m else vn(o["profit"], 0)
            rp = f"\\textbf{{{vn(o['rpd'])}}}" if m == best_m else vn(o["rpd"])
            lines.append(f"{lab} & {name} & {p} & {rp} & {vn(o['value'], 0)} & {vn(o['cost'], 0)}\\\\")
        lines.append("\\midrule")
    best_all = min(METHODS, key=meanrpd.get)
    lines.append(f"\\multicolumn{{2}}{{@{{}}l}}{{MeanRPD trên 9 instance}} & & "
                 + " / ".join(f"\\textbf{{{vn(meanrpd[m])}}}" if m == best_all else vn(meanrpd[m]) for m in METHODS) + " & & \\\\")
    write("bang4.tex", "\n".join(lines) + "\n")
    for g, out in groups.items():
        macro(f"TotNhat{g}", min(METHODS, key=lambda m: out[m]["rpd"]))
    best_g4 = {g: min(METHODS, key=lambda m: out[m]["rpd"]) for g, out in groups.items()}
    if len(set(best_g4.values())) == 1:
        macro("TotNhatCau", f"cấu hình tốt nhất ở cả {len(best_g4)} nhóm là {next(iter(best_g4.values()))}".replace("cả 3 nhóm", "cả ba nhóm"))
    else:
        macro("TotNhatCau", "cấu hình tốt nhất theo nhóm là " + ", ".join(f"{m} ở nhóm {g}" for g, m in best_g4.items()))
    for m, key in zip(METHODS, ["Greedy", "Std", "Full"]):
        macro(f"BangBon{key}", vn(meanrpd[m]))
        macro(f"BangBon{key}Raw", f"{meanrpd[m]:.3f}")
        for g, out in groups.items():
            macro(f"BangBon{key}{g}", vn(out[m]["rpd"]))
            macro(f"BangBon{key}{g}Raw", f"{out[m]['rpd']:.3f}")
            macro(f"BangBon{key}{g}Profit", vn(out[m]["profit"], 0))
    # Bảng theo từng instance: P̄ của ba phương pháp và ai thắng giữa Full và Std (hoà nếu chênh < 1e-6).
    # Tệp bang4_instance.tex được ghi hai lần: lần này chưa có cột so sánh theo cặp, lần sau ghi đè kèm cột đó.
    insts = sorted({i for _, i in mean}, key=lambda s: [int(x) for x in s.split("/")[-1].split(".")])
    lines, wins = [], {"Full": 0, "Std": 0, "hoà": 0}
    for s in insts:
        vals = {m: mean[(m, s)] for m in METHODS}
        std, full = vals["CP-HLNS-Std"], vals["Full CP-HLNS"]
        diff = 100 * (full - std) / std
        if abs(full - std) < 1e-6:
            verdict, wins["hoà"] = "hoà", wins["hoà"] + 1
        elif full > std:
            verdict, wins["Full"] = f"Full ($+{vn(diff, 1)}\\%$)", wins["Full"] + 1
        else:
            verdict, wins["Std"] = f"Std ($-{vn(-diff, 1)}\\%$)", wins["Std"] + 1
        best_m = max(vals, key=vals.get)
        cells = " & ".join((f"\\textbf{{{vn(vals[m], 0)}}}" if m == best_m and verdict != "hoà" else vn(vals[m], 0)) for m in METHODS)
        lines.append(f"\\code{{{s.split('/')[-1]}}} & {cells} & {verdict}\\\\")
    write("bang4_instance.tex", "\n".join(lines) + "\n")
    macro("FullThang", str(wins["Full"]))
    macro("FullHoa", str(wins["hoà"]))
    macro("FullKem", str(wins["Std"]))
    losers = [s.split("/")[-1] for s in insts if mean[("Full CP-HLNS", s)] < mean[("CP-HLNS-Std", s)] - 1e-6]
    macro("FullKemList", ", ".join(f"\\code{{{s}}}" for s in losers))
    # So sánh theo cặp trên các lần chạy (cùng hạt giống, cùng hiện thực hoá): thắng / hoà / thua và p của kiểm định
    # Wilcoxon (zero_method="zsplit" chia đều các cặp hoà). Có ý nghĩa khi p < 0,05.
    sig_win, sig_loss, paired_lines, pvals, wl = 0, 0, {}, {}, {}
    for s in insts:
        by = defaultdict(dict)
        for r in t4:
            if r["instance"] == s:
                by[r["config"]][(r["realisation"], r["seed"])] = float(r["profit"])
        keys = sorted(by["Full CP-HLNS"])
        d = [by["Full CP-HLNS"][k] - by["CP-HLNS-Std"][k] for k in keys]
        w, t, l = sum(x > 1e-6 for x in d), sum(abs(x) <= 1e-6 for x in d), sum(x < -1e-6 for x in d)
        p = 1.0 if w + l == 0 else wilcoxon(d, zero_method="zsplit").pvalue
        pvals[s], wl[s] = p, (w, l)
        sig_win += p < 0.05 and w > l
        sig_loss += p < 0.05 and l > w
        # Instance hoà ở mọi lần chạy không có phép kiểm nào để làm: in "---" thay vì p = 1 (REV-1).
        paired_lines[s] = f"{w}/{t}/{l} & {vn(p, 3) if w + l else '---'}"
    macro("FullThangCoYNghia", str(sig_win))
    macro("FullKemCoYNghia", str(sig_loss))
    macro("CoYNghiaChuaHieuChinh", str(sum(p < 0.05 for p in pvals.values())))
    # Hiệu chỉnh Bonferroni cho một phép kiểm mỗi instance: ngưỡng 0,05 / số instance.
    bonf = 0.05 / len(insts)
    macro("BonferroniNguong", vn(bonf, 4))
    macro("BonferroniSoPhepKiem", str(len(insts)))
    macro("FullThangCoYNghiaBonferroni", str(sum(p < bonf and wl[s][0] > wl[s][1] for s, p in pvals.items())))
    macro("FullKemCoYNghiaBonferroni", str(sum(p < bonf and wl[s][1] > wl[s][0] for s, p in pvals.items())))
    macro("CoYNghiaBonferroni", str(sum(p < bonf for p in pvals.values())))
    macro("PMinBangBon", vn(min(pvals.values()), 4))
    macro("SoInstBangBon", str(len(insts)))
    lines = [ln.removesuffix("\\\\") for ln in lines]
    lines = [f"{ln} & {paired_lines[s]}\\\\" for ln, s in zip(lines, insts)]
    write("bang4_instance.tex", "\n".join(lines) + "\n")
    macro("FullKemDetail", "; ".join(
        f"\\code{{{s.split('/')[-1]}}}: ${vn(100 * (mean[('Full CP-HLNS', s)] - mean[('CP-HLNS-Std', s)]) / mean[('CP-HLNS-Std', s)], 1)}\\%$"
        for s in insts if mean[("Full CP-HLNS", s)] < mean[("CP-HLNS-Std", s)] - 1e-6))
    macro("TiLeNhan", vn(100 * accept_rate, 1))
    macro("GapGreedyStd", vn(meanrpd["Greedy-PAR"] - meanrpd["CP-HLNS-Std"], 1))
    macro("GapStdFull", vn(meanrpd["CP-HLNS-Std"] - meanrpd["Full CP-HLNS"], 2))
    macro("GapStdFullRaw", f"{meanrpd['CP-HLNS-Std'] - meanrpd['Full CP-HLNS']:.2f}")  # English abstract
    macro("GapStdFullSoVoiDungSai", "lớn hơn" if meanrpd["CP-HLNS-Std"] - meanrpd["Full CP-HLNS"] > TOL else "không vượt quá")
    if RERUN_MAX:  # hai khoảng cách chính so với chênh lệch lớn nhất giữa hai lần chạy lại Bảng 2 (bội số)
        macro("GapGreedyStdBoiChayLai", vn((meanrpd["Greedy-PAR"] - meanrpd["CP-HLNS-Std"]) / RERUN_MAX, 0))
        macro("GapStdFullBoiChayLai", vn((meanrpd["CP-HLNS-Std"] - meanrpd["Full CP-HLNS"]) / RERUN_MAX, 1))
    # Khoảng cách Greedy − Std và Std − Full theo nhóm cỡ (điểm phần trăm RPD), để kiểm câu "khoảng cách tăng theo quy mô".
    gap_g = {g: out["Greedy-PAR"]["rpd"] - out["CP-HLNS-Std"]["rpd"] for g, out in groups.items()}
    for g, out in groups.items():
        macro(f"GapGreedyStd{g}", vn(gap_g[g], 1))
        macro(f"GapGreedyStd{g}Raw", f"{gap_g[g]:.3f}")
        macro(f"GapStdFull{g}", vn(out["CP-HLNS-Std"]["rpd"] - out["Full CP-HLNS"]["rpd"], 2))
    order = [gap_g[g] for g in ["Small", "Medium", "Large"] if g in gap_g]
    macro("GapGreedyStdXuHuong", "tăng theo quy mô" if all(a < b for a, b in zip(order, order[1:]))
          else ("Large lớn hơn Small nhưng không tăng đơn điệu qua Medium" if order and order[-1] > order[0]
                else "không tăng theo quy mô"))
    # Full so với Std theo từng instance (%), chỉ xét các instance mà Full vượt Std
    vuot = {s.split("/")[-1]: 100 * (mean[("Full CP-HLNS", s)] - mean[("CP-HLNS-Std", s)]) / mean[("CP-HLNS-Std", s)] for s in insts}
    pos = {k: v for k, v in vuot.items() if v > 1e-6}
    if pos:
        macro("FullVuotMin", vn(min(pos.values()), 1))
        macro("FullVuotMax", vn(max(pos.values()), 1))
        macro("FullVuotMaxInst", f"\\code{{{max(pos, key=pos.get)}}}")
        macro("FullVuotMinInst", f"\\code{{{min(pos, key=pos.get)}}}")
    same = [s.split("/")[-1] for s in insts if len({round(mean[(m, s)], 4) for m in METHODS}) == 1]
    macro("BaCauHinhBangSo", str(len(same)))
    macro("BaCauHinhBangList", ", ".join(f"\\code{{{x}}}" for x in same) if same else "không có")
    greedy_never_better = all(mean[("Greedy-PAR", s)] <= min(mean[("CP-HLNS-Std", s)], mean[("Full CP-HLNS", s)]) + 1e-6 for s in insts)
    macro("GreedyKhongThang", "trên cả" if greedy_never_better else "không phải trên cả")
    for g, out in groups.items():
        for m, key in zip(METHODS, ["Greedy", "Std", "Full"]):
            macro(f"ChiPhiTrenGiaTri{key}{g}", vn(out[m]["cost"] / out[m]["value"], 2))
    # tỉ số (Greedy − Std) / (Std − Full): chỉ có nghĩa khi mẫu số vượt dung sai, nếu không in "không xác định"
    den = meanrpd["CP-HLNS-Std"] - meanrpd["Full CP-HLNS"]
    macro("TiSoKhoangCach", vn((meanrpd["Greedy-PAR"] - meanrpd["CP-HLNS-Std"]) / den, 1) if den > TOL else "không xác định")
    lg = groups["Large"]
    macro("LargeValueGain", vn(100 * (lg["Full CP-HLNS"]["value"] / lg["Greedy-PAR"]["value"] - 1), 1))
    cost_change = 100 * (lg["Full CP-HLNS"]["cost"] / lg["Greedy-PAR"]["cost"] - 1)
    macro("LargeCostChange", ("giảm " if cost_change < 0 else "tăng ") + vn(abs(cost_change), 1))
    # phần lợi nhuận Full hơn Greedy đến từ đâu, theo nhóm: giá trị nhận cao hơn hay chi phí thấp hơn
    for g, out in groups.items():
        dv = out["Full CP-HLNS"]["value"] - out["Greedy-PAR"]["value"]
        dc = out["Greedy-PAR"]["cost"] - out["Full CP-HLNS"]["cost"]
        macro(f"Nguon{g}", "doanh thu" if dv >= dc else "chi phí")
        macro(f"Nguon{g}Value", vn(dv, 0))
        macro(f"Nguon{g}Cost", vn(dc, 0))
        macro(f"Nguon{g}TiSo", vn(max(dv, dc) / min(dv, dc), 1) if min(dv, dc) > 0 else "---")
    nguon = {g: ("doanh thu" if out["Full CP-HLNS"]["value"] - out["Greedy-PAR"]["value"]
                 >= out["Greedy-PAR"]["cost"] - out["Full CP-HLNS"]["cost"] else "chi phí") for g, out in groups.items()}
    if len(set(nguon.values())) == 1:
        macro("NguonCau", f"Ở cả ba nhóm, phần lớn cải thiện đến từ vế {next(iter(nguon.values()))}")
    else:
        macro("NguonCau", "Phần lớn cải thiện đến từ vế " + ", ".join(f"{v} ở nhóm {g}" for g, v in nguon.items()))
    # tỉ lệ nhận đơn của Full theo nhóm, rồi khoảng tỉ lệ theo từng instance
    for g, stems in GROUPS.items():
        rs = [r for r in t4 if r["config"] == "Full CP-HLNS" and r["instance"].split("/")[-1] in stems]
        a, b = sum(int(r["accepted"]) for r in rs), sum(int(r["rejected"]) for r in rs)
        macro(f"TiLeNhan{g}", vn(100 * a / (a + b), 1))
    per_inst_rates = []
    for s in insts:
        rs = [r for r in t4 if r["config"] == "Full CP-HLNS" and r["instance"] == s]
        a, b = sum(int(r["accepted"]) for r in rs), sum(int(r["rejected"]) for r in rs)
        per_inst_rates.append(100 * a / (a + b))
    macro("TiLeNhanMin", vn(min(per_inst_rates), 1))
    macro("TiLeNhanMax", vn(max(per_inst_rates), 1))
    n_runs = len(t4)
    macro("SoLanChayBangBon", str(n_runs))

    # Các mức độ nhạy chạy 10 hiện thực hoá; mức chuẩn dùng 10 hiện thực hoá đầu của table4.csv (cùng hạt giống) cho cùng cỡ mẫu.
    t4_10 = [r for r in t4 if int(r["realisation"]) < 10]
    # Các mức độ nhạy theo bộ sinh: (nhãn, tiền tố tệp, các mức, mức chuẩn). Mức chuẩn dùng lại chính table4.csv;
    # nó chỉ được đếm một lần (ở nhóm dod) khi tổng hợp số mức Full giữ được ưu thế.
    # dod = 0,0 là mốc "giá của tính động" (REV-6), vscale = 0,5 là chế độ lợi nhuận ràng buộc (REV-12); thiếu CSV thì bỏ qua mức đó.
    levels =[("dod", "dod", ["0.0", "0.5", "0.7", "0.9", "1.0"], "0.9"), ("tw", "tw", ["2.0", "3.0", "4.0"], "3.0"),
              ("vscale", "vscale", ["0.5", "0.8", "1.0", "1.2"], "1.0")]
    lines, hold_full = [], 0
    n_levels, greedy_gaps, profits = 0, [], {}
    for label, prefix, lvls, base in levels:
        for i, lv in enumerate(lvls):
            rows = t4_10 if lv == base else load(f"table4_{prefix}{lv}")
            if not rows:
                continue
            mr, _, _, _, rate, pf = table4_summary(rows)
            profits[(label, lv)] = pf
            if lv != base or label == "dod":  # mức chuẩn chỉ đếm một lần
                n_levels += 1
                if mr["Full CP-HLNS"] <= mr["CP-HLNS-Std"]:
                    hold_full += 1
                greedy_gaps.append(mr["Greedy-PAR"] - mr["CP-HLNS-Std"])
            lab = label if i == 0 else ""
            lvs = f"\\textbf{{{vn(float(lv), 1)}}}" if lv == base else vn(float(lv), 1)
            best_m = min(METHODS, key=lambda m: mr[m])
            cells = " & ".join((f"\\textbf{{{vn(mr[m])}}}" if m == best_m else vn(mr[m])) for m in METHODS)
            lines.append(f"{lab} & {lvs} & {cells} & {vn(pf / 1e6, 3)} M & {vn(100 * rate, 1)}\\%\\\\")
            macro(f"DoNhay{label}{lv.replace('.', '')}Greedy", vn(mr["Greedy-PAR"]))
            macro(f"DoNhay{label}{lv.replace('.', '')}Std", vn(mr["CP-HLNS-Std"]))
            macro(f"DoNhay{label}{lv.replace('.', '')}Full", vn(mr["Full CP-HLNS"]))
            macro(f"DoNhay{label}{lv.replace('.', '')}Profit", vn(pf / 1e6, 2))
            macro(f"DoNhay{label}{lv.replace('.', '')}Rate", vn(100 * rate, 1))
            macro(f"DoNhay{label}{lv.replace('.', '')}StdFull", vn(mr["CP-HLNS-Std"] - mr["Full CP-HLNS"], 2))
        lines.append("\\midrule")
    write("do_nhay.tex", "\n".join(lines[:-1]) + "\n")
    macro("DoNhaySoMuc", str(n_levels))
    macro("DoNhayFullGiu", f"{hold_full}/{n_levels}")
    macro("DoNhayGreedyGapMin", vn(min(greedy_gaps), 1))
    macro("DoNhayGreedyGapMax", vn(max(greedy_gaps), 1))
    # Ba vòng lặp dưới đây duyệt lại cùng các mức (đếm mức chuẩn một lần) để lấy: các mức Full thua Std,
    # khoảng chênh Std − Full, và tỉ số (Greedy − Std) / (Std − Full).
    exceptions = []
    for label, prefix, lvls, base in levels:
        for lv in lvls:
            rows = t4_10 if lv == base else load(f"table4_{prefix}{lv}")
            if rows and (lv != base or label == "dod"):
                mr, *_ = table4_summary(rows)
                if mr["Full CP-HLNS"] > mr["CP-HLNS-Std"]:
                    exceptions.append(f"$\\mathrm{{{label}}} = {vn(float(lv), 1)}$")
    macro("DoNhayNgoaiLe", ", ".join(exceptions) if exceptions else "không có")
    gaps_sf = {}
    for label, prefix, lvls, base in levels:
        for lv in lvls:
            rows = t4_10 if lv == base else load(f"table4_{prefix}{lv}")
            if rows and (lv != base or label == "dod"):
                mr, *_ = table4_summary(rows)
                gaps_sf[f"$\\mathrm{{{label}}} = {vn(float(lv), 1)}$"] = mr["CP-HLNS-Std"] - mr["Full CP-HLNS"]
    if gaps_sf:
        # các mức mà ưu thế Std − Full không vượt dung sai chọn (tức nằm trong mức nhiễu lặp lại)
        in_noise = [k for k, v in gaps_sf.items() if v <= TOL]
        macro("DoNhayStdFullTrongNhieu", str(len(in_noise)))
        macro("DoNhayStdFullTrongNhieuList", ", ".join(in_noise) if in_noise else "không có")
        macro("DoNhayStdFullTrongNhieuGap", ", ".join(f"${vn(gaps_sf[k], 2)}$" for k in in_noise) if in_noise else "---")
        macro("DoNhayStdFullNgoaiNhieu", f"{len(gaps_sf) - len(in_noise)}/{len(gaps_sf)}")
        # REV-15 (PL-3): "ngoại lệ là …, nơi Std và Full gần như trùng nhau" chỉ đúng khi có ngoại lệ và mọi ngoại lệ
        # đều nằm trong dung sai.
        if not exceptions:
            macro("DoNhayNgoaiLeCau", "không có mức nào Full kém Std")
        elif all(e in in_noise for e in exceptions):
            macro("DoNhayNgoaiLeCau", f"ngoại lệ là {', '.join(exceptions)}, nơi Std và Full gần như trùng nhau")
        else:
            macro("DoNhayNgoaiLeCau", f"ngoại lệ là {', '.join(exceptions)}, nơi Std tốt hơn Full")
        macro("DoNhayStdFullMin", vn(min(gaps_sf.values()), 2))
        if RERUN_MAX:  # số mức mà Std − Full vượt cả chênh lệch lớn nhất giữa hai lần chạy lại Bảng 2
            macro("DoNhayStdFullVuotChayLai", f"{sum(v > RERUN_MAX for v in gaps_sf.values())}/{len(gaps_sf)}")
        macro("DoNhayStdFullMax", vn(max(gaps_sf.values()), 2))
        macro("DoNhayStdFullMaxAt", max(gaps_sf, key=gaps_sf.get))
        macro("DoNhayStdFullMinAt", min(gaps_sf, key=gaps_sf.get))
    gg = []
    for label, prefix, lvls, base in levels:
        for lv in lvls:
            rows = t4_10 if lv == base else load(f"table4_{prefix}{lv}")
            if rows and (lv != base or label == "dod"):
                mr, *_ = table4_summary(rows)
                den = mr["CP-HLNS-Std"] - mr["Full CP-HLNS"]
                # Tỉ số (Greedy − Std) / (Std − Full) chỉ có nghĩa khi mẫu số vượt dung sai; nếu không là không xác định.
                gg.append((mr["Greedy-PAR"] - mr["CP-HLNS-Std"]) / den if den > TOL else None)
    pos_r = [x for x in gg if x is not None]
    macro("DoNhayTiSoMin", vn(min(pos_r), 1) if pos_r else "không xác định")
    macro("DoNhayTiSoMax", vn(max(pos_r), 1) if pos_r else "không xác định")
    macro("DoNhayTiSoKhongXacDinh", str(sum(x is None for x in gg)))
    dods = [profits[("dod", lv)] for lv in ["0.0", "0.5", "0.7", "0.9", "1.0"] if ("dod", lv) in profits]
    macro("DoNhayDodDonDieu", "giảm đơn điệu" if all(a > b for a, b in zip(dods, dods[1:])) else "không đơn điệu")

# -----------------------------------------------------------------------------
# REV-1: phép kiểm chính cho JCAR (Full − Std) trên Bảng 4 (30 hiện thực hoá) và trên mọi mức độ nhạy
# -----------------------------------------------------------------------------
FULL, STD, GREEDY = METHODS[2], METHODS[1], METHODS[0]
SET_NAMES = {"VuaLon": "Medium + Large", "TatCa": "Cả 9 instance", "Nho": "Small"}
stem_of = lambda s: s.split("/")[-1]
group_of = lambda s: next(g for g, st in GROUPS.items() if stem_of(s) in st)
if t4:
    t4_10 = [r for r in t4 if int(r["realisation"]) < 10]
    d_main = paired_rel(t4, FULL, STD)
    res_main = {key: paired_test(d_main, stems) for key, stems in SETS.items()}
    for key, res in res_main.items():
        paired_macros(f"Jcar{key}", res)
    paired_macros("JcarChinh", res_main["VuaLon"])  # tập chính khai báo trước (D8): 6 instance Medium + Large
    write("jcar_kiem_dinh.tex", "\n".join(
        f"{SET_NAMES[k]} & {r['n']} & {ci_text(r)} & {vp(r['p'])} & {ci_br(r['t_lo'], r['t_hi'])} & "
        f"{ci_br(r['boot_lo'], r['boot_hi'])} & {r['w']}/{r['t']}/{r['l']} & {vp(r['sign_p'])}\\\\" for k, r in res_main.items()) + "\n")
    # Theo từng instance (mô tả): Δ̄_s, CI bootstrap trong instance, thắng / hoà / thua; instance hoà toàn bộ in "---".
    rng = np.random.default_rng(PAIRED_SEED)
    lines = []
    for s, v in d_main.items():
        v = np.array(v)
        w, l = int((v > 1e-9).sum()), int((v < -1e-9).sum())
        if w + l == 0:
            lines.append(f"\\code{{{stem_of(s)}}} & {group_of(s)} & --- & --- & 0/{len(v)}/0\\\\")
            continue
        lo, hi = ci_of(v[rng.integers(0, len(v), size=(PAIRED_B, len(v)))].mean(axis=1))
        lines.append(f"\\code{{{stem_of(s)}}} & {group_of(s)} & {mth(v.mean(), 2)} & {ci_br(lo, hi)} & {w}/{len(v) - w - l}/{l}\\\\")
    write("jcar_instance.tex", "\n".join(lines) + "\n")
    macro("SoHienThucHoaBangBon", str(len({r["realisation"] for r in t4})))
    # Tóm tắt (REV-7): Full so với Greedy-PAR, cùng phép kiểm.
    d_fg = paired_rel(t4, FULL, GREEDY)
    for key, stems in SETS.items():
        paired_macros(f"FullGreedy{key}", paired_test(d_fg, stems))
    # REV-16: số bước lặp trung bình mỗi lần chạy (và mỗi thời điểm quyết định) của Std và Full trên Bảng 4.
    for m_, key in [(STD, "Std"), (FULL, "Full")]:
        rs = [r for r in t4 if r["config"] == m_]
        macro(f"BuocLapTB{key}", vn(statistics.mean(int(r["iterations"]) for r in rs), 0))
        macro(f"BuocLapMoiEpoch{key}", vn(sum(int(r["iterations"]) for r in rs) / sum(int(r["epochs"]) for r in rs), 0))
    # REV-7/REV-13: số cặp (lần chạy) Greedy-PAR hơn Std, mức hơn lớn nhất, và dải số cặp ấy qua các mức độ nhạy; dải
    # (Greedy − Std)/Std theo lần chạy ở nhóm Small.
    d_gs = paired_rel(t4, GREEDY, STD)
    gs = [x for v in d_gs.values() for x in v]
    macro("GreedyHonStdSoCap", str(sum(x > 1e-9 for x in gs)))
    macro("GreedyHonStdTongCap", str(len(gs)))
    macro("GreedyHonStdMax", vn(max(gs), 1))
    small = [x for s_, v in d_gs.items() if stem_of(s_) in GROUPS["Small"] for x in v]
    macro("SmallGreedyStdMin", vn(min(small), 1))
    macro("SmallGreedyStdMax", vn(max(small), 1))
    var_counts = []
    for lab, pre, lvls, base in levels:
        for lv in lvls:
            if lv != base:
                rows = load(f"table4_{pre}{lv}")
                if rows:
                    xs = [x for v in paired_rel(rows, GREEDY, STD).values() for x in v]
                    var_counts.append((sum(x > 1e-9 for x in xs), len(xs)))
    if var_counts:
        macro("GreedyHonStdDoNhayMin", str(min(c for c, _ in var_counts)))
        macro("GreedyHonStdDoNhayMax", str(max(c for c, _ in var_counts)))
        macro("GreedyHonStdDoNhayTongCap", str(max(n for _, n in var_counts)))  # số cặp mỗi mức (9 instance × 10)
    # REV-13: dữ liệu hộp (Δ % Full − Std theo lần chạy) cho pgfplots, một dòng `\addplot` mỗi instance theo thứ tự bảng;
    # râu là phân vị 10 và 90, hộp là tứ phân vị. Dùng trong một môi trường `axis` (thư viện `statistics`).
    lines = []
    for i, (s_, v) in enumerate(d_main.items(), start=1):
        q10, q25, q50, q75, q90 = np.percentile(v, [10, 25, 50, 75, 90])
        lines.append(f"\\addplot+[boxplot prepared={{draw position={i}, lower whisker={q10:.3f}, lower quartile={q25:.3f}, "
                     f"median={q50:.3f}, upper quartile={q75:.3f}, upper whisker={q90:.3f}}}] coordinates {{}};")
    write("boxplot_delta.tex", "\n".join(lines) + "\n")
    macro("BoxplotNhan", ",".join(f"{{{stem_of(s_)}}}" for s_ in d_main))
    # REV-14: hiệu MeanRPD Std − Full của các lần chạy trước (niên biểu, Phụ lục A): lần A (experiments/old_2026-10-15) và lần C
    # (experiments/old_2026-10-16); lần B: experiments/old_2026-10-15b (Bảng 2 lưới K đặc tả, Bảng 3 lưới α đặc tả, Bảng 4 với
    # (γ, n_anc, K, α) = (0,25; 8; 2; 0,99)). Lần D là lần hiện hành (`\GapStdFull`, mã `\PhienBanBangBon`).
    macro("PhienBanBangBon", f"\\code{{{t4[0]['git_rev']}}}")
    for tag, folder in [("A", "old_2026-10-15"), ("B", "old_2026-10-15b"), ("C", "old_2026-10-16")]:
        rows = load_from(folder, "table4")
        if rows:
            mr = rpd_table(rows)[0]
            macro(f"GapStdFullLan{tag}", vn(mr[STD] - mr[FULL], 2))
            macro(f"PhienBanLan{tag}", f"\\code{{{rows[0]['git_rev']}}}")

    # Cùng phép kiểm trên mọi mức độ nhạy (10 hiện thực hoá; mức chuẩn là 10 hiện thực hoá đầu của table4.csv).
    lines, pos = [], {"VuaLon": 0, "TatCa": 0}
    distinct = {"VuaLon": [], "TatCa": []}  # (tên mức, là mức chuẩn?, CI nằm hẳn trên 0?, p < 0,05?) theo mức khác nhau
    n_lv = 0
    for label, prefix, lvls, base in levels:
        first = True  # nhãn nhóm in ở dòng đầu tiên có dữ liệu
        for lv in lvls:
            rows = t4_10 if lv == base else load(f"table4_{prefix}{lv}")
            if not rows:
                continue
            d = paired_rel(rows, FULL, STD)
            rs = {k: paired_test(d, SETS[k]) for k in ("VuaLon", "TatCa")}
            key = f"DoNhay{label}{lv.replace('.', '')}Jcar"
            for k, r in rs.items():
                ghi_ci(f"{key}{k}", r)
                for nm, v in [("Hieu", vn(r["est"], 2)), ("CiDuoi", vn_ci(r["lo"], 2)), ("CiTren", vn_ci(r["hi"], 2)), ("P", vp(r["p"]))]:
                    macro(f"{key}{k}{nm}", v)
                pos[k] += r["lo"] > 0
            if lv != base or label == "dod":  # đếm mỗi mức khác nhau một lần (mức chuẩn chỉ một lần, ở nhóm dod)
                ten = "mức chuẩn" if lv == base else f"$\\mathrm{{{label}}} = {vn(float(lv), 1)}$"
                for k, r in rs.items():
                    distinct[k].append((ten, lv == base, r["lo"] > 0, r["p"] < 0.05))
            n_lv += 1
            lvs = f"\\textbf{{{vn(float(lv), 1)}}}" if lv == base else vn(float(lv), 1)
            lines.append(f"{label if first else ''} & {lvs} & {ci_text(rs['VuaLon'])} & {vp(rs['VuaLon']['p'])} & "
                         f"{ci_text(rs['TatCa'])} & {vp(rs['TatCa']['p'])}\\\\")
            first = False
        lines.append("\\midrule")
    write("do_nhay_jcar.tex", "\n".join(lines[:-1]) + "\n")
    macro("DoNhayJcarSoMuc", str(n_lv))
    for k in pos:  # số mức (đếm cả mức chuẩn) mà CI 95 % của Δ̄ nằm hẳn trên 0
        macro(f"DoNhayJcar{k}CiDuong", f"{pos[k]}/{n_lv}")
    # Theo mức khác nhau (mức chuẩn đếm một lần): số mức CI nằm hẳn trên 0, danh sách các mức ấy ngoài mức chuẩn, số mức có
    # p < 0,05, và các mức mà CI và p không khớp nhau (một bên có ý nghĩa, bên kia không).
    def ds(xs):
        return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " và " + xs[-1] if xs else "không có mức nào"
    for k, rows_k in distinct.items():
        n_d = len(rows_k)
        macro(f"DoNhayJcar{k}SoMucKhacNhau", str(n_d))
        macro(f"DoNhayJcar{k}CiDuongMuc", f"{sum(c for _, _, c, _ in rows_k)}/{n_d}")
        macro(f"DoNhayJcar{k}CiDuongList", ds([t for t, b, c, _ in rows_k if c and not b]))
        macro(f"DoNhayJcar{k}PDuoiMuc", f"{sum(q for *_, q in rows_k)}/{n_d}")
        lech = [t for t, _, c, q in rows_k if c != q]
        macro(f"DoNhayJcar{k}KhongKhopSo", str(len(lech)))
        macro(f"DoNhayJcar{k}KhongKhopList", ds(lech))

# -----------------------------------------------------------------------------
# REV-2: lặp lại Bảng 4 trên cùng 10 hiện thực hoá (lần chạy trước experiments/old_2026-10-16 so với lần chạy hiện hành)
# -----------------------------------------------------------------------------
old4 = load_from(OLD_RUN, "table4")
if t4 and old4:
    lap_lai = []  # (tên trường hợp, CI không chứa 0?, p < 0,05?) cho câu tổng hợp `\LapLaiCau`
    for tag, rows in [("LapLaiCu", old4), ("LapLaiMoiMuoi", t4_10)]:
        d = paired_rel(rows, FULL, STD)
        for k in ("VuaLon", "TatCa"):
            r_ = paired_test(d, SETS[k])
            paired_macros(f"{tag}{k}", r_)
            ten = ("lần chạy trước" if tag == "LapLaiCu" else "lần chạy này") + (", Medium và Large" if k == "VuaLon"
                                                                                  else ", cả chín instance")
            lap_lai.append((f"{ten}, $p = {vp(r_['p'])}$", not (r_["lo"] <= 0 <= r_["hi"]), r_["p"] < 0.05))
        mr = rpd_table(rows)[0]
        macro(f"{tag}GapStdFull", vn(mr[STD] - mr[FULL], 2))
    # REV-2 sau khi sửa bootstrap (Stage 4.5, C-1): câu tổng hợp bốn trường hợp mười hiện thực hoá, sinh từ dữ liệu.
    sig = [t for t, c, q in lap_lai if c and q]
    non = [t for t, c, q in lap_lai if not c and not q]
    lech = [t for t, c, q in lap_lai if c != q]
    cau = f"{len(sig)} có khoảng tin cậy không chứa $0$ và $p < 0{{,}}05$"
    if non:
        cau += f", {len(non)} có khoảng tin cậy chứa $0$ và $p \\ge 0{{,}}05$ ({'; '.join(non)})"
    if lech:
        cau += f"; khoảng tin cậy và $p$ không khớp nhau ở {'; '.join(lech)}"
    macro("LapLaiCau", cau)
    key = lambda r: (r["instance"], r["config"], r["realisation"], r["seed"])
    p_old = {key(r): float(r["profit"]) for r in old4}
    same = [k for k in (key(r) for r in t4_10) if k in p_old]
    p_new = {key(r): float(r["profit"]) for r in t4_10}
    lech = [abs(p_new[k] - p_old[k]) / max(1.0, abs(p_old[k])) for k in same]
    macro("LapLaiSoLanChay", str(len(same)))
    macro("LapLaiSoLanChayTrung", str(sum(x <= 1e-9 for x in lech)))
    macro("LapLaiLechMax", vn(100 * max(lech), 1) if lech else "0")
    macro("LapLaiPhienBanCu", f"\\code{{{old4[0]['git_rev']}}}")

# -----------------------------------------------------------------------------
# REV-13: phân phối của Δ (Full − Std) trên mọi cặp, rủi ro đuôi, tỉ lệ lần chạy thua Greedy-PAR
# -----------------------------------------------------------------------------
if t4:
    pooled = np.array([x for v in d_main.values() for x in v])
    n_p = len(pooled)
    macro("PhanPhoiSoCap", str(n_p))
    macro("PhanPhoiFullHon", vn(100 * (pooled > 1e-9).mean(), 1))
    macro("PhanPhoiFullKem", vn(100 * (pooled < -1e-9).mean(), 1))
    macro("PhanPhoiHoa", vn(100 * (abs(pooled) <= 1e-9).mean(), 1))
    for q in (10, 50, 90):
        macro(f"PhanPhoiQ{q}", vn(float(np.percentile(pooled, q)), 2))
    macro("PhanPhoiMin", vn(float(pooled.min()), 1))
    macro("PhanPhoiMax", vn(float(pooled.max()), 1))
    lose = {}
    for m, key in [(STD, "Std"), (FULL, "Full")]:  # lần chạy mà phương pháp có tìm kiếm thua Greedy-PAR (cùng cặp)
        d = paired_rel(t4, m, GREEDY)
        allv = np.array([x for v in d.values() for x in v])
        lose[m] = {s: float((np.array(v) < -1e-9).mean()) for s, v in d.items()}
        macro(f"PhanPhoi{key}ThuaGreedy", vn(100 * (allv < -1e-9).mean(), 1))
        macro(f"PhanPhoi{key}ThuaGreedySo", str(int((allv < -1e-9).sum())))
        macro(f"PhanPhoi{key}ThuaGreedyMax", vn(float(-allv.min()), 1) if (allv < -1e-9).any() else "0")
    lines = []
    for s, v in d_main.items():
        v = np.array(v)
        qs = " & ".join(mth(float(x), 1) for x in np.percentile(v, [0, 10, 50, 90, 100]))
        lines.append(f"\\code{{{stem_of(s)}}} & {qs} & {vn(100 * lose[STD][s], 0)} & {vn(100 * lose[FULL][s], 0)}\\\\")
    write("phan_phoi.tex", "\n".join(lines) + "\n")

# -----------------------------------------------------------------------------
# REV-3, REV-12, REV-17: bộ đếm hoạt động của Full trên Bảng 4 (JCAR, cặp PAR-SP-R, phân rã từ chối, drone, độ trễ quyết định)
# -----------------------------------------------------------------------------
if t4 and "jcar_new_gain" in t4[0]:
    full_rows = [r for r in t4 if r["config"] == FULL]
    sets = {**{g: [r for r in full_rows if stem_of(r["instance"]) in st] for g, st in GROUPS.items()}, "TatCa": full_rows}
    avg = lambda rs, c: statistics.mean(float(r[c]) for r in rs)
    lines = []
    for g, rs in sets.items():
        vals = {c: avg(rs, c) for c in ["jcar", "jcar_success", "jcar_accepted", "jcar_new_gain", "jcar_best", "jcar_rollback"]}
        share = 100 * vals["jcar_new_gain"] / vals["jcar_accepted"] if vals["jcar_accepted"] else float("nan")
        for c, nm in [("jcar", "Goi"), ("jcar_success", "ThanhCong"), ("jcar_accepted", "DuocNhan"), ("jcar_new_gain", "DonMoi"),
                      ("jcar_best", "Best"), ("jcar_rollback", "QuayLui")]:
            macro(f"Jcar{nm}{g}", vn(vals[c], 1))
        macro(f"JcarDonMoiTiLe{g}", vn(share, 1))
        name = "Cả 9 instance" if g == "TatCa" else g
        lines.append(f"{name} & " + " & ".join(vn(vals[c], 0 if c in ('jcar', 'jcar_success', 'jcar_accepted') else 1)
                                                 for c in vals) + f" & {vn(share, 1)}\\\\")
    write("jcar_hoat_dong.tex", "\n".join(lines) + "\n")
    macro("JcarDonMoiSoLanChayCo", str(sum(int(r["jcar_new_gain"]) > 0 for r in full_rows)))
    macro("JcarSoLanChay", str(len(full_rows)))
    # Instance mà Full trùng khít Std ở mọi lần chạy: JCAR vẫn được gọi, có cho đơn mới không?
    tie_insts = [s for s, v in d_main.items() if all(abs(x) <= 1e-9 for x in v)]
    macro("JcarInstHoaList", ", ".join(f"\\code{{{stem_of(s)}}}" for s in tie_insts) if tie_insts else "không có")
    tie_rows = [r for r in full_rows if r["instance"] in tie_insts]
    macro("JcarInstHoaGoi", vn(avg(tie_rows, "jcar"), 0) if tie_rows else "---")
    macro("JcarInstHoaDonMoi", vn(avg(tie_rows, "jcar_new_gain"), 2) if tie_rows else "---")
    # Tương quan hạng (9 instance) giữa số lần JCAR cho đơn mới mỗi lần chạy và Δ̄_s: cơ chế "phá thiên lệch cam kết trước" dự báo
    # tương quan dương.
    gain = [avg([r for r in full_rows if r["instance"] == s], "jcar_new_gain") for s in d_main]
    rho = spearmanr(gain, [statistics.mean(v) for v in d_main.values()])
    macro("JcarDonMoiTuongQuan", vn(float(rho.statistic), 2) if rho.statistic == rho.statistic else "---")
    macro("JcarDonMoiTuongQuanP", vp(float(rho.pvalue)))

    # Phân rã từ chối, nhận theo tam phân vị d(0, i), nhận qua cặp, độ trễ quyết định; thêm dòng cho vscale = 0,5 (REV-12).
    def tertile_sizes(n):
        return [sum(1 for k in range(n) if 3 * k // n == t) for t in range(3)]

    horizon = {}  # T của từng instance (đọc từ dataset), để quy độ trễ quyết định về bước lưới T/H

    def close_of(inst):
        if inst not in horizon:
            set_, stem = inst.split("/")
            path = os.path.join(ROOT, "dataset", set_, f"{stem}_r0.json")
            horizon[inst] = json.load(open(path))["close"] if os.path.exists(path) else float("nan")
        return horizon[inst]

    def ops(rs, g):
        rej = sum(int(r["rejected"]) for r in rs)
        acc = sum(int(r["accepted"]) for r in rs)
        tot = acc + rej
        parts = [100 * sum(int(r[c]) for r in rs) / max(1, rej) for c in ["rej_infeasible", "rej_unprofitable", "rej_capacity"]]
        sizes = [sum(tertile_sizes(int(r["accepted"]) + int(r["rejected"]))[t] for r in rs) for t in range(3)]
        terc = [100 * sum(int(r[c]) for r in rs) / max(1, sizes[t]) for t, c in enumerate(["acc_near", "acc_mid", "acc_far"])]
        pair = 100 * sum(int(r["pair_accepted"]) for r in rs) / max(1, acc)
        neg = avg(rs, "pair_neg_accepted")
        # độ trễ trung bình chia cho bước lưới T/H (cột `epochs` là H + 1); khoảng 50 % nếu đơn đến đều trong mỗi bước
        delay = statistics.mean(float(r["decision_delay"]) / (close_of(r["instance"]) / (int(r["epochs"]) - 1)) for r in rs)
        for nm, v, nd in [("TiLeNhan", 100 * acc / tot, 1), ("TuChoiKhongKhaThi", parts[0], 1), ("TuChoiKhongLai", parts[1], 1),
                          ("TuChoiNangLuc", parts[2], 1), ("NhanGan", terc[0], 1), ("NhanGiua", terc[1], 1), ("NhanXa", terc[2], 1),
                          ("NhanQuaCap", pair, 1), ("CapAm", neg, 2), ("DoTreQuyetDinh", avg(rs, "decision_delay"), 0),
                          ("DoTreQuyetDinhTiLe", 100 * delay, 0)]:
            macro(f"VanHanh{nm}{g}", vn(v, nd))
        macro(f"VanHanhCapAmTong{g}", str(sum(int(r["pair_neg_accepted"]) for r in rs)))
        return [100 * acc / tot, *parts, *terc, pair, neg]

    lines = []
    for g, rs in sets.items():
        v = ops(rs, g)
        name = "Cả 9 instance" if g == "TatCa" else g
        lines.append(f"{name} & " + " & ".join(vn(x, 1) for x in v[:-1]) + f" & {vn(v[-1], 2)}\\\\")
    vs05 = [r for r in load("table4_vscale0.5") if r["config"] == FULL]
    if vs05 and "rej_infeasible" in vs05[0]:
        v = ops(vs05, "Vscale05")
        lines.append("\\midrule")
        lines.append("vscale $= 0{,}5$ & " + " & ".join(vn(x, 1) for x in v[:-1]) + f" & {vn(v[-1], 2)}\\\\")
    write("tu_choi.tex", "\n".join(lines) + "\n")

    # REV-17: phần yêu cầu và phần giá trị được nhận do drone phục vụ.
    lines = []
    for g, rs in sets.items():
        dn = 100 * sum(int(r["drone_served"]) for r in rs) / max(1, sum(int(r["accepted"]) for r in rs))
        dv = 100 * sum(float(r["drone_value"]) for r in rs) / max(1.0, sum(float(r["value"]) for r in rs))
        macro(f"DroneTiLeDon{g}", vn(dn, 1))
        macro(f"DroneTiLeGiaTri{g}", vn(dv, 1))
        name = "Cả 9 instance" if g == "TatCa" else g
        lines.append(f"{name} & {vn(dn, 1)} & {vn(dv, 1)}\\\\")
    write("drone.tex", "\n".join(lines) + "\n")

# -----------------------------------------------------------------------------
# REV-5: Bảng 4 tại hai điểm vận hành thay thế (10 hiện thực hoá), so với điểm chốt trên cùng 10 hiện thực hoá đầu
# -----------------------------------------------------------------------------
if t4:
    lines = []
    r0 = t4[0]
    points = [("Chot", "Điểm chốt", t4_10, (float(r0["gamma"]), r0["n_anc"], r0["k"], float(r0["alpha"])))]
    for i in ("1", "2"):
        rows = load(f"table4_alt{i}")
        if rows:
            r1 = rows[0]
            points.append((i, f"Thay thế {i}", rows, (float(r1["gamma"]), r1["n_anc"], r1["k"], float(r1["alpha"]))))
    holds = 0
    alt_main = []  # kết quả phép kiểm chính (Medium + Large) ở các điểm thay thế, cho câu tóm tắt sinh tự động
    for key, name, rows, (g, a, k, al) in points:
        mr = rpd_table(rows)[0]
        d = paired_rel(rows, FULL, STD)
        rs = {s: paired_test(d, SETS[s]) for s in ("VuaLon", "TatCa")}
        order = mr[GREEDY] > mr[STD] >= mr[FULL]  # Greedy < Std ≤ Full theo lợi nhuận
        holds += order and key != "Chot"
        if key != "Chot":
            alt_main.append(rs["VuaLon"])
        pre = f"DiemThayThe{key}"
        for m, nm in zip(METHODS, ["Greedy", "Std", "Full"]):
            macro(f"{pre}{nm}", vn(mr[m]))
        macro(f"{pre}ThuBac", "giữ" if order else "không giữ")
        for s, r in rs.items():
            ghi_ci(f"{pre}Jcar{s}", r)
            for nm, v in [("Hieu", vn(r["est"], 2)), ("CiDuoi", vn_ci(r["lo"], 2)), ("CiTren", vn_ci(r["hi"], 2)), ("P", vp(r["p"]))]:
                macro(f"{pre}Jcar{s}{nm}", v)
        macro(f"{pre}JcarDau", "dương" if rs["TatCa"]["est"] > 1e-9 else ("âm" if rs["TatCa"]["est"] < -1e-9 else "bằng 0"))
        lines.append(f"{name} & $({vn(g, 2)};\\ {a};\\ {k};\\ {vn(al, 4)})$ & " + " / ".join(vn(mr[m]) for m in METHODS)
                     + f" & {ci_text(rs['VuaLon'])} & {ci_text(rs['TatCa'])} & {'giữ' if order else 'không giữ'}\\\\")
    write("diem_thay_the.tex", "\n".join(lines) + "\n")
    if len(points) > 1:
        macro("DiemThayTheThuBacGiu", f"{holds}/{len(points) - 1}")
        so = {1: "một", 2: "hai", 3: "ba"}
        n_alt = len(alt_main)
        n_pos = sum(r["est"] > 1e-9 for r in alt_main)
        n_ci0 = sum(r["lo"] <= 0 <= r["hi"] for r in alt_main)
        dau = (f"dương ở cả {so.get(n_alt, n_alt)} điểm" if n_pos == n_alt
               else (f"dương ở {n_pos}/{n_alt} điểm" if n_pos else "không dương ở điểm nào"))
        ci = ("nhưng khoảng tin cậy ở mọi điểm thay thế đều chứa $0$" if n_ci0 == n_alt
              else ("và khoảng tin cậy ở mọi điểm thay thế đều không chứa $0$" if n_ci0 == 0
                    else f"khoảng tin cậy chứa $0$ ở {n_ci0}/{n_alt} điểm"))
        macro("DiemThayTheJcarCau", f"hiệu Full so với Std trên Medium và Large {dau}, {ci}")

# -----------------------------------------------------------------------------
# REV-6: giá của tính động: Full ở dod = 0 (mọi yêu cầu biết từ đầu) so với dod = 0,9, với ngân sách chuẩn và gấp 5
# -----------------------------------------------------------------------------
dod0 = load("table4_dod0.0")
if t4 and dod0:
    x5, dod0_x5 = load("table4_x5"), load("table4_dod0.0_x5")
    pbar = lambda rows, m=FULL: {stem_of(s): v for (c, s), v in mean_profit(rows).items() if c == m}
    total = lambda rows, m=FULL: sum(pbar(rows, m).values())
    base9, base0 = pbar(t4_10), pbar(dod0)
    ratio = 100 * total(t4_10) / total(dod0)
    per_inst = [100 * base9[s] / base0[s] for s in base0 if s in base9 and base0[s] > 0]
    macro("GiaDongDodKhongLoiNhuan", vn(total(dod0) / 1e6, 2))
    macro("GiaDongTiSo", vn(ratio, 1))
    macro("GiaDongPhanTram", vn(100 - ratio, 1))
    macro("GiaDongTiSoTB", vn(statistics.mean(per_inst), 1))
    macro("GiaDongPhanTramTB", vn(100 - statistics.mean(per_inst), 1))
    macro("GiaDongTiSoMin", vn(min(per_inst), 1))
    macro("GiaDongTiSoMax", vn(max(per_inst), 1))
    std_ratio = 100 * total(t4_10, STD) / total(dod0, STD)
    macro("GiaDongStdTiSo", vn(std_ratio, 1))
    jc = statistics.mean(statistics.mean(v) for v in d_main.values())  # Δ̄ JCAR trên 9 instance (%)
    macro("GiaDongBoiJcar", vn((100 - statistics.mean(per_inst)) / jc, 0) if abs(jc) > 0.01 else "---")
    lines = []
    for lv in ["0.0", "0.5", "0.7", "0.9", "1.0"]:
        rows = t4_10 if lv == "0.9" else load(f"table4_dod{lv}")
        if rows:
            lines.append(f"{vn(float(lv), 1)} & 0{{,}}2 & {vn(total(rows) / 1e6, 3)} & {vn(100 * total(rows) / total(dod0), 1)}\\\\")
    if x5 and dod0_x5:
        r5 = 100 * total(x5) / total(dod0_x5)
        macro("GiaDongTiSoXNam", vn(r5, 1))
        macro("GiaDongPhanTramXNam", vn(100 - r5, 1))
        macro("NganSachXNamDodKhongTang", vn(100 * (total(dod0_x5) / total(dod0) - 1), 1))
        macro("NganSachXNamDodChinTang", vn(100 * (total(x5) / total(t4_10) - 1), 1))
        lines.append("\\midrule")
        lines.append(f"0{{,}}0 & 1{{,}}0 & {vn(total(dod0_x5) / 1e6, 3)} & {vn(100.0, 1)}\\\\")
        lines.append(f"0{{,}}9 & 1{{,}}0 & {vn(total(x5) / 1e6, 3)} & {vn(r5, 1)}\\\\")
    write("gia_tinh_dong.tex", "\n".join(lines) + "\n")

# -----------------------------------------------------------------------------
# REV-10: ablation trên bộ kiểm thử (30 hiện thực hoá, ghép cặp với table4.csv): Full so với từng biến thể
# -----------------------------------------------------------------------------
abl = load("ablation")
if t4 and abl:
    both = t4 + abl
    variants = [(STD, "Std", "CP-HLNS-Std (tham số của Full)"), ("Std-tuned", "StdRieng", "CP-HLNS-Std hiệu chỉnh riêng"),
                ("Full-noSA", "KhongSA", "Full không SA"), ("Full-PAR-S", "ParS", "Full với PAR-S ($n_{\\mathrm{anc}} = 0$)"),
                ("Greedy-PAR+LS", "GreedyLS", "Greedy-PAR + cải thiện cục bộ"), (GREEDY, "Greedy", "Greedy-PAR")]
    lines = []
    for cfg, key, name in variants:
        d = paired_rel(both, FULL, cfg)
        if not d:
            continue
        rs = {s: paired_test(d, SETS[s]) for s in ("VuaLon", "TatCa")}
        for s, r in rs.items():
            paired_macros(f"Abl{key}{s}", r)
        r9 = rs["TatCa"]
        lines.append(f"{name} & {ci_text(rs['VuaLon'])} & {vp(rs['VuaLon']['p'])} & {ci_text(r9)} & {vp(r9['p'])} & "
                     f"{r9['w']}/{r9['t']}/{r9['l']}\\\\")
    write("ablation.tex", "\n".join(lines) + "\n")
    d = paired_rel(both, "Std-tuned", STD)  # Std hiệu chỉnh riêng so với Std dùng tham số của Full
    if d:
        for s in ("VuaLon", "TatCa"):
            paired_macros(f"AblStdRiengSoVoiStd{s}", paired_test(d, SETS[s]))

# -----------------------------------------------------------------------------
# Độ nhạy theo H: tổng P̄ trên chín instance cho mỗi H, so với H tốt nhất và với H = 40
# -----------------------------------------------------------------------------
hs = load("hsens")
if hs:
    mean = mean_profit(hs)
    cfgs = sorted({c for c, _ in mean}, key=lambda c: int(c[1:]))
    insts = sorted({s for _, s in mean})
    lines = []
    total = {c: sum(mean[(c, s)] for s in insts) for c in cfgs}
    best = max(total, key=total.get)
    acc = {c: sum(int(r["accepted"]) for r in hs if r["config"] == c) / sum(1 for r in hs if r["config"] == c) for c in cfgs}
    wall = {c: statistics.mean(float(r["wall_time"]) for r in hs if r["config"] == c) for c in cfgs}
    for c in cfgs:
        t = f"\\textbf{{{vn(total[c], 0)}}}" if c == best else vn(total[c], 0)
        lines.append(f"{c[1:]} & {t} & {vn(100 * (total[c] / total[best] - 1), 2)} & {vn(acc[c], 1)} & {vn(wall[c], 1)}\\\\")
    write("hsens.tex", "\n".join(lines) + "\n")
    macro("HsensBest", best[1:])
    if "H40" in total:
        for c in cfgs:
            macro(f"Hsens{c[1:]}SoVoiBonMuoi", vn(100 * (total[c] / total["H40"] - 1), 1))
    macro("HsensRuns", str(len(hs)))
    if "H40" in wall:  # thời gian chạy trung bình so với H = 40 (lần), cho câu "gấp hai và gấp bốn"
        for c in cfgs:
            macro(f"Hsens{c[1:]}ThoiGianSoVoiBonMuoi", vn(wall[c] / wall["H40"], 1))
    for c in cfgs:
        macro(f"Hsens{c[1:]}Rel", vn(100 * (total[c] / total[best] - 1), 2))

# REV-11: tách tần suất quyết định khỏi tổng ngân sách. hsens.csv: 0,2 s mỗi epoch (tổng ngân sách tăng theo H);
# hsens_tong.csv: tổng ngân sách cố định 8,2 s, mỗi epoch 8,2/(H + 1) s. Mỗi nhánh: tổng P̄ trên chín instance so với H = 40 của
# chính nhánh đó, và số bước lặp mỗi epoch (gộp: tổng bước lặp / tổng epoch). Bảng hai nhánh đặt cạnh nhau.
hs_tong = load("hsens_tong")
if hs and hs_tong:
    def branch(rows):
        mean = mean_profit(rows)
        cfgs = sorted({c for c, _ in mean}, key=lambda c: int(c[1:]))
        insts = sorted({s for _, s in mean})
        total = {c: sum(mean[(c, s)] for s in insts) for c in cfgs}
        it = {c: sum(int(r["iterations"]) for r in rows if r["config"] == c) / sum(int(r["epochs"]) for r in rows if r["config"] == c)
              for c in cfgs}
        budget = {c: float(next(r["epoch_limit"] for r in rows if r["config"] == c)) for c in cfgs}
        return cfgs, total, it, budget

    c1, tot1, it1, _ = branch(hs)
    c2, tot2, it2, bud2 = branch(hs_tong)
    lines = []
    for c in c1:
        rel1 = 100 * (tot1[c] / tot1["H40"] - 1)
        rel2 = 100 * (tot2[c] / tot2["H40"] - 1) if c in tot2 else float("nan")
        lines.append(f"{c[1:]} & {mth(rel1, 2)} & {vn(it1[c], 0)} & {vn(bud2.get(c, float('nan')), 3)} & {mth(rel2, 2)} & "
                     f"{vn(it2.get(c, float('nan')), 0)}\\\\")
        macro(f"Hsens{c[1:]}BuocMoiEpoch", vn(it1[c], 0))
        if c in tot2:
            macro(f"HsensTong{c[1:]}SoVoiBonMuoi", vn(rel2, 1))
            macro(f"HsensTong{c[1:]}BuocMoiEpoch", vn(it2[c], 0))
            macro(f"HsensTong{c[1:]}NganSach", vn(bud2[c], 3))
    write("hsens_hai_nhanh.tex", "\n".join(lines) + "\n")
    macro("HsensTongBest", max(tot2, key=tot2.get)[1:])
    macro("HsensTongNganSachTong", vn(8.2, 1))
    macro("HsensSoLanChayMoiH", str(len(hs) // len(c1)))
    # "Ngân sách gấp 4–5 thì tăng H hay tăng ngân sách mỗi epoch?": H = 160 với 0,2 s/epoch (tổng 32,2 s) so với H = 40 với
    # 1,0 s/epoch (table4_x5.csv, tổng 41 s), cả hai so với H = 40 với 0,2 s/epoch trên cùng 10 hiện thực hoá đầu.
    x5 = load("table4_x5")
    if x5 and "H160" in tot1:
        tot_x5 = sum(v for (c, s), v in mean_profit(x5).items())
        macro("NganSachXNamSoVoiBonMuoi", vn(100 * (tot_x5 / tot1["H40"] - 1), 1))
        macro("NganSachHMotSauMuoiSoVoiBonMuoi", vn(100 * (tot1["H160"] / tot1["H40"] - 1), 1))

# -----------------------------------------------------------------------------
# Chẩn đoán (`--experiment diag`, experiments/diag_*.csv): các số đo của Mục 5.2–5.3 và Phụ lục B
# -----------------------------------------------------------------------------
lst = lambda xs: ", ".join(str(x) for x in xs)

# Thống kê dữ liệu, một dòng mỗi tệp: hai bộ gốc, bộ sinh bằng phép kẹp cũ theo e_i (kep_e), bộ hiện hành (hien_tai).
du_lieu = load("diag_du_lieu")
if du_lieu:
    grp = lambda g, *sets: [r for r in du_lieu if r["group"] == g and (not sets or r["set"] in sets)]
    f = lambda rows, c: [float(r[c]) for r in rows]
    stem = lambda r: re.sub(r"(_r\d+)?\.json$", "", r["file"])

    def per_source(rows, c):
        """Trung bình cột `c` theo nguồn (gộp các hiện thực hoá của cùng một nguồn)."""
        acc = defaultdict(list)
        for r in rows:
            acc[(r["set"], stem(r))].append(float(r[c]))
        return [statistics.mean(v) for v in acc.values()]

    w3, wtw = grp("goc", "WithTimeWindows3"), grp("goc", "WithTimeWindows")
    if w3:  # bộ "động" thứ hai thực chất là tĩnh: t^rel = e_i / 10 000
        macro("GocTinhSoTep", str(len(w3)))
        macro("GocTinhSoTepEChia", str(sum(float(r["trel_eq_e1e4_share"]) >= 1 - 1e-12 for r in w3)))
        macro("GocTinhMaxTrel", vn(max(f(w3, "max_trel")), 3))
        macro("GocTinhChanTroiMax", vn(max(f(w3, "close")), 0))
    if wtw:  # bộ gốc còn lại: t^rel dồn trong nửa đầu chân trời
        macro("GocDongSoTep", str(len(wtw)))
        macro("GocDongMaxTrelTMin", vn(min(f(wtw, "max_trel_over_t")), 2))
        macro("GocDongMaxTrelTMax", vn(max(f(wtw, "max_trel_over_t")), 2))
        macro("GocDongEpochCuoiMin", str(min(int(r["last_new_epoch"]) for r in wtw)))
        macro("GocDongEpochCuoiMax", str(max(int(r["last_new_epoch"]) for r in wtw)))
    ke = grp("kep_e")
    if ke:  # quy tắc kẹp cũ theo e_i, sinh lại trên 14 nguồn hiện hành × 10 hiện thực hoá
        macro("KepESoTep", str(len(ke)))
        macro("KepESoNguon", str(len({(r["set"], stem(r)) for r in ke})))
        macro("KepEMaxTrelTMin", vn(min(per_source(ke, "max_trel_over_t")), 2))
        macro("KepEMaxTrelTMax", vn(max(per_source(ke, "max_trel_over_t")), 2))
        macro("KepEEpochCuoiMin", str(min(int(r["last_new_epoch"]) for r in ke)))
        macro("KepEEpochCuoiMax", str(max(int(r["last_new_epoch"]) for r in ke)))
        macro("KepEBangEMin", vn(100 * min(per_source(ke, "trel_eq_e_share")), 0))
        macro("KepEBangEMax", vn(100 * max(per_source(ke, "trel_eq_e_share")), 0))
        macro("KepETinhMax", vn(100 * max(per_source(ke, "static_share")), 0))
    ht = grp("hien_tai")
    if ht:
        macro("NguonMaxETMin", vn(min(f(ht, "max_e_over_t")), 2))
        macro("NguonMaxETMax", vn(max(f(ht, "max_e_over_t")), 2))
        # Phụ lục B: tỉ lệ yêu cầu (trên tổng số yêu cầu) mà chuyến drone riêng rời kho sớm nhất bị loại oan vì L^D tính
        # cả thời gian chờ, nhưng khả thi khi lùi giờ rời; đo trên bộ hiện hành.
        n_all = sum(int(r["n"]) for r in ht)
        macro("DroneLuiGioTiLe", vn(100 * sum(float(r["drone_shift_share"]) * int(r["n"]) for r in ht) / n_all, 1))
        # Lưới bước cố định so với H cố định (Mục 5.3): số thời điểm quyết định ⌈T/Δ⌉ + 1 trên 14 nguồn.
        macro("LuoiCoDinhBuoc", vn(float(ht[0]["step"]), 0))
        macro("LuoiCoDinhMin", str(min(int(r["epochs_fixed_step"]) for r in ht)))
        macro("LuoiCoDinhMax", str(max(int(r["epochs_fixed_step"]) for r in ht)))

# Bảng `tab:don_bay`: năm biến thể của 100.10.1 gốc, trung bình trên các hạt giống (max |Q| lấy lớn nhất).
don_bay = load("diag_don_bay")
if don_bay:
    names = {"goc": ("gốc", "Goc"), "doi_xe_x2": ("đội xe $\\times 2$", "DoiXeX2"), "doi_xe_x4": ("đội xe $\\times 4$", "DoiXeX4"),
             "cua_so_x3": ("cửa sổ thời gian $\\times 3$", "CuaSoX3"),
             "cua_so_x3_doi_xe_x2": ("cửa sổ $\\times 3$ $+$ đội xe $\\times 2$", "CuaSoX3DoiXeX2")}
    rows_by = defaultdict(list)
    for r in don_bay:
        rows_by[r["variant"]].append(r)
    stats_by = {v: dict(q_sum=statistics.mean(int(r["q_sum"]) for r in rs), q_max=max(int(r["q_max"]) for r in rs),
                        distinct=statistics.mean(int(r["distinct"]) for r in rs)) for v, rs in rows_by.items()}
    top = max(stats_by, key=lambda v: stats_by[v]["distinct"])
    lines = []
    for v in names:
        if v not in stats_by:
            continue
        st = stats_by[v]
        cells = [names[v][0], vn(st["q_sum"], 0), str(st["q_max"]), vn(st["distinct"], 0)]
        if v == top:
            cells = [f"\\textbf{{{c}}}" for c in cells]
        lines.append(" & ".join(cells) + "\\\\")
        macro(f"DonBay{names[v][1]}QTong", vn(st["q_sum"], 0))
        macro(f"DonBay{names[v][1]}QMax", str(st["q_max"]))
        macro(f"DonBay{names[v][1]}KhacBiet", vn(st["distinct"], 0))
    write("don_bay.tex", "\n".join(lines) + "\n")
    macro("DonBaySoHatGiong", str(len(rows_by[top])))

# Bộ hiệu chỉnh cũ ở dạng gốc (tw = 1) và chỉ nới cửa sổ (tw = 3, giữ t^rel của tệp): số giá trị lợi nhuận khác nhau trên
# mọi lần chạy của mỗi instance, và cỡ |Q(S)| (chỉ tính các epoch có |Q| > 0) cùng q̂ = ⌈γ|Q|⌉ lớn nhất theo γ.
goc = load("diag_goc")
if goc:
    order = ["WithTimeWindows/10.5.1", "WithTimeWindows3/12.10.2", "WithTimeWindows/20.5.4", "WithTimeWindows/50.40.4", "WithTimeWindows/100.10.1"]
    for tw, key in [("1", "TwMot"), ("3", "TwBa")]:
        rs = [r for r in goc if r["tw"] == tw]
        if not rs:
            continue
        counts = [len({r["profit"] for r in rs if r["instance"] == i}) for i in order if any(r["instance"] == i for r in rs)]
        macro(f"Goc{key}SoGiaTriList", lst(counts))
        macro(f"Goc{key}SoGiaTriMax", str(max(counts)))
        macro(f"Goc{key}SoInstPhanBiet", str(sum(c > 1 for c in counts)))
        macro(f"Goc{key}LanChayMoiInst", str(len(rs) // len(counts)))
        macro(f"Goc{key}SoCauHinh", str(len({r["config"] for r in rs})))
        qmin = min((int(r["q_min"]) for r in rs if int(r["q_max"]) > 0), default=0)
        qmax = max(int(r["q_max"]) for r in rs)
        macro(f"Goc{key}QMin", str(qmin))
        macro(f"Goc{key}QMax", str(qmax))
        for g in SPEC_GAMMAS:  # ⌈·⌉ với sai số dấu phẩy động như `removal_target` (γ·|Q| tính trong f64)
            macro(f"Goc{key}QHatMax{round(g*100):02d}", str(math.ceil(g * qmax - 1e-9)))
        macro(f"Goc{key}QHatMaxTatCa", str(math.ceil(max(SPEC_GAMMAS) * qmax - 1e-9)))

# Nguồn 10–20 khách qua phép biến đổi chuẩn và năm nguồn của bộ hiệu chỉnh: số giá trị P̄ (trung bình ba lần chạy đầu)
# khác nhau giữa mười hai cấu hình lưới đặc tả của Bảng 1.
def distinct_means(rows):
    m = mean_profit(rows)
    return {i: len({round(v, 4) for (c, s), v in m.items() if s == i}) for i in sorted({s for _, s in m})}


nho = load("diag_nguon_nho")
if nho:
    d = distinct_means(nho)
    macro("NguonNhoList", ", ".join(f"\\code{{{i.split('/')[-1]}}}" for i in d))
    macro("NguonNhoSoGiaTriList", lst(d.values()))
    macro("NguonNhoSoGiaTriMax", str(max(d.values())))
if t1:
    first3 = [r for r in t1 if int(r["realisation"]) < 3 and round(float(r["gamma"]), 2) in SPEC_GAMMAS]
    d = distinct_means(first3)
    macro("HieuChinhBaLanSoGiaTriList", lst(d.values()))
    macro("HieuChinhBaLanSoGiaTriMin", str(min(d.values())))

# -----------------------------------------------------------------------------
# Mã nguồn: số tệp, số dòng, số dòng không phải comment/dòng trống, số unit test (Mục 5.1, Kết luận)
# -----------------------------------------------------------------------------
src_files = sorted(glob.glob(os.path.join(ROOT, "src", "**", "*.rs"), recursive=True))
if src_files:
    src_lines = [ln for p in src_files for ln in open(p, encoding="utf-8").read().splitlines()]
    code = [ln for ln in src_lines if ln.strip() and not ln.strip().startswith("//")]
    macro("SoTepNguon", str(len(src_files)))
    macro("SoDongMa", vn(len(src_lines), 0))
    macro("SoDongMaThuc", vn(len(code), 0))
    macro("SoKiemThu", str(sum(ln.strip() == "#[test]" for ln in src_lines)))

# Tham số được chọn nằm ở biên lưới của nó (sau mọi mở rộng lưới), để mục hạn chế nêu được bằng macro.
if o_bien:
    edge = [ten for ten, at in o_bien.values() if at]
    macro("ThamSoOBienSo", str(len(edge)))
    macro("ThamSoOBienList", ", ".join(edge) if edge else "không tham số nào")
    # REV-15: câu hạn chế ở Ch6 sinh trọn theo số tham số ở biên (không gõ cứng "hai tham số này"); vế "không phân biệt
    # được" chỉ viết khi khoảng tin cậy so với mức kế tiếp (Bảng độ tin cậy tham số) của mọi tham số ở biên chứa 0.
    def ci_chua_khong(key):
        lo, hi = macros.get(f"Boot{key[:-4]}KeTiepCiDuoi"), macros.get(f"Boot{key[:-4]}KeTiepCiTren")
        if lo is None or hi is None:
            return None
        f = lambda x: float(x.replace("{,}", ".").replace("$", ""))
        return f(lo) <= 0 <= f(hi)
    edge_keys = [k for k, (ten, at) in o_bien.items() if at]
    dai_tu = "tham số này" if len(edge) == 1 else "các tham số này"
    if not edge:
        macro("ThamSoOBienCau", "Sau các lần mở rộng, không tham số nào còn ở biên lưới.")
        macro("ThamSoOBienHuong", "")
    else:
        ci0 = [ci_chua_khong(k) for k in edge_keys]
        if all(c is True for c in ci0):
            tail = (f"các mức kề biên của {dai_tu} không phân biệt được trong nhiễu, "
                    "nên chưa loại trừ được khả năng một giá trị ngoài lưới cho kết quả khác")
        else:
            tail = "vì thế chưa loại trừ được khả năng một giá trị ngoài lưới cho kết quả khác"
        macro("ThamSoOBienCau", f"Sau các lần mở rộng, chỉ {', '.join(edge)} còn ở biên lưới; {tail}.")
        macro("ThamSoOBienHuong", f"các giá trị ngoài biên lưới của {', '.join(edge)}, ")

# Ch6 (PL-1): "với đúng lưới của tài liệu, điểm vận hành sẽ khác" sinh theo việc quy tắc chọn trên phần lưới của đặc tả
# có cho cùng bộ tham số hay không (so chuỗi đã định dạng của cùng một hàm `vn`).
_cap = [("GammaStarLuoiDacTa", "GammaStar", "$\\gamma$"), ("NjcarStarLuoiDacTa", "NjcarStar", "$n_{\\mathrm{JCAR}}$"),
        ("NancStarLuoiDacTa", "NancStar", "$n_{\\mathrm{anc}}$"), ("KStarLuoiDacTa", "KStar", "$K$"),
        ("AlphaStarLuoiDacTa", "AlphaStar", "$\\alpha$")]
if all(a in macros and b in macros for a, b, _ in _cap):
    lech = [f"{t} thành ${macros[a]}$" for a, b, t in _cap if macros[a] != macros[b]]
    macro("LuoiDacTaCau", ("chỉ dùng đúng lưới của tài liệu, quy tắc chọn sẽ đổi " + ", ".join(lech)) if lech
          else "chỉ dùng đúng lưới của tài liệu, quy tắc chọn vẫn cho cùng bộ tham số")

# -----------------------------------------------------------------------------
# Kiểm bất biến trên mọi lần chạy: ba bộ đếm của mọi CSV phải bằng 0, nếu không thì dừng, không ghi số liệu
# -----------------------------------------------------------------------------
main_files = ["pilot", "noise", "table1", "table2", "table3", "table4"]
extra_files = [f"table4_{s}" for s in ["dod0.5", "dod0.7", "dod1.0", "tw2.0", "tw4.0", "vscale0.8", "vscale1.2"]] + ["hsens"]
# Các khối bổ sung của đợt sửa Stage 4 (REV-5, REV-6, REV-10, REV-11, REV-12).
rev_files = ["table4_dod0.0", "table4_vscale0.5", "table4_x5", "table4_dod0.0_x5", "table4_alt1", "table4_alt2", "std_tune", "ablation",
             "hsens_tong"]
# Các lần chạy chẩn đoán (diag_du_lieu không chạy bộ giải nên không có bộ đếm bất biến).
diag_files = ["diag_don_bay", "diag_goc", "diag_nguon_nho"]
all_rows = [r for f in main_files + extra_files + rev_files + diag_files for r in load(f)]
# Chỉ dừng khi ghi số liệu cho luận văn: `--pick` chạy giữa giao thức, lúc các CSV phía sau còn là của lần chạy cũ.
missing = [f for f in main_files + extra_files + rev_files + diag_files if load(f) and "commitment_violations" not in load(f)[0]]
if missing and not PICK:
    sys.exit(f"CSV cũ thiếu cột bất biến, cần chạy lại: {missing}")
violations = sum(int(r["commitment_violations"]) + int(r["continuation_repairs"]) + int(r["split_failures"])
                 for r in all_rows if "commitment_violations" in r)
if violations and not PICK:
    sys.exit(f"BẤT BIẾN VỠ: {violations} vi phạm trong các CSV — xem experiments/logs/")
macro("ViPhamBatBien", str(violations))

# -----------------------------------------------------------------------------
# Stage 4.5 (N-1): hệ quả của việc sửa bootstrap hai tầng trên mọi CI đã báo cáo, so với bản cài sai `cluster_cu` (cùng hạt
# giống): số CI chuyển từ chứa 0 sang không chứa 0 (`SuaBootSangKhongChua`), theo chiều ngược lại (`SuaBootSangChua`), trong đó
# số chuyển theo hướng có lợi cho phương pháp đứng trước trong phép so sánh, tức cận dưới vượt lên trên 0 (`SuaBootSangDuong`),
# và tổng số CI (`SuaBootSoCi`, mỗi phép tính đếm một lần).
def chua0(lo, hi):
    return lo <= 0 <= hi


# Hai phép tính có CI nhưng không in ở đâu trong luận văn: không thuộc tập "đã báo cáo" mà câu ở Ch5 nói tới.
CI_KHONG_IN = {"FullGreedyNho", "AblStdRiengSoVoiStdTatCa"}
ci_bao_cao = {k: v for k, v in ci_bao_cao.items() if not set(v) <= CI_KHONG_IN}
macro("SuaBootSoCi", str(len(ci_bao_cao)))
_sang = [k for k in ci_bao_cao if chua0(k[2], k[3]) and not chua0(k[0], k[1])]
macro("SuaBootSangKhongChua", str(len(_sang)))
macro("SuaBootSangDuong", str(sum(k[0] > 0 for k in _sang)))
macro("SuaBootSangChua", str(sum(not chua0(k[2], k[3]) and chua0(k[0], k[1]) for k in ci_bao_cao)))
macro("SuaBootHep", str(sum(k[1] - k[0] < k[3] - k[2] for k in ci_bao_cao)))
for k in _sang:
    print("SuaBoot: chứa 0 → không chứa 0:", ", ".join(ci_bao_cao[k]), file=sys.stderr)

# Đầu ra: tổng số lần chạy, rồi in giá trị chọn (`--pick`) hoặc ghi so_lieu.tex
# -----------------------------------------------------------------------------
n_main = sum(len(load(f)) for f in main_files)
n_extra = sum(len(load(f)) for f in extra_files)
macro("SoLanChayChinh", vn(n_main, 0))
macro("SoLanChayBoSung", vn(n_extra, 0))
macro("SoLanChayTong", vn(n_main + n_extra, 0))
macro("SoLanChayChanDoan", vn(sum(len(load(f)) for f in diag_files), 0))
n_rev = sum(len(load(f)) for f in rev_files)
macro("SoLanChaySuaDoi", vn(n_rev, 0))  # các khối bổ sung của đợt sửa Stage 4 (chưa tính vào SoLanChayTong)
macro("SoLanChayTatCa", vn(n_main + n_extra + n_rev + sum(len(load(f)) for f in diag_files), 0))
for key, f in [("DodKhong", "table4_dod0.0"), ("VscaleNamMuoi", "table4_vscale0.5"), ("XNam", "table4_x5"), ("DodKhongXNam", "table4_dod0.0_x5"),
               ("ThayThe", "table4_alt1"), ("StdRieng", "std_tune"), ("Ablation", "ablation"), ("HsensTong", "hsens_tong")]:
    if load(f):
        macro(f"SoLanChay{key}", vn(len(load(f)), 0))
# Thời gian máy của toàn bộ các lần chạy có cột wall_time (giờ CPU), để nêu chi phí tính toán của giao thức.
macro("ThoiGianMayGio", vn(sum(float(r["wall_time"]) for f in main_files + extra_files + rev_files + diag_files
                               for r in load(f) if "wall_time" in r) / 3600, 1))
# Số lần chạy của từng giai đoạn (Bảng `tab:giao_thuc` và chú thích các bảng)
for key, f in [("Pilot", "pilot"), ("Nhieu", "noise"), ("BangMot", "table1"), ("BangHai", "table2"), ("BangBa", "table3")]:
    macro(f"SoLanChay{key}", vn(len(load(f)), 0))
sens = [len(load(f)) for f in extra_files if f.startswith("table4_") and load(f)]
if sens:
    macro("SoLanChayDoNhayMoiMuc", vn(max(sens), 0))

if PICK:
    # Bảng chưa chạy cho giá trị rỗng; phía gọi (`need` trong run_experiments.py) tự kiểm.
    for var, key in [("ALPHA_PILOT", "AlphaPilotRaw"), ("GAMMA", "GammaStarRaw"), ("NJCAR", "NjcarStar"),
                     ("NANC", "NancStar"), ("K", "KStar"), ("ALPHA_STAR", "AlphaStarRaw")]:
        print(f"{var}={macros.get(key, '')}")
    # Điểm vận hành thay thế (REV-5) và Std hiệu chỉnh riêng (REV-10).
    for name, v in ALT.items():
        print(f"{name}_GAMMA={v['gamma']}\n{name}_NANC={v['nanc']}\n{name}_K={v['k']}\n{name}_ALPHA={v['alpha']}")
    if STD_PICK:
        print(f"STD_GAMMA={STD_PICK[0]:.2f}\nSTD_ALPHA={STD_PICK[1]}")
    sys.exit(0)

write("so_lieu.tex", "% Sinh tự động bởi scripts/make_tables.py — không sửa tay.\n"
      + "".join(f"\\newcommand{{\\{tex_name(k)}}}{{{v}}}\n" for k, v in sorted(macros.items())))
print(f"đã ghi {len(macros)} macro và {len(os.listdir(OUT)) - 1} bảng vào {OUT}")
for k in ["NrefVal", "AlphaPilot", "GammaStar", "NjcarStar", "NancStar", "KStar", "AlphaStar", "BangBonGreedy", "BangBonStd", "BangBonFull", "FullThang", "FullKem", "DoNhayFullGiu"]:
    print(f"  {k:>16} = {macros.get(k)}")
