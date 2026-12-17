#![recursion_limit = "512"]
// Created by Nguyễn Tùng Dương on 24/05/2026.
//! Điểm vào của chương trình (v1.1). Các chế độ dòng lệnh:
//!   `--run <tệp> [khoá=giá trị]`          một lần chạy cho bộ chạy kịch bản: in một dòng JSON số đo, `out=` xuất lời giải
//!   `--fingerprint <tệp> [khoá=giá trị]`  dấu vân tay hồi quy (số vòng cố định)
//!   `--solve <tệp>`                       giải bằng ba phương pháp và in lộ trình (xem nhanh)
//!   `--gen-calibration [khoá=giá trị]`    sinh bộ dữ liệu Calibration (X1…X5) và Benchmark cũ từ bộ gốc
//!
//! Giao thức thực nghiệm chính thức chạy qua `scripts/run_scenario.py` (kịch bản cố định, bộ kiểm tra độc lập,
//! CSV có trạng thái); chế độ `--experiment` của v1.0 (ngân sách đồng hồ, quét α) đã bỏ, xem tag `v1.0`.

mod common;
mod config;
mod convert;
mod deadline;
mod cphlns;
mod epoch;
mod insertion;
mod instancegen;
mod simulator;
mod audit;

use common::RawInput;
use cphlns::Method;
use std::env;

// -----------------------------------------------------------------------------
// Đọc tham số dòng lệnh dạng `khoá=giá trị`
// -----------------------------------------------------------------------------

/// Các tham số `khoá=giá trị` sau tên chế độ; mọi khoá đều có giá trị mặc định ở nơi đọc.
/// Giá trị không phân tích được thì lặng lẽ dùng mặc định.
struct Args(Vec<String>);

impl Args {
    /// Giá trị thô của `khoá`, nếu có.
    fn str(&self, key: &str) -> Option<&str> {
        self.0.iter().find_map(|a| a.strip_prefix(key).and_then(|r| r.strip_prefix('=')))
    }
    fn f64(&self, key: &str, default: f64) -> f64 {
        self.str(key).and_then(|v| v.parse().ok()).unwrap_or(default)
    }
    fn usize(&self, key: &str, default: usize) -> usize {
        self.str(key).and_then(|v| v.parse().ok()).unwrap_or(default)
    }
}

/// In hướng dẫn sử dụng (chuỗi tiếng Việt, đồng thời là tài liệu các khoá của `--experiment`).
fn usage() {
    println!(
        "\
Bài toán lấy hàng động về depot với xe tải và drone độc lập — CP-HLNS (Rust)

  --run <tệp.json> method=greedy|std|full|alns seed=N (iters=N | time=GIÂY) [delta=GIÂY gamma= njcar= nanc= k= epochs=H out=lời_giải.json]
        Một lần chạy. iters= ngân sách số vòng lặp tối đa mỗi lần họp (Fixed-Iteration); time= giới hạn thời gian mỗi lần họp
        (Fixed-Time). delta= ghi đè Δ của tệp; tệp không có Δ thì dùng lưới cũ t_h = hT/H (epochs=H, mặc định 40).
        In một dòng JSON số đo; out= ghi lời giải đầy đủ cho scripts/check_solution.py.
        Ablation và nhóm B: sa=0 (bỏ SA), jcar=0 (bỏ JCAR), jcar_target=1 (B6 ưu tiên j*), jcar_topk=K (B7), jcar_pairs=1 (B8).
        rc6: jcar_mode=1|2|3|4 (M1 mandatory-first, M2 không forward check, M3 không quay lui, M4 JCAR gốc; mặc định 4),
        policy=0|1|2 (fully-flexible, mode-fixed, vehicle-fixed; mặc định 0), par_exp=E (PAR-S-EXP, E lần chèn thử mỗi lần gọi PAR).
        rc7: jcar_mode=5 (M5 Equal-priority repair); method=alns (ALNS-DAOB-inspired) với arho= aseg= aeta= adelta= ameta=0|1.
        rc8: method=alns alns_branch=0|5|2|4 (Off | ALNS-M5 | ALNS-M2 | ALNS-JCAR) alns_h=H (mặc định 27).
        RC9.0: audit=1 khảo sát cơ hội tái phân công trên bản sao của BEST mỗi lần họp; audit=2 (Stage 7) chỉ phân rã đơn bị từ chối
        (không đổi quỹ đạo; khoá audit_* trong summary).
        Stage 6: method=alns alns_repair=0|1|2|3|4 (V0 DAOB | V1 tích hợp | V2 cam kết trước | V3 Greedy/Regret+PAR | V4 R1/R2/R3+PAR).

  --convert <tệp.json> [out=tệp_ra.json]
        In RawInput sau khi đọc và kiểm tra (JSON bộ sinh hoặc RawInput cũ), để đối chiếu bộ chuyển đổi.

  --fingerprint <tệp.json> method=greedy|std|full [iters=200 seed=42 epochs=40]
        Dấu vân tay hồi quy: lợi nhuận, lớp từng yêu cầu và toàn bộ lộ trình (một dòng JSON).

  --solve <tệp.json> [epoch=0.2 epochs=40 seed=42]
        Giải bằng Greedy-PAR, CP-HLNS-Std, Full CP-HLNS (ngân sách đồng hồ, chỉ để xem nhanh); in lộ trình.

  --gen-calibration [tw=3.0 fleet=1.0 dod=0.9 span=0.9 reps=10 benchreps= vscale=1.0 suffix= clamp=e]
        Sinh X1…X5 và bộ Benchmark; suffix= ghi ra thư mục riêng; clamp=e dùng phép kẹp cũ theo e_i (chỉ để chẩn đoán);
        benchreps= số hiện thực hoá riêng cho Benchmark (mặc định bằng reps; giao thức dùng benchreps=30)."
    );
}

/// In lỗi ra stderr và thoát với mã 1.
fn fail(msg: impl std::fmt::Display) -> ! {
    eprintln!("Lỗi: {}", msg);
    std::process::exit(1);
}

// -----------------------------------------------------------------------------
// --solve: giải một instance và in lộ trình
// -----------------------------------------------------------------------------

/// Giải một instance bằng ba phương pháp (Greedy-PAR, CP-HLNS-Std, Full CP-HLNS) với bộ tham số `CALIBRATED_*`,
/// rồi in lợi nhuận toàn chân trời và lộ trình từng xe. Nút `i + 1` trong lộ trình là yêu cầu `i`.
fn solve(path: &str, args: &Args) -> Result<(), String> {
    let data: RawInput = convert::load_input(path)?;
    let params = config::AlgoParams { epoch_time_limit: args.f64("epoch", 0.2), epochs: args.usize("epochs", 40), ..config::AlgoParams::calibrated() };
    let seed = args.usize("seed", 42) as u32;
    println!("{}\n{}", path, "=".repeat(60));
    for method in [Method::GreedyPar, Method::Standard, Method::Full] {
        let started = std::time::Instant::now();
        let mut sim = simulator::Simulator::new(&data, method, params, seed);
        sim.run();
        let (state, stats) = (&sim.state, &sim.stats);
        let p = state.profit();
        println!(
            "[{}]  profit {:.2} = value {:.2} − cost {:.2} | nhận {} / từ chối {} | {} vòng lặp, {} JCAR | {:.2} s",
            method.label(),
            p.net(),
            p.value,
            p.cost,
            stats.accepted,
            stats.rejected,
            stats.search.iterations,
            stats.search.jcar_invocations,
            started.elapsed().as_secs_f64()
        );
        for (v, idx, trips) in state.vehicles() {
            println!("  {:?} {}:", v, idx);
            for t in trips {
                // Chuyến in dạng `5 -> 2 -> 0` (bắt đầu ở nút 5, không phải kho) là phần dư `(v, …, 0)`;
                // chuyến không kết thúc bằng `0` là phần đã thực thi của xe tải đang chạy.
                let mut nodes = vec![t.start_node.to_string()];
                nodes.extend(t.stops.iter().map(|s| (s + 1).to_string()));
                if t.returns_to_depot {
                    nodes.push("0".into());
                }
                println!("    {}  (rời {:.0}, về {:.0})", nodes.join(" -> "), t.depart_time, t.return_time);
            }
        }
        println!("{}", "-".repeat(60));
    }
    Ok(())
}

// -----------------------------------------------------------------------------
// --fingerprint: dấu vân tay hồi quy (chỉ đo, không đổi thuật toán)
// -----------------------------------------------------------------------------

/// Chạy một instance bằng một phương pháp với trần vòng lặp cố định (không giới hạn thời gian) và in một dòng JSON:
/// lợi nhuận, lớp cuối của từng yêu cầu và toàn bộ lộ trình (mốc giờ làm tròn 1e-6). Dùng để kiểm tra hồi quy.
fn fingerprint(path: &str, args: &Args) -> Result<(), String> {
    let data: RawInput = convert::load_input(path)?;
    let method = match args.str("method").unwrap_or("full") {
        "greedy" => Method::GreedyPar,
        "std" => Method::Standard,
        "full" => Method::Full,
        other => return Err(format!("method không hợp lệ: {}", other)),
    };
    let params = config::AlgoParams {
        epoch_time_limit: f64::INFINITY,
        epochs: args.usize("epochs", 40),
        max_iterations: args.usize("iters", 200),
        ..config::AlgoParams::calibrated()
    };
    let seed = args.usize("seed", 42) as u32;
    let mut sim = simulator::Simulator::new(&data, method, params, seed);
    sim.run();
    let st = &sim.state;
    let p = st.profit();
    let r6 = |x: f64| (x * 1e6).round() / 1e6;
    let classes: Vec<String> = st.class.iter().map(|c| format!("{:?}", c)).collect();
    let mut lanes = Vec::new();
    for (v, idx, trips) in st.vehicles() {
        let ts: Vec<serde_json::Value> = trips
            .iter()
            .map(|t| serde_json::json!({"start": t.start_node, "stops": t.stops, "ret": t.returns_to_depot, "dep": r6(t.depart_time), "back": r6(t.return_time)}))
            .collect();
        lanes.push(serde_json::json!({"veh": format!("{:?}{}", v, idx), "trips": ts}));
    }
    let out = serde_json::json!({
        "file": path, "method": method.label(), "seed": seed, "iters": params.max_iterations, "epochs": params.epochs,
        "value": r6(p.value), "cost": r6(p.cost), "profit": r6(p.net()),
        "iterations": sim.stats.search.iterations, "jcar": sim.stats.search.jcar_invocations,
        "classes": classes, "lanes": lanes
    });
    println!("{}", out);
    Ok(())
}

// -----------------------------------------------------------------------------
// --run: một lần chạy cho bộ chạy kịch bản (A8); in một dòng JSON số đo và (tuỳ chọn) xuất lời giải cho bộ kiểm tra (A6)
// -----------------------------------------------------------------------------

/// Một lần chạy `(instance, phương pháp, seed, tham số)`. Khoá: `method=greedy|std|full`, `seed=`, `iters=` (ngân sách số vòng
/// tối đa mỗi lần họp; mặc định không giới hạn), `time=` (giây mỗi lần họp; mặc định không giới hạn), `delta=` (ghi đè `Δ`),
/// `epochs=` (lưới cũ H, chỉ dùng khi không có `Δ`), `gamma= njcar= nanc= k=`, `out=` (tệp JSON lời giải).
/// Phải đặt ít nhất một trong `iters=`, `time=`.
fn run_single(path: &str, args: &Args) -> Result<(), String> {
    let loaded = convert::load_input_full(path)?;
    let data = &loaded.data;
    let method = match args.str("method").unwrap_or("full") {
        "greedy" => Method::GreedyPar,
        "std" => Method::Standard,
        "full" => Method::Full,
        "alns" => Method::AlnsDaob,
        other => return Err(format!("method không hợp lệ: {}", other)),
    };
    let base = config::AlgoParams::calibrated();
    let iters = args.str("iters").map(|v| v.parse::<usize>().map_err(|_| format!("iters không hợp lệ: {}", v))).transpose()?;
    let time = args.str("time").map(|v| v.parse::<f64>().map_err(|_| format!("time không hợp lệ: {}", v))).transpose()?;
    if iters.is_none() && time.is_none() && method != Method::GreedyPar {
        return Err("cần đặt ngân sách: iters= (Fixed-Iteration) hoặc time= (Fixed-Time)".into());
    }
    let delta = args.str("delta").map(|v| v.parse::<f64>().map_err(|_| format!("delta không hợp lệ: {}", v))).transpose()?;
    if let Some(d) = delta {
        if !(d.is_finite() && d > 0.0) {
            return Err(format!("delta phải dương: {}", d));
        }
    }
    let params = config::AlgoParams {
        gamma: args.f64("gamma", base.gamma),
        n_jcar: args.usize("njcar", base.n_jcar),
        n_anc: args.usize("nanc", base.n_anc),
        k_related: args.usize("k", base.k_related),
        epochs: args.usize("epochs", base.epochs),
        max_iterations: iters.unwrap_or(usize::MAX),
        epoch_time_limit: time.unwrap_or(f64::INFINITY),
        delta_override: delta,
        simulated_annealing: args.usize("sa", 1) != 0,
        jcar_enabled: args.usize("jcar", 1) != 0,
        jcar_variant: config::JcarVariant {
            target_first: args.usize("jcar_target", 0) != 0,
            top_k: args.usize("jcar_topk", 1).max(1),
            pairs: args.usize("jcar_pairs", 0) != 0,
            mode: config::JcarMode::from_code(args.usize("jcar_mode", 4)).ok_or("jcar_mode phải là 1, 2, 3 hoặc 4 (M1…M4)")?,
        },
        commitment_policy: config::CommitmentPolicy::from_code(args.usize("policy", 0))
            .ok_or("policy phải là 0 (fully-flexible), 1 (mode-fixed) hoặc 2 (vehicle-fixed)")?,
        par_exp_trials: args.usize("par_exp", 0),
        alns: config::AlnsParams {
            rho: args.f64("arho", base.alns.rho),
            segment: args.usize("aseg", base.alns.segment).max(1),
            eta: args.f64("aeta", base.alns.eta).clamp(0.0, 1.0),
            meta_delta: args.usize("adelta", base.alns.meta_delta),
            meta_enabled: args.usize("ameta", 1) != 0,
            branch: config::AlnsBranchMode::from_code(args.usize("alns_branch", 0)).ok_or("alns_branch phải là 0 (Off), 5 (M5), 2 (M2) hoặc 4 (M4)")?,
            h: {
                let h = args.usize("alns_h", base.alns.h);
                if h == 0 {
                    return Err("alns_h phải ≥ 1".into());
                }
                h
            },
            repair_mode: config::AlnsRepairMode::from_code(args.usize("alns_repair", 0)).ok_or("alns_repair phải là 0…4 (V0…V4 của Stage 6)")?,
        },
        ..base
    };
    // Stage 6: V1–V4 chỉ có nghĩa với `method=alns` và không kết hợp với nhánh bổ sung rc8.
    if params.alns.repair_mode != config::AlnsRepairMode::Daob && (method != cphlns::Method::AlnsDaob || params.alns.branch != config::AlnsBranchMode::Off) {
        return Err("alns_repair ≠ 0 chỉ dùng với method=alns và alns_branch=0".into());
    }
    // rc8: nhánh bổ sung chỉ có nghĩa với `method=alns`; không lặng lẽ bỏ qua cấu hình sai.
    if params.alns.branch != config::AlnsBranchMode::Off && method != cphlns::Method::AlnsDaob {
        return Err("alns_branch ≠ 0 chỉ dùng với method=alns".into());
    }
    let seed = args.usize("seed", 42) as u32;
    let out = args.str("out");
    let started = std::time::Instant::now();
    let mut sim = simulator::Simulator::new(data, method, params, seed);
    if out.is_some() {
        sim.plan_log = Some(Vec::new());
    }
    // RC9.0: `audit=1` bật khảo sát cơ hội tái phân công (chỉ đọc bản sao của BEST; quỹ đạo không đổi). Mặc định 0.
    match args.usize("audit", 0) {
        0 => {}
        1 => sim.audit = Some(audit::Auditor::default()),
        // Stage 7: chỉ phân rã đơn bị từ chối (chỉ đọc, ngoài hạn chót; quỹ đạo không đổi).
        2 => sim.audit = Some(audit::Auditor { rejections_only: true, ..Default::default() }),
        _ => return Err("audit phải là 0, 1 hoặc 2".into()),
    }
    sim.run();
    let wall = started.elapsed().as_secs_f64();
    let st = &sim.state;
    let p = st.profit();
    let stats = &sim.stats;
    let secs: Vec<f64> = stats.epoch_log.iter().map(|e| e.seconds).collect();
    let mut sorted = secs.clone();
    sorted.sort_by(f64::total_cmp);
    let pct = |q: f64| if sorted.is_empty() { 0.0 } else { sorted[((q * sorted.len() as f64).ceil() as usize).clamp(1, sorted.len()) - 1] };
    let count_reason = |r: cphlns::StopReason| stats.epoch_log.iter().filter(|e| e.stop_reason == r).count();
    let over = time.map(|lim| secs.iter().map(|&s| (s - lim).max(0.0)).collect::<Vec<f64>>()).unwrap_or_default();
    let classes: Vec<String> = st.class.iter().map(|c| format!("{:?}", c)).collect();
    let assign = st.assignment();
    let served_truck = assign.iter().filter(|a| matches!(a, Some((common::VehicleType::Truck, _)))).count();
    let served_drone = assign.iter().filter(|a| matches!(a, Some((common::VehicleType::Drone, _)))).count();
    let (fin_veh, fin_t2d, fin_d2t) = sim.final_reassignments();
    let summary = serde_json::json!({
        "status": "ok",
        "instance": path, "method": method.label(), "seed": seed,
        "budget_mode": if time.is_some() { "fixed_time" } else if iters.is_some() { "fixed_iteration" } else { "none" },
        "max_iterations": iters, "time_limit": time,
        "delta": sim.effective_delta(), "epochs_legacy_h": if sim.effective_delta().is_none() { Some(params.epochs) } else { None },
        "max_wait": data.effective_max_wait(), "trucks": data.truck_num, "drones": data.drone_num,
        "gamma": params.gamma, "n_jcar": params.n_jcar, "n_anc": params.n_anc, "k": params.k_related,
        "sa": params.simulated_annealing, "jcar_enabled": params.jcar_enabled,
        "jcar_target": params.jcar_variant.target_first, "jcar_topk": params.jcar_variant.top_k, "jcar_pairs": params.jcar_variant.pairs,
        "jcar_mode": params.jcar_variant.mode.code(), "policy": params.commitment_policy.label(), "par_exp": params.par_exp_trials,
        "served_truck": served_truck, "served_drone": served_drone,
        "plan_reassign_vehicle": stats.plan_reassign_vehicle, "plan_truck_to_drone": stats.plan_truck_to_drone,
        "plan_drone_to_truck": stats.plan_drone_to_truck,
        "final_reassign_vehicle": fin_veh, "final_truck_to_drone": fin_t2d, "final_drone_to_truck": fin_d2t,
        "search_reassign_vehicle": stats.search.search_reassign_vehicle, "search_truck_to_drone": stats.search.search_truck_to_drone,
        "search_drone_to_truck": stats.search.search_drone_to_truck,
        "jcar_reassign_vehicle": stats.search.jcar_reassign_vehicle, "jcar_reassign_mode": stats.search.jcar_reassign_mode,
        "jcar_dead_end": stats.search.jcar_dead_end,
        "par_pair_evals": stats.search.par_pair_evals, "par_pair_insertions": stats.search.par_pair_insertions,
        "exp_trials": stats.search.exp_trials, "exp_success": stats.search.exp_success, "exp_accepted": stats.exp_accepted,
        "policy_violations": stats.search.policy_violations,
        "alns_rho": params.alns.rho, "alns_segment": params.alns.segment, "alns_eta": params.alns.eta, "alns_delta": params.alns.meta_delta,
        "alns_infeasible": stats.search.alns_infeasible, "alns_meta_destroy": stats.search.alns_meta_destroy,
        "alns_destroy_calls": stats.search.alns_destroy_calls, "alns_repair_calls": stats.search.alns_repair_calls,
        "alns_meta": params.alns.meta_enabled,
        "alns_branch": params.alns.branch.code(), "alns_branch_label": params.alns.branch.label(), "alns_h": params.alns.h,
        "alns_repair": params.alns.repair_mode.code(), "alns_repair_label": params.alns.repair_mode.label(),
        "s6_reconstructions": stats.search.s6_reconstructions, "s6_new_admitted": stats.search.s6_new_admitted,
        "s6_new_before_com": stats.search.s6_new_before_com, "s6_reconstruct_seconds": stats.search.s6_reconstruct_seconds,
        "s6_rule_calls": stats.search.s6_rule_calls,
        "jcar_pool": stats.search.jcar_pool, "jcar_destroyed": stats.search.jcar_destroyed, "jcar_removed": stats.search.jcar_removed,
        "jcar_removed_commit": stats.search.jcar_removed_commit, "jcar_removed_new": stats.search.jcar_removed_new,
        "search_iterations": stats.search.search_iterations, "destroy_attempts": stats.search.destroy_attempts,
        "destroy_failures": stats.search.destroy_failures, "destroy_timeout": stats.search.destroy_timeout,
        "repair_attempts": stats.search.repair_attempts, "repair_infeasible": stats.search.repair_infeasible,
        "repair_timeout": stats.search.repair_timeout, "candidate_timeout": stats.search.candidate_timeout,
        "feasible_candidates": stats.search.candidates, "accepted_candidates": stats.search.accepted_candidates,
        "new_best_candidates": stats.search.new_best_candidates,
        "nb_removable": stats.search.nb_removable, "nb_removed": stats.search.nb_removed,
        "nb_removed_commit": stats.search.nb_removed_commit, "nb_removed_new": stats.search.nb_removed_new,
        "alns_meta_two_ops": stats.search.alns_meta_two_ops, "alns_rrp1_effective": stats.search.alns_rrp1_effective,
        "alns_segments": stats.search.alns_segments, "init_seconds": stats.search.init_seconds,
        "sim_seconds": stats.epoch_log.iter().map(|e| e.sim_seconds).sum::<f64>(),
        "alns_rrp_fallback": stats.search.alns_rrp_fallback, "alns_rrp1": stats.search.alns_code1[0], "alns_ripp1": stats.search.alns_code1[1], "alns_itsr1": stats.search.alns_code1[2],
        "profit": p.net(), "value": p.value, "cost": p.cost,
        "accepted": stats.accepted, "rejected": stats.rejected,
        "epochs": stats.epochs, "iterations": stats.search.iterations,
        "improvements": stats.search.improvements, "candidates": stats.search.candidates,
        "jcar": stats.search.jcar_invocations, "jcar_success": stats.search.jcar_success, "jcar_accepted": stats.search.jcar_accepted,
        "jcar_new_gain": stats.search.jcar_new_gain, "jcar_best": stats.search.jcar_best, "jcar_rollback": stats.search.jcar_rollback,
        "jcar_target_inserted": stats.search.jcar_target_inserted, "jcar_target_kept": stats.search.jcar_target_kept,
        "jcar_target_accepted": stats.search.jcar_target_accepted, "jcar_pair_insertions": stats.search.jcar_pair_insertions,
        "jcar_net_served": stats.search.jcar_net_served, "jcar_net_served_accepted": stats.search.jcar_net_served_accepted,
        "jcar_profit_gain": stats.search.jcar_profit_gain, "jcar_profit_gain_accepted": stats.search.jcar_profit_gain_accepted,
        "jcar_seconds": stats.search.jcar_seconds,
        "pair_accepted": stats.pair_accepted, "pair_neg_accepted": stats.pair_neg_accepted,
        "pair_econ_accepted": stats.pair_econ_accepted, "pair_feas_accepted": stats.pair_feas_accepted,
        "rej_infeasible": stats.rej_infeasible, "rej_unprofitable": stats.rej_unprofitable, "rej_capacity": stats.rej_capacity,
        "commitment_violations": stats.commitment_violations, "continuation_repairs": stats.continuation_repairs, "split_failures": stats.split_failures,
        "stop_iterations": count_reason(cphlns::StopReason::Iterations), "stop_time": count_reason(cphlns::StopReason::Time),
        "stop_no_destroy": count_reason(cphlns::StopReason::NoDestroy), "stop_greedy": count_reason(cphlns::StopReason::Greedy),
        "epoch_sec_mean": if secs.is_empty() { 0.0 } else { secs.iter().sum::<f64>() / secs.len() as f64 },
        "epoch_sec_p95": pct(0.95), "epoch_sec_max": sorted.last().copied().unwrap_or(0.0),
        "overrun_mean": if over.is_empty() { 0.0 } else { over.iter().sum::<f64>() / over.len() as f64 },
        "overrun_max": over.iter().copied().fold(0.0, f64::max), "overrun_epochs": over.iter().filter(|&&x| x > 0.0).count(),
        "overrun_epochs_1ms": over.iter().filter(|&&x| x > 1e-3).count(),
        "wall_time": wall,
    });
    // rc7: thống kê cơ chế JCAR, `tk` = ứng viên giữ đơn mục tiêu, `nt` = không giữ.
    let mut summary = summary;
    for (tag, m) in [("tk", &stats.search.jcar_mech[0]), ("nt", &stats.search.jcar_mech[1])] {
        let obj = summary.as_object_mut().expect("summary là object");
        obj.insert(format!("jcar_{}_cand", tag), m.candidates.into());
        obj.insert(format!("jcar_{}_acc", tag), m.accepted.into());
        obj.insert(format!("jcar_{}_best", tag), m.best.into());
        obj.insert(format!("jcar_{}_drev_acc", tag), m.drev_accepted.into());
        obj.insert(format!("jcar_{}_dcost_acc", tag), m.dcost_accepted.into());
        obj.insert(format!("jcar_{}_drev_best", tag), m.drev_best.into());
        obj.insert(format!("jcar_{}_dcost_best", tag), m.dcost_best.into());
        obj.insert(format!("jcar_{}_other_new_acc", tag), m.other_new_accepted.into());
    }
    // rc8: thống kê nhánh bổ sung của ALNS (tiền tố `br_`), đặc tả RC8 v1.2.1 Mục 10.
    {
        let b = &stats.search.branch;
        let obj = summary.as_object_mut().expect("summary là object");
        macro_rules! put {
            ($($f:ident),*) => { $( obj.insert(concat!("br_", stringify!($f)).to_string(), serde_json::json!(b.$f)); )* };
        }
        put!(attempts, ineligible, completed, target_failed, destroy_failed, repair_failed, timeout_target, timeout_destroy, timeout_repair,
            timeout_before_completion, completion_timeout, timeout_before_ls, invariant_failed, completion_done, completion_failed,
            completion_inserted, candidates, accepted, new_best, policy_violations, pool_sum, q_sum, removed, removed_commit, removed_new,
            forward_checks, forward_rejects, critical_insertions, rollbacks, veto_count, checkpoints_saved, depth_sum, depth_max,
            target_blocked, target_g_sum, target_g_n, target_inserted_core, target_margin_sum, target_margin_n,
            target_kept_after_completion, target_kept_candidate, target_accepted, target_new_best, reassign_vehicle_cand,
            reassign_mode_cand, reassign_vehicle_acc, reassign_mode_acc, seconds, seconds_target, seconds_destroy, seconds_core,
            seconds_completion, seconds_ls);
        obj.insert("br_outcomes".into(), b.outcomes().into());
        let search_secs: f64 = stats.epoch_log.iter().map(|e| (e.seconds - e.init_seconds).max(0.0)).sum();
        obj.insert("br_rate".into(), serde_json::json!(if stats.search.search_iterations > 0 { b.attempts as f64 / stats.search.search_iterations as f64 } else { 0.0 }));
        obj.insert("br_time_share".into(), serde_json::json!(if search_secs > 0.0 { (b.seconds + b.seconds_ls) / search_secs } else { 0.0 }));
        obj.insert("search_seconds".into(), serde_json::json!(search_secs));
        obj.insert("regular_search_iterations".into(), (stats.search.search_iterations - b.attempts).into());
        obj.insert("regular_candidates".into(), (stats.search.candidates - b.candidates).into());
        obj.insert("regular_accepted".into(), (stats.search.accepted_candidates - b.accepted).into());
        obj.insert("regular_new_best".into(), (stats.search.new_best_candidates - b.new_best).into());
        for (g, gname) in cphlns::ECON_GROUPS.iter().enumerate() {
            for (k, kname) in cphlns::ECON_KEPT.iter().enumerate() {
                let e = &b.econ[g][k];
                let pre = format!("br_{}_{}", gname, kname);
                obj.insert(format!("{}_n", pre), e.n.into());
                obj.insert(format!("{}_drev", pre), serde_json::json!(e.drev));
                obj.insert(format!("{}_dcost", pre), serde_json::json!(e.dcost));
                obj.insert(format!("{}_dprofit", pre), serde_json::json!(e.dprofit));
                obj.insert(format!("{}_dprofit_sq", pre), serde_json::json!(e.dprofit_sq));
                obj.insert(format!("{}_new_net", pre), e.new_net.into());
                obj.insert(format!("{}_other_new", pre), e.other_new_added.into());
                obj.insert(format!("{}_new_lost", pre), e.new_lost.into());
            }
        }
    }
    // RC9.0: khoá `audit_*` chỉ xuất hiện khi `audit=1` (đường `audit=0` giữ nguyên summary).
    let mut summary = summary;
    if let (Some(a), Some(obj)) = (sim.audit.as_ref(), summary.as_object_mut()) {
        for (k, v) in a.summary_fields() {
            obj.insert(k, v);
        }
    }
    if let Some(out) = out {
        let mut solution = serde_json::json!({
            "format": "cphlns-solution-2",
            "summary": summary,
            "source_ids": loaded.source_ids,
            "decision_times": sim.decision_times(),
            "epochs": stats.epoch_log,
            "plans": sim.plan_log,
            "final": {"classes": classes, "lanes": simulator::lanes_json(st)},
        });
        if let (Some(a), Some(obj)) = (sim.audit.as_ref(), solution.as_object_mut()) {
            obj.insert("audit".into(), a.detail_json());
        }
        std::fs::write(out, serde_json::to_string(&solution).map_err(|e| e.to_string())?).map_err(|e| format!("{}: {}", out, e))?;
    }
    println!("{}", summary);
    Ok(())
}

// -----------------------------------------------------------------------------
// main: chọn chế độ theo tham số đầu tiên
// -----------------------------------------------------------------------------

fn main() {
    let argv: Vec<String> = env::args().collect();
    if argv.len() < 2 {
        usage();
        return;
    }
    let args = Args(argv[2..].to_vec());
    let result = match argv[1].as_str() {
        "--run" => match argv.get(2) {
            Some(path) => run_single(path, &args),
            None => fail("cần đường dẫn tệp instance"),
        },
        // A5: in `RawInput` sau chuyển đổi (để đối chiếu với adapter cũ); `out=` ghi ra tệp.
        "--convert" => match argv.get(2) {
            Some(path) => convert::load_input(path).and_then(|d| {
                let text = serde_json::to_string(&d).map_err(|e| e.to_string())?;
                match args.str("out") {
                    Some(out) => std::fs::write(out, text + "\n").map_err(|e| format!("{}: {}", out, e)),
                    None => {
                        println!("{}", text);
                        Ok(())
                    }
                }
            }),
            None => fail("cần đường dẫn tệp instance"),
        },
        "--fingerprint" => match argv.get(2) {
            Some(path) => fingerprint(path, &args),
            None => fail("cần đường dẫn tệp instance"),
        },
        "--solve" => match argv.get(2) {
            Some(path) => solve(path, &args),
            None => fail("cần đường dẫn tệp instance"),
        },
        // Sinh dữ liệu: mọi khoá đều có mặc định trong `GenParams::default()`; `suffix=` ghi ra thư mục riêng.
        "--gen-calibration" => {
            let d = instancegen::GenParams::default();
            let params = instancegen::GenParams {
                tw_scale: args.f64("tw", d.tw_scale),
                fleet_scale: args.f64("fleet", d.fleet_scale),
                dod: args.f64("dod", d.dod).clamp(0.0, 1.0),
                arrival_span: args.f64("span", d.arrival_span).clamp(0.0, 1.0),
                realisations: args.usize("reps", d.realisations).max(1),
                bench_realisations: args.str("benchreps").and_then(|v| v.parse::<usize>().ok()).map(|n| n.max(1)),
                arrival_seed: d.arrival_seed,
                value_scale: args.f64("vscale", d.value_scale).max(1e-6),
                clamp_to_opening: args.str("clamp") == Some("e"),
            };
            let suffix = args.str("suffix").unwrap_or("");
            instancegen::describe(&params);
            println!("  thư mục đích     : {} + {}", instancegen::calib_dir(suffix), instancegen::bench_dir(suffix));
            instancegen::generate(&params, suffix).map(|files| {
                for (name, n) in files {
                    println!("  {}  ({} khách)", name, n);
                }
            })
        }
        "--help" | "-h" => {
            usage();
            Ok(())
        }
        other => {
            usage();
            fail(format!("tham số không hợp lệ: {}", other))
        }
    };
    if let Err(e) = result {
        fail(e);
    }
}
