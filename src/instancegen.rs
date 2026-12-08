// Created by Nguyễn Tùng Dương on 14/08/2026.
//! Sinh bộ hiệu chỉnh `X1…X5` (cho Bảng 1–3) và bộ kiểm thử Benchmark (cho Bảng 4) từ các instance gốc.
//! Chạy: `cargo run --release -- --gen-calibration [tw=… dod=… span=… vscale=… reps=… suffix=…]`.
//!
//! Vị trí trong luồng số liệu: đây là bước đầu tiên của `make dataset` / `run_experiments.py`; mọi CSV của
//! `experiment.rs` đọc các tệp do mô-đun này ghi ra.
//!
//! Vì sao phải sinh lại: bộ gốc không dùng trực tiếp được. Cửa sổ quá hẹp khiến `|Q(S)|` chỉ 1–8 (nên `q̂ ≤ 2` với
//! mọi `γ`), `WithTimeWindows3` thực chất là tĩnh (`t^rel = e_i / 10 000`), còn `WithTimeWindows` không có đơn nào
//! xuất hiện sau `0.47 T`. Phép biến đổi cho mỗi yêu cầu `i`:
//!
//! ```text
//!   ℓ_i'    = min(e_i + (ℓ_i − e_i) · tw_scale, T)                nới cửa sổ thời gian
//!   ĉ_i     = max(0, min(ℓ_i' − τ^T_{0i}, T − 2 τ^T_{0i} − s_i))    mốc xuất hiện muộn nhất còn phục vụ được
//!   t_i^rel = 0 với xác suất 1 − dod; ngược lại min(U[0, span·T], ĉ_i)   rút lại thời điểm xuất hiện
//!   v_i, s_i                                                        ghi cứng vào tệp
//! ```
//!
//! Không bao giờ kẹp về `e_i`: mọi instance nguồn có `max e_i ≈ 0.41–0.49 T`, nên phép kẹp ấy dựng lại đúng bức tường
//! `0.47 T` và vô hiệu hoá `dod`.
//!
//! Các phần: tên tệp và hiện thực hoá → tham số biến đổi → rút thời điểm xuất hiện → ghi bộ dữ liệu → test.

use crate::common::{RawInput, Rng, VRPState};
use crate::config::{Economics, SynthesisRule, MAX_WAIT_TIME};
use std::fs;

// -----------------------------------------------------------------------------
// Bộ nguồn và tên tệp: instance gốc nào sinh ra bộ nào, và quy ước đặt tên hiện thực hoá
// -----------------------------------------------------------------------------

pub const CALIB_DIR: &str = "dataset/Calibration";
pub const BENCH_DIR: &str = "dataset/Benchmark";
/// Hậu tố hiện thực hoá (`X1_r0.json`); đặt sau phần tên gốc để `size_group` vẫn đọc được số khách ở đầu tên.
pub const REALISATION_TAG: &str = "_r";
/// Hạt giống gốc cho tiến trình xuất hiện; mỗi (nguồn, hiện thực hoá) suy ra hạt giống riêng qua `arrival_seed_for`.
const ARRIVAL_SEED: u32 = 0xA771_0000;

/// Năm nguồn cho `X1…X5`: ba nguồn 50 khách và hai nguồn 100 khách, tách rời `BENCH_SOURCES`. Không dùng instance
/// 10–20 khách: trên đó mọi cấu hình cho cùng một kế hoạch (`P̄_{c,s}` giống hệt ở mọi ô Bảng 1–3 của giao thức trước,
/// và lặp lại trên 20.20.1 khi kiểm 3 lần chạy), nên chúng không mang thông tin hiệu chỉnh.
const SOURCES: &[(&str, &str)] = &[
    ("WithTimeWindows", "50.20.2.json"),
    ("WithTimeWindows", "50.10.3.json"),
    ("WithTimeWindows", "50.40.2.json"),
    ("WithTimeWindows", "100.20.2.json"),
    ("WithTimeWindows", "100.40.2.json"),
];

/// Chín nguồn của bộ kiểm thử, ba nguồn mỗi nhóm cỡ (Small / Medium / Large), tách rời `SOURCES`.
const BENCH_SOURCES: &[(&str, &str)] = &[
    ("WithTimeWindows", "10.10.1.json"),
    ("WithTimeWindows", "10.20.3.json"),
    ("WithTimeWindows", "12.5.2.json"),
    ("WithTimeWindows", "20.10.2.json"),
    ("WithTimeWindows", "50.10.1.json"),
    ("WithTimeWindows", "50.20.3.json"),
    ("WithTimeWindows", "100.10.2.json"),
    ("WithTimeWindows", "100.20.1.json"),
    ("WithTimeWindows", "100.30.4.json"),
];

/// Thư mục ứng với `suffix`: `""` là bộ chuẩn, `"_dod0.5"` là một mức của bảng độ nhạy.
pub fn calib_dir(suffix: &str) -> String {
    format!("{}{}", CALIB_DIR, suffix)
}

/// Như `calib_dir`, cho bộ kiểm thử Benchmark.
pub fn bench_dir(suffix: &str) -> String {
    format!("{}{}", BENCH_DIR, suffix)
}

/// Tên tệp của hiện thực hoá `rep`; nếu bộ không có hiện thực hoá (bộ gốc) thì trả về `{stem}.json`.
pub fn realisation_file(dir: &str, stem: &str, rep: usize) -> String {
    let tagged = format!("{}{}{}.json", stem, REALISATION_TAG, rep);
    if std::path::Path::new(&format!("{}/{}", dir, tagged)).exists() {
        tagged
    } else {
        format!("{}.json", stem)
    }
}

/// Số hiện thực hoá có trên đĩa cho `stem` (đếm `_r0`, `_r1`, … liên tiếp); tối thiểu 1.
pub fn realisation_count(dir: &str, stem: &str) -> usize {
    (0..).take_while(|rep| std::path::Path::new(&format!("{}/{}{}{}.json", dir, stem, REALISATION_TAG, rep)).exists()).count().max(1)
}

/// Tên logic của instance: `100.20.1_r3.json` → `100.20.1`. Chỉ bỏ hậu tố khi sau `_r` toàn là chữ số.
pub fn instance_stem(filename: &str) -> &str {
    let base = filename.strip_suffix(".json").unwrap_or(filename);
    match base.rfind(REALISATION_TAG) {
        Some(pos) => {
            let tail = &base[pos + REALISATION_TAG.len()..];
            if !tail.is_empty() && tail.chars().all(|c| c.is_ascii_digit()) {
                &base[..pos]
            } else {
                base
            }
        }
        None => base,
    }
}

// -----------------------------------------------------------------------------
// Tham số biến đổi: các núm `tw`, `dod`, `span`, `vscale`, số hiện thực hoá; giá trị mặc định là bộ chuẩn
// -----------------------------------------------------------------------------

/// Tham số của phép biến đổi. Mặc định (`tw = 3`, `dod = 0.9`, `span = 0.9`, 10 hiện thực hoá) sinh bộ chuẩn;
/// các bảng độ nhạy chỉ đổi một núm mỗi lần.
#[derive(Debug, Clone, Copy)]
pub struct GenParams {
    /// Hệ số nới cửa sổ thời gian (`tw`).
    pub tw_scale: f64,
    /// Hệ số nhân đội xe (làm tròn lên, không bao giờ thu nhỏ đội xe).
    pub fleet_scale: f64,
    /// Mức động (`dod`): tỉ lệ yêu cầu chưa biết tại `t = 0`.
    pub dod: f64,
    /// Yêu cầu động xuất hiện đều trên `[0, span·T]`.
    pub arrival_span: f64,
    /// Số hiện thực hoá độc lập cho mỗi instance nguồn.
    pub realisations: usize,
    /// Số hiện thực hoá riêng cho bộ kiểm thử (`benchreps=`); `None` là bằng `realisations`. Hiện thực hoá `r` chỉ phụ thuộc
    /// `(nguồn, r)`, nên `r < realisations` trùng từng bit giữa hai lần sinh khác số hiện thực hoá.
    pub bench_realisations: Option<usize>,
    pub arrival_seed: u32,
    /// Hệ số nhân lên `v_i` đã ghi cứng (tác dụng như đổi `value_ratio`).
    pub value_scale: f64,
    /// Chỉ dùng cho chẩn đoán (`--experiment diag part=data`): kẹp `t_i^rel` về `e_i` như bộ sinh cũ thay vì `ĉ_i`.
    /// Bộ chuẩn và mọi bảng độ nhạy luôn dùng `false`.
    pub clamp_to_opening: bool,
}

impl Default for GenParams {
    fn default() -> Self {
        Self {
            tw_scale: 3.0,
            fleet_scale: 1.0,
            dod: 0.9,
            arrival_span: 0.9,
            realisations: 10,
            bench_realisations: None,
            arrival_seed: ARRIVAL_SEED,
            value_scale: 1.0,
            clamp_to_opening: false,
        }
    }
}

// -----------------------------------------------------------------------------
// Rút thời điểm xuất hiện: mốc kẹp `ĉ_i` và tiến trình đến của một hiện thực hoá
// -----------------------------------------------------------------------------

/// Hạt giống riêng cho (nguồn `source_idx`, hiện thực hoá `rep`): trộn bằng hai hằng số lẻ để các luồng không trùng nhau.
fn arrival_seed_for(base: u32, source_idx: usize, rep: usize) -> u32 {
    base.wrapping_add((source_idx as u32).wrapping_mul(0x9E37_79B1)).wrapping_add((rep as u32).wrapping_mul(0x85EB_CA77))
}

/// `ĉ_i`: thời điểm xuất hiện muộn nhất mà một chuyến xe tải riêng `0 → i → 0`, rời kho ngay lúc đó, vẫn tới kịp `ℓ_i'`
/// và về kho trước `T`. Kẹp như vậy bảo đảm đơn đã hé lộ còn cơ hội được phục vụ; không bao giờ âm.
fn latest_serviceable_release(window_end: f64, service_dur: f64, depot_travel: f64, horizon: f64) -> f64 {
    let by_horizon = if horizon.is_finite() { horizon - 2.0 * depot_travel - service_dur } else { f64::INFINITY };
    f64::max(0.0, f64::min(window_end - depot_travel, by_horizon))
}

/// Thời điểm xuất hiện cho một hiện thực hoá. Mỗi yêu cầu rút đúng hai số ngẫu nhiên (động hay tĩnh, rồi vị trí) dù
/// nhánh nào được chọn, nên luồng số không phụ thuộc nhánh và đổi `dod` không làm xáo trộn vị trí của các đơn khác.
fn release_times(caps: &[f64], horizon: f64, params: &GenParams, seed: u32) -> Vec<f64> {
    let mut rng = Rng::new(seed);
    let span = if horizon.is_finite() { horizon * params.arrival_span } else { 0.0 };
    caps.iter()
        .map(|&cap| {
            let is_dynamic = rng.uniform() < params.dod;
            let position = rng.uniform();
            if is_dynamic {
                f64::min(position * span, cap.max(0.0))
            } else {
                0.0
            }
        })
        .collect()
}

// -----------------------------------------------------------------------------
// Ghi bộ dữ liệu: biến đổi từng nguồn và ghi các tệp `{stem}_r{rep}.json`
// -----------------------------------------------------------------------------

/// Sinh cả bộ hiệu chỉnh lẫn bộ kiểm thử vào các thư mục có hậu tố `suffix`; trả về (tên tệp, số yêu cầu) của mọi tệp đã ghi.
pub fn generate(params: &GenParams, suffix: &str) -> Result<Vec<(String, usize)>, String> {
    let mut out = transform(SOURCES, &calib_dir(suffix), true, params)?;
    let bench = GenParams { realisations: params.bench_realisations.unwrap_or(params.realisations), ..*params };
    out.extend(transform(BENCH_SOURCES, &bench_dir(suffix), false, &bench)?);
    Ok(out)
}

/// Biến đổi các nguồn `sources` (không phải bộ hiệu chỉnh hay bộ kiểm thử) vào `out_dir`, giữ tên gốc; dùng cho chẩn đoán.
pub fn generate_sources(sources: &[(&str, &str)], out_dir: &str, params: &GenParams) -> Result<Vec<(String, usize)>, String> {
    transform(sources, out_dir, false, params)
}

/// Biến đổi một danh sách nguồn vào `out_dir`. `rename_to_x` đổi tên thành `X1…X5` (bộ hiệu chỉnh); bộ kiểm thử giữ tên gốc.
fn transform(sources: &[(&str, &str)], out_dir: &str, rename_to_x: bool, params: &GenParams) -> Result<Vec<(String, usize)>, String> {
    fs::create_dir_all(out_dir).map_err(|e| format!("{}: {}", out_dir, e))?;
    let econ = Economics::default();
    let mut out = Vec::new();
    for (idx, (set, filename)) in sources.iter().enumerate() {
        let path = format!("dataset/{}/{}", set, filename);
        let source: RawInput =
            serde_json::from_str(&fs::read_to_string(&path).map_err(|e| format!("{}: {}", path, e))?).map_err(|e| format!("{}: {}", path, e))?;
        // `VRPState::new` áp dụng `SynthesisRule`; lấy `v_i`, `s_i` từ đó để tệp ghi ra khớp đúng với những gì bộ giải thấy.
        let scored = VRPState::new(&source, MAX_WAIT_TIME);
        let horizon = source.close.unwrap_or(f64::INFINITY);
        // Bước 1: nới cửa sổ `ℓ_i'`, không vượt chân trời `T`.
        let widened: Vec<f64> = scored
            .requests
            .iter()
            .map(|r| {
                let w = r.time_window_start + (r.time_window_end - r.time_window_start) * params.tw_scale;
                if horizon.is_finite() {
                    f64::min(w, horizon)
                } else {
                    w
                }
            })
            .collect();
        // Bước 2: mốc kẹp `ĉ_i` theo thời gian xe tải đi từ kho tới khách (nút `i + 1` là yêu cầu `i`).
        let caps: Vec<f64> = scored
            .requests
            .iter()
            .enumerate()
            .map(|(i, r)| {
                if params.clamp_to_opening {
                    r.time_window_start
                } else {
                    latest_serviceable_release(widened[i], r.service_dur, scored.dist_matrix[0][i + 1] / scored.truck.vel, horizon)
                }
            })
            .collect();
        let scale_fleet = |n: usize| usize::max(n, (n as f64 * params.fleet_scale).ceil() as usize);
        let stem = if rename_to_x { format!("X{}", idx + 1) } else { filename.trim_end_matches(".json").to_string() };

        // Xoá tệp cũ của instance này để một bộ không bao giờ trộn hai lần sinh khác nhau
        // (tệp không hậu tố, và các hiện thực hoá thừa từ lần sinh trước có nhiều `reps` hơn).
        let _ = fs::remove_file(format!("{}/{}.json", out_dir, stem));
        for rep in params.realisations.max(1).. {
            if fs::remove_file(format!("{}/{}{}{}.json", out_dir, stem, REALISATION_TAG, rep)).is_err() {
                break;
            }
        }
        // Bước 3: mỗi hiện thực hoá rút lại thời điểm xuất hiện rồi ghi một tệp; các cột theo định dạng gốc
        // (x, y, q_i, drone được, t^rel, e_i, ℓ_i') cộng thêm v_i và s_i.
        for rep in 0..params.realisations.max(1) {
            let releases = release_times(&caps, horizon, params, arrival_seed_for(params.arrival_seed, idx, rep));
            let rows: Vec<Vec<f64>> = scored
                .requests
                .iter()
                .enumerate()
                .map(|(i, r)| {
                    vec![
                        r.x,
                        r.y,
                        r.demand,
                        if r.can_drone { 1.0 } else { 0.0 },
                        releases[i],
                        r.time_window_start,
                        widened[i],
                        r.value * params.value_scale,
                        r.service_dur,
                    ]
                })
                .collect();
            let n = rows.len();
            // Ghi cứng cả tham số kinh tế để tệp tự đủ, không phụ thuộc giá trị mặc định trong `config.rs` về sau.
            let generated = RawInput {
                requests: rows,
                truck_num: scale_fleet(source.truck_num),
                drone_num: scale_fleet(source.drone_num),
                truck_cost_coeff: Some(econ.truck_cost_coeff),
                drone_cost_coeff: Some(econ.drone_cost_coeff),
                truck_turnaround: Some(econ.truck_turnaround),
                drone_turnaround: Some(econ.drone_turnaround),
                ..source.clone()
            };
            let name = format!("{}/{}{}{}.json", out_dir, stem, REALISATION_TAG, rep);
            fs::write(&name, serde_json::to_string(&generated).map_err(|e| e.to_string())?).map_err(|e| format!("{}: {}", name, e))?;
            out.push((name, n));
        }
    }
    Ok(out)
}

/// In quy tắc sinh dữ liệu (dùng cho mục dữ liệu của luận văn).
pub fn describe(params: &GenParams) {
    let (econ, synth) = (Economics::default(), SynthesisRule::default());
    println!("Quy tắc sinh bộ dữ liệu (từ dataset gốc):");
    println!("  cửa sổ thời gian : ℓ_i' = min(e_i + (ℓ_i − e_i)·{}, T)", params.tw_scale);
    println!("  đội xe           : ×{}", params.fleet_scale);
    let clamp = if params.clamp_to_opening { "e_i (quy tắc cũ, chỉ để chẩn đoán)" } else { "ĉ_i" };
    println!("  t_i^rel          = 0 với xác suất {:.2}; ngược lại ~U[0, {}·T], kẹp ≤ {}", 1.0 - params.dod, params.arrival_span, clamp);
    println!("  ĉ_i              = max(0, min(ℓ_i' − τ^T_0i, T − 2·τ^T_0i − s_i))");
    println!("  hiện thực hoá    : {} bộ độc lập mỗi instance (seed 0x{:08X})", params.realisations, params.arrival_seed);
    println!("  s_i              = {} + {}·q_i", synth.service_base, synth.service_per_demand);
    println!("  v_i              = {}·c^T·2·d(0,i)·U[{}, {}] × {}", synth.value_ratio, 1.0 - synth.value_jitter, 1.0 + synth.value_jitter, params.value_scale);
    println!("  c^T = {}, c^D = {}, δ^T = {} s, δ^D = {} s", econ.truck_cost_coeff, econ.drone_cost_coeff, econ.truck_turnaround, econ.drone_turnaround);
}

// -----------------------------------------------------------------------------
// Test: phép nới cửa sổ, mức động, mốc kẹp `ĉ_i`, độ trải thời điểm xuất hiện, tái lập, tên tệp
// -----------------------------------------------------------------------------

/// Kiểm các tính chất của bộ sinh: cửa sổ không vượt `T`, `dod` điều khiển tỉ lệ đơn tĩnh, đơn hé lộ luôn còn phục vụ
/// được, thời điểm xuất hiện trải hết `[0, span·T]` (kể cả trên instance thật), hiện thực hoá khác nhau nhưng tái lập được.
#[cfg(test)]
mod tests {
    use super::*;

    fn arrival_params(dod: f64, span: f64) -> GenParams {
        GenParams { dod, arrival_span: span, realisations: 3, ..GenParams::default() }
    }

    /// Mốc kẹp phải thực sự có tác dụng, nếu không test đang kiểm một chế độ không bao giờ xảy ra.
    fn assert_clamp_binds(caps: &[f64], horizon: f64, span: f64) {
        assert!(caps.iter().any(|&c| c < horizon * span), "mọi ĉ_i ≥ span·T: phép kẹp không hoạt động");
    }

    fn source_10_5_1() -> RawInput {
        serde_json::from_str(&fs::read_to_string("dataset/WithTimeWindows/10.5.1.json").unwrap()).unwrap()
    }

    #[test]
    fn widening_respects_the_planning_horizon() {
        let source = source_10_5_1();
        let horizon = source.close.unwrap();
        for r in VRPState::new(&source, MAX_WAIT_TIME).requests.iter() {
            let l = f64::min(r.time_window_start + (r.time_window_end - r.time_window_start) * 100.0, horizon);
            assert!(l <= horizon + 1e-9 && l >= r.time_window_end - 1e-9);
        }
    }

    /// Vẫn đúng khi mốc kẹp có tác dụng.
    #[test]
    fn the_degree_of_dynamism_controls_how_many_requests_are_known_up_front() {
        let caps = vec![50.0; 400];
        assert_clamp_binds(&caps, 1_000.0, 0.9);
        assert!(release_times(&caps, 1_000.0, &arrival_params(0.0, 0.9), 7).iter().all(|&t| t == 0.0));
        let known = |dod: f64| release_times(&caps, 1_000.0, &arrival_params(dod, 0.9), 7).iter().filter(|&&t| t == 0.0).count();
        assert!(known(1.0) <= 1);
        assert!((150..=250).contains(&known(0.5)));
    }

    #[test]
    fn every_revealed_request_can_still_be_served_by_a_dedicated_trip() {
        let (horizon, tau, s) = (10_000.0, 120.0, 40.0);
        let ends: Vec<f64> = (0..200).map(|i| 500.0 + i as f64 * 45.0).collect();
        let caps: Vec<f64> = ends.iter().map(|&l| latest_serviceable_release(l, s, tau, horizon)).collect();
        assert_clamp_binds(&caps, horizon, 0.9);
        for (i, &rel) in release_times(&caps, horizon, &arrival_params(1.0, 0.9), 11).iter().enumerate() {
            assert!(rel + tau <= ends[i] + 1e-9, "đơn {} không tới kịp ℓ", i);
            assert!(rel + 2.0 * tau + s <= horizon + 1e-9, "đơn {} vượt T", i);
        }
    }

    #[test]
    fn the_reachability_cap_floors_at_zero_for_unservable_requests() {
        assert_eq!(latest_serviceable_release(50.0, 10.0, 120.0, 10_000.0), 0.0);
        assert_eq!(latest_serviceable_release(9_000.0, 10.0, 120.0, 200.0), 0.0);
        assert_eq!(latest_serviceable_release(1_000.0, 40.0, 120.0, 10_000.0), 880.0);
        assert_eq!(latest_serviceable_release(9_000.0, 40.0, 120.0, 1_000.0), 720.0);
    }

    #[test]
    fn arrivals_spread_across_the_requested_span() {
        let caps: Vec<f64> = (0..500).map(|i| if i % 2 == 0 { 300.0 } else { 880.0 }).collect();
        assert_clamp_binds(&caps, 1_000.0, 0.9);
        let t = release_times(&caps, 1_000.0, &arrival_params(1.0, 0.9), 3);
        let max = t.iter().cloned().fold(0.0, f64::max);
        assert!(max <= 900.0 + 1e-9 && max > 800.0);
        assert!(t.iter().any(|&x| x > 500.0), "nửa sau chân trời không có đơn");
    }

    /// Hồi quy: độ trải thời điểm xuất hiện vẫn còn trên một instance nguồn thật (kẹp về `e_i` sẽ giết nó).
    #[test]
    fn the_arrival_span_survives_the_clamp_on_a_real_source_instance() {
        let params = arrival_params(0.9, 0.9);
        let source = source_10_5_1();
        let horizon = source.close.unwrap();
        let scored = VRPState::new(&source, MAX_WAIT_TIME);
        let caps: Vec<f64> = scored
            .requests
            .iter()
            .enumerate()
            .map(|(i, r)| {
                let w = f64::min(r.time_window_start + (r.time_window_end - r.time_window_start) * params.tw_scale, horizon);
                latest_serviceable_release(w, r.service_dur, scored.dist_matrix[0][i + 1] / scored.truck.vel, horizon)
            })
            .collect();
        assert_clamp_binds(&caps, horizon, params.arrival_span);
        let (mut latest, mut total, mut statics) = (0.0f64, 0, 0);
        for rep in 0..10 {
            for &x in &release_times(&caps, horizon, &params, arrival_seed_for(params.arrival_seed, 0, rep)) {
                latest = latest.max(x);
                total += 1;
                statics += (x == 0.0) as usize;
            }
        }
        assert!(latest > 0.5 * horizon, "nửa sau chân trời vẫn chết");
        assert!((0.03..=0.20).contains(&(statics as f64 / total as f64)));
    }

    #[test]
    fn realisations_differ_from_each_other_but_are_reproducible() {
        let (caps, p) = (vec![1_000.0; 100], arrival_params(0.9, 0.9));
        let a = release_times(&caps, 1_000.0, &p, arrival_seed_for(ARRIVAL_SEED, 0, 0));
        let b = release_times(&caps, 1_000.0, &p, arrival_seed_for(ARRIVAL_SEED, 0, 1));
        assert_ne!(a, b);
        assert_eq!(a, release_times(&caps, 1_000.0, &p, arrival_seed_for(ARRIVAL_SEED, 0, 0)));
    }

    #[test]
    fn the_realisation_tag_is_stripped_only_when_it_is_really_a_tag() {
        assert_eq!(instance_stem("X1_r0.json"), "X1");
        assert_eq!(instance_stem("100.20.1_r12.json"), "100.20.1");
        assert_eq!(instance_stem("X1.json"), "X1");
        assert_eq!(instance_stem("foo_rbar.json"), "foo_rbar");
        assert_eq!(instance_stem("foo_r.json"), "foo_r");
    }

    #[test]
    fn fleet_scaling_never_shrinks_the_fleet() {
        let scale = |n: usize, s: f64| usize::max(n, (n as f64 * s).ceil() as usize);
        assert_eq!((scale(4, 0.5), scale(4, 1.0), scale(4, 2.0), scale(3, 1.5)), (4, 4, 8, 5));
    }
}
