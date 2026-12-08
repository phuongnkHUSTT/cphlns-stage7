// Created by Nguyễn Tùng Dương on 10/08/2026.
//! Giao thức thực nghiệm của Experiment.pdf: pilot (đo `N_ref`, đề xuất `α`), đo nhiễu lặp lại (`noise`), Bảng 1–3
//! (hiệu chỉnh trên `X1…X5`), Bảng 4 (ba phương pháp trên bộ kiểm thử), độ nhạy theo `H`, và `diagnose`.
//! Chạy: `cargo run --release -- --experiment <pilot|noise|table1|…>`. Thước đo là `MeanRPD`, càng nhỏ càng tốt.
//!
//! Vị trí trong luồng số liệu (mustread/guide.md, mục 7.1): `run_experiments.py` gọi lần lượt các bảng ở đây → mỗi bảng ghi một
//! `experiments/<bảng>.csv` (một dòng = một lần chạy) → `make_tables.py` đọc CSV, tính lại MeanRPD và chọn tham số.
//! Bảng in ra màn hình ở đây chỉ để xem nhanh; giá trị chốt cho luận văn do `make_tables.py` quyết định.
//!
//! Các phần: tuỳ chọn chung → một lần chạy và lưới chạy → MeanRPD → ghi CSV và `git_rev` → các bảng → chẩn đoán → test.

use crate::common::RawInput;
use crate::config::AlgoParams;
use crate::cphlns::{EpochStats, Method};
use crate::simulator::{Simulator, SimulatorStats};
use rayon::prelude::*;
use std::collections::BTreeMap;
use std::fs;
use std::time::Instant;

/// `R = 10` lần chạy cho mỗi cặp (cấu hình, instance).
pub const RUNS_PER_CONFIG: usize = 10;
/// Số lần lặp cấu hình tâm khi đo nhiễu: 10 lần cho 45 cặp so sánh (`C(10, 2)`), đủ để lấy phân vị 95 % mà vẫn chỉ tốn
/// 500 lần chạy (khoảng 10 phút trên 4 luồng).
pub const NOISE_REPS: usize = 10;
/// Pilot chỉ cần một giá trị trung bình; `0.01^{1/N_ref}` rất phẳng theo `N_ref`, nên 3 lần chạy × 5 instance là đủ.
const PILOT_RUNS: usize = 3;
const OUT_DIR: &str = "experiments";
const CALIBRATION_INSTANCES: usize = 5;
/// Dung sai thực hành theo Experiment.pdf (0.05–0.10 điểm phần trăm `MeanRPD`). Chỉ dùng cho lựa chọn in ra màn hình ở
/// đây; `make_tables.py` dùng `max{0.10, nhiễu đo được}`.
const RPD_TOLERANCE: f64 = 0.10;

// -----------------------------------------------------------------------------
// Tuỳ chọn chung: ngân sách, bộ dữ liệu, tên CSV; tìm danh sách instance của bộ hiệu chỉnh và bộ kiểm thử
// -----------------------------------------------------------------------------

/// Tuỳ chọn dùng chung cho mọi bảng: ngân sách (`epoch_limit`, `epochs`, `max_iterations`), số lần chạy, bộ dữ liệu
/// (`suffix`) và tên CSV (`out`). Luôn truyền `suffix` kèm `out` để một lần chạy độ nhạy không bao giờ ghi đè CSV của bộ chuẩn.
#[derive(Debug, Clone)]
pub struct Protocol {
    pub epoch_limit: f64,
    pub epochs: usize,
    pub runs: usize,
    pub max_iterations: usize,
    pub suffix: String,
    pub out: Option<String>,
}

impl Protocol {
    /// Tên CSV: `out` nếu có, ngược lại tên mặc định của bảng.
    fn csv_name(&self, default: &str) -> String {
        self.out.clone().unwrap_or_else(|| default.to_string())
    }

    /// Ghép ngân sách của giao thức vào bộ tham số thuật toán `base`.
    fn params(&self, base: AlgoParams) -> AlgoParams {
        AlgoParams { epoch_time_limit: self.epoch_limit, epochs: self.epochs, max_iterations: self.max_iterations, ..base }
    }

    /// Bộ hiệu chỉnh `X1…X5` (tên logic) ứng với `suffix`; báo lỗi kèm lệnh sinh nếu tệp chưa có trên đĩa.
    fn calibration(&self) -> Result<Vec<(String, String)>, String> {
        let set = format!("Calibration{}", self.suffix);
        let dir = format!("dataset/{}", set);
        let pairs: Vec<(String, String)> = (1..=CALIBRATION_INSTANCES).map(|i| (set.clone(), format!("X{}", i))).collect();
        for (_, stem) in &pairs {
            let file = crate::instancegen::realisation_file(&dir, stem, 0);
            if !std::path::Path::new(&format!("{}/{}", dir, file)).exists() {
                return Err(format!("thiếu {}/{} — sinh trước bằng: cargo run --release -- --gen-calibration suffix={}", dir, file, self.suffix));
            }
        }
        Ok(pairs)
    }

    /// Bộ kiểm thử của Bảng 4: quét thư mục, gom tên logic, lấy `per_group` instance đầu (theo thứ tự tên) mỗi nhóm cỡ.
    fn benchmark(&self, per_group: usize) -> Result<Vec<(String, String)>, String> {
        let dir = crate::instancegen::bench_dir(&self.suffix);
        let set = dir.rsplit('/').next().unwrap_or("Benchmark").to_string();
        let mut stems: Vec<String> = fs::read_dir(&dir)
            .map_err(|e| format!("thiếu {} ({}) — sinh trước bằng: cargo run --release -- --gen-calibration suffix={}", dir, e, self.suffix))?
            .flatten()
            .filter_map(|e| e.file_name().to_str().filter(|f| f.ends_with(".json")).map(|f| crate::instancegen::instance_stem(f).to_string()))
            .collect();
        stems.sort();
        stems.dedup();
        let mut chosen = Vec::new();
        for group in ["Small", "Medium", "Large"] {
            chosen.extend(stems.iter().filter(|s| size_group(s) == group).take(per_group).map(|s| (set.clone(), s.clone())));
        }
        if chosen.is_empty() {
            return Err(format!("{} rỗng", dir));
        }
        Ok(chosen)
    }

    /// In một dòng cho biết bảng nào đang chạy, trên dữ liệu nào và sẽ ghi ra CSV nào.
    fn announce(&self, table: &str, data: &str) {
        println!("[{}] dữ liệu: {}  →  experiments/{}.csv", table, data, self.csv_name(table));
    }
}

// -----------------------------------------------------------------------------
// Một lần chạy và lưới chạy: mô phỏng trọn chân trời cho một (instance, cấu hình, phương pháp, hạt giống)
// -----------------------------------------------------------------------------

/// Kết quả một lần chạy, tương ứng một dòng CSV. `instance` là tên logic (`Calibration/X1`), không kèm hiện thực hoá,
/// vì `P̄_{c,s}` lấy trung bình theo tên này.
#[derive(Debug, Clone)]
pub struct RunResult {
    pub instance: String,
    pub config: String,
    pub seed: u32,
    pub realisation: usize,
    /// Lợi nhuận toàn chân trời `value − cost` (không phải `P_h` của một epoch).
    pub profit: f64,
    pub value: f64,
    pub cost: f64,
    pub accepted: usize,
    pub rejected: usize,
    pub iterations: usize,
    pub jcar: usize,
    pub improvements: usize,
    pub epochs: usize,
    pub wall_time: f64,
    /// Bộ đếm bất biến (phải đều bằng 0): cam kết bị đánh rơi, lần phải sửa cứu kế hoạch tiếp diễn, chuyến đang chạy không tách được.
    pub commitment_violations: usize,
    pub continuation_repairs: usize,
    pub split_failures: usize,
    /// Bộ đếm hoạt động (REV-3, chỉ ghi log): JCAR, cặp PAR-SP-R, phân rã từ chối, drone, độ trễ quyết định, nhận theo
    /// tam phân vị `d(0, i)`. Ý nghĩa từng cột: `EpochStats` và `SimulatorStats`.
    pub search: EpochStats,
    pub sim: SimulatorStats,
    pub drone_served: usize,
    pub drone_value: f64,
    /// Tham số thực sự dùng, để mỗi dòng CSV truy ngược được về cấu hình của nó.
    pub params: AlgoParams,
}

/// Một lần chạy: một hiện thực hoá của một instance, một cấu hình, một phương pháp, một hạt giống.
pub fn run_one(set: &str, stem: &str, realisation: usize, params: &AlgoParams, method: Method, seed: u32, label: &str) -> Result<RunResult, String> {
    let dir = format!("dataset/{}", set);
    let path = format!("{}/{}", dir, crate::instancegen::realisation_file(&dir, stem, realisation));
    let data: RawInput = serde_json::from_str(&fs::read_to_string(&path).map_err(|e| format!("{}: {}", path, e))?).map_err(|e| format!("{}: {}", path, e))?;
    let started = Instant::now();
    let mut sim = Simulator::new(&data, method, *params, seed);
    sim.label = format!("{}/{}#r{} {} seed={}", set, stem, realisation, label, seed);
    let profit = sim.run().profit();
    let (drone_served, drone_value) = sim.drone_service();
    Ok(RunResult {
        instance: format!("{}/{}", set, stem),
        config: label.to_string(),
        seed,
        realisation,
        profit: profit.net(),
        value: profit.value,
        cost: profit.cost,
        accepted: sim.stats.accepted,
        rejected: sim.stats.rejected,
        iterations: sim.stats.search.iterations,
        jcar: sim.stats.search.jcar_invocations,
        improvements: sim.stats.search.improvements,
        epochs: sim.stats.epochs,
        wall_time: started.elapsed().as_secs_f64(),
        commitment_violations: sim.stats.commitment_violations,
        continuation_repairs: sim.stats.continuation_repairs,
        split_failures: sim.stats.split_failures,
        search: sim.stats.search.clone(),
        sim: sim.stats.clone(),
        drone_served,
        drone_value,
        params: *params,
    })
}

/// Một cấu hình cần đánh giá: nhãn (cột `config` của CSV) và bộ tham số.
#[derive(Debug, Clone)]
pub struct Config {
    pub label: String,
    pub params: AlgoParams,
}

/// Chạy song song lưới (cấu hình × instance × lần chạy). Lần chạy `r` dùng hiện thực hoá `r` (quay vòng nếu bộ có ít
/// hiện thực hoá hơn) và hạt giống tất định `1000 + 7919·r`, nên mọi cấu hình được so trên cùng các cặp (dữ liệu, hạt giống).
/// Lần chạy lỗi được in ra stderr và bỏ qua.
fn run_grid(configs: &[Config], instances: &[(String, String)], method: Method, runs: usize) -> Vec<RunResult> {
    let mut jobs = Vec::new();
    for cfg in configs {
        for (set, stem) in instances {
            let reps = crate::instancegen::realisation_count(&format!("dataset/{}", set), stem);
            for r in 0..runs {
                jobs.push((cfg, set.as_str(), stem.as_str(), r % reps, 1000 + r as u32 * 7919));
            }
        }
    }
    let total = jobs.len();
    println!("Đang chạy {} lần thử...", total);
    let done = std::sync::atomic::AtomicUsize::new(0);
    jobs.par_iter()
        .filter_map(|(cfg, set, stem, rep, seed)| {
            let out = run_one(set, stem, *rep, &cfg.params, method, *seed, &cfg.label);
            let n = done.fetch_add(1, std::sync::atomic::Ordering::SeqCst) + 1;
            if n.is_multiple_of(10) || n == total {
                println!("  {}/{}", n, total);
            }
            out.map_err(|e| eprintln!("  lỗi: {}", e)).ok()
        })
        .collect()
}

// -----------------------------------------------------------------------------
// MeanRPD: trung bình lợi nhuận theo (cấu hình, instance), độ lệch so với cấu hình tốt nhất của cùng bảng
// -----------------------------------------------------------------------------

/// `P̄_{c,s}`: lợi nhuận trung bình theo (cấu hình, instance) trên mọi lần chạy.
fn mean_profit(results: &[RunResult]) -> BTreeMap<(String, String), f64> {
    let mut acc: BTreeMap<(String, String), (f64, usize)> = BTreeMap::new();
    for r in results {
        let e = acc.entry((r.config.clone(), r.instance.clone())).or_insert((0.0, 0));
        e.0 += r.profit;
        e.1 += 1;
    }
    acc.into_iter().map(|(k, (s, n))| (k, s / n as f64)).collect()
}

/// `MeanRPD_c` theo cấu hình và `RPD_{c,s}` theo từng instance (mustread/guide.md, mục 7.3):
/// `RPD_{c,s} = 100·(P^best_s − P̄_{c,s}) / max{1, P^best_s}`, với `P^best_s` là `P̄` tốt nhất trong các cấu hình có mặt.
/// Mẫu số `max{1, ·}` chặn trường hợp lợi nhuận tốt nhất âm hoặc bằng 0 (Experiment.pdf).
fn mean_rpd(results: &[RunResult]) -> (BTreeMap<String, f64>, BTreeMap<(String, String), f64>) {
    let means = mean_profit(results);
    let mut best: BTreeMap<String, f64> = BTreeMap::new();
    for ((_, inst), &m) in &means {
        let e = best.entry(inst.clone()).or_insert(f64::NEG_INFINITY);
        *e = e.max(m);
    }
    let mut detail = BTreeMap::new();
    let mut acc: BTreeMap<String, (f64, usize)> = BTreeMap::new();
    for ((cfg, inst), &m) in &means {
        let b = best[inst];
        let rpd = 100.0 * (b - m) / f64::max(1.0, b);
        detail.insert((cfg.clone(), inst.clone()), rpd);
        let e = acc.entry(cfg.clone()).or_insert((0.0, 0));
        e.0 += rpd;
        e.1 += 1;
    }
    (acc.into_iter().map(|(k, (s, n))| (k, s / n as f64)).collect(), detail)
}

// -----------------------------------------------------------------------------
// Ghi CSV và `git_rev`: mỗi dòng mang tham số đã dùng và phiên bản bộ giải đã sinh ra nó
// -----------------------------------------------------------------------------

/// Ghi `experiments/<name>.csv`, một dòng mỗi lần chạy. Ý nghĩa từng cột: mustread/guide.md, mục 7.2.
fn write_csv(name: &str, results: &[RunResult]) -> Result<(), String> {
    fs::create_dir_all(OUT_DIR).map_err(|e| e.to_string())?;
    let path = format!("{}/{}.csv", OUT_DIR, name);
    let rev = git_rev();
    let mut out = String::from(
        "instance,config,seed,realisation,profit,value,cost,accepted,rejected,iterations,jcar,improvements,epochs,wall_time,\
         commitment_violations,continuation_repairs,split_failures,gamma,n_jcar,n_anc,k,alpha,epoch_limit,max_iterations,sa,\
         jcar_success,jcar_accepted,jcar_new_gain,jcar_best,jcar_rollback,pair_accepted,pair_neg_accepted,\
         rej_infeasible,rej_unprofitable,rej_capacity,drone_served,drone_value,decision_delay,acc_near,acc_mid,acc_far,git_rev\n",
    );
    for r in results {
        let p = &r.params;
        let (s, m) = (&r.search, &r.sim);
        let decided = (r.accepted + r.rejected).max(1) as f64;
        out.push_str(&format!(
            "{},{},{},{},{:.4},{:.4},{:.4},{},{},{},{},{},{},{:.3},{},{},{},{},{},{},{},{},{},{},{},\
             {},{},{},{},{},{},{},{},{},{},{},{:.4},{:.3},{},{},{},{}\n",
            r.instance,
            r.config,
            r.seed,
            r.realisation,
            r.profit,
            r.value,
            r.cost,
            r.accepted,
            r.rejected,
            r.iterations,
            r.jcar,
            r.improvements,
            r.epochs,
            r.wall_time,
            r.commitment_violations,
            r.continuation_repairs,
            r.split_failures,
            p.gamma,
            p.n_jcar,
            p.n_anc,
            p.k_related,
            p.alpha,
            p.epoch_time_limit,
            if p.max_iterations == usize::MAX { "inf".to_string() } else { p.max_iterations.to_string() },
            u8::from(p.simulated_annealing),
            s.jcar_success,
            s.jcar_accepted,
            s.jcar_new_gain,
            s.jcar_best,
            s.jcar_rollback,
            m.pair_accepted,
            m.pair_neg_accepted,
            m.rej_infeasible,
            m.rej_unprofitable,
            m.rej_capacity,
            r.drone_served,
            r.drone_value,
            m.decision_delay_sum / decided,
            m.accepted_by_tertile[0],
            m.accepted_by_tertile[1],
            m.accepted_by_tertile[2],
            rev
        ));
    }
    fs::write(&path, out).map_err(|e| e.to_string())?;
    println!("Đã ghi {}", path);
    Ok(())
}

/// Commit cuối cùng đã sửa bộ giải (`src/`, `Cargo.*`), thêm `+dirty` nếu các đường dẫn đó còn thay đổi chưa commit;
/// `unknown` khi chạy ngoài git. Commit chỉ đụng tài liệu hay luận văn không làm nó đổi, nên khi chạy tiếp giao thức, một bảng
/// chỉ bị chạy lại khi mã sinh ra nó thay đổi. Bỏ `src/config.rs` ra ngoài: chính giao thức ghi lại khối `CALIBRATED_*` của tệp
/// đó, và mọi tham số một dòng đã dùng đều nằm trong các cột CSV của nó. Phải khớp với `solver_rev()` trong `run_experiments.py`.
fn git_rev() -> String {
    const PATHS: [&str; 4] = ["src", ":(exclude)src/config.rs", "Cargo.toml", "Cargo.lock"];
    let git = |args: &[&str]| {
        std::process::Command::new("git").args(args).output().ok().filter(|o| o.status.success()).map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
    };
    let rev = git(&[&["log", "-1", "--format=%h", "--"][..], &PATHS[..]].concat()).filter(|s| !s.is_empty());
    match rev {
        Some(rev) if git(&[&["status", "--porcelain", "--"][..], &PATHS[..]].concat()).is_some_and(|s| !s.is_empty()) => format!("{}+dirty", rev),
        Some(rev) => rev,
        None => "unknown".into(),
    }
}

// -----------------------------------------------------------------------------
// Các bảng của giao thức: pilot → nhiễu → Bảng 1 → 2 → 3 (hiệu chỉnh) → Bảng 4 → độ nhạy `H`
// -----------------------------------------------------------------------------

/// Trong nhóm gần tốt nhất (`≤ min + RPD_TOLERANCE`), lấy tham số lớn nhất hoặc nhỏ nhất tuỳ `prefer_larger`
/// (ưu tiên `γ` nhỏ, `n_JCAR` lớn, `n_anc` và `K` nhỏ). Chênh lệch dưới dung sai coi là hoà, nên ta chọn giá trị
/// rẻ hơn / an toàn hơn thay vì tin vào một khác biệt chỉ do nhiễu.
fn pick_within_tolerance<T: Copy + PartialOrd>(candidates: &[(T, f64)], prefer_larger: bool) -> T {
    let best = candidates.iter().map(|c| c.1).fold(f64::INFINITY, f64::min);
    candidates
        .iter()
        .filter(|c| c.1 <= best + RPD_TOLERANCE)
        .map(|c| c.0)
        .reduce(|a, b| if (b > a) == prefer_larger { b } else { a })
        .unwrap_or(candidates[0].0)
}

fn config(label: String, params: AlgoParams) -> Config {
    Config { label, params }
}

/// Pilot: đo số vòng lặp trung bình mỗi epoch `N_ref = Σ iterations / Σ epochs` (Experiment.pdf: "số bước lặp trung bình
/// trong 1 epoch"), rồi đề xuất `α = 0.01^{1/N_ref}`, tức sau `N_ref` bước nhiệt độ còn 1 % `θ_0`. Chạy với tham số mặc
/// định (`AlgoParams::default()`) trên bộ hiệu chỉnh; `make_tables.py` dùng đúng định nghĩa này.
pub fn pilot(proto: &Protocol) -> Result<(), String> {
    proto.announce("pilot", &format!("dataset/Calibration{}", proto.suffix));
    let instances = proto.calibration()?;
    let cfg = vec![config("pilot".into(), proto.params(AlgoParams::default()))];
    let results = run_grid(&cfg, &instances, Method::Full, PILOT_RUNS);
    write_csv(&proto.csv_name("pilot"), &results)?;
    let n_ref = n_ref(&results).ok_or("pilot không thu được lần chạy nào")?;
    println!("\n=== PILOT ===\nN_ref (trung bình vòng lặp/epoch) = {:.1}\nα đề xuất = 0.01^(1/N_ref) = {:.6}", n_ref, 0.01f64.powf(1.0 / n_ref));
    Ok(())
}

/// `N_ref`: trung bình gộp số vòng lặp mỗi epoch trên mọi lần chạy pilot (tổng vòng lặp chia tổng epoch,
/// không phải trung bình của các tỉ số).
fn n_ref(results: &[RunResult]) -> Option<f64> {
    let (iters, epochs) = results.iter().fold((0usize, 0usize), |(i, e), r| (i + r.iterations, e + r.epochs));
    (epochs > 0).then(|| iters as f64 / epochs as f64)
}

/// Bảng 1: lưới `γ × n_JCAR` (4 × 3 = 12 cấu hình) với `n_anc = 8`, `K = 4` cố định và `α` của pilot; `gammas` rỗng
/// nghĩa là lưới của đặc tả. `γ*` chọn theo trung bình hàng, `n*_JCAR` theo trung bình cột, mỗi cái trong vùng gần hoà.
pub fn table1(alpha: f64, proto: &Protocol, gammas: &[f64]) -> Result<(), String> {
    proto.announce("table1", &format!("dataset/Calibration{}", proto.suffix));
    let instances = proto.calibration()?;
    let default_gammas = [0.05, 0.10, 0.15, 0.20];
    let gammas = if gammas.is_empty() { &default_gammas[..] } else { gammas };
    let njcars = [9usize, 18, 27];
    let label = |g: f64, n: usize| format!("g{:.2}_j{}", g, n);
    let configs: Vec<Config> = gammas
        .iter()
        .flat_map(|&g| njcars.iter().map(move |&n| (g, n)))
        .map(|(g, n)| config(label(g, n), proto.params(AlgoParams { gamma: g, n_jcar: n, n_anc: 8, k_related: 4, alpha, ..Default::default() })))
        .collect();
    let results = run_grid(&configs, &instances, Method::Full, proto.runs);
    write_csv(&proto.csv_name("table1"), &results)?;
    let (mean, _) = mean_rpd(&results);
    let cell = |g: f64, n: usize| mean.get(&label(g, n)).copied().unwrap_or(f64::NAN);

    println!("\n=== BẢNG 1: MeanRPD(%) theo γ × n_JCAR ===");
    println!("{:>8}{:>10}{:>10}{:>10}{:>12}", "γ\\n_JCAR", 9, 18, 27, "Mean theo γ");
    // Trung bình hàng: khoá là `γ·100` làm tròn, để so sánh bằng số nguyên.
    let mut row_means = Vec::new();
    for &g in gammas {
        let row: Vec<f64> = njcars.iter().map(|&n| cell(g, n)).collect();
        let m = row.iter().sum::<f64>() / row.len() as f64;
        println!("{:>8.2}{:>10.3}{:>10.3}{:>10.3}{:>12.3}", g, row[0], row[1], row[2], m);
        row_means.push(((g * 100.0).round() as i64, m));
    }
    let col_means: Vec<(i64, f64)> = njcars.iter().map(|&n| (n as i64, gammas.iter().map(|&g| cell(g, n)).sum::<f64>() / gammas.len() as f64)).collect();
    println!("{:>8}{:>10.3}{:>10.3}{:>10.3}", "Mean", col_means[0].1, col_means[1].1, col_means[2].1);
    println!(
        "\nSơ tuyển: γ = {:.2}, n_JCAR = {}  (dung sai cố định {:.2} điểm %; giá trị chọn chính thức do `make_tables.py --pick` tính theo dung sai đo từ nhiễu)",
        pick_within_tolerance(&row_means, false) as f64 / 100.0,
        pick_within_tolerance(&col_means, true),
        RPD_TOLERANCE
    );
    Ok(())
}

/// Bảng 2: lưới `n_anc × K` (3 × 3 = 9 cấu hình) với `γ*`, `n*_JCAR` cố định; `ks` rỗng nghĩa là lưới `K` của đặc tả.
/// Ô nhỏ nhất thắng; trong vùng gần hoà lấy cặp `(n_anc, K)` nhỏ nhất theo thứ tự từ điển (ưu tiên `n_anc` nhỏ, rồi `K` nhỏ).
pub fn table2(gamma: f64, n_jcar: usize, alpha: f64, proto: &Protocol, ks: &[usize]) -> Result<(), String> {
    proto.announce("table2", &format!("dataset/Calibration{}", proto.suffix));
    let instances = proto.calibration()?;
    let default_ks = [2usize, 4, 6];
    let (ancs, ks) = ([4usize, 8, 12], if ks.is_empty() { &default_ks[..] } else { ks });
    let label = |a: usize, k: usize| format!("a{}_k{}", a, k);
    let configs: Vec<Config> = ancs
        .iter()
        .flat_map(|&a| ks.iter().map(move |&k| (a, k)))
        .map(|(a, k)| config(label(a, k), proto.params(AlgoParams { gamma, n_jcar, n_anc: a, k_related: k, alpha, ..Default::default() })))
        .collect();
    let results = run_grid(&configs, &instances, Method::Full, proto.runs);
    write_csv(&proto.csv_name("table2"), &results)?;
    let (mean, _) = mean_rpd(&results);

    println!("\n=== BẢNG 2: MeanRPD(%) theo n_anc × K ===");
    print!("{:>10}", "n_anc\\K");
    ks.iter().for_each(|k| print!("{:>10}", k));
    println!();
    let mut cells = Vec::new();
    for &a in &ancs {
        print!("{:>10}", a);
        for &k in ks {
            let v = mean.get(&label(a, k)).copied().unwrap_or(f64::NAN);
            print!("{:>10.3}", v);
            cells.push(((a, k), v));
        }
        println!();
    }
    let best = cells.iter().map(|c| c.1).fold(f64::INFINITY, f64::min);
    let (a, k) = cells.iter().filter(|c| c.1 <= best + RPD_TOLERANCE).map(|c| c.0).min().unwrap_or((4, 2));
    println!("\nSơ tuyển: n_anc = {}, K = {}  (dung sai cố định {:.2} điểm %; giá trị chọn chính thức do `make_tables.py --pick` tính theo dung sai đo từ nhiễu)", a, k, RPD_TOLERANCE);
    Ok(())
}

/// Bảng 3: các giá trị `α` với bốn tham số đã chọn cố định; `α* = argmin MeanRPD` (không dùng dung sai).
/// `alphas` rỗng nghĩa là lưới của đặc tả.
pub fn table3(gamma: f64, n_jcar: usize, n_anc: usize, k: usize, proto: &Protocol, alphas: &[f64]) -> Result<(), String> {
    proto.announce("table3", &format!("dataset/Calibration{}", proto.suffix));
    let instances = proto.calibration()?;
    let default_alphas = [0.990, 0.995, 0.999, 0.9995];
    let alphas = if alphas.is_empty() { &default_alphas[..] } else { alphas };
    let label = |a: f64| format!("alpha{:.6}", a);
    let configs: Vec<Config> =
        alphas.iter().map(|&a| config(label(a), proto.params(AlgoParams { gamma, n_jcar, n_anc, k_related: k, alpha: a, ..Default::default() }))).collect();
    let results = run_grid(&configs, &instances, Method::Full, proto.runs);
    write_csv(&proto.csv_name("table3"), &results)?;
    let (mean, _) = mean_rpd(&results);
    println!("\n=== BẢNG 3: MeanRPD(%) theo α ===");
    let mut best = (f64::INFINITY, alphas[0]);
    for &a in alphas {
        let v = mean.get(&label(a)).copied().unwrap_or(f64::NAN);
        println!("{:>10.6}{:>14.3}", a, v);
        if v < best.0 {
            best = (v, a);
        }
    }
    println!("\nChọn: α* = {:.4}", best.1);
    Ok(())
}

/// Hiệu chỉnh riêng cho CP-HLNS-Std (ablation REV-10, không thuộc giao thức đặc tả): lưới `γ × α` của Std trên bộ hiệu
/// chỉnh, các tham số khác lấy từ `params` (bộ đã chốt cho Full; `n_JCAR` không có tác dụng ở Std). `make_tables.py --pick`
/// chọn ô có MeanRPD nhỏ nhất (`STD_GAMMA`, `STD_ALPHA`) rồi chạy `table4 methods=stdtuned` trên bộ kiểm thử.
pub fn stdtune(params: &AlgoParams, gammas: &[f64], alphas: &[f64], proto: &Protocol) -> Result<(), String> {
    proto.announce("std_tune", &format!("dataset/Calibration{}", proto.suffix));
    let instances = proto.calibration()?;
    let label = |g: f64, a: f64| format!("g{:.2}_a{:.6}", g, a);
    let configs: Vec<Config> = gammas
        .iter()
        .flat_map(|&g| alphas.iter().map(move |&a| (g, a)))
        .map(|(g, a)| config(label(g, a), proto.params(AlgoParams { gamma: g, alpha: a, ..*params })))
        .collect();
    let results = run_grid(&configs, &instances, Method::Standard, proto.runs);
    write_csv(&proto.csv_name("std_tune"), &results)?;
    let (mean, _) = mean_rpd(&results);
    println!("\n=== Std hiệu chỉnh riêng: MeanRPD(%) theo γ × α ===");
    for c in &configs {
        println!("{:>20}{:>10.3}", c.label, mean.get(&c.label).copied().unwrap_or(f64::NAN));
    }
    Ok(())
}

/// Đo nhiễu lặp lại: chạy `reps` lần (mặc định `NOISE_REPS`) cấu hình trung tâm của Bảng 1 với cùng hạt giống và cùng hiện
/// thực hoá. Mọi khác biệt chỉ đến từ ngân sách tính theo đồng hồ; `make_tables.py` lấy phân vị 95 % của
/// `|MeanRPD_i − MeanRPD_j|` trên mọi cặp lần lặp `i < j` làm dung sai gần hoà của Bảng 1–2.
pub fn noise(alpha: f64, reps: usize, proto: &Protocol) -> Result<(), String> {
    proto.announce("noise", &format!("dataset/Calibration{}", proto.suffix));
    let instances = proto.calibration()?;
    let params = proto.params(AlgoParams { gamma: 0.10, n_jcar: 18, n_anc: 8, k_related: 4, alpha, ..Default::default() });
    let configs: Vec<Config> = (1..=reps.max(2)).map(|i| config(format!("rep{}", i), params)).collect();
    let results = run_grid(&configs, &instances, Method::Full, proto.runs);
    write_csv(&proto.csv_name("noise"), &results)?;
    let (mean, _) = mean_rpd(&results);
    println!("\n=== LẶP LẠI: MeanRPD(%) của {} lần chạy giống hệt ===", configs.len());
    for (c, v) in &mean {
        println!("{:>6} {:.3}", c, v);
    }
    Ok(())
}

/// Nhóm cỡ theo số khách ở đầu tên tệp: ≤ 15 là Small, 16–60 là Medium, còn lại là Large.
fn size_group(filename: &str) -> &'static str {
    match filename.split('.').next().and_then(|s| s.parse::<usize>().ok()).unwrap_or(0) {
        0..=15 => "Small",
        16..=60 => "Medium",
        _ => "Large",
    }
}

/// Các phương pháp có thể chạy trên bộ kiểm thử (`methods=` của `table4`): ba phương pháp của Bảng 4 (mặc định
/// `greedy,std,full`) và các biến thể đo của ablation REV-10, không thuộc đặc tả và không bao giờ chạy nếu không được gọi tên:
/// - `greedyls`: Greedy-PAR rồi cải thiện cục bộ (`Method::GreedyParLs`);
/// - `fullnosa`: Full với luật chấp nhận chỉ nhận ứng viên không kém hơn (`simulated_annealing = false`);
/// - `fullpars`: Full với PAR-S (`n_anc = 0`: không có ứng viên cặp);
/// - `stdtuned`: Std với `γ`, `α` hiệu chỉnh riêng cho Std (`std_tuned = (γ, α)`, từ `--experiment stdtune`).
pub fn bench_variants(names: &[&str], params: &AlgoParams, std_tuned: (f64, f64)) -> Result<Vec<(Config, Method)>, String> {
    names
        .iter()
        .map(|&n| {
            let (label, method, p) = match n {
                "greedy" => (Method::GreedyPar.label(), Method::GreedyPar, *params),
                "std" => (Method::Standard.label(), Method::Standard, *params),
                "full" => (Method::Full.label(), Method::Full, *params),
                "greedyls" => (Method::GreedyParLs.label(), Method::GreedyParLs, *params),
                "fullnosa" => ("Full-noSA", Method::Full, AlgoParams { simulated_annealing: false, ..*params }),
                "fullpars" => ("Full-PAR-S", Method::Full, AlgoParams { n_anc: 0, ..*params }),
                "stdtuned" => ("Std-tuned", Method::Standard, AlgoParams { gamma: std_tuned.0, alpha: std_tuned.1, ..*params }),
                other => return Err(format!("phương pháp không hợp lệ: {}", other)),
            };
            Ok((config(label.into(), p), method))
        })
        .collect()
}

/// Bảng 4: các phương pháp `variants` (mặc định Greedy-PAR, CP-HLNS-Std, Full CP-HLNS) với bộ tham số đã hiệu chỉnh trên
/// bộ kiểm thử tách rời, báo cáo theo nhóm cỡ. MeanRPD ở đây lấy mốc là phương pháp tốt nhất trên từng instance.
/// Mọi phương pháp dùng cùng các cặp (hiện thực hoá `r`, hạt giống `1000 + 7919·r`), nên các CSV khác nhau ghép cặp được.
pub fn table4(variants: &[(Config, Method)], per_group: usize, proto: &Protocol) -> Result<(), String> {
    proto.announce("table4", &crate::instancegen::bench_dir(&proto.suffix));
    let instances = proto.benchmark(per_group)?;
    // Không quay vòng hiện thực hoá ở bộ kiểm thử: lần chạy `r` phải dùng đúng hiện thực hoá `r` để ghép cặp giữa các CSV.
    for (set, stem) in &instances {
        let reps = crate::instancegen::realisation_count(&format!("dataset/{}", set), stem);
        if reps < proto.runs {
            return Err(format!("{}/{} chỉ có {} hiện thực hoá < runs={} — sinh lại bằng --gen-calibration benchreps={}", set, stem, reps, proto.runs, proto.runs));
        }
    }
    let mut results = Vec::new();
    for (cfg, m) in variants {
        results.extend(run_grid(&[config(cfg.label.clone(), proto.params(cfg.params))], &instances, *m, proto.runs));
    }
    write_csv(&proto.csv_name("table4"), &results)?;
    let (_, rpd) = mean_rpd(&results);
    let means = mean_profit(&results);

    println!("\n=== BẢNG 4: so sánh ba phương pháp ===");
    println!("{:<8} {:<14} {:>14} {:>9} {:>16} {:>14}", "Nhóm", "Phương pháp", "Profit", "RPD(%)", "Accepted value", "Cost");
    let avg = |v: &[f64]| if v.is_empty() { f64::NAN } else { v.iter().sum::<f64>() / v.len() as f64 };
    for group in ["Small", "Medium", "Large"] {
        let in_group: Vec<String> = instances.iter().filter(|(_, f)| size_group(f) == group).map(|(s, f)| format!("{}/{}", s, f)).collect();
        if in_group.is_empty() {
            continue;
        }
        // Mỗi phương pháp: lợi nhuận và RPD trung bình theo instance; giá trị nhận và chi phí trung bình theo lần chạy.
        for (cfg, _) in variants {
            let label = cfg.label.clone();
            let p: Vec<f64> = in_group.iter().filter_map(|i| means.get(&(label.clone(), i.clone())).copied()).collect();
            let r: Vec<f64> = in_group.iter().filter_map(|i| rpd.get(&(label.clone(), i.clone())).copied()).collect();
            let rows: Vec<&RunResult> = results.iter().filter(|x| x.config == label && in_group.contains(&x.instance)).collect();
            let val: Vec<f64> = rows.iter().map(|x| x.value).collect();
            let cost: Vec<f64> = rows.iter().map(|x| x.cost).collect();
            println!("{:<8} {:<14} {:>14.2} {:>9.3} {:>16.2} {:>14.2}", group, label, avg(&p), avg(&r), avg(&val), avg(&cost));
        }
    }
    Ok(())
}

/// Độ nhạy theo `H`: Full CP-HLNS với tham số đã hiệu chỉnh trên bộ kiểm thử, đổi số thời điểm quyết định. Mặc định
/// (`total = 0`) ngân sách mỗi epoch giữ nguyên, nên tổng ngân sách tăng theo `H`. Với `total > 0` (REV-11) tổng ngân sách cố
/// định: mỗi epoch được `total / (H + 1)` giây, để tách tần suất quyết định khỏi tổng ngân sách.
pub fn hsens(params: &AlgoParams, per_group: usize, hs: &[usize], total: f64, proto: &Protocol) -> Result<(), String> {
    proto.announce("hsens", &crate::instancegen::bench_dir(&proto.suffix));
    let instances = proto.benchmark(per_group)?;
    let budget = |h: usize| if total > 0.0 { total / (h + 1) as f64 } else { proto.epoch_limit };
    let configs: Vec<Config> =
        hs.iter().map(|&h| config(format!("H{}", h), AlgoParams { epochs: h, epoch_time_limit: budget(h), ..proto.params(*params) })).collect();
    let results = run_grid(&configs, &instances, Method::Full, proto.runs);
    write_csv(&proto.csv_name("hsens"), &results)?;
    let (mean, _) = mean_rpd(&results);
    println!("\n=== ĐỘ NHẠY THEO H: MeanRPD(%) ===");
    for &h in hs {
        println!("{:>6}{:>14.3}", h, mean.get(&format!("H{}", h)).copied().unwrap_or(f64::NAN));
    }
    Ok(())
}

// -----------------------------------------------------------------------------
// Chẩn đoán: in diễn biến từng epoch của một lần chạy Full CP-HLNS
// -----------------------------------------------------------------------------

/// Chẩn đoán một lần chạy Full CP-HLNS (hạt giống 1000): mỗi epoch in số đơn mới, số cam kết linh hoạt, `|Q|`, số ứng viên,
/// số ứng viên khác biệt, số lần cải thiện và lợi nhuận. Tự gọi `run_epoch` từng bước thay vì `Simulator::run` để đọc trạng
/// thái giữa các epoch.
pub fn diagnose(set: &str, file: &str, params: &AlgoParams) -> Result<(), String> {
    let path = format!("dataset/{}/{}", set, file);
    let data: RawInput = serde_json::from_str(&fs::read_to_string(&path).map_err(|e| format!("{}: {}", path, e))?).map_err(|e| format!("{}: {}", path, e))?;
    let mut sim = Simulator::new(&data, Method::Full, *params, 1000);
    println!("{:>9} {:>5} {:>5} {:>7} {:>8} {:>8} {:>7} {:>12}", "t_h", "new", "flex", "|Q|", "cands", "distinct", "improv", "profit");
    for h in 0..=params.epochs.max(1) {
        let before = sim.stats.search.clone();
        // Đếm trước khi chạy epoch: đơn sắp hé lộ tại `t_h` cộng đơn mới còn treo, và số cam kết linh hoạt hiện có.
        let now = sim.horizon() * h as f64 / params.epochs.max(1) as f64;
        let n_new = sim.state.requests.iter().filter(|r| r.request_time <= now && sim.state.class[r.id] == crate::epoch::RequestClass::Unrevealed).count()
            + sim.state.unassigned_new().len();
        let n_flex = sim.state.class.iter().filter(|c| **c == crate::epoch::RequestClass::Flexible).count();
        sim.run_epoch(h);
        let s = &sim.stats.search;
        println!(
            "{:9.0} {:5} {:5} {:7} {:8} {:8} {:7} {:12.1}",
            sim.state.current_time,
            n_new,
            n_flex,
            s.q_size,
            s.candidates - before.candidates,
            s.distinct_candidates - before.distinct_candidates,
            s.improvements - before.improvements,
            sim.state.profit().net()
        );
    }
    Ok(())
}

// -----------------------------------------------------------------------------
// Chẩn đoán cho luận văn (`diag`): số đo của Mục 5.2–5.3 và Phụ lục B, ghi `experiments/diag_*.csv`
// -----------------------------------------------------------------------------

/// Năm nguồn của bộ hiệu chỉnh cũ (X1…X5 trước commit 5b74ce2): các chẩn đoán "bộ gốc không hiệu chỉnh được" đo trên đây.
const OLD_CALIBRATION_SOURCES: [(&str, &str); 5] = [
    ("WithTimeWindows", "10.5.1"),
    ("WithTimeWindows3", "12.10.2"),
    ("WithTimeWindows", "20.5.4"),
    ("WithTimeWindows", "50.40.4"),
    ("WithTimeWindows", "100.10.1"),
];
/// Nguồn nhỏ (10–20 khách) không dùng cho bộ hiệu chỉnh; sinh lại bằng đúng phép biến đổi chuẩn vào `DIAG_SMALL_DIR`.
const SMALL_SOURCES: [(&str, &str); 3] = [("WithTimeWindows", "10.5.1.json"), ("WithTimeWindows3", "12.10.2.json"), ("WithTimeWindows", "20.20.1.json")];
const DIAG_SMALL_SET: &str = "Diag_nguon_nho";
/// Năm biến thể của Bảng `tab:don_bay` trên `100.10.1` gốc: (nhãn, hệ số nới cửa sổ, hệ số đội xe).
const LEVER_VARIANTS: [(&str, f64, f64); 5] =
    [("goc", 1.0, 1.0), ("doi_xe_x2", 1.0, 2.0), ("doi_xe_x4", 1.0, 4.0), ("cua_so_x3", 3.0, 1.0), ("cua_so_x3_doi_xe_x2", 3.0, 2.0)];

/// Mười hai cấu hình lưới đặc tả của Bảng 1 (`n_anc = 8`, `K = 4`), dùng lại cho các phép kiểm "có phân biệt được cấu hình không".
fn spec_table1_configs(alpha: f64, proto: &Protocol) -> Vec<Config> {
    [0.05, 0.10, 0.15, 0.20]
        .iter()
        .flat_map(|&g| [9usize, 18, 27].map(move |n| (g, n)))
        .map(|(g, n)| {
            config(format!("g{:.2}_j{}", g, n), proto.params(AlgoParams { gamma: g, n_jcar: n, n_anc: 8, k_related: 4, alpha, ..Default::default() }))
        })
        .collect()
}

/// Đọc một tệp instance.
fn load_input(path: &str) -> Result<RawInput, String> {
    serde_json::from_str(&fs::read_to_string(path).map_err(|e| format!("{}: {}", path, e))?).map_err(|e| format!("{}: {}", path, e))
}

/// Bản sao của instance gốc với cửa sổ nới `ℓ_i' = min(e_i + (ℓ_i − e_i)·tw, T)` và đội xe nhân `fleet` (làm tròn lên),
/// giữ nguyên thời điểm xuất hiện của tệp. `tw = 1` giữ nguyên cửa sổ đến từng bit.
fn widen(data: &RawInput, tw: f64, fleet: f64) -> RawInput {
    let mut d = data.clone();
    let horizon = d.close.unwrap_or(f64::INFINITY);
    if tw != 1.0 {
        for row in &mut d.requests {
            row[6] = f64::min(row[5] + (row[6] - row[5]) * tw, horizon);
        }
    }
    let scale = |n: usize| usize::max(n, (n as f64 * fleet).ceil() as usize);
    (d.truck_num, d.drone_num) = (scale(d.truck_num), scale(d.drone_num));
    d
}

/// Một lần chạy Full CP-HLNS theo dõi từng epoch: `|Q(S)|` sau khởi tạo (tổng, nhỏ nhất khác 0, lớn nhất) và số ứng viên khác
/// biệt. Trả về các cột CSV `profit,iterations,candidates,distinct,q_sum,q_min,q_max,epochs,` cùng ba bộ đếm bất biến.
fn run_traced(data: &RawInput, params: &AlgoParams, seed: u32, label: &str) -> String {
    let mut sim = Simulator::new(data, Method::Full, *params, seed);
    sim.label = label.to_string();
    let (mut q_sum, mut q_min, mut q_max) = (0usize, usize::MAX, 0usize);
    for h in 0..=params.epochs.max(1) {
        sim.run_epoch(h);
        let q = sim.stats.search.q_size;
        q_sum += q;
        q_max = q_max.max(q);
        if q > 0 {
            q_min = q_min.min(q);
        }
    }
    let s = &sim.stats;
    format!(
        "{:.4},{},{},{},{},{},{},{},{},{},{}",
        sim.state.profit().net(),
        s.search.iterations,
        s.search.candidates,
        s.search.distinct_candidates,
        q_sum,
        if q_min == usize::MAX { 0 } else { q_min },
        q_max,
        s.epochs,
        s.commitment_violations,
        s.continuation_repairs,
        s.split_failures
    )
}
const TRACE_HEADER: &str = "profit,iterations,candidates,distinct,q_sum,q_min,q_max,epochs,commitment_violations,continuation_repairs,split_failures";

/// Ghi `experiments/<name>.csv` từ các dòng đã định dạng, thêm cột `git_rev` cuối mỗi dòng.
fn write_rows(name: &str, header: &str, rows: &[String]) -> Result<(), String> {
    fs::create_dir_all(OUT_DIR).map_err(|e| e.to_string())?;
    let path = format!("{}/{}.csv", OUT_DIR, name);
    let rev = git_rev();
    let mut out = format!("{},git_rev\n", header);
    for r in rows {
        out.push_str(&format!("{},{}\n", r, rev));
    }
    fs::write(&path, out).map_err(|e| e.to_string())?;
    println!("Đã ghi {} ({} dòng)", path, rows.len());
    Ok(())
}

/// Thống kê tiến trình đến và cửa sổ của một tệp (không chạy bộ giải): `max e_i/T`, `max t^rel` và `/T`, chỉ số epoch cuối có
/// đơn mới với lưới `H` điểm, tỉ lệ đơn tĩnh, tỉ lệ `t^rel = e_i`, tỉ lệ `t^rel = e_i/10 000`, tỉ lệ yêu cầu mà chuyến drone
/// riêng `0 → i → 0` rời kho đúng thời điểm quyết định đầu tiên sau `t^rel` bị loại (vì `L^D` tính cả thời gian chờ) nhưng khả
/// thi nếu được lùi giờ rời (`departure_shift`), và số thời điểm quyết định nếu dùng lưới bước cố định `step` giây.
fn data_stats(data: &RawInput, epochs: usize, step: f64) -> String {
    use crate::common::{Trip, VehicleType};
    let state = crate::common::VRPState::new(data, crate::config::MAX_WAIT_TIME);
    let (reqs, t, n) = (&state.requests, state.close_time, state.requests.len() as f64);
    let h = epochs.max(1) as f64;
    let max_e = reqs.iter().map(|r| r.time_window_start).fold(0.0, f64::max);
    let max_rel = reqs.iter().map(|r| r.request_time).fold(0.0, f64::max);
    let share = |f: &dyn Fn(&crate::common::Request) -> bool| reqs.iter().filter(|r| f(r)).count() as f64 / n;
    let ctx = state.ctx(VehicleType::Drone);
    let shift_only = share(&|r| {
        if !r.can_drone {
            return false;
        }
        let t0 = (r.request_time * h / t).ceil() * t / h;
        let mut fixed = Trip::new(vec![r.id], t0);
        let mut free = fixed.clone();
        !fixed.eval_fixed_dep(&ctx) && free.eval(&ctx)
    });
    format!(
        "{},{:.4},{:.6},{:.6},{:.6},{},{:.6},{:.6},{:.6},{:.6},{},{}",
        reqs.len(),
        t,
        max_e / t,
        max_rel,
        max_rel / t,
        (max_rel * h / t - 1e-9).ceil().max(0.0) as usize,
        share(&|r| r.request_time <= 1e-12),
        share(&|r| (r.request_time - r.time_window_start).abs() <= 1e-9),
        share(&|r| (r.request_time - r.time_window_start / 10_000.0).abs() <= 1e-6),
        shift_only,
        step,
        (t / step).ceil() as usize + 1
    )
}

/// Chẩn đoán của luận văn, mỗi phần một CSV (`part=all` chạy cả bốn):
/// - `data` → `diag_du_lieu.csv`: thống kê `data_stats` cho từng tệp của hai bộ gốc, của bộ sinh bằng phép kẹp cũ theo `e_i`
///   (sinh lại vào `dataset/*_kep_e`, không dùng cho bảng nào) và của bộ hiện hành; không chạy bộ giải.
/// - `don_bay` → `diag_don_bay.csv`: Bảng `tab:don_bay`, năm biến thể của `100.10.1` gốc, `γ = 0,20`, `PILOT_RUNS` hạt giống.
/// - `goc` → `diag_goc.csv`: bộ hiệu chỉnh cũ ở dạng gốc (`tw = 1`, `PILOT_RUNS` lần chạy) và chỉ nới cửa sổ (`tw = 3`, giữ
///   thời điểm xuất hiện của tệp, `proto.runs` lần chạy), mười hai cấu hình lưới đặc tả của Bảng 1.
/// - `nguon_nho` → `diag_nguon_nho.csv`: ba nguồn 10–20 khách qua phép biến đổi chuẩn, mười hai cấu hình × `PILOT_RUNS` lần.
///
/// Lần chạy `r` dùng hạt giống `1000 + 7919·r` như `run_grid`.
pub fn diag(part: &str, alpha: f64, step: f64, proto: &Protocol) -> Result<(), String> {
    let all = part == "all";
    let seed = |r: usize| 1000 + r as u32 * 7919;
    if all || part == "data" {
        let kep_e = crate::instancegen::GenParams { clamp_to_opening: true, ..Default::default() };
        crate::instancegen::generate(&kep_e, "_kep_e")?;
        let groups = [
            ("goc", "WithTimeWindows"),
            ("goc", "WithTimeWindows3"),
            ("kep_e", "Calibration_kep_e"),
            ("kep_e", "Benchmark_kep_e"),
            ("hien_tai", "Calibration"),
            ("hien_tai", "Benchmark"),
        ];
        let mut rows = Vec::new();
        for (group, set) in groups {
            let dir = format!("dataset/{}", set);
            let mut files: Vec<String> = fs::read_dir(&dir)
                .map_err(|e| format!("{}: {}", dir, e))?
                .flatten()
                .filter_map(|e| e.file_name().to_str().filter(|f| f.ends_with(".json")).map(String::from))
                .collect();
            files.sort();
            for f in files {
                let data = load_input(&format!("{}/{}", dir, f))?;
                rows.push(format!("{},{},{},{}", group, set, f, data_stats(&data, proto.epochs, step)));
            }
        }
        let header = "group,set,file,n,close,max_e_over_t,max_trel,max_trel_over_t,last_new_epoch,static_share,trel_eq_e_share,trel_eq_e1e4_share,drone_shift_share,step,epochs_fixed_step";
        write_rows(&proto.csv_name("diag_du_lieu"), header, &rows)?;
    }
    if all || part == "don_bay" {
        let source = load_input("dataset/WithTimeWindows/100.10.1.json")?;
        let params = proto.params(AlgoParams { gamma: 0.20, alpha, ..Default::default() });
        let jobs: Vec<(&str, f64, f64, usize)> = LEVER_VARIANTS.iter().flat_map(|&(v, tw, fl)| (0..PILOT_RUNS).map(move |r| (v, tw, fl, r))).collect();
        println!("[diag don_bay] {} lần chạy", jobs.len());
        let rows: Vec<String> = jobs
            .par_iter()
            .map(|&(v, tw, fl, r)| {
                format!("{},{},{},{},{}", v, tw, fl, seed(r), run_traced(&widen(&source, tw, fl), &params, seed(r), &format!("don_bay/{}", v)))
            })
            .collect();
        write_rows(&proto.csv_name("diag_don_bay"), &format!("variant,tw,fleet,seed,{}", TRACE_HEADER), &rows)?;
    }
    if all || part == "goc" {
        let configs = spec_table1_configs(alpha, proto);
        let mut jobs = Vec::new();
        for (set, stem) in OLD_CALIBRATION_SOURCES {
            let data = load_input(&format!("dataset/{}/{}.json", set, stem))?;
            for (tw, runs) in [(1.0, PILOT_RUNS), (3.0, proto.runs)] {
                let input = std::sync::Arc::new(widen(&data, tw, 1.0));
                for cfg in &configs {
                    for r in 0..runs {
                        jobs.push((format!("{}/{}", set, stem), tw, input.clone(), cfg, r));
                    }
                }
            }
        }
        println!("[diag goc] {} lần chạy", jobs.len());
        let done = std::sync::atomic::AtomicUsize::new(0);
        let rows: Vec<String> = jobs
            .par_iter()
            .map(|(inst, tw, input, cfg, r)| {
                let out = run_traced(input, &cfg.params, seed(*r), &format!("{} tw={} {}", inst, tw, cfg.label));
                let n = done.fetch_add(1, std::sync::atomic::Ordering::SeqCst) + 1;
                if n.is_multiple_of(50) || n == jobs.len() {
                    println!("  {}/{}", n, jobs.len());
                }
                format!("{},{},{},{},{},{},{},{}", inst, tw, cfg.label, seed(*r), cfg.params.gamma, cfg.params.n_jcar, cfg.params.epoch_time_limit, out)
            })
            .collect();
        write_rows(&proto.csv_name("diag_goc"), &format!("instance,tw,config,seed,gamma,n_jcar,epoch_limit,{}", TRACE_HEADER), &rows)?;
    }
    if all || part == "nguon_nho" {
        crate::instancegen::generate_sources(&SMALL_SOURCES, &format!("dataset/{}", DIAG_SMALL_SET), &crate::instancegen::GenParams::default())?;
        let instances: Vec<(String, String)> =
            SMALL_SOURCES.iter().map(|(_, f)| (DIAG_SMALL_SET.to_string(), f.trim_end_matches(".json").to_string())).collect();
        let results = run_grid(&spec_table1_configs(alpha, proto), &instances, Method::Full, PILOT_RUNS);
        write_csv(&proto.csv_name("diag_nguon_nho"), &results)?;
    }
    Ok(())
}

// -----------------------------------------------------------------------------
// Test: luật chọn trong vùng gần hoà, công thức RPD/MeanRPD, nhóm cỡ, `N_ref`
// -----------------------------------------------------------------------------

/// Kiểm phần tính toán của giao thức: luật dung sai chọn đúng hướng ưu tiên nhưng không đè người thắng rõ ràng,
/// RPD bằng 0 cho cấu hình tốt nhất và lấy trung bình lần chạy trước, mẫu số an toàn khi lợi nhuận âm, nhóm cỡ, `N_ref` gộp.
#[cfg(test)]
mod tests {
    use super::*;

    /// Một `RunResult` tối giản chỉ có cấu hình, instance và lợi nhuận.
    fn r(config: &str, instance: &str, profit: f64) -> RunResult {
        RunResult {
            instance: instance.into(),
            config: config.into(),
            seed: 0,
            realisation: 0,
            profit,
            value: 0.0,
            cost: 0.0,
            accepted: 0,
            rejected: 0,
            iterations: 0,
            jcar: 0,
            improvements: 0,
            epochs: 1,
            wall_time: 0.0,
            commitment_violations: 0,
            continuation_repairs: 0,
            split_failures: 0,
            search: EpochStats::default(),
            sim: SimulatorStats::default(),
            drone_served: 0,
            drone_value: 0.0,
            params: AlgoParams::default(),
        }
    }

    #[test]
    fn tolerance_rule_prefers_larger_njcar_when_columns_are_within_noise() {
        let cols = vec![(9i64, 2.653), (18, 2.777), (27, 2.710)];
        assert_eq!(pick_within_tolerance(&cols, true), 27);
        assert_eq!(pick_within_tolerance(&cols, false), 9);
    }

    #[test]
    fn a_clear_winner_is_not_overridden_by_the_preference() {
        let cols = vec![(9i64, 4.0), (18, 3.5), (27, 1.0)];
        assert_eq!(pick_within_tolerance(&cols, false), 27);
        assert_eq!(pick_within_tolerance(&cols, true), 27);
    }

    #[test]
    fn gamma_selection_uses_row_means() {
        let rows = vec![(5i64, 4.493), (10, 5.072), (15, 1.085), (20, 0.204)];
        assert_eq!(pick_within_tolerance(&rows, false), 20);
    }

    #[test]
    fn best_configuration_has_zero_rpd() {
        let results = vec![r("A", "i1", 100.0), r("B", "i1", 50.0), r("A", "i2", 200.0), r("B", "i2", 200.0)];
        let (mean, detail) = mean_rpd(&results);
        assert!(detail[&("A".into(), "i1".into())].abs() < 1e-9);
        assert!((detail[&("B".into(), "i1".into())] - 50.0).abs() < 1e-9);
        assert!(mean["A"].abs() < 1e-9 && (mean["B"] - 25.0).abs() < 1e-9);
    }

    #[test]
    fn profit_is_averaged_over_runs_before_rpd() {
        let results = vec![r("A", "i1", 80.0), r("A", "i1", 120.0), r("B", "i1", 100.0)];
        let (mean, _) = mean_rpd(&results);
        assert!(mean["A"].abs() < 1e-9 && mean["B"].abs() < 1e-9);
    }

    #[test]
    fn negative_best_profit_uses_a_guarded_denominator() {
        let (_, detail) = mean_rpd(&[r("A", "i1", -10.0), r("B", "i1", -30.0)]);
        assert!(detail[&("B".into(), "i1".into())] > 0.0);
        assert!(detail[&("A".into(), "i1".into())].abs() < 1e-9);
    }

    #[test]
    fn size_groups_follow_the_customer_count_in_the_filename() {
        assert_eq!(size_group("10.5.1.json"), "Small");
        assert_eq!(size_group("12.10.2"), "Small");
        assert_eq!(size_group("20.5.4.json"), "Medium");
        assert_eq!(size_group("50.40.4"), "Medium");
        assert_eq!(size_group("100.10.1.json"), "Large");
    }

    #[test]
    fn n_ref_is_the_pooled_mean_of_iterations_per_epoch() {
        let mut a = r("p", "i1", 0.0);
        (a.iterations, a.epochs) = (100, 10);
        let mut b = r("p", "i2", 0.0);
        (b.iterations, b.epochs) = (500, 10);
        assert!((n_ref(&[a, b]).unwrap() - 30.0).abs() < 1e-12);
        assert!(n_ref(&[]).is_none());
    }
}
