// rc7: ALNS-DAOB-inspired, thuật toán đối chứng có cơ sở văn liệu (Li et al. 2016, EJOR 252:27–38; Santos et al. 2026).
//! ALNS-DAOB-inspired trong một epoch: baseline thay cho CP-HLNS ở `solve_epoch` khi `Method::AlnsDaob`.
//!
//! Thích nghi ALNS có điều chỉnh động hành vi toán tử (DAOB) của Li et al. (2016) cho bài toán của chúng ta, với cách ánh xạ:
//! yêu cầu "reserved" = cam kết Flexible, yêu cầu "selective" = đơn mới của epoch. Các điều kiện so sánh công bằng với CP-HLNS:
//! cùng lời giải khởi đầu (`S^cont` rồi PAR, như dòng 1 của Algorithm 5), cùng quyền tái phân công cam kết (mọi vị trí lấy từ
//! `feasible_positions`, nên chính sách cam kết áp như nhau), cùng cải thiện cục bộ `local_improve` cho mọi ứng viên, cùng luật chấp
//! nhận SA và lịch nhiệt theo tiến độ ngân sách (A1), cùng ngân sách (số vòng lặp hoặc thời gian mỗi lần họp), cùng checker.
//!
//! Thành phần (theo Li et al. 2016, mục 4.2–4.6):
//! - sáu toán tử phá huỷ: ngẫu nhiên, lợi nhuận thấp nhất, giá thấp nhất, tốn kém nhất, Shaw, tương đồng giá; mỗi toán tử gỡ
//!   `⌈ρ·n⌉` yêu cầu (`n` = số yêu cầu gỡ được theo chính sách RRP). Bốn toán tử xếp hạng chọn ngẫu nhiên hoá theo
//!   `⌊u^p·|L|⌋` của Ropke & Pisinger (2006) (`p = 3`; Shaw và tương đồng giá `p = 6`);
//! - meta-destroy: sau `δ` vòng liên tiếp không cải thiện `S^best`, dùng hai toán tử phá huỷ thay vì một;
//! - hai toán tử sửa chữa: tham lam (tăng lợi nhuận lớn nhất) và regret-2 (chênh lệch giữa xe tốt nhất và xe tốt nhì); chèn mọi yêu
//!   cầu chưa xếp (không chỉ yêu cầu vừa gỡ) chừng nào còn chèn được; còn cam kết không xếp được thì ứng viên không khả thi, bị loại;
//! - DAOB: ba nhóm chính sách RRP (gỡ cả cam kết / chỉ đơn mới), RIPP (cam kết và đơn mới cùng ưu tiên / cam kết trước),
//!   ITSR (chèn đơn mới bất kể lãi / chỉ khi có lãi). Mỗi vòng chọn độc lập từng nhóm, mã 2 với xác suất `P2`, mã 1 với `1 − P2`;
//!   `P2` = tiến độ ngân sách lúc bắt đầu phân đoạn (dạng liên tục của `seg/nsegs`), nên áp được cả ngân sách số vòng và thời gian;
//! - chọn toán tử thích nghi: trọng số theo phân đoạn `niters` vòng, điểm `ϱ1..ϱ4 = 10, 5, 3, 1` (Bảng 1 của Li), công thức (18)
//!   với hệ số phản ứng `η`; lời giải "đã gặp" nhận diện theo `P_h` làm tròn (như vùng lời giải theo lợi nhuận của Li);
//! - cuối mỗi phân đoạn: tìm kiếm cục bộ chọn lọc của Li (gỡ đơn mới làm giảm lợi nhuận, chèn đơn mới có lãi) cộng `local_improve`.
//! Điểm `v_i − ΔC_i` của cam kết (RIPP1, toán tử lợi nhuận thấp nhất) chỉ là điểm xếp hạng, không phải doanh thu mới.

use super::{localsearch, par, EpochStats, StopReason, LOCAL_SEARCH_PASSES};
use crate::common::dissim::Relatedness;
use crate::common::{Admission, Rng, VRPState};
use crate::config::AlgoParams;
use crate::epoch::RequestClass;
use crate::insertion::{apply, feasible_positions};
use std::cmp::Ordering;
use std::collections::HashSet;
use std::time::Instant;

/// Điểm thưởng `ϱ1..ϱ4` (Li et al. 2016, Bảng 1 và Bảng 3).
const SCORES: [f64; 4] = [10.0, 5.0, 3.0, 1.0];
/// Hệ số ngẫu nhiên hoá `p` của Ropke & Pisinger (2006): toán tử xếp hạng theo lợi nhuận/chi phí/giá, và Shaw/tương đồng giá.
const P_RANK: i32 = 3;
const P_SHAW: i32 = 6;

/// Chính sách DAOB của một vòng: `true` = mã 1 (rộng), `false` = mã 2 (bảo thủ).
#[derive(Debug, Clone, Copy)]
struct Policies {
    rrp1: bool,
    ripp1: bool,
    itsr1: bool,
}

/// Công thức (18) của Li et al. (2016): toán tử có điểm `β > 0` trong phân đoạn thì `ω ← (1 − η)ω + η β/α` (`α` = số lần gọi);
/// điểm bằng 0 thì giữ nguyên trọng số.
fn update_weights(w: &mut [f64], score: &[f64], calls: &[usize], eta: f64) {
    for k in 0..w.len() {
        if score[k] > 0.0 {
            w[k] = (1.0 - eta) * w[k] + eta * score[k] / calls[k].max(1) as f64;
        }
    }
}

/// Chọn theo bánh xe roulette trên trọng số.
fn roulette(weights: &[f64], rng: &mut Rng) -> usize {
    let total: f64 = weights.iter().sum();
    let mut u = rng.uniform() * total;
    for (k, w) in weights.iter().enumerate() {
        if u < *w {
            return k;
        }
        u -= w;
    }
    weights.len() - 1
}

/// Chỉ số ngẫu nhiên hoá `⌊u^p · len⌋` trên danh sách đã xếp hạng (ưu tiên đầu danh sách).
fn biased_index(len: usize, p: i32, rng: &mut Rng) -> usize {
    ((rng.uniform().powi(p) * len as f64) as usize).min(len.saturating_sub(1))
}

/// Tập yêu cầu gỡ được theo RRP: mọi yêu cầu điều chỉnh được (RRP1) hoặc chỉ đơn mới đang được xếp (RRP2). Tăng dần, không trùng.
fn removable_pool(state: &VRPState, rrp1: bool) -> Vec<usize> {
    let mut pool: Vec<usize> = state.removable_requests().into_iter().filter(|&i| rrp1 || state.class[i] == RequestClass::New).collect();
    pool.sort_unstable();
    pool.dedup();
    pool
}

/// `(id, v_i − tiết kiệm khi gỡ, tiết kiệm khi gỡ)` của các yêu cầu trong `pool` còn đang được xếp.
fn scores_in(state: &VRPState, pool: &HashSet<usize>) -> Vec<(usize, f64, f64)> {
    super::destroy::economic_scores(state).into_iter().filter(|s| pool.contains(&s.0)).collect()
}

/// Kết quả một lần phá huỷ / sửa chữa.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Outcome {
    Done,
    /// Phá huỷ: `detach` thất bại; sửa chữa: còn cam kết không xếp được.
    Failed,
    /// Hết hạn chót giữa chừng (lời giải dở dang, bỏ).
    TimedOut,
}

/// Các yêu cầu của `pool` còn đang được xếp trong `state` (gỡ được ở bước tiếp theo).
fn still_served(state: &VRPState, pool: &[usize]) -> Vec<usize> {
    pool.iter().copied().filter(|&i| state.is_served(i)).collect()
}

/// Sáu toán tử phá huỷ. Gỡ tối đa `target` yêu cầu trong `pool` còn đang được xếp (meta-destroy: toán tử thứ hai không gỡ lại yêu
/// cầu toán tử thứ nhất đã gỡ). Phía gọi bảo đảm còn ít nhất một yêu cầu để gỡ. Kiểm hạn chót giữa các lần gỡ.
fn destroy(op: usize, state: &mut VRPState, pool: &[usize], target: usize, rel: &Relatedness, rng: &mut Rng) -> Outcome {
    let mut left: HashSet<usize> = still_served(state, pool).into_iter().collect();
    let target = target.min(left.len());
    if target == 0 {
        return Outcome::Done;
    }
    let sorted = |v: &HashSet<usize>| {
        let mut x: Vec<usize> = v.iter().copied().collect();
        x.sort_unstable();
        x
    };
    match op {
        // Lợi nhuận thấp nhất / tốn kém nhất: xếp hạng lại sau mỗi lần gỡ (Algorithm 3 của Li), gỡ từng yêu cầu một.
        1 | 3 => {
            for _ in 0..target {
                if crate::deadline::expired("alns_destroy") {
                    return Outcome::TimedOut;
                }
                let mut s = scores_in(state, &left);
                if s.is_empty() {
                    break;
                }
                if op == 1 {
                    s.sort_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(Ordering::Equal).then(a.0.cmp(&b.0)));
                } else {
                    s.sort_by(|a, b| b.2.partial_cmp(&a.2).unwrap_or(Ordering::Equal).then(a.0.cmp(&b.0)));
                }
                let id = s[biased_index(s.len(), P_RANK, rng)].0;
                if !state.detach(&HashSet::from([id])) {
                    return Outcome::Failed;
                }
                left.remove(&id);
            }
            Outcome::Done
        }
        _ => {
            let mut removed: Vec<usize> = Vec::new();
            match op {
                // Ngẫu nhiên.
                0 => {
                    let mut x = sorted(&left);
                    rng.shuffle(&mut x);
                    removed.extend(x.into_iter().take(target));
                }
                // Giá thấp nhất (xếp hạng cố định theo `v_i`).
                2 => {
                    let mut x = sorted(&left);
                    x.sort_by(|&a, &b| state.requests[a].value.partial_cmp(&state.requests[b].value).unwrap_or(Ordering::Equal).then(a.cmp(&b)));
                    while removed.len() < target {
                        let id = x.remove(biased_index(x.len(), P_RANK, rng));
                        removed.push(id);
                    }
                }
                // Shaw: hạt giống ngẫu nhiên; mỗi bước lấy một yêu cầu đã gỡ làm mốc và xếp phần còn lại theo độ không tương đồng `ρ`
                // (khoảng cách, thời gian, khả năng drone) tăng dần. Tương đồng giá: xếp theo `|v_r − v_i|` tới hạt giống (Algorithm 4).
                _ => {
                    let mut x = sorted(&left);
                    let seed = x.remove(rng.randint(x.len()));
                    removed.push(seed);
                    while removed.len() < target && !x.is_empty() {
                        if crate::deadline::expired("alns_destroy") {
                            return Outcome::TimedOut;
                        }
                        let r = if op == 4 { removed[rng.randint(removed.len())] } else { seed };
                        if op == 4 {
                            x.sort_by(|&a, &b| rel.rho(r, a).partial_cmp(&rel.rho(r, b)).unwrap_or(Ordering::Equal).then(a.cmp(&b)));
                        } else {
                            let vr = state.requests[r].value;
                            x.sort_by(|&a, &b| {
                                (state.requests[a].value - vr).abs().partial_cmp(&(state.requests[b].value - vr).abs()).unwrap_or(Ordering::Equal).then(a.cmp(&b))
                            });
                        }
                        removed.push(x.remove(biased_index(x.len(), P_SHAW, rng)));
                    }
                }
            }
            if state.detach(&removed.into_iter().collect()) {
                Outcome::Done
            } else {
                Outcome::Failed
            }
        }
    }
}

/// Hai toán tử sửa chữa (`regret = false`: tham lam; `true`: regret-2) theo RIPP và ITSR. Điểm của một yêu cầu tại một vị trí là
/// `v_i − ΔC`. Ứng viên của mỗi bước: RIPP1 = mọi cam kết chưa xếp cùng các đơn mới đủ điều kiện; RIPP2 = cam kết chưa xếp, hết cam
/// kết thì đơn mới đủ điều kiện. Đơn mới đủ điều kiện: ITSR1 = có vị trí khả thi; ITSR2 = điểm tốt nhất vượt `ε_P`. Tham lam chọn
/// điểm cao nhất; regret-2 chọn chênh lệch lớn nhất giữa điểm tốt nhất trên xe tốt nhất và trên xe tốt nhì (chỉ còn một xe: vô cùng,
/// hoà thì điểm cao hơn). Hoà sau cùng thì mã nhỏ. Trả `false` khi còn cam kết không xếp được (ứng viên không khả thi) hoặc hết giờ.
fn repair(state: &mut VRPState, regret: bool, pol: Policies, eps: f64) -> Outcome {
    loop {
        if crate::deadline::expired("alns_repair") {
            return Outcome::TimedOut;
        }
        let com = state.unassigned_committed();
        let new = state.unassigned_new();
        let use_new = pol.ripp1 || com.is_empty();
        let mut best: Option<(f64, f64, usize, crate::insertion::Position)> = None;
        let candidates = com.iter().map(|&i| (i, true)).chain(new.iter().filter(|_| use_new).map(|&i| (i, false)));
        for (i, is_com) in candidates {
            // Kiểm hạn chót giữa các lần đánh giá ứng viên (mỗi lần liệt kê mọi vị trí của một yêu cầu).
            if crate::deadline::expired("alns_repair") {
                return Outcome::TimedOut;
            }
            let positions = feasible_positions(state, i);
            let Some(first) = positions.first() else {
                if is_com {
                    return Outcome::Failed;
                }
                continue;
            };
            let value = state.requests[i].value;
            let top = value - first.delta_cost;
            if !is_com && !pol.itsr1 && top <= eps {
                continue;
            }
            let key = if regret {
                // điểm tốt nhất trên từng xe; regret = tốt nhất − tốt nhì
                let mut per_vehicle: Vec<((usize, usize), f64)> = Vec::new();
                for p in &positions {
                    let k = (p.mode as usize, p.vehicle_idx);
                    if !per_vehicle.iter().any(|(kk, _)| *kk == k) {
                        per_vehicle.push((k, value - p.delta_cost));
                    }
                }
                if per_vehicle.len() < 2 {
                    f64::INFINITY
                } else {
                    per_vehicle[0].1 - per_vehicle[1].1
                }
            } else {
                top
            };
            let better = match &best {
                None => true,
                Some((bk, bt, bid, _)) => key > *bk || (key == *bk && (top > *bt || (top == *bt && i < *bid))),
            };
            if better {
                best = Some((key, top, i, first.clone()));
            }
        }
        let Some((_, _, id, pos)) = best else {
            return if state.is_complete() { Outcome::Done } else { Outcome::Failed };
        };
        if !apply(state, id, &pos) {
            return Outcome::Failed;
        }
        if state.class[id] == RequestClass::New {
            state.admission[id] = Admission::Single;
        }
    }
}

/// Tìm kiếm cục bộ chọn lọc của Li (mục 4.6): lặp gỡ đơn mới có lợi nhuận biên âm nhất (tiết kiệm khi gỡ lớn hơn `v_i`), rồi chèn
/// tham lam các đơn mới có lãi (ITSR2); sau cùng `local_improve`. Chỉ đụng đơn mới, không bao giờ bỏ cam kết.
fn selective_local_search(state: &mut VRPState, eps: f64) {
    loop {
        if crate::deadline::expired("alns_ls") {
            return;
        }
        let worst = super::destroy::economic_scores(state)
            .into_iter()
            .filter(|s| state.class[s.0] == RequestClass::New && s.1 < -eps)
            .min_by(|a, b| a.1.partial_cmp(&b.1).unwrap_or(Ordering::Equal).then(a.0.cmp(&b.0)));
        let Some((id, _, _)) = worst else { break };
        if !state.detach(&HashSet::from([id])) {
            break;
        }
    }
    if repair(state, false, Policies { rrp1: false, ripp1: false, itsr1: false }, eps) == Outcome::TimedOut {
        return;
    }
    localsearch::local_improve(state, LOCAL_SEARCH_PASSES);
}

/// Giải một epoch bằng ALNS-DAOB-inspired từ `S^cont`; cùng giao diện và cùng ngân sách với `solve_epoch`.
pub fn solve_epoch_alns(state: &VRPState, params: &AlgoParams, seed: u32) -> (VRPState, EpochStats) {
    let started = Instant::now();
    let _deadline = crate::deadline::start(started, params.epoch_time_limit);
    let mut rng = Rng::new(seed);
    let mut stats = EpochStats::default();
    let rel = Relatedness::build(state);
    let cont_cost = state.total_cost();
    let eps = params.eps_profit;

    // Lời giải khởi đầu như CP-HLNS: `S^cont` rồi PAR.
    let _ = par::take_counters();
    let mut current = state.clone();
    par::par(&mut current, &rel, params);
    stats.init_seconds = started.elapsed().as_secs_f64();
    let mut best = current.clone();
    stats.q_size = current.removable_requests().len();
    let theta0 = AlgoParams::initial_temperature(best.incremental_profit(cont_cost));
    let mut theta = theta0;
    let mut current_profit = current.incremental_profit(cont_cost);
    let mut best_profit = current_profit;
    let mut work = current.clone();

    let a = params.alns;
    let (mut wd, mut wr) = ([1.0f64; 6], [1.0f64; 2]);
    let (mut sd, mut sr) = ([0.0f64; 6], [0.0f64; 2]);
    let (mut cd, mut cr) = ([0usize; 6], [0usize; 2]);
    let mut visited: HashSet<i64> = HashSet::new();
    let key = |p: f64| (p * 1e3).round() as i64;
    visited.insert(key(current_profit));
    let mut p2 = 0.0;
    let mut no_improve = 0usize;
    let seg_len = a.segment.max(1);
    let mut stop_reason: Option<StopReason> = None;

    while started.elapsed().as_secs_f64() < params.epoch_time_limit && stats.iterations < params.max_iterations {
        // Đầu mỗi phân đoạn (trừ phân đoạn đầu): cập nhật trọng số theo (18), đặt lại điểm, tìm kiếm cục bộ chọn lọc trên lời giải
        // hiện tại, và tính lại `P2` theo tiến độ ngân sách.
        if stats.iterations > 0 && stats.iterations % seg_len == 0 {
            update_weights(&mut wd, &sd, &cd, a.eta);
            update_weights(&mut wr, &sr, &cr, a.eta);
            (sd, sr, cd, cr) = ([0.0; 6], [0.0; 2], [0; 6], [0; 2]);
            selective_local_search(&mut current, eps);
            if current.validate_commitment_policy() && current.is_complete() {
                current_profit = current.incremental_profit(cont_cost);
                if current_profit > best_profit + eps {
                    best.reuse_from(&current);
                    best_profit = current_profit;
                    stats.improvements += 1;
                    stats.last_improvement_iter = stats.iterations;
                    no_improve = 0;
                }
            } else {
                stats.policy_violations += 1;
                current.reuse_from(&best);
                current_profit = best_profit;
            }
            p2 = crate::config::budget_progress(stats.iterations, params.max_iterations, started.elapsed().as_secs_f64(), params.epoch_time_limit);
            stats.alns_segments += 1;
            // rc7.1 (A2): hết giờ sau tìm kiếm cục bộ chọn lọc thì không bắt đầu vòng mới.
            if crate::deadline::expired("alns_segment") {
                break;
            }
        }
        stats.iterations += 1;

        // Chính sách DAOB của vòng này.
        let pol = Policies { rrp1: rng.uniform() >= p2, ripp1: rng.uniform() >= p2, itsr1: rng.uniform() >= p2 };
        stats.alns_code1[0] += usize::from(pol.rrp1);
        stats.alns_code1[1] += usize::from(pol.ripp1);
        stats.alns_code1[2] += usize::from(pol.itsr1);

        // Phá huỷ (một toán tử, hoặc hai khi meta-destroy) rồi sửa chữa. RRP2 rỗng (không đơn mới nào đang được xếp) thì chuyển sang
        // RRP1 và ghi bộ đếm; cả hai rỗng (không còn gì gỡ được) thì dừng epoch, như điều kiện `q̂(S) = 0` của CP-HLNS.
        let mut pool = removable_pool(&current, pol.rrp1);
        let mut rrp1 = pol.rrp1;
        if pool.is_empty() && !pol.rrp1 {
            pool = removable_pool(&current, true);
            stats.alns_rrp_fallback += 1;
            rrp1 = true;
        }
        if pool.is_empty() {
            stats.iterations -= 1;
            stop_reason = Some(StopReason::NoDestroy);
            break;
        }
        stats.search_iterations += 1;
        stats.alns_rrp1_effective += usize::from(rrp1);
        let mut has_candidate = false;
        let mut ops: Vec<usize> = Vec::new();
        let mut rop = None;
        {
            let target = ((a.rho * pool.len() as f64).ceil() as usize).max(1);
            let meta = a.meta_enabled && no_improve >= a.meta_delta;
            stats.alns_meta_destroy += usize::from(meta);
            stats.nb_removable += pool.len();
            work.reuse_from(&current);
            // rc7.1 (A1): meta-destroy chỉ gọi toán tử thứ hai khi còn yêu cầu để gỡ; toán tử thứ nhất gỡ hết thì sang sửa chữa.
            let mut outcome = Outcome::Done;
            for k in 0..(1 + usize::from(meta)) {
                if k == 1 && still_served(&work, &pool).is_empty() {
                    break;
                }
                let op = roulette(&wd, &mut rng);
                ops.push(op);
                cd[op] += 1;
                stats.alns_destroy_calls[op] += 1;
                stats.destroy_attempts += 1;
                stats.alns_meta_two_ops += usize::from(k == 1);
                outcome = destroy(op, &mut work, &pool, target, &rel, &mut rng);
                if outcome != Outcome::Done {
                    break;
                }
            }
            match outcome {
                Outcome::Failed => stats.destroy_failures += 1,
                Outcome::TimedOut => stats.destroy_timeout += 1,
                Outcome::Done => {
                    let (all, c, n) = super::removed_counts(&current, &work);
                    stats.nb_removed += all;
                    stats.nb_removed_commit += c;
                    stats.nb_removed_new += n;
                    let r = roulette(&wr, &mut rng);
                    rop = Some(r);
                    cr[r] += 1;
                    stats.alns_repair_calls[r] += 1;
                    stats.repair_attempts += 1;
                    match repair(&mut work, r == 1, pol, eps) {
                        Outcome::Done => {
                            if crate::deadline::expired("candidate") {
                                stats.candidate_timeout += 1;
                            } else {
                                localsearch::local_improve(&mut work, LOCAL_SEARCH_PASSES);
                                if work.validate_commitment_policy() {
                                    has_candidate = true;
                                } else {
                                    debug_assert!(false, "ALNS: ứng viên vi phạm chính sách cam kết");
                                    stats.policy_violations += 1;
                                }
                            }
                        }
                        Outcome::Failed => {
                            stats.repair_infeasible += 1;
                            stats.alns_infeasible += 1;
                        }
                        Outcome::TimedOut => stats.repair_timeout += 1,
                    }
                }
            }
        }

        let mut new_best = false;
        if has_candidate {
            stats.candidates += 1;
            debug_assert!(work.is_complete() && work.validate_global());
            let cand_profit = work.incremental_profit(cont_cost);
            let delta = cand_profit - current_profit;
            if delta.abs() > 1e-9 {
                stats.distinct_candidates += 1;
            }
            let accept = delta >= 0.0 || (params.simulated_annealing && rng.uniform() < f64::exp(delta / theta));
            if cand_profit > best_profit + eps {
                best.reuse_from(&work);
                best_profit = cand_profit;
                stats.improvements += 1;
                stats.last_improvement_iter = stats.iterations;
                new_best = true;
            }
            let fresh = visited.insert(key(cand_profit));
            let score = if new_best {
                SCORES[0]
            } else if delta > eps {
                if fresh {
                    SCORES[1]
                } else {
                    SCORES[2]
                }
            } else if accept && fresh {
                SCORES[3]
            } else {
                0.0
            };
            for &op in &ops {
                sd[op] += score;
            }
            if let Some(r) = rop {
                sr[r] += score;
            }
            stats.new_best_candidates += usize::from(new_best);
            if accept {
                stats.accepted_candidates += 1;
                std::mem::swap(&mut current, &mut work);
                current_profit = cand_profit;
            }
        }
        no_improve = if new_best { 0 } else { no_improve + 1 };
        theta = crate::config::cooling_temperature(
            theta0,
            crate::config::budget_progress(stats.iterations, params.max_iterations, started.elapsed().as_secs_f64(), params.epoch_time_limit),
        );
    }
    stats.take_par_counters();
    stats.stop_reason = stop_reason.unwrap_or(if stats.iterations >= params.max_iterations { StopReason::Iterations } else { StopReason::Time });
    stats.seconds = started.elapsed().as_secs_f64();
    stats.timeout_in = crate::deadline::tripped().or(if stats.stop_reason == StopReason::Time { Some("loop") } else { None });
    (best, stats)
}

// Test: tám tổ hợp RRP/RIPP/ITSR, sửa chữa không khả thi, công thức trọng số, lời giải hợp lệ và tất định, tôn trọng chính sách
// cam kết, không gọi JCAR, hạn chót.
#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::{RawInput, Trip};
    use crate::config::CommitmentPolicy;

    fn row(x: f64, y: f64, value: f64) -> Vec<f64> {
        vec![x, y, 1.0, 1.0, 0.0, 0.0, 1e6, value, 0.0]
    }

    /// Hai xe tải, một drone; bốn cam kết đã xếp (hai mỗi xe tải), bốn đơn mới chưa xếp (hai có lãi, hai lỗ).
    fn state() -> VRPState {
        let rows = vec![
            row(10.0, 0.0, 50.0),
            row(20.0, 0.0, 50.0),
            row(-10.0, 0.0, 50.0),
            row(-20.0, 0.0, 50.0),
            row(15.0, 5.0, 500.0),
            row(-15.0, 5.0, 500.0),
            row(400.0, 0.0, 1.0),
            row(-400.0, 0.0, 1.0),
        ];
        let input = RawInput {
            requests: rows,
            truck_vel: 1.0,
            drone_vel: 1.0,
            truck_cap: 100.0,
            drone_cap: 100.0,
            drone_lim: f64::INFINITY,
            truck_num: 2,
            drone_num: 1,
            close: Some(1e6),
            ..Default::default()
        };
        let mut st = VRPState::new(&input, f64::INFINITY);
        st.current_time = 0.0;
        st.truck_trips[0] = vec![Trip::new(vec![0, 1], 0.0)];
        st.truck_trips[1] = vec![Trip::new(vec![2, 3], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved = (4..8).collect();
        for i in 0..4 {
            st.class[i] = RequestClass::Flexible;
        }
        st.home = st.assignment();
        st
    }

    fn all_policies() -> Vec<Policies> {
        let mut out = Vec::new();
        for m in 0..8 {
            out.push(Policies { rrp1: m & 1 != 0, ripp1: m & 2 != 0, itsr1: m & 4 != 0 });
        }
        out
    }

    /// Đủ tám tổ hợp × sáu toán tử phá huỷ × hai sửa chữa: không mất cam kết, RRP2 không gỡ cam kết, ITSR2 không xếp đơn lỗ.
    #[test]
    fn every_policy_combination_keeps_commitments_and_respects_its_rules() {
        let base = state();
        let rel = Relatedness::build(&base);
        for pol in all_policies() {
            for op in 0..6 {
                for regret in [false, true] {
                    for seed in 0..3 {
                        let mut st = base.clone();
                        let mut rng = Rng::new(seed);
                        let pool = removable_pool(&st, pol.rrp1);
                        if !pol.rrp1 {
                            assert!(pool.iter().all(|&i| st.class[i] == RequestClass::New));
                        }
                        let before: Vec<bool> = (0..4).map(|i| st.is_served(i)).collect();
                        if !pool.is_empty() {
                            assert_eq!(destroy(op, &mut st, &pool, 2, &rel, &mut rng), Outcome::Done);
                        }
                        if !pol.rrp1 {
                            assert_eq!((0..4).map(|i| st.is_served(i)).collect::<Vec<_>>(), before, "RRP2 gỡ cam kết");
                        }
                        assert_eq!(repair(&mut st, regret, pol, 1e-9), Outcome::Done, "{:?} op {} regret {}", pol, op, regret);
                        assert!(st.is_complete() && st.has_unique_assignments() && st.validate_global());
                        if !pol.itsr1 {
                            assert!(!st.is_served(6) && !st.is_served(7), "ITSR2 xếp đơn lỗ ({:?})", pol);
                        } else {
                            assert!(st.is_served(6) && st.is_served(7), "ITSR1 phải xếp mọi đơn khả thi ({:?})", pol);
                        }
                    }
                }
            }
        }
    }

    /// Cam kết không còn vị trí khả thi: sửa chữa báo thất bại (ứng viên bị loại), ở cả RIPP1 lẫn RIPP2.
    #[test]
    fn repair_fails_when_a_commitment_cannot_be_placed() {
        let mut st = state();
        st.policy = CommitmentPolicy::VehicleFixed;
        st.home[0] = Some((crate::common::VehicleType::Drone, 5)); // xe không tồn tại: cam kết 0 hết chỗ
        assert!(st.detach(&HashSet::from([0])));
        for ripp1 in [true, false] {
            let mut s = st.clone();
            assert_eq!(repair(&mut s, false, Policies { rrp1: true, ripp1, itsr1: false }, 1e-9), Outcome::Failed);
        }
    }

    /// rc7.1 (A1): chỉ một yêu cầu gỡ được, meta-destroy bật ở mọi vòng: toán tử thứ nhất gỡ hết, toán tử thứ hai bị bỏ qua (không
    /// đếm), sửa chữa vẫn chạy và sinh ứng viên; không có phá huỷ thất bại.
    #[test]
    fn meta_destroy_skips_the_second_operator_when_nothing_is_left() {
        let mut st = state();
        // chỉ giữ cam kết 0 gỡ được: các cam kết khác thành Locked
        for i in 1..4 {
            st.class[i] = RequestClass::Locked;
        }
        st.unserved.clear();
        for i in 4..8 {
            st.class[i] = RequestClass::Rejected;
        }
        assert_eq!(st.removable_requests(), vec![0]);
        let p = AlgoParams { alns: crate::config::AlnsParams { meta_delta: 0, ..params(30).alns }, ..params(30) };
        let (a, sa) = solve_epoch_alns(&st, &p, 2);
        assert!(sa.alns_meta_destroy > 0);
        assert_eq!(sa.alns_meta_two_ops, 0);
        assert_eq!(sa.destroy_failures, 0);
        assert_eq!(sa.destroy_attempts, sa.search_iterations);
        assert!(sa.feasible_candidates() > 0);
        assert!(a.is_complete() && a.validate_global());
    }

    /// rc7.1 (A1): meta-destroy với hai toán tử không gỡ trùng yêu cầu; tổng số gỡ bằng tổng hai lần.
    #[test]
    fn two_destroy_operators_never_remove_the_same_request() {
        let base = state();
        let rel = Relatedness::build(&base);
        let pool = removable_pool(&base, true);
        for seed in 0..5 {
            let mut st = base.clone();
            let mut rng = Rng::new(seed);
            assert_eq!(destroy(0, &mut st, &pool, 2, &rel, &mut rng), Outcome::Done);
            let first: HashSet<usize> = pool.iter().copied().filter(|&i| !st.is_served(i)).collect();
            assert_eq!(destroy(4, &mut st, &pool, 2, &rel, &mut rng), Outcome::Done);
            let both: HashSet<usize> = pool.iter().copied().filter(|&i| !st.is_served(i)).collect();
            assert_eq!(first.len(), 2);
            assert_eq!(both.len(), 4, "toán tử thứ hai phải gỡ 2 yêu cầu khác");
        }
    }

    /// rc7.1 (A2): hết hạn chót thì phá huỷ và sửa chữa dừng với `TimedOut`.
    #[test]
    fn destroy_and_repair_stop_at_the_deadline() {
        let base = state();
        let rel = Relatedness::build(&base);
        let pool = removable_pool(&base, true);
        let _g = crate::deadline::start(std::time::Instant::now(), 0.0);
        let mut st = base.clone();
        assert_eq!(destroy(1, &mut st, &pool, 2, &rel, &mut Rng::new(1)), Outcome::TimedOut);
        let mut st = base.clone();
        assert_eq!(repair(&mut st, false, Policies { rrp1: true, ripp1: true, itsr1: true }, 1e-9), Outcome::TimedOut);
    }

    /// rc7.1 (A3): các bộ đếm khớp nhau: mọi vòng đều được giải thích.
    #[test]
    fn counters_account_for_every_iteration() {
        for (meta, seed) in [(true, 1), (false, 2), (true, 3)] {
            let p = AlgoParams { alns: crate::config::AlnsParams { meta_enabled: meta, ..params(90).alns }, ..params(90) };
            let (_, s) = solve_epoch_alns(&state(), &p, seed);
            assert_eq!(s.iterations, s.search_iterations);
            assert_eq!(s.destroy_attempts, s.search_iterations + s.alns_meta_two_ops);
            assert_eq!(s.repair_attempts, s.search_iterations - s.destroy_failures - s.destroy_timeout);
            assert_eq!(s.repair_attempts, s.candidates + s.repair_infeasible + s.repair_timeout + s.candidate_timeout + s.policy_violations);
            assert!(s.nb_removed <= s.nb_removable && s.nb_removed == s.nb_removed_commit + s.nb_removed_new);
            if !meta {
                assert_eq!(s.alns_meta_destroy, 0);
            }
        }
    }

    #[test]
    fn weight_update_follows_formula_18() {
        let mut w = [1.0, 1.0, 2.0];
        update_weights(&mut w, &[10.0, 0.0, 3.0], &[2, 5, 1], 0.8);
        assert!((w[0] - (0.2 * 1.0 + 0.8 * 5.0)).abs() < 1e-12);
        assert_eq!(w[1], 1.0, "điểm 0 thì giữ nguyên trọng số");
        assert!((w[2] - (0.2 * 2.0 + 0.8 * 3.0)).abs() < 1e-12);
    }

    #[test]
    fn roulette_never_picks_a_zero_weight_and_follows_weights() {
        let mut rng = Rng::new(1);
        let mut hits = [0usize; 3];
        for _ in 0..3000 {
            hits[roulette(&[1.0, 0.0, 3.0], &mut rng)] += 1;
        }
        assert_eq!(hits[1], 0);
        assert!(hits[2] > 2 * hits[0]);
    }

    fn params(n: usize) -> AlgoParams {
        AlgoParams { max_iterations: n, epoch_time_limit: f64::INFINITY, alns: crate::config::AlnsParams { segment: 7, meta_delta: 5, ..Default::default() }, ..AlgoParams::calibrated() }
    }

    /// Lời giải cuối hoàn chỉnh, khả thi, tất định theo seed; đúng `N` vòng; không gọi JCAR; dùng đủ các toán tử.
    #[test]
    fn epoch_is_valid_deterministic_and_never_calls_jcar() {
        let st = state();
        let (a, sa) = solve_epoch_alns(&st, &params(60), 3);
        let (b, _) = solve_epoch_alns(&st, &params(60), 3);
        assert!(a.is_complete() && a.validate_global() && a.has_unique_assignments());
        assert_eq!(a.profit().net(), b.profit().net());
        assert_eq!(sa.iterations, 60);
        assert_eq!(sa.stop_reason, StopReason::Iterations);
        assert_eq!(sa.jcar_invocations, 0);
        assert!(sa.alns_meta_destroy > 0);
        assert!(sa.alns_destroy_calls.iter().all(|&c| c > 0), "{:?}", sa.alns_destroy_calls);
        assert!(a.incremental_profit(st.total_cost()) >= 0.0);
    }

    /// Vehicle-fixed: mọi cam kết vẫn ở xe được gán.
    #[test]
    fn vehicle_fixed_is_respected() {
        let mut st = state();
        st.policy = CommitmentPolicy::VehicleFixed;
        let home = st.home.clone();
        let (a, sa) = solve_epoch_alns(&st, &params(80), 5);
        assert_eq!(sa.policy_violations, 0);
        let now = a.assignment();
        assert!((0..4).all(|i| now[i] == home[i]));
    }

    /// Fixed-Time: hết hạn chót thì dừng, trả lời giải hoàn chỉnh (lời giải khởi đầu nếu cần).
    #[test]
    fn respects_the_deadline() {
        let st = state();
        let p = AlgoParams { max_iterations: usize::MAX, epoch_time_limit: 0.0, ..params(1) };
        let (a, sa) = solve_epoch_alns(&st, &p, 1);
        assert_eq!(sa.iterations, 0);
        assert_eq!(sa.stop_reason, StopReason::Time);
        assert!(a.is_complete() && a.validate_global());
    }
}
