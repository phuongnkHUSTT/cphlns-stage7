#!/usr/bin/env python3
# Created by Nguyễn Tùng Dương on 16/09/2026.
"""Chạy trọn giao thức thực nghiệm: sinh dữ liệu, pilot, đo nhiễu, Bảng 1–4, các bảng độ nhạy, và các khối bổ sung của
đợt sửa Stage 4 (docs/pipeline/stage3/quyet_dinh_bien_tap.md): Bảng 4 với 30 hiện thực hoá (REV-2), mốc dod = 0 và ngân sách gấp 5
(REV-6), điểm vận hành thay thế (REV-5), ablation (REV-10), H theo tổng ngân sách cố định (REV-11), vscale = 0,5 (REV-12).

Vị trí trong luồng số liệu (docs/CODE_GUIDE.md, mục 7.1): đây là `make experiments`; đầu ra là `experiments/*.csv`
(nhật ký từng bước ở `experiments/logs/`), sau đó `make tables` biến CSV thành bảng và macro cho luận văn.

Chạy tiếp được: một bước bị bỏ qua khi CSV của nó đủ số dòng, do đúng phiên bản bộ giải hiện tại sinh ra
và dùng đúng tham số mong đợi. Giá trị chọn ở bảng trước được đọc lại bằng `make_tables.py --pick`, và
`CALIBRATED_*` được ghi vào src/config.rs trước Bảng 4.

Chạy trên 4 luồng: máy có 4 nhân hiệu năng và 6 nhân tiết kiệm, còn ngân sách mỗi epoch tính theo đồng hồ,
nên trộn hai loại nhân sẽ khiến số vòng lặp của một lần chạy phụ thuộc vào nơi nó được xếp lịch.

Chạy: python3 scripts/run_experiments.py [--dry-run]   (--dry-run chỉ in các lệnh, không chạy gì)
"""
import csv
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
DRY = "--dry-run" in sys.argv
os.environ.setdefault("RAYON_NUM_THREADS", "4")
LOG = os.path.join("experiments", "logs")
os.makedirs(LOG, exist_ok=True)

# Lệnh gọi bộ giải và tuỳ chọn chung: ngân sách 0,2 giây mỗi epoch, H = 40, 10 lần chạy mỗi (cấu hình, instance).
# Bộ đọc tham số của bộ giải lấy lần xuất hiện ĐẦU TIÊN của một khoá, nên không được lặp khoá: BENCH không kèm `runs=`.
CARGO = ["cargo", "run", "--release", "-q", "--"]
COMMON = ["epoch=0.2", "epochs=40", "runs=10"]
BENCH = ["--experiment", "table4", "preset=calibrated", "epoch=0.2", "epochs=40", "pergroup=3"]
# Bộ kiểm thử có 30 hiện thực hoá (REV-2): Bảng 4 và ablation chạy cả 30; độ nhạy và các khối khác dùng 10 hiện thực hoá đầu.
BENCH_REPS = 30


# -----------------------------------------------------------------------------
# Hàm phụ trợ: gọi bộ giải, kiểm CSV đã xong chưa, đọc giá trị đã chọn, ghi CALIBRATED_*
# -----------------------------------------------------------------------------

def run(args, log):
    """Chạy bộ giải với `args`; stdout và stderr (cảnh báo bất biến) ghi vào experiments/logs/<log>.log."""
    print("$", " ".join(CARGO + args), ">", f"{LOG}/{log}.log", flush=True)
    if DRY:
        return
    with open(os.path.join(LOG, f"{log}.log"), "w") as f:
        subprocess.run(CARGO + args, stdout=f, stderr=subprocess.STDOUT, check=True)


def solver_rev():
    """Cùng phiên bản với `git_rev` trong src/experiment.rs, nhưng không kèm dấu `+dirty`."""
    return subprocess.check_output(["git", "log", "-1", "--format=%h", "--", "src", ":(exclude)src/config.rs",
                                    "Cargo.toml", "Cargo.lock"], text=True).strip()


def done_csv(name, rows, by_config=None, **expect):
    """CSV đã xong: đủ `rows` dòng, mọi dòng do phiên bản bộ giải hiện tại sinh ra, và chạy với đúng các tham số `expect`
    (cộng thêm `by_config[nhãn cấu hình]` cho các dòng của cấu hình đó, khi các cấu hình trong cùng CSV dùng tham số khác nhau).
    Thiếu cột được kiểm (CSV của phiên bản cũ) cũng là chưa xong."""
    path = os.path.join("experiments", f"{name}.csv")
    if not os.path.exists(path):
        return False
    with open(path) as f:
        data = list(csv.DictReader(f))
    if len(data) < rows or any(r.get("git_rev", "").split("+")[0] != solver_rev() for r in data):
        return False
    want = lambda r: {**expect, **(by_config or {}).get(r.get("config"), {})}
    return all(k in r and abs(float(r[k]) - float(v)) < 1e-9 for r in data for k, v in want(r).items())


def picks():
    """Các giá trị đã chọn do `make_tables.py --pick` tính từ CSV hiện có: ALPHA_PILOT, GAMMA, NJCAR, NANC, K, ALPHA_STAR
    (quy tắc của đặc tả); ALT1_*, ALT2_* (điểm vận hành thay thế của REV-5, từ tần suất chọn bootstrap); STD_GAMMA, STD_ALPHA
    (Std hiệu chỉnh riêng, REV-10)."""
    out = subprocess.check_output([sys.executable, "scripts/make_tables.py", "--pick"], text=True)
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def need(p, *keys):
    """Lấy các khoá `keys` từ `picks()`; dừng hẳn nếu thiếu (bảng nguồn của giá trị đó chưa chạy xong). Ở `--dry-run` giá trị
    thiếu được thay bằng tên khoá để vẫn in được trọn trình tự lệnh."""
    for k in keys:
        if not p.get(k):
            if DRY:
                p[k] = f"<{k}>"
                continue
            sys.exit(f"thiếu {k} — bảng nguồn của nó chưa chạy xong")
    return [p[k] for k in keys]


def set_calibrated(gamma, njcar, nanc, k, alpha):
    """Ghi các giá trị đã chọn vào khối `CALIBRATED_*` của src/config.rs rồi biên dịch lại.

    config.rs nằm ngoài `git_rev`, nên bước này không làm các CSV đã có bị coi là cũ.
    """
    path = os.path.join("src", "config.rs")
    src = open(path).read()
    for name, value in [("GAMMA: f64", gamma), ("N_JCAR: usize", njcar), ("N_ANC: usize", nanc),
                        ("K: usize", k), ("ALPHA: f64", alpha)]:
        src, n = re.subn(rf"^pub const CALIBRATED_{name} = .*;$", f"pub const CALIBRATED_{name} = {value};", src, flags=re.M)
        assert n == 1, name
    print(f"CALIBRATED_* = gamma={gamma} njcar={njcar} nanc={nanc} k={k} alpha={alpha}")
    if DRY:
        return
    open(path, "w").write(src)
    subprocess.run(["cargo", "build", "--release", "-q"], check=True)


# -----------------------------------------------------------------------------
# Giao thức: mỗi bước chỉ chạy khi CSV của nó chưa xong. Số dòng mong đợi = cấu hình × instance × lần chạy.
# -----------------------------------------------------------------------------

# Sinh dữ liệu: tất định nên chạy lại luôn cũng ra đúng các tệp cũ. Bộ kiểm thử có BENCH_REPS hiện thực hoá; hiện thực hoá
# r chỉ phụ thuộc (nguồn, r), nên r0–r9 trùng từng bit với bộ 10 hiện thực hoá trước đây (REV-2).
run(["--gen-calibration", f"benchreps={BENCH_REPS}"], "gen")

# Pilot: 1 cấu hình × 5 instance × 3 lần chạy = 15 dòng → α của pilot.
if not done_csv("pilot", 15):
    run(["--experiment", "pilot", "epoch=0.2", "epochs=40"], "pilot")
(alpha_pilot,) = need(picks(), "ALPHA_PILOT")

# Nhiễu lặp lại: cấu hình tâm Bảng 1 lặp NOISE_REPS lần (10 × 5 × 10 = 500 dòng, 45 cặp lần lặp); phân vị 95 % của
# |MeanRPD_i − MeanRPD_j| trên các cặp đặt dung sai gần hoà dùng khi chọn ở Bảng 1–2 (make_tables.py).
NOISE_REPS = 10
if not done_csv("noise", NOISE_REPS * 50, alpha=alpha_pilot):
    run(["--experiment", "noise", f"alpha={alpha_pilot}", f"reps={NOISE_REPS}", *COMMON], "noise")

# Bảng 1: γ × n_JCAR với lưới γ mở rộng tới 0,35 (lệch có ghi chú so với lưới 0,05–0,20 của Experiment.pdf, để bước chọn
# không bị chặn ở biên trên 0,20), 7 × 3 × 5 × 10 = 1050 dòng → γ*, n*_JCAR. Lưới γ mở rộng nay là một phần của Bảng 1.
GAMMAS = "0.05,0.10,0.15,0.20,0.25,0.30,0.35"
if not done_csv("table1", 7 * 3 * 50, alpha=alpha_pilot):
    run(["--experiment", "table1", f"alpha={alpha_pilot}", f"gammas={GAMMAS}", *COMMON], "table1")
gamma, njcar = need(picks(), "GAMMA", "NJCAR")

# Bảng 2: n_anc × K với lưới K mở rộng xuống 1 (lệch có ghi chú so với lưới {2, 4, 6} của Experiment.pdf, để bước chọn
# không bị chặn ở biên dưới K = 2), 3 × 4 × 5 × 10 = 600 dòng → n*_anc, K*.
KS = "1,2,4,6"
if not done_csv("table2", 3 * 4 * 50, gamma=gamma, n_jcar=njcar, alpha=alpha_pilot):
    run(["--experiment", "table2", f"gamma={gamma}", f"njcar={njcar}", f"alpha={alpha_pilot}", f"ks={KS}", *COMMON], "table2")
nanc, k = need(picks(), "NANC", "K")

# Bảng 3: α với lưới mở rộng xuống 0,95 và 0,97 (lệch có ghi chú so với lưới 0,99–0,9995 của Experiment.pdf, để α* không
# bị chặn ở biên dưới 0,99), 6 × 5 × 10 = 300 dòng → α*.
ALPHAS = "0.95,0.97,0.99,0.995,0.999,0.9995"
if not done_csv("table3", 6 * 50, gamma=gamma, n_jcar=njcar, n_anc=nanc, k=k):
    run(["--experiment", "table3", f"gamma={gamma}", f"njcar={njcar}", f"nanc={nanc}", f"k={k}", f"alphas={ALPHAS}", *COMMON],
        "table3")
(alpha_star,) = need(picks(), "ALPHA_STAR")

# Chốt bộ tham số; mọi bước sau chạy với `preset=calibrated` và được kiểm theo FINAL.
set_calibrated(gamma, njcar, nanc, k, alpha_star)
FINAL = dict(gamma=gamma, n_jcar=njcar, n_anc=nanc, k=k, alpha=alpha_star)

# Bảng 4 (REV-2): 3 phương pháp × 9 instance × 30 lần chạy = 810 dòng; 10 lần chạy đầu trùng (hiện thực hoá, hạt giống) với
# Bảng 4 của lần chạy trước (experiments/old_2026-10-16/table4.csv), nên so được như một phép lặp.
if not done_csv("table4", 3 * 9 * BENCH_REPS, **FINAL):
    run([*BENCH, f"runs={BENCH_REPS}"], "table4")

# Độ nhạy theo bộ sinh: mỗi mức (dod, tw, vscale; đổi một núm mỗi lần) có bộ dữ liệu riêng, rồi chạy lại Bảng 4 trên đó.
# dod = 0,0 là mốc "giá của tính động" (REV-6: mọi yêu cầu biết từ t = 0, cùng vị trí và giá trị); vscale = 0,5 là chế độ lợi
# nhuận thực sự ràng buộc (REV-12).
for suffix, gen in [(f"_dod{d}", ["tw=3.0", f"dod={d}", "span=0.9"]) for d in ["0.0", "0.5", "0.7", "1.0"]] \
        + [(f"_tw{w}", [f"tw={w}", "dod=0.9", "span=0.9"]) for w in ["2.0", "4.0"]] \
        + [(f"_vscale{v}", ["tw=3.0", "dod=0.9", "span=0.9", f"vscale={v}"]) for v in ["0.5", "0.8", "1.2"]]:
    run(["--gen-calibration", *gen, "reps=10", f"suffix={suffix}"], f"gen{suffix}")
    if not done_csv(f"table4{suffix}", 270, **FINAL):
        run([*BENCH, "runs=10", f"suffix={suffix}", f"out=table4{suffix}"], f"table4{suffix}")

# REV-6: Full với ngân sách mỗi epoch gấp 5 (1,0 s) ở dod = 0 và dod = 0,9, để biết mốc dod = 0 có bị ngân sách chặn không.
# 1 phương pháp × 9 instance × 10 lần chạy = 90 dòng mỗi CSV.
for suffix in ["_dod0.0", ""]:
    name = f"table4{suffix}_x5"
    if not done_csv(name, 90, epoch_limit=1.0, **FINAL):
        run(["--experiment", "table4", "preset=calibrated", "epoch=1.0", "epochs=40", "runs=10", "pergroup=3", "methods=full",
             f"suffix={suffix}", f"out={name}"], name)

# REV-5: Bảng 4 (Greedy, Std, Full) tại hai điểm vận hành thay thế lấy từ tần suất chọn bootstrap của Bảng 1–3
# (`make_tables.py --pick`, ALT1_* và ALT2_*), 10 hiện thực hoá: 2 × 270 dòng.
p = picks()
for alt in ["ALT1", "ALT2"]:
    g, a, kk, al = need(p, f"{alt}_GAMMA", f"{alt}_NANC", f"{alt}_K", f"{alt}_ALPHA")
    want = dict(gamma=g, n_jcar=njcar, n_anc=a, k=kk, alpha=al)
    if not done_csv(f"table4_{alt.lower()}", 270, **want):
        run([*BENCH, "runs=10", f"gamma={g}", f"nanc={a}", f"k={kk}", f"alpha={al}", f"out=table4_{alt.lower()}"], f"table4_{alt.lower()}")

# REV-10 (iv): hiệu chỉnh riêng cho Std trên bộ hiệu chỉnh, γ × α = 4 × 2 cấu hình × 5 instance × 10 lần chạy = 400 dòng;
# các tham số khác là bộ đã chốt. Ô có MeanRPD nhỏ nhất là (STD_GAMMA, STD_ALPHA).
STD_GAMMAS, STD_ALPHAS = "0.20,0.25,0.30,0.35", "0.99,0.9995"
if not done_csv("std_tune", 4 * 2 * 50, n_anc=nanc, k=k):
    run(["--experiment", "stdtune", "preset=calibrated", *COMMON, f"gammas={STD_GAMMAS}", f"alphas={STD_ALPHAS}"], "std_tune")
std_g, std_a = need(picks(), "STD_GAMMA", "STD_ALPHA")

# REV-10 (i)–(iv): ablation trên bộ kiểm thử 30 hiện thực hoá, ghép cặp với table4.csv: Greedy-PAR+LS, Full không SA, Full với
# PAR-S (n_anc = 0), Std hiệu chỉnh riêng. 4 × 9 × 30 = 1080 dòng.
ABL = {"Greedy-PAR+LS": {}, "Full-noSA": dict(sa=0), "Full-PAR-S": dict(n_anc=0),
       "Std-tuned": dict(gamma=std_g, alpha=std_a)}
if not done_csv("ablation", 4 * 9 * BENCH_REPS, by_config=ABL, **FINAL):
    run([*BENCH, f"runs={BENCH_REPS}", "methods=greedyls,fullnosa,fullpars,stdtuned", f"stdgamma={std_g}", f"stdalpha={std_a}",
         "out=ablation"], "ablation")

# Độ nhạy theo H: 5 giá trị H × 9 instance × 10 lần chạy = 450 dòng (ngân sách 0,2 s mỗi epoch, tổng ngân sách tăng theo H).
HS = [10, 20, 40, 80, 160]
if not done_csv("hsens", 450, epoch_limit=0.2, **FINAL):
    run(["--experiment", "hsens", "preset=calibrated", "epoch=0.2", "runs=10", "pergroup=3", f"hs={','.join(map(str, HS))}"], "hsens")

# REV-11: H với tổng ngân sách cố định 8,2 s (= 41 × 0,2 s, tổng ngân sách của H = 40): mỗi epoch được 8,2/(H + 1) giây. 450 dòng.
TOTAL = 8.2
if not done_csv("hsens_tong", 450, by_config={f"H{h}": dict(epoch_limit=TOTAL / (h + 1)) for h in HS}, **FINAL):
    run(["--experiment", "hsens", "preset=calibrated", f"total={TOTAL}", "runs=10", "pergroup=3", f"hs={','.join(map(str, HS))}",
         "out=hsens_tong"], "hsens_tong")

# Chẩn đoán cho Mục 5.2–5.3 và Phụ lục B (`--experiment diag`), mỗi phần một CSV: thống kê dữ liệu (620 tệp, không chạy bộ
# giải), Bảng đòn bẩy (5 biến thể × 3 hạt giống), bộ hiệu chỉnh cũ ở dạng gốc và chỉ nới cửa sổ (5 × 12 × (3 + 10) = 780),
# ba nguồn nhỏ qua phép biến đổi chuẩn (3 × 12 × 3 = 108).
for part, rows in [("data", 620), ("don_bay", 15), ("goc", 780), ("nguon_nho", 108)]:
    if not done_csv(f"diag_{part}" if part != "data" else "diag_du_lieu", rows):
        run(["--experiment", "diag", f"part={part}", f"alpha={alpha_pilot}", *COMMON], f"diag_{part}")
print("DONE")
