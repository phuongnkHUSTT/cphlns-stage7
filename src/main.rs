#![recursion_limit = "512"]
// Created by Nguyễn Tùng Dương on 24/05/2026.
//! Điểm vào của chương trình. Ba chế độ dòng lệnh:
//!   `--solve <tệp>`                      giải một instance bằng ba phương pháp, in lợi nhuận và lộ trình từng xe
//!   `--experiment <bảng> [khoá=giá trị]`  chạy một bước của giao thức Experiment.pdf, ghi `experiments/*.csv`
//!   `--gen-calibration [khoá=giá trị]`    sinh bộ dữ liệu Calibration (X1…X5) và Benchmark từ bộ gốc
//!
//! Tệp này chỉ đọc tham số và chuyển tiếp: `--solve` → `simulator::Simulator::run`, `--experiment` → các hàm của
//! `experiment`, `--gen-calibration` → `instancegen::generate`. Danh sách khoá đầy đủ nằm trong `usage`.
//! Giao thức đầy đủ (pilot → nhiễu → Bảng 1–4 → độ nhạy) do `scripts/run_experiments.py` gọi lần lượt.

mod common;
mod config;
mod convert;
mod deadline;
mod cphlns;
mod epoch;
mod experiment;
mod insertion;
mod instancegen;
mod simulator;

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

  --solve <tệp.json> [epoch=0.2 epochs=40 seed=42]
        Giải một instance bằng Greedy-PAR, CP-HLNS-Std, Full CP-HLNS; in lộ trình.

  --experiment pilot  [epoch= epochs= iters=]           Đo N_ref, đề xuất α
  --experiment noise  [alpha= reps=10]                  Cấu hình tâm Bảng 1 chạy reps lần: đo nhiễu lặp lại
  --experiment table1 [alpha= gammas=0.25,0.30 ...]     γ × n_JCAR
  --experiment table2 [gamma= njcar= alpha= ks=1,2,4,6 ...]  n_anc × K
  --experiment table3 [gamma= njcar= nanc= k= alphas=0.95,0.97,... ...]  α
  --experiment table4 [pergroup=3 methods=greedy,std,full]
                                                        So sánh ba phương pháp (mặc định preset=calibrated); methods= thêm
                                                        biến thể đo (ablation, không thuộc đặc tả): greedyls (Greedy-PAR + LS),
                                                        fullnosa (Full không SA), fullpars (Full với PAR-S, n_anc = 0),
                                                        stdtuned (Std với stdgamma= stdalpha= hiệu chỉnh riêng)
  --experiment stdtune [gammas=0.20,0.25,0.30,0.35 alphas=0.99,0.9995]
                                                        Hiệu chỉnh γ × α riêng cho Std trên bộ hiệu chỉnh (preset=calibrated)
  --experiment hsens  [hs=10,20,40,80,160 runs=3 total=]
                                                        Độ nhạy theo H (mặc định preset=calibrated); total=8.2 cố định tổng
                                                        ngân sách: mỗi epoch được total/(H+1) giây
  --experiment diagnose set= file= [gamma= epochs=]     Chẩn đoán một lần chạy
  --experiment diag   [part=all|data|don_bay|goc|nguon_nho alpha= step=140]
                                                        Số đo chẩn đoán của luận văn → experiments/diag_*.csv
      Khoá chung: epoch= (ngân sách mỗi epoch, s) epochs= (H) runs= (R)
                  iters= (trần vòng lặp, tái lập bit-chính-xác) preset=pilot|calibrated (mặc định pilot,
                  riêng table4/hsens mặc định calibrated)
                  suffix=_dod0.5 (bộ dữ liệu) out=table4_dod0.5 (tên CSV)
      Bảng độ nhạy phải dùng cặp suffix= + out= để không ghi đè bộ chuẩn.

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
        ..base
    };
    let seed = args.usize("seed", 42) as u32;
    let out = args.str("out");
    let started = std::time::Instant::now();
    let mut sim = simulator::Simulator::new(data, method, params, seed);
    if out.is_some() {
        sim.plan_log = Some(Vec::new());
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
    let summary = serde_json::json!({
        "status": "ok",
        "instance": path, "method": method.label(), "seed": seed,
        "budget_mode": if time.is_some() { "fixed_time" } else if iters.is_some() { "fixed_iteration" } else { "none" },
        "max_iterations": iters, "time_limit": time,
        "delta": sim.effective_delta(), "epochs_legacy_h": if sim.effective_delta().is_none() { Some(params.epochs) } else { None },
        "max_wait": data.effective_max_wait(), "trucks": data.truck_num, "drones": data.drone_num,
        "gamma": params.gamma, "n_jcar": params.n_jcar, "n_anc": params.n_anc, "k": params.k_related,
        "profit": p.net(), "value": p.value, "cost": p.cost,
        "accepted": stats.accepted, "rejected": stats.rejected,
        "epochs": stats.epochs, "iterations": stats.search.iterations,
        "improvements": stats.search.improvements, "candidates": stats.search.candidates,
        "jcar": stats.search.jcar_invocations, "jcar_success": stats.search.jcar_success, "jcar_accepted": stats.search.jcar_accepted,
        "jcar_new_gain": stats.search.jcar_new_gain, "jcar_best": stats.search.jcar_best, "jcar_rollback": stats.search.jcar_rollback,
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
        "wall_time": wall,
    });
    if let Some(out) = out {
        let solution = serde_json::json!({
            "format": "cphlns-solution-1",
            "summary": summary,
            "source_ids": loaded.source_ids,
            "decision_times": sim.decision_times(),
            "epochs": stats.epoch_log,
            "plans": sim.plan_log,
            "final": {"classes": classes, "lanes": simulator::lanes_json(st)},
        });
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
        "--experiment" => {
            let table = argv.get(2).unwrap_or_else(|| fail("cần tên bảng: pilot | noise | table1 | table2 | table3 | table4 | stdtune | hsens | diagnose | diag"));
            // Bảng 4 và khảo sát độ nhạy theo H đánh giá phương pháp cuối cùng, nên mặc định dùng bộ tham số đã hiệu chỉnh.
            let default_preset = if matches!(table.as_str(), "table4" | "hsens" | "stdtune") { "calibrated" } else { "pilot" };
            let base = match args.str("preset").unwrap_or(default_preset) {
                "calibrated" => config::AlgoParams::calibrated(),
                "pilot" => config::AlgoParams::default(),
                other => fail(format!("preset không hợp lệ: {}", other)),
            };
            // Tham số chung của giao thức (ngân sách, số epoch, số lần chạy, trần vòng lặp, bộ dữ liệu, tên CSV).
            let proto = experiment::Protocol {
                epoch_limit: args.f64("epoch", 0.2),
                epochs: args.usize("epochs", 40),
                runs: args.usize("runs", experiment::RUNS_PER_CONFIG),
                max_iterations: args.usize("iters", usize::MAX),
                suffix: args.str("suffix").unwrap_or("").to_string(),
                out: args.str("out").map(str::to_string),
            };
            // Tham số thuật toán: lấy từ preset rồi ghi đè bằng các khoá có mặt trên dòng lệnh.
            let params = config::AlgoParams {
                gamma: args.f64("gamma", base.gamma),
                n_jcar: args.usize("njcar", base.n_jcar),
                n_anc: args.usize("nanc", base.n_anc),
                k_related: args.usize("k", base.k_related),
                alpha: args.f64("alpha", base.alpha),
                epoch_time_limit: proto.epoch_limit,
                epochs: proto.epochs,
                ..base
            };
            let list = |key: &str, default: &str| -> Vec<f64> { args.str(key).unwrap_or(default).split(',').filter_map(|x| x.parse().ok()).collect() };
            match table.as_str() {
                "pilot" => experiment::pilot(&proto),
                "noise" => experiment::noise(params.alpha, args.usize("reps", experiment::NOISE_REPS), &proto),
                "table1" => experiment::table1(params.alpha, &proto, &list("gammas", "")),
                "table2" => experiment::table2(params.gamma, params.n_jcar, params.alpha, &proto, &list("ks", "").iter().map(|&k| k as usize).collect::<Vec<_>>()),
                "table3" => experiment::table3(params.gamma, params.n_jcar, params.n_anc, params.k_related, &proto, &list("alphas", "")),
                "table4" => {
                    let names: Vec<&str> = args.str("methods").unwrap_or("greedy,std,full").split(',').collect();
                    let std_tuned = (args.f64("stdgamma", params.gamma), args.f64("stdalpha", params.alpha));
                    experiment::bench_variants(&names, &params, std_tuned).and_then(|v| experiment::table4(&v, args.usize("pergroup", 3), &proto))
                }
                "stdtune" => experiment::stdtune(&params, &list("gammas", "0.20,0.25,0.30,0.35"), &list("alphas", "0.99,0.9995"), &proto),
                "hsens" => {
                    let hs: Vec<usize> = list("hs", "10,20,40,80,160").into_iter().map(|h| h as usize).collect();
                    experiment::hsens(&params, args.usize("pergroup", 3), &hs, args.f64("total", 0.0), &proto)
                }
                "diag" => experiment::diag(args.str("part").unwrap_or("all"), params.alpha, args.f64("step", 140.0), &proto),
                "diagnose" => experiment::diagnose(args.str("set").unwrap_or("Calibration"), args.str("file").unwrap_or("X5_r0.json"), &params),
                other => fail(format!("bảng không hợp lệ: {}", other)),
            }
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
