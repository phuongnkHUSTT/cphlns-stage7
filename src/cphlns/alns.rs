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

use super::{jcar, localsearch, par, BranchStats, EconGroup, EpochStats, StopReason, LOCAL_SEARCH_PASSES};
use crate::common::dissim::Relatedness;
use crate::common::{Admission, Rng, VRPState};
use crate::config::{AlgoParams, AlnsBranchMode, AlnsRepairMode};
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

/// Chính sách DAOB của một vòng: `true` = mã 1 (rộng), `false` = mã 2 (bảo thủ). `admit_new = false` (Stage 6, V3) thì sửa chữa chỉ
/// khôi phục cam kết, không xét đơn mới (PAR nhận đơn mới sau đó); mọi chỗ khác `admit_new = true`.
#[derive(Debug, Clone, Copy)]
struct Policies {
    rrp1: bool,
    ripp1: bool,
    itsr1: bool,
    admit_new: bool,
}

impl Policies {
    /// Stage 6: chính sách dùng ở vòng này. V0 dùng đúng chính sách vừa rút; V1–V4 ghi đè bằng RRP-1, ITSR-2 và RIPP cố định
    /// (V1: RIPP-1; V2: RIPP-2; V3, V4: chỉ cam kết, đơn mới do PAR).
    fn for_mode(mode: AlnsRepairMode, drawn: Policies) -> Policies {
        match mode {
            AlnsRepairMode::Daob => drawn,
            AlnsRepairMode::Integrated => Policies { rrp1: true, ripp1: true, itsr1: false, admit_new: true },
            AlnsRepairMode::CommitFirst => Policies { rrp1: true, ripp1: false, itsr1: false, admit_new: true },
            AlnsRepairMode::CommitGreedyPar | AlnsRepairMode::CommitRulesPar => Policies { rrp1: true, ripp1: false, itsr1: false, admit_new: false },
        }
    }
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
/// Stage 6: `nbc` cộng 1 mỗi lần chèn một đơn mới khi vẫn còn cam kết chưa xếp (chỉ đọc, không đổi lựa chọn).
fn repair(state: &mut VRPState, regret: bool, pol: Policies, eps: f64, nbc: &mut usize) -> Outcome {
    loop {
        if crate::deadline::expired("alns_repair") {
            return Outcome::TimedOut;
        }
        let com = state.unassigned_committed();
        let new = state.unassigned_new();
        let use_new = pol.admit_new && (pol.ripp1 || com.is_empty());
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
            *nbc += usize::from(!com.is_empty());
        }
    }
}

/// RC9.0: một lượt Greedy ITSR-2 trên lời giải hoàn chỉnh (đúng hàm sửa chữa của ALNS đóng băng, tham lam, RIPP-2, ITSR-2): chèn
/// lần lượt đơn mới chưa xếp có `v − ΔC > ε_P` cho tới khi không còn. Dùng cho khảo sát `audit` (không gọi trong tìm kiếm).
pub(crate) fn greedy_itsr2(state: &mut VRPState, eps: f64) {
    let _ = repair(state, false, Policies { rrp1: false, ripp1: false, itsr1: false, admit_new: true }, eps, &mut 0);
}

/// Stage 6: bước sửa chữa của vòng phá huỷ–sửa chữa thường theo `mode`, toán tử thứ `r` của bánh xe roulette (V0–V3: `0` tham lam,
/// `1` regret-2; V4: `0` R1, `1` R2, `2` R3 của CP-HLNS). `Done` = mọi cam kết đã được khôi phục. V3, V4 chưa nhận đơn mới ở bước này:
/// phía gọi kiểm hạn chót rồi gọi `admit_after_repair` (cùng thứ tự với CP-HLNS: hạn chót → PAR → `local_improve`).
fn repair_step(state: &mut VRPState, mode: AlnsRepairMode, r: usize, pol: Policies, eps: f64, rng: &mut Rng, nbc: &mut usize) -> Outcome {
    if mode == AlnsRepairMode::CommitRulesPar {
        use super::repair::{RepairOutcome, RepairRule};
        let rule = [RepairRule::Cheapest, RepairRule::Regret2, RepairRule::MinAlternative][r];
        match super::repair::repair(state, rng, rule) {
            RepairOutcome::Complete => Outcome::Done,
            RepairOutcome::Failed => Outcome::Failed,
            RepairOutcome::TimedOut => Outcome::TimedOut,
        }
    } else {
        repair(state, r == 1, pol, eps, nbc)
    }
}

/// Stage 6: V3, V4 gọi PAR (cùng hàm, cùng tham số với CP-HLNS) để nhận đơn mới sau khi đã khôi phục cam kết; V0–V2 không làm gì.
fn admit_after_repair(state: &mut VRPState, mode: AlnsRepairMode, rel: &Relatedness, params: &AlgoParams) {
    if mode.par_admits_new() {
        par::par(state, rel, params);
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
    if repair(state, false, Policies { rrp1: false, ripp1: false, itsr1: false, admit_new: true }, eps, &mut 0) == Outcome::TimedOut {
        return;
    }
    localsearch::local_improve(state, LOCAL_SEARCH_PASSES);
}

// -----------------------------------------------------------------------------
// rc8: nhánh bổ sung "stagnation-triggered targeted reconstruction" (đặc tả RC8 v1.2.1, Mục 3–7)
// -----------------------------------------------------------------------------

#[cfg(test)]
thread_local! {
    /// Hook kiểm thử T29: ép greedy completion trả `Failed` (chỉ có trong bản build test).
    pub(crate) static FORCE_COMPLETION_FAIL: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
    /// Hook kiểm thử T30: coi hạn chót đã hết ngay khi vào greedy completion.
    pub(crate) static FORCE_COMPLETION_TIMEOUT: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
}

/// Greedy completion (Mục 7.1): đúng một lần `repair(W, greedy, RIPP-2, ITSR-2)` trên lời giải đã đủ cam kết. RRP không dùng.
fn greedy_completion(work: &mut VRPState, eps: f64) -> Outcome {
    #[cfg(test)]
    {
        if FORCE_COMPLETION_TIMEOUT.with(|c| c.get()) {
            return Outcome::TimedOut;
        }
    }
    let out = repair(work, false, Policies { rrp1: true, ripp1: false, itsr1: false, admit_new: true }, eps, &mut 0);
    #[cfg(test)]
    {
        if out == Outcome::Done && FORCE_COMPLETION_FAIL.with(|c| c.get()) {
            return Outcome::Failed;
        }
    }
    out
}

/// Kết quả một lần gọi nhánh: có ứng viên hoàn chỉnh (đã local search, đã qua kiểm tra chính sách) hay không, và đơn mục tiêu.
struct BranchRun {
    candidate: bool,
    target: Option<usize>,
}

/// Một lần gọi nhánh trên `current`, ứng viên (nếu có) nằm trong `work`. Ghi đúng một kết cục vào `bs`. Không đổi `current`.
fn run_branch(current: &VRPState, work: &mut VRPState, rel: &Relatedness, params: &AlgoParams, mode: AlnsBranchMode, rng: &mut Rng, bs: &mut BranchStats) -> BranchRun {
    let variant = mode.jcar_variant().expect("run_branch chỉ gọi khi mode ≠ Off");
    let eps = params.eps_profit;
    let t_start = Instant::now();
    bs.attempts += 1;
    let mut run = BranchRun { candidate: false, target: None };
    let finish = |bs: &mut BranchStats| bs.seconds += t_start.elapsed().as_secs_f64();

    // Chọn mục tiêu và tập gỡ (Mục 4), kiểm hạn chót giữa các lần đánh giá mục tiêu.
    let t0 = Instant::now();
    let selected = select_target_checked(current);
    let Ok(selected) = selected else {
        bs.seconds_target += t0.elapsed().as_secs_f64();
        bs.timeout_target += 1;
        finish(bs);
        return run;
    };
    let Some((target, g)) = selected else {
        bs.seconds_target += t0.elapsed().as_secs_f64();
        bs.target_failed += 1;
        finish(bs);
        return run;
    };
    run.target = Some(target);
    match g {
        None => bs.target_blocked += 1,
        Some(g) => {
            bs.target_g_sum += g;
            bs.target_g_n += 1;
        }
    }
    let (to_remove, pool, q) = jcar::removal_set(current, rel, target, params.gamma);
    bs.pool_sum += pool;
    bs.q_sum += q;
    bs.seconds_target += t0.elapsed().as_secs_f64();
    if crate::deadline::expired("branch_target") {
        bs.timeout_target += 1;
        finish(bs);
        return run;
    }
    let Some(to_remove) = to_remove else {
        bs.target_failed += 1;
        finish(bs);
        return run;
    };

    // Phá huỷ hỗn hợp (detach một lần).
    let t0 = Instant::now();
    work.reuse_from(current);
    let detached = work.detach(&to_remove.iter().copied().collect());
    bs.seconds_destroy += t0.elapsed().as_secs_f64();
    if !detached {
        bs.destroy_failed += 1;
        finish(bs);
        return run;
    }
    let (all, c, n) = super::removed_counts(current, work);
    bs.removed += all;
    bs.removed_commit += c;
    bs.removed_new += n;
    if crate::deadline::expired("branch_destroy") {
        bs.timeout_destroy += 1;
        finish(bs);
        return run;
    }

    // Lõi M5 / M2 / M4 (dừng khi hết cam kết chưa xếp).
    let t0 = Instant::now();
    let mut trace = jcar::JcarTrace { target: Some(target), target_g: g, ..Default::default() };
    let core = jcar::repair_core(work, target, rel, params, variant, rng, &mut trace);
    bs.seconds_core += t0.elapsed().as_secs_f64();
    bs.forward_checks += trace.forward_checks;
    bs.forward_rejects += trace.forward_rejects;
    bs.critical_insertions += trace.critical_insertions;
    bs.rollbacks += trace.rollbacks;
    bs.veto_count += trace.veto_count;
    bs.checkpoints_saved += trace.checkpoints_saved;
    bs.depth_sum += trace.depth_sum;
    bs.depth_max = bs.depth_max.max(trace.depth_max);
    bs.target_inserted_core += usize::from(trace.target_inserted);
    if let Some(m) = trace.target_margin {
        bs.target_margin_sum += m;
        bs.target_margin_n += 1;
    }
    match core {
        jcar::CoreOutcome::Done => {}
        jcar::CoreOutcome::Failed => {
            bs.repair_failed += 1;
            finish(bs);
            return run;
        }
        jcar::CoreOutcome::TimedOut => {
            bs.timeout_repair += 1;
            finish(bs);
            return run;
        }
    }
    if !work.unassigned_committed().is_empty() {
        debug_assert!(false, "lõi trả Done nhưng còn cam kết chưa xếp");
        bs.invariant_failed += 1;
        finish(bs);
        return run;
    }
    if crate::deadline::expired("branch_before_completion") {
        bs.timeout_before_completion += 1;
        finish(bs);
        return run;
    }

    // Greedy completion (Mục 7.1): Done / TimedOut / Failed.
    let t0 = Instant::now();
    let served_before = work.unserved.len();
    let completion = greedy_completion(work, eps);
    bs.seconds_completion += t0.elapsed().as_secs_f64();
    match completion {
        Outcome::Done => {
            bs.completion_done += 1;
            bs.completion_inserted += served_before.saturating_sub(work.unserved.len());
        }
        Outcome::TimedOut => {
            bs.completion_timeout += 1;
            finish(bs);
            return run;
        }
        Outcome::Failed => {
            bs.completion_failed += 1;
            bs.invariant_failed += 1;
            finish(bs);
            return run;
        }
    }
    if !work.unassigned_committed().is_empty() {
        bs.invariant_failed += 1;
        finish(bs);
        return run;
    }
    bs.target_kept_after_completion += usize::from(work.is_served(target));
    bs.completed += 1;
    finish(bs);

    // Khối chung: hết hạn chót trước local search thì bỏ ứng viên; không thì local search một lần và kiểm chính sách.
    if crate::deadline::expired("candidate") {
        bs.timeout_before_ls += 1;
        return run;
    }
    let t0 = Instant::now();
    localsearch::local_improve(work, LOCAL_SEARCH_PASSES);
    bs.seconds_ls += t0.elapsed().as_secs_f64();
    if !work.validate_commitment_policy() {
        debug_assert!(false, "nhánh: ứng viên vi phạm chính sách cam kết");
        bs.policy_violations += 1;
        return run;
    }
    run.candidate = true;
    run
}

/// `jcar::select_target` có kiểm hạn chót giữa các lần đánh giá một đơn mới (chỉ dùng trong nhánh ALNS; CP-HLNS giữ hàm gốc).
fn select_target_checked(state: &VRPState) -> Result<Option<(usize, Option<f64>)>, ()> {
    if crate::deadline::expired("branch_target") {
        return Err(());
    }
    let out = jcar::select_target(state);
    if crate::deadline::expired("branch_target") {
        return Err(());
    }
    Ok(out)
}

/// Ghi thống kê kinh tế, đơn hàng và tái phân công của một ứng viên nhánh vào ba nhóm (Mục 10.3).
fn record_branch_candidate(bs: &mut BranchStats, current: &VRPState, cand: &VRPState, target: Option<usize>, accepted: bool, new_best: bool) {
    let kept = target.is_some_and(|t| cand.is_served(t));
    let drev = cand.admitted_new_value() - current.admitted_new_value();
    let dcost = cand.total_cost() - current.total_cost();
    let dprofit = drev - dcost;
    let is_new = |st: &VRPState, i: usize| st.class[i] == RequestClass::New && st.is_served(i);
    let n = cand.requests.len();
    let served_new = |st: &VRPState| (0..n).filter(|&i| is_new(st, i)).count() as i64;
    let other_added = (0..n).filter(|&i| Some(i) != target && is_new(cand, i) && !is_new(current, i)).count();
    let lost = (0..n).filter(|&i| is_new(current, i) && !is_new(cand, i)).count();
    let one = EconGroup {
        n: 1,
        drev,
        dcost,
        dprofit,
        dprofit_sq: dprofit * dprofit,
        new_net: served_new(cand) - served_new(current),
        other_new_added: other_added,
        new_lost: lost,
    };
    let k = usize::from(!kept);
    let (veh, t2d, d2t) = super::reassignments(&current.assignment(), cand);
    bs.candidates += 1;
    bs.econ[0][k].add(&one);
    bs.target_kept_candidate += usize::from(kept);
    bs.reassign_vehicle_cand += veh;
    bs.reassign_mode_cand += t2d + d2t;
    if accepted {
        bs.accepted += 1;
        bs.econ[1][k].add(&one);
        bs.target_accepted += usize::from(kept);
        bs.reassign_vehicle_acc += veh;
        bs.reassign_mode_acc += t2d + d2t;
    }
    if new_best {
        debug_assert!(accepted, "ứng viên tạo best mới phải được SA nhận");
        bs.new_best += 1;
        bs.econ[2][k].add(&one);
        bs.target_new_best += usize::from(kept);
    }
}

#[cfg(test)]
thread_local! {
    /// Hook kiểm thử Stage 6: khi bật (`Some`), mỗi lần gọi `solve_epoch_alns` lưu một bản sao trạng thái đầu vào của epoch, để kiểm
    /// thử suy biến chạy trên trạng thái thật của instance pilot (chỉ có trong bản build test).
    pub(crate) static CAPTURE_EPOCH_STATES: std::cell::RefCell<Option<Vec<VRPState>>> = const { std::cell::RefCell::new(None) };
}

/// Giải một epoch bằng ALNS-DAOB-inspired từ `S^cont`; cùng giao diện và cùng ngân sách với `solve_epoch`.
pub fn solve_epoch_alns(state: &VRPState, params: &AlgoParams, seed: u32) -> (VRPState, EpochStats) {
    #[cfg(test)]
    CAPTURE_EPOCH_STATES.with(|c| {
        if let Some(v) = c.borrow_mut().as_mut() {
            v.push(state.clone());
        }
    });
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
    // Stage 6: bánh xe sửa chữa có `nrep` toán tử (2 ở V0–V3, 3 ở V4); chỉ dùng `nrep` phần tử đầu.
    let mode = a.repair_mode;
    let nrep = mode.repair_ops();
    let (mut wd, mut wr) = ([1.0f64; 6], [1.0f64; 3]);
    let (mut sd, mut sr) = ([0.0f64; 6], [0.0f64; 3]);
    let (mut cd, mut cr) = ([0usize; 6], [0usize; 3]);
    let mut visited: HashSet<i64> = HashSet::new();
    let key = |p: f64| (p * 1e3).round() as i64;
    visited.insert(key(current_profit));
    let mut p2 = 0.0;
    let mut no_improve = 0usize;
    // rc8: bộ đếm bế tắc của nhánh `b`, độc lập với `no_improve` (= `m` của meta-destroy).
    let mut b_stall = 0usize;
    let seg_len = a.segment.max(1);
    let mut stop_reason: Option<StopReason> = None;

    while started.elapsed().as_secs_f64() < params.epoch_time_limit && stats.iterations < params.max_iterations {
        // Đầu mỗi phân đoạn (trừ phân đoạn đầu): cập nhật trọng số theo (18), đặt lại điểm, tìm kiếm cục bộ chọn lọc trên lời giải
        // hiện tại, và tính lại `P2` theo tiến độ ngân sách.
        if stats.iterations > 0 && stats.iterations % seg_len == 0 {
            update_weights(&mut wd, &sd, &cd, a.eta);
            update_weights(&mut wr[..nrep], &sr[..nrep], &cr[..nrep], a.eta);
            (sd, sr, cd, cr) = ([0.0; 6], [0.0; 3], [0; 6], [0; 3]);
            selective_local_search(&mut current, eps);
            if current.validate_commitment_policy() && current.is_complete() {
                current_profit = current.incremental_profit(cont_cost);
                if current_profit > best_profit + eps {
                    best.reuse_from(&current);
                    best_profit = current_profit;
                    stats.improvements += 1;
                    stats.last_improvement_iter = stats.iterations;
                    no_improve = 0;
                    b_stall = 0;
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

        // rc8: nhánh bổ sung chạy khi và chỉ khi mode ≠ Off, `b ≥ H` và áp dụng được; kiểm tra trước khi rút ngẫu nhiên chính sách DAOB.
        // Mode Off: không gọi gì thêm, không rút số ngẫu nhiên (hồi quy rc7.1).
        let branch = a.branch != AlnsBranchMode::Off && b_stall >= a.h && {
            let ok = jcar::applicable(&current);
            stats.branch.ineligible += usize::from(!ok);
            ok
        };
        let mut has_candidate = false;
        let mut ops: Vec<usize> = Vec::new();
        let mut rop = None;
        let mut branch_target = None;
        if branch {
            stats.search_iterations += 1;
            let r = run_branch(&current, &mut work, &rel, params, a.branch, &mut rng, &mut stats.branch);
            has_candidate = r.candidate;
            branch_target = r.target;
        } else {
        // Chính sách DAOB của vòng này. Stage 6: luôn rút đủ ba số như V0, rồi V1–V4 ghi đè chính sách.
        let drawn = Policies { rrp1: rng.uniform() >= p2, ripp1: rng.uniform() >= p2, itsr1: rng.uniform() >= p2, admit_new: true };
        let pol = Policies::for_mode(mode, drawn);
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
                    let r = roulette(&wr[..nrep], &mut rng);
                    rop = Some(r);
                    cr[r] += 1;
                    if mode == AlnsRepairMode::CommitRulesPar {
                        stats.s6_rule_calls[r] += 1;
                    } else {
                        stats.alns_repair_calls[r] += 1;
                    }
                    stats.repair_attempts += 1;
                    // Stage 6: bộ đếm tái thiết (chỉ đọc).
                    let t_rec = Instant::now();
                    let new_open = super::unserved_new_count(&work);
                    let outcome = repair_step(&mut work, mode, r, pol, eps, &mut rng, &mut stats.s6_new_before_com);
                    match outcome {
                        Outcome::Done => {
                            if crate::deadline::expired("candidate") {
                                stats.candidate_timeout += 1;
                                stats.s6_reconstruct_seconds += t_rec.elapsed().as_secs_f64();
                            } else {
                                admit_after_repair(&mut work, mode, &rel, params);
                                stats.s6_reconstructions += 1;
                                stats.s6_new_admitted += new_open.saturating_sub(super::unserved_new_count(&work));
                                stats.s6_reconstruct_seconds += t_rec.elapsed().as_secs_f64();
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
                            stats.s6_reconstruct_seconds += t_rec.elapsed().as_secs_f64();
                        }
                        Outcome::TimedOut => {
                            stats.repair_timeout += 1;
                            stats.s6_reconstruct_seconds += t_rec.elapsed().as_secs_f64();
                        }
                    }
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
            // rc8 (v1.2.1): cờ `new_best` tính trước khi cập nhật `S^best`.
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
            if branch {
                record_branch_candidate(&mut stats.branch, &current, &work, branch_target, accept, new_best);
            }
            if accept {
                stats.accepted_candidates += 1;
                std::mem::swap(&mut current, &mut work);
                current_profit = cand_profit;
            }
        }
        no_improve = if new_best { 0 } else { no_improve + 1 };
        // rc8: nhánh (thành công hay không) đặt lại `b`; vòng thường: best mới thì `b = 0`, không thì `b + 1`.
        b_stall = if branch || new_best { 0 } else { b_stall + 1 };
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
            out.push(Policies { rrp1: m & 1 != 0, ripp1: m & 2 != 0, itsr1: m & 4 != 0, admit_new: true });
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
                        assert_eq!(repair(&mut st, regret, pol, 1e-9, &mut 0), Outcome::Done, "{:?} op {} regret {}", pol, op, regret);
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
            assert_eq!(repair(&mut s, false, Policies { rrp1: true, ripp1, itsr1: false, admit_new: true }, 1e-9, &mut 0), Outcome::Failed);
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
        assert_eq!(repair(&mut st, false, Policies { rrp1: true, ripp1: true, itsr1: true, admit_new: true }, 1e-9, &mut 0), Outcome::TimedOut);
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

    // -------------------------------------------------------------------------
    // rc8: nhánh bổ sung (đặc tả RC8 v1.2.1, Mục 11.2)
    // -------------------------------------------------------------------------

    const MODES: [AlnsBranchMode; 3] = [AlnsBranchMode::EqualPriority, AlnsBranchMode::Unprotected, AlnsBranchMode::ProtectedJcar];

    fn bparams(n: usize, mode: AlnsBranchMode, h: usize) -> AlgoParams {
        let base = params(n);
        AlgoParams { alns: crate::config::AlnsParams { branch: mode, h, ..base.alns }, ..base }
    }

    /// T20 + T31: bất biến kế toán của bộ đếm nhánh và ba nhóm kinh tế lồng nhau.
    fn check_branch_counters(s: &EpochStats) {
        let b = &s.branch;
        assert_eq!(b.attempts, b.outcomes(), "mỗi lần gọi đúng một kết cục: {:?}", b);
        assert_eq!(b.candidates, b.completed - b.timeout_before_ls - b.policy_violations);
        assert!(b.new_best <= b.accepted && b.accepted <= b.candidates);
        assert!(b.target_new_best <= b.target_accepted && b.target_accepted <= b.target_kept_candidate && b.target_kept_candidate <= b.candidates);
        assert_eq!(b.removed, b.removed_commit + b.removed_new);
        assert_eq!(b.completion_failed, 0);
        assert_eq!(b.policy_violations, 0);
        for (g, total) in [(0, b.candidates), (1, b.accepted), (2, b.new_best)] {
            assert_eq!(b.econ[g][0].n + b.econ[g][1].n, total, "nhóm {}", g);
            for k in 0..2 {
                let e = &b.econ[g][k];
                assert!((e.dprofit - (e.drev - e.dcost)).abs() < 1e-6, "Δprofit = Δrevenue − Δcost");
            }
        }
        assert_eq!(b.econ[0][0].n, b.target_kept_candidate);
        assert!(s.search_iterations >= b.attempts);
        // Vòng thường không bị tính lần gọi repair ALNS từ greedy completion (T26).
        assert_eq!(s.alns_repair_calls.iter().sum::<usize>(), s.repair_attempts);
    }

    /// T01: mode Off không gọi nhánh; `H` không ảnh hưởng gì khi Off.
    #[test]
    fn off_mode_never_calls_the_branch_and_ignores_h() {
        let st = state();
        let (a, sa) = solve_epoch_alns(&st, &params(60), 3);
        let (b, sb) = solve_epoch_alns(&st, &bparams(60, AlnsBranchMode::Off, 1), 3);
        assert_eq!(a.profit().net(), b.profit().net());
        assert_eq!(sa.iterations, sb.iterations);
        assert_eq!(sa.alns_destroy_calls, sb.alns_destroy_calls);
        assert_eq!((sb.branch.attempts, sb.branch.ineligible), (0, 0));
    }

    /// T02: chỉ kích hoạt khi `b ≥ H` và áp dụng được; `H` lớn hơn số vòng thì không bao giờ gọi; không có đơn mới thì không gọi
    /// (đếm `ineligible`) và vẫn chạy ALNS thường.
    #[test]
    fn branch_triggers_only_when_stalled_and_applicable() {
        let st = state();
        for mode in MODES {
            let (_, s) = solve_epoch_alns(&st, &bparams(40, mode, 1000), 1);
            assert_eq!(s.branch.attempts, 0);
            let (_, s) = solve_epoch_alns(&st, &bparams(40, mode, 2), 1);
            assert!(s.branch.attempts > 0, "{:?}", mode);
            assert!(s.branch.attempts <= 40 / 3 + 1, "tối đa xấp xỉ 1/(H+1)");
            check_branch_counters(&s);
        }
        let mut no_new = state();
        no_new.unserved.clear();
        for i in 4..8 {
            no_new.class[i] = RequestClass::Rejected;
        }
        let (_, s) = solve_epoch_alns(&no_new, &bparams(40, AlnsBranchMode::ProtectedJcar, 1), 1);
        assert_eq!(s.branch.attempts, 0);
        assert!(s.branch.ineligible > 0);
        assert_eq!(s.iterations, s.search_iterations);
    }

    /// T05: cùng S thì ba lõi có cùng `j*`, cùng `|Q(S)|`, `q`, cùng tập gỡ và cùng lời giải sau detach.
    #[test]
    fn three_cores_share_target_and_removal_set() {
        let st = state();
        let rel = Relatedness::build(&st);
        let (target, _) = jcar::select_target(&st).unwrap();
        let (d, pool, q) = jcar::removal_set(&st, &rel, target, 0.25);
        let d = d.unwrap();
        let mut seen = Vec::new();
        for mode in MODES {
            let mut bs = BranchStats::default();
            let mut w = st.clone();
            let r = run_branch(&st, &mut w, &rel, &AlgoParams { gamma: 0.25, ..params(1) }, mode, &mut Rng::new(4), &mut bs);
            assert_eq!(r.target, Some(target));
            assert_eq!((bs.pool_sum, bs.q_sum, bs.removed), (pool, q, d.len()));
            seen.push((bs.removed_commit, bs.removed_new));
            let mut a = st.clone();
            assert!(a.detach(&d.iter().copied().collect()));
            let mut b = st.clone();
            b.reuse_from(&st);
            assert!(b.detach(&d.iter().copied().collect()));
            assert_eq!(a.assignment(), b.assignment());
            assert_eq!(a.unserved, b.unserved);
        }
        assert!(seen.windows(2).all(|w| w[0] == w[1]));
    }

    /// T11: nhánh thất bại (không có đơn mục tiêu) không đổi `current`, ghi đúng một kết cục.
    #[test]
    fn failed_branch_leaves_current_untouched() {
        let mut st = state();
        st.unserved.clear();
        let rel = Relatedness::build(&st);
        let before = st.clone();
        let mut w = st.clone();
        let mut bs = BranchStats::default();
        let r = run_branch(&st, &mut w, &rel, &params(1), AlnsBranchMode::ProtectedJcar, &mut Rng::new(1), &mut bs);
        assert!(!r.candidate);
        assert_eq!((bs.attempts, bs.target_failed, bs.outcomes()), (1, 1, 1));
        assert_eq!(st.assignment(), before.assignment());
    }

    /// T12 + T28: `b` và `m` độc lập: nhánh chạy nhiều lần mà meta-destroy vẫn kích hoạt ở vòng thường.
    #[test]
    fn branch_counter_is_independent_of_meta_counter() {
        for mode in MODES {
            let p = AlgoParams { alns: crate::config::AlnsParams { meta_delta: 3, ..bparams(120, mode, 1).alns }, ..bparams(120, mode, 1) };
            let (_, s) = solve_epoch_alns(&state(), &p, 2);
            assert!(s.branch.attempts > 5, "{:?}", mode);
            assert!(s.alns_meta_destroy > 0, "meta-destroy phải còn kích hoạt khi có nhánh ({:?})", mode);
            check_branch_counters(&s);
        }
    }

    /// T16: hết hạn chót trước khi chọn mục tiêu thì kết cục `TimedOut(TargetSelection)`.
    #[test]
    fn branch_respects_the_deadline() {
        let st = state();
        let rel = Relatedness::build(&st);
        let _g = crate::deadline::start(std::time::Instant::now(), 0.0);
        for mode in MODES {
            let mut w = st.clone();
            let mut bs = BranchStats::default();
            let r = run_branch(&st, &mut w, &rel, &params(1), mode, &mut Rng::new(1), &mut bs);
            assert!(!r.candidate);
            assert_eq!((bs.timeout_target, bs.outcomes()), (1, 1));
        }
    }

    /// T17: tất định theo seed ở mọi mode.
    #[test]
    fn every_mode_is_deterministic() {
        for mode in MODES {
            let (a, sa) = solve_epoch_alns(&state(), &bparams(80, mode, 2), 7);
            let (b, sb) = solve_epoch_alns(&state(), &bparams(80, mode, 2), 7);
            assert_eq!(a.profit().net(), b.profit().net());
            assert_eq!(a.assignment(), b.assignment());
            assert_eq!((sa.branch.attempts, sa.branch.accepted, sa.branch.rollbacks), (sb.branch.attempts, sb.branch.accepted, sb.branch.rollbacks));
            assert!(a.is_complete() && a.validate_global() && a.has_unique_assignments());
        }
    }

    /// T18: ba chính sách cam kết × ba lõi: không vi phạm, Vehicle-fixed giữ nguyên xe.
    #[test]
    fn every_policy_and_core_keeps_commitment_rights() {
        for policy in [CommitmentPolicy::Flexible, CommitmentPolicy::ModeFixed, CommitmentPolicy::VehicleFixed] {
            for mode in MODES {
                let mut st = state();
                st.policy = policy;
                let home = st.home.clone();
                let (a, s) = solve_epoch_alns(&st, &bparams(80, mode, 2), 3);
                assert_eq!(s.policy_violations, 0);
                check_branch_counters(&s);
                assert!(a.validate_commitment_policy());
                if policy == CommitmentPolicy::VehicleFixed {
                    let now = a.assignment();
                    assert!((0..4).all(|i| now[i] == home[i]));
                }
            }
        }
    }

    /// T24: M2 và M5 không có forward check, ưu tiên tới hạn, checkpoint hay quay lui.
    #[test]
    fn unprotected_cores_have_no_protection_activity() {
        for mode in [AlnsBranchMode::EqualPriority, AlnsBranchMode::Unprotected] {
            let (_, s) = solve_epoch_alns(&state(), &bparams(120, mode, 1), 5);
            let b = &s.branch;
            assert!(b.attempts > 0);
            assert_eq!((b.forward_checks, b.forward_rejects, b.critical_insertions, b.rollbacks, b.checkpoints_saved, b.veto_count), (0, 0, 0, 0, 0, 0));
        }
        let (_, s) = solve_epoch_alns(&state(), &bparams(120, AlnsBranchMode::ProtectedJcar, 1), 5);
        assert!(s.branch.forward_checks > 0, "M4 phải có forward check");
    }

    /// T26 + T27: greedy completion không chèn đơn lỗ, không gọi PAR (bộ đếm cặp không tăng), không tính vào repair ALNS.
    #[test]
    fn completion_is_greedy_without_par() {
        let st = state();
        let rel = Relatedness::build(&st);
        for mode in MODES {
            let _ = par::take_counters();
            let mut w = st.clone();
            let mut bs = BranchStats::default();
            let r = run_branch(&st, &mut w, &rel, &params(1), mode, &mut Rng::new(2), &mut bs);
            let c = par::take_counters();
            assert_eq!((c.pair_evals, c.pair_insertions), (0, 0), "{:?}", mode);
            assert!(r.candidate, "{:?}: {:?}", mode, bs);
            assert_eq!(bs.completion_done, 1);
            assert!(!w.is_served(6) && !w.is_served(7), "completion không chèn đơn lỗ");
            assert!(w.is_complete() && w.validate_global());
        }
    }

    /// T29: completion trả Failed (hook, sau khi W đã qua kiểm tra đủ cam kết): lỗi bất biến, ứng viên bị bỏ.
    #[test]
    fn completion_failure_is_an_invariant_failure() {
        let st = state();
        let rel = Relatedness::build(&st);
        FORCE_COMPLETION_FAIL.with(|c| c.set(true));
        let mut w = st.clone();
        let mut bs = BranchStats::default();
        let r = run_branch(&st, &mut w, &rel, &params(1), AlnsBranchMode::ProtectedJcar, &mut Rng::new(2), &mut bs);
        FORCE_COMPLETION_FAIL.with(|c| c.set(false));
        assert!(!r.candidate);
        assert_eq!((bs.completion_failed, bs.invariant_failed, bs.repair_failed, bs.completed, bs.outcomes()), (1, 1, 0, 0, 1));
    }

    /// T30: completion hết giờ: bỏ ứng viên, không dùng lời giải dở dang, không tính là lỗi bất biến hay repair failure.
    #[test]
    fn completion_timeout_discards_the_candidate() {
        let st = state();
        let rel = Relatedness::build(&st);
        FORCE_COMPLETION_TIMEOUT.with(|c| c.set(true));
        let mut w = st.clone();
        let mut bs = BranchStats::default();
        let r = run_branch(&st, &mut w, &rel, &params(1), AlnsBranchMode::EqualPriority, &mut Rng::new(2), &mut bs);
        FORCE_COMPLETION_TIMEOUT.with(|c| c.set(false));
        assert!(!r.candidate);
        assert_eq!((bs.completion_timeout, bs.completion_failed, bs.invariant_failed, bs.repair_failed, bs.outcomes()), (1, 0, 0, 0, 1));
    }

    /// T25: trên snapshot mà mọi cam kết còn ≥ 2 vị trí, veto rỗng, cùng trạng thái RNG và đơn mới vượt qua forward check, M2 và M4
    /// đi cùng chuỗi lựa chọn (cùng cam kết R3, cùng đơn mới): cùng lời giải và cùng trạng thái RNG sau lõi; M4 có forward check
    /// nhưng không bị từ chối, không quay lui.
    #[test]
    fn m2_and_m4_coincide_before_protection_is_needed() {
        let st = state();
        let mut w = st.clone();
        assert!(w.detach(&HashSet::from([0, 2])));
        let counts: Vec<usize> = w.unassigned_committed().iter().map(|&i| feasible_positions(&w, i).len()).collect();
        assert!(counts.iter().all(|&n| n >= 2), "điều kiện T25: mọi cam kết còn ≥ 2 vị trí");
        let rel = Relatedness::build(&st);
        let p = params(1);
        let mut out = Vec::new();
        for mode in [AlnsBranchMode::Unprotected, AlnsBranchMode::ProtectedJcar] {
            let mut work = w.clone();
            let mut rng = Rng::new(11);
            let mut trace = jcar::JcarTrace::default();
            let r = jcar::repair_core(&mut work, 4, &rel, &p, mode.jcar_variant().unwrap(), &mut rng, &mut trace);
            assert_eq!(r, jcar::CoreOutcome::Done);
            out.push((work.assignment(), work.unserved.clone(), rng.uniform(), trace));
        }
        assert_eq!(out[0].0, out[1].0, "cùng lời giải");
        assert_eq!(out[0].1, out[1].1);
        assert_eq!(out[0].2, out[1].2, "cùng trạng thái RNG");
        assert!(out[1].3.forward_checks > 0 && out[1].3.forward_rejects == 0 && out[1].3.rollbacks == 0);
        assert!(out[0].1.len() < w.unserved.len(), "có chèn đơn mới trong lõi");
    }

    // -------------------------------------------------------------------------
    // Stage 6 (đặc tả Stage 6 v1.0, Mục 7): chế độ tái thiết V0–V4, kiểm thử suy biến T1 (V1 = V2) và T2 (V2 = V3)
    // -------------------------------------------------------------------------

    /// Dấu vân tay đầy đủ của một lời giải: điểm dừng và mốc giờ của mọi chuyến trên mọi xe, tập chưa xếp, nhãn nhận, chi phí (bit).
    fn s6_fingerprint(st: &VRPState) -> String {
        let mut out = String::new();
        for (v, k, trips) in st.vehicles() {
            for t in trips {
                out += &format!("{:?}{}:{:?}@{:x}/{:x}|", v, k, t.stops, t.start_time.to_bits(), t.return_time.to_bits());
                for x in &t.service_times {
                    out += &format!("{:x},", x.to_bits());
                }
            }
        }
        let mut un: Vec<usize> = st.unserved.iter().copied().collect();
        un.sort_unstable();
        out += &format!("#{:?}#{:?}#{:x}", un, st.admission, st.total_cost().to_bits());
        out
    }

    /// Năm số tiếp theo của bộ sinh: hai bộ sinh có cùng trạng thái thì cho cùng dãy.
    fn rng_tail(rng: &mut Rng) -> Vec<u32> {
        (0..5).map(|_| rng.next_u32()).collect()
    }

    /// Tái thiết đúng như vòng phá huỷ–sửa chữa thường: `repair_step` rồi (V3, V4) `admit_after_repair`.
    fn s6_reconstruct(st: &mut VRPState, mode: AlnsRepairMode, r: usize, rel: &Relatedness, params: &AlgoParams, rng: &mut Rng) -> (Outcome, usize) {
        let drawn = Policies { rrp1: false, ripp1: false, itsr1: true, admit_new: true };
        let pol = Policies::for_mode(mode, drawn);
        let mut nbc = 0;
        let out = repair_step(st, mode, r, pol, params.eps_profit, rng, &mut nbc);
        if out == Outcome::Done {
            admit_after_repair(st, mode, rel, params);
        }
        (out, nbc)
    }

    /// Trạng thái đầu vào thật của mọi epoch (sau khi hé lộ đơn) của một instance pilot, lấy qua hook `CAPTURE_EPOCH_STATES`; mỗi
    /// trạng thái được dựng thành lời giải khởi đầu như `solve_epoch_alns` (`S^cont` rồi PAR).
    fn pilot_states(path: &str) -> Vec<(VRPState, Relatedness)> {
        let data = crate::convert::load_input(path).expect("pilot V3");
        let params = AlgoParams { max_iterations: 3, epoch_time_limit: f64::INFINITY, ..AlgoParams::calibrated() };
        CAPTURE_EPOCH_STATES.with(|c| *c.borrow_mut() = Some(Vec::new()));
        let mut sim = crate::simulator::Simulator::new(&data, super::super::Method::AlnsDaob, params, 1);
        sim.run();
        let states = CAPTURE_EPOCH_STATES.with(|c| c.borrow_mut().take().unwrap());
        states
            .into_iter()
            .map(|st| {
                let rel = Relatedness::build(&st);
                let mut cur = st.clone();
                par::par(&mut cur, &rel, &params);
                (cur, rel)
            })
            .collect()
    }

    const S6_PILOTS: [&str; 2] = ["dataset/pilot_v3/C101_s1_d60_P1_t2_d2_e300_c0.4_L1800.json", "dataset/pilot_v3/RC201_s1_d60_P1_t2_d2_e300_c0.4_L1800.json"];

    #[test]
    fn s6_mode_codes_and_default() {
        assert_eq!(crate::config::AlnsParams::default().repair_mode, AlnsRepairMode::Daob);
        assert_eq!(AlgoParams::calibrated().alns.repair_mode, AlnsRepairMode::Daob);
        for c in 0..5 {
            assert_eq!(AlnsRepairMode::from_code(c).unwrap().code(), c);
        }
        assert!(AlnsRepairMode::from_code(5).is_none());
        assert_eq!(AlnsRepairMode::CommitRulesPar.repair_ops(), 3);
        assert_eq!(AlnsRepairMode::Daob.repair_ops(), 2);
    }

    /// V0 dùng nguyên chính sách vừa rút; V1–V4 cố định RRP-1 và ITSR-2, V1 RIPP-1, V2 RIPP-2, V3–V4 không cho sửa chữa nhận đơn mới.
    #[test]
    fn s6_policy_override() {
        for drawn in all_policies() {
            let d = Policies::for_mode(AlnsRepairMode::Daob, drawn);
            assert_eq!((d.rrp1, d.ripp1, d.itsr1, d.admit_new), (drawn.rrp1, drawn.ripp1, drawn.itsr1, true));
            for (mode, ripp1, admit) in [
                (AlnsRepairMode::Integrated, true, true),
                (AlnsRepairMode::CommitFirst, false, true),
                (AlnsRepairMode::CommitGreedyPar, false, false),
                (AlnsRepairMode::CommitRulesPar, false, false),
            ] {
                let p = Policies::for_mode(mode, drawn);
                assert_eq!((p.rrp1, p.ripp1, p.itsr1, p.admit_new), (true, ripp1, false, admit), "{:?}", mode);
            }
        }
    }

    /// Cả năm chế độ: lời giải hợp lệ, đủ cam kết, tất định; bộ đếm chính sách đúng cấu hình cố định; V2–V4 không bao giờ chèn đơn
    /// mới khi còn cam kết chưa khôi phục; V4 dùng cả ba luật R1/R2/R3 và không dùng tham lam/regret-2.
    #[test]
    fn s6_every_mode_is_valid_deterministic_and_counts_correctly() {
        let (st, _) = pilot_states(S6_PILOTS[0]).into_iter().filter(|(s, _)| s.removable_requests().len() >= 6).nth(3).expect("epoch đủ lớn");
        for code in 0..5 {
            let mode = AlnsRepairMode::from_code(code).unwrap();
            let p = AlgoParams {
                max_iterations: 300,
                epoch_time_limit: f64::INFINITY,
                alns: crate::config::AlnsParams { rho: 0.3, segment: 100, eta: 0.8, meta_delta: 100, repair_mode: mode, ..Default::default() },
                ..AlgoParams::calibrated()
            };
            let (a, sa) = solve_epoch_alns(&st, &p, 11);
            let (b, sb) = solve_epoch_alns(&st, &p, 11);
            assert_eq!(s6_fingerprint(&a), s6_fingerprint(&b), "{:?} không tất định", mode);
            assert_eq!(sa.iterations, sb.iterations);
            assert!(a.is_complete() && a.validate_global() && a.validate_commitment_policy(), "{:?}", mode);
            let it = sa.search_iterations;
            assert!(it > 0);
            assert_eq!(sa.s6_reconstructions, sa.repair_attempts - sa.repair_infeasible - sa.repair_timeout - sa.candidate_timeout);
            assert_eq!(sa.repair_attempts, sa.s6_rule_calls.iter().sum::<usize>() + sa.alns_repair_calls.iter().sum::<usize>());
            match mode {
                AlnsRepairMode::Daob => assert!(sa.s6_rule_calls == [0; 3]),
                _ => {
                    assert_eq!((sa.alns_code1[0], sa.alns_code1[2]), (it, 0), "{:?}: RRP-1, ITSR-2", mode);
                    assert_eq!(sa.alns_code1[1], if mode == AlnsRepairMode::Integrated { it } else { 0 }, "{:?}: RIPP", mode);
                }
            }
            if matches!(mode, AlnsRepairMode::CommitFirst | AlnsRepairMode::CommitGreedyPar | AlnsRepairMode::CommitRulesPar) {
                assert_eq!(sa.s6_new_before_com, 0, "{:?}", mode);
            }
            if mode == AlnsRepairMode::CommitRulesPar {
                assert!(sa.s6_rule_calls.iter().all(|&c| c > 0), "V4 phải gọi cả R1, R2, R3: {:?}", sa.s6_rule_calls);
                assert_eq!(sa.alns_repair_calls, [0, 0]);
            } else {
                assert_eq!(sa.s6_rule_calls, [0, 0, 0]);
            }
        }
    }

    /// T1 (đặc tả Stage 6 v1.0, Mục 7.2): khi tập ứng viên không có cam kết chưa xếp, V1 (RIPP-1) và V2 (RIPP-2) dùng chung hàm sửa
    /// chữa và phải cho kết quả trùng từng bit: cùng trạng thái sau phá huỷ (phá huỷ chỉ gỡ đơn mới), cùng bộ sinh, cùng toán tử.
    /// Chạy trên trạng thái thật của hai instance pilot (mọi epoch), sáu toán tử phá huỷ, hai toán tử sửa chữa, ba seed.
    #[test]
    fn s6_t1_integrated_equals_commit_first_without_pending_commitments() {
        let params = AlgoParams::calibrated();
        let (mut cases, mut admitted) = (0usize, 0usize);
        for path in S6_PILOTS {
            for (cur, rel) in pilot_states(path) {
                let pool = removable_pool(&cur, false);
                if pool.is_empty() {
                    continue;
                }
                assert!(pool.iter().all(|&i| cur.class[i] == RequestClass::New));
                for op in 0..6 {
                    for seed in 0..3u32 {
                        let mut w = cur.clone();
                        let mut rng = Rng::new(seed);
                        let target = ((0.3 * pool.len() as f64).ceil() as usize).max(1);
                        if destroy(op, &mut w, &pool, target, &rel, &mut rng) != Outcome::Done {
                            continue;
                        }
                        assert!(w.unassigned_committed().is_empty(), "tiền điều kiện T1: không có cam kết chưa xếp");
                        for r in 0..2 {
                            let (mut a, mut b) = (w.clone(), w.clone());
                            let (mut ra, mut rb) = (rng.clone(), rng.clone());
                            let (oa, na) = s6_reconstruct(&mut a, AlnsRepairMode::Integrated, r, &rel, &params, &mut ra);
                            let (ob, nb) = s6_reconstruct(&mut b, AlnsRepairMode::CommitFirst, r, &rel, &params, &mut rb);
                            assert_eq!(oa, ob);
                            assert_eq!((na, nb), (0, 0));
                            assert_eq!(s6_fingerprint(&a), s6_fingerprint(&b), "T1 {} op {} seed {} r {}", path, op, seed, r);
                            assert_eq!(rng_tail(&mut ra), rng_tail(&mut rb));
                            cases += 1;
                            admitted += super::super::unserved_new_count(&w) - super::super::unserved_new_count(&a);
                        }
                    }
                }
            }
        }
        eprintln!("[T1] {} trường hợp trùng từng bit, {} đơn mới được chèn", cases, admitted);
        assert!(cases >= 200 && admitted > 0, "T1 không được kiểm đủ: {} trường hợp, {} đơn mới được chèn", cases, admitted);
    }

    /// Đối chứng của T1: khi còn cam kết chưa xếp, V1 có chèn đơn mới trước cam kết và kết quả khác V2 ở ít nhất một trường hợp
    /// (bảo đảm T1 không đúng một cách hiển nhiên).
    #[test]
    fn s6_t1_contrast_integrated_differs_when_commitments_are_pending() {
        let params = AlgoParams::calibrated();
        let (mut differ, mut nbc_total) = (0usize, 0usize);
        for path in S6_PILOTS {
            for (cur, rel) in pilot_states(path) {
                let pool = removable_pool(&cur, true);
                if !pool.iter().any(|&i| cur.class[i] == RequestClass::Flexible) {
                    continue;
                }
                for seed in 0..3u32 {
                    let mut w = cur.clone();
                    let mut rng = Rng::new(seed);
                    let target = ((0.3 * pool.len() as f64).ceil() as usize).max(1);
                    if destroy(0, &mut w, &pool, target, &rel, &mut rng) != Outcome::Done || w.unassigned_committed().is_empty() {
                        continue;
                    }
                    let (mut a, mut b) = (w.clone(), w.clone());
                    let (_, na) = s6_reconstruct(&mut a, AlnsRepairMode::Integrated, 0, &rel, &params, &mut rng.clone());
                    let (_, nb) = s6_reconstruct(&mut b, AlnsRepairMode::CommitFirst, 0, &rel, &params, &mut rng.clone());
                    assert_eq!(nb, 0);
                    nbc_total += na;
                    differ += usize::from(s6_fingerprint(&a) != s6_fingerprint(&b));
                }
            }
        }
        eprintln!("[T1 đối chứng] {} trường hợp V1 ≠ V2, {} lần V1 chèn đơn mới trước cam kết", differ, nbc_total);
        assert!(differ > 0 && nbc_total > 0, "V1 phải khác V2 khi còn cam kết chưa xếp ({} khác, {} lần chèn trước)", differ, nbc_total);
    }

    /// T2 (đặc tả Stage 6 v1.0, Mục 7.2): khi tập ứng viên không có yêu cầu tuỳ chọn nào (kể cả đơn mới đang nhận tạm vừa bị gỡ), V2
    /// (tham lam/regret-2, RIPP-2, ITSR-2) và V3 (tham lam/regret-2 chỉ cam kết, rồi PAR) phải trùng từng bit: cùng trạng thái sau phá
    /// huỷ, cùng bộ sinh. Trạng thái thật của hai pilot; mọi đơn mới chưa xếp được đánh dấu bị từ chối trước khi phá huỷ, và phá huỷ chỉ
    /// gỡ cam kết, nên `U^new` rỗng sau phá huỷ (khẳng định).
    #[test]
    fn s6_t2_commit_first_equals_greedy_then_par_without_optional_requests() {
        let params = AlgoParams::calibrated();
        let (mut cases, mut restored) = (0usize, 0usize);
        for path in S6_PILOTS {
            for (mut cur, rel) in pilot_states(path) {
                for i in cur.unassigned_new() {
                    cur.class[i] = RequestClass::Rejected;
                }
                let pool: Vec<usize> = removable_pool(&cur, true).into_iter().filter(|&i| cur.class[i] == RequestClass::Flexible).collect();
                if pool.is_empty() {
                    continue;
                }
                for op in 0..6 {
                    for seed in 0..3u32 {
                        let mut w = cur.clone();
                        let mut rng = Rng::new(seed);
                        let target = ((0.3 * pool.len() as f64).ceil() as usize).max(1);
                        if destroy(op, &mut w, &pool, target, &rel, &mut rng) != Outcome::Done {
                            continue;
                        }
                        assert!(w.unassigned_new().is_empty(), "tiền điều kiện T2: không có yêu cầu tuỳ chọn trong tập ứng viên");
                        assert!(!w.unassigned_committed().is_empty());
                        for r in 0..2 {
                            let (mut a, mut b) = (w.clone(), w.clone());
                            let (mut ra, mut rb) = (rng.clone(), rng.clone());
                            let (oa, _) = s6_reconstruct(&mut a, AlnsRepairMode::CommitFirst, r, &rel, &params, &mut ra);
                            let (ob, _) = s6_reconstruct(&mut b, AlnsRepairMode::CommitGreedyPar, r, &rel, &params, &mut rb);
                            assert_eq!(oa, ob);
                            assert_eq!(s6_fingerprint(&a), s6_fingerprint(&b), "T2 {} op {} seed {} r {}", path, op, seed, r);
                            assert_eq!(rng_tail(&mut ra), rng_tail(&mut rb));
                            cases += 1;
                            restored += usize::from(oa == Outcome::Done);
                        }
                    }
                }
            }
        }
        eprintln!("[T2] {} trường hợp trùng từng bit, {} lần khôi phục thành công", cases, restored);
        assert!(cases >= 200 && restored > 0, "T2 không được kiểm đủ: {} trường hợp, {} lần khôi phục thành công", cases, restored);
    }

    /// Đối chứng của T2: khi có đơn mới vừa bị gỡ trong tập ứng viên, V2 và V3 có thể khác nhau; kiểm rằng V3 vẫn khôi phục đủ cam kết
    /// và chỉ nhận đơn mới qua PAR (sửa chữa không chèn đơn mới nào).
    #[test]
    fn s6_t2_contrast_v3_repair_admits_no_new_request_before_par() {
        let params = AlgoParams::calibrated();
        let mut checked = 0;
        for (cur, rel) in pilot_states(S6_PILOTS[0]) {
            let pool = removable_pool(&cur, true);
            if pool.is_empty() {
                continue;
            }
            let mut w = cur.clone();
            let mut rng = Rng::new(5);
            let target = ((0.3 * pool.len() as f64).ceil() as usize).max(1);
            if destroy(0, &mut w, &pool, target, &rel, &mut rng) != Outcome::Done {
                continue;
            }
            let open_new = super::super::unserved_new_count(&w);
            let pol = Policies::for_mode(AlnsRepairMode::CommitGreedyPar, Policies { rrp1: false, ripp1: true, itsr1: true, admit_new: true });
            let mut a = w.clone();
            let out = repair_step(&mut a, AlnsRepairMode::CommitGreedyPar, 0, pol, params.eps_profit, &mut rng.clone(), &mut 0);
            if out == Outcome::Done {
                assert!(a.unassigned_committed().is_empty());
                assert_eq!(super::super::unserved_new_count(&a), open_new, "V3: sửa chữa không được nhận đơn mới");
                checked += 1;
            }
        }
        assert!(checked > 0);
    }
}
