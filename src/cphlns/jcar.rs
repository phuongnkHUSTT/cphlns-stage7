// Created by Nguyễn Tùng Dương on 10/08/2026.
//! JCAR = Algorithm 4 của Problem.pdf: tái thiết đồng thời cam kết và đơn mới (luận văn Chương 3, mục "JCAR").
//!
//! Chỉ chạy ở `Method::Full`, khi nhánh chuẩn bế tắc (`n_stall ≥ n_JCAR`). Nhánh chuẩn luôn theo thứ tự
//! "phá huỷ → chèn lại mọi cam kết → nhận đơn mới", nên một đơn mới có lãi có thể bị chặn vĩnh viễn vì cam kết chiếm sai chỗ.
//! JCAR phá thế đó:
//! 1. chọn đơn mục tiêu `j*`: đơn mới bị chặn có giá trị cao nhất, không có thì đơn có lợi nhuận biên tốt nhất;
//! 2. phá huỷ hỗn hợp quanh `j*` theo `ρ` (cả cam kết Flexible lẫn đơn mới đã chèn tạm), bắt buộc có ít nhất một cam kết;
//! 3. chèn đan xen: cam kết xếp theo luật `R3`, đơn mới xếp theo luật PAR; một đơn mới được chèn trước khi hết cam kết chỉ khi mọi
//!    cam kết còn lại vẫn còn chỗ. Trước mỗi lần chèn đơn mới, lưu một điểm quay lui vào ngăn xếp; khi một cam kết hết chỗ, quay lui
//!    lần chèn đơn mới gần nhất và ép chèn một cam kết;
//! 4. kết thúc bằng PAR-SP-R trên lời giải đã hoàn chỉnh.
//!
//! Trả `None` khi thất bại; `solve_epoch` vẫn đặt lại con trỏ toán tử và `n_stall` dù thành công hay không.
//!
//! Nhóm B (bật bằng `AlgoParams::jcar_variant`, mặc định tắt = Algorithm 4 nguyên bản):
//! - B6 `target_first`: thử chèn `j*` trước (ngay sau bước gỡ và ở mỗi bước không gấp);
//! - B7 `top_k`: thử tối đa `k` đơn mới theo thứ tự PAR thay vì chỉ đơn tốt nhất;
//! - B8 `pairs`: ứng viên chèn xen kẽ gồm cả cặp của PAR-SP-R.
//! Mọi lần chèn đơn mới (kể cả `j*` và cặp) đều kèm điểm quay lui; quay lui cấm cả nhóm vừa chèn. Lập luận dừng giữ nguyên.

use super::par;
use crate::common::dissim::Relatedness;
use crate::common::{Admission, Rng, VRPState};
use crate::config::{AlgoParams, JcarMode, JcarVariant};
use crate::cphlns::destroy;
use crate::epoch::RequestClass;
use crate::insertion::{apply, feasible_positions};
use std::cmp::Ordering;
use std::collections::HashSet;

// -----------------------------------------------------------------------------
// Điều kiện áp dụng và chọn đơn mục tiêu
// -----------------------------------------------------------------------------

/// JCAR áp dụng được khi còn đơn mới chưa nhận và có ít nhất một cam kết Flexible gỡ được (Locked không gỡ được).
pub fn applicable(state: &VRPState) -> bool {
    !state.unassigned_new().is_empty() && state.removable_requests().iter().any(|&i| state.class[i] == RequestClass::Flexible)
}

/// Lợi nhuận biên đơn lẻ tốt nhất của `i`; `None` nếu `i` bị chặn (không có vị trí khả thi nào).
fn best_single_profit(state: &VRPState, i: usize) -> Option<f64> {
    let positions = feasible_positions(state, i);
    if positions.is_empty() {
        return None;
    }
    let value = state.requests[i].value;
    Some(positions.iter().map(|p| value - p.delta_cost).fold(f64::NEG_INFINITY, f64::max))
}

// -----------------------------------------------------------------------------
// JCAR: Algorithm 4
// -----------------------------------------------------------------------------

/// Trả `Some(lời giải hoàn chỉnh)`, hoặc `None` khi thất bại (vòng này không có ứng viên).
/// `rollbacks` cộng thêm số lần quay lui (bộ đếm REV-3, chỉ ghi log).
/// Bộ đếm của một lần gọi JCAR (chỉ đọc, không đổi lựa chọn): đơn mục tiêu, nó có từng được chèn trong vòng chèn xen kẽ không,
/// và số cặp được chèn (kể cả cặp về sau bị quay lui).
#[derive(Debug, Clone, Default)]
pub struct JcarTrace {
    pub target: Option<usize>,
    pub target_inserted: bool,
    pub pair_insertions: usize,
    /// rc6: lần gọi bị huỷ vì một cam kết hết chỗ mà cơ chế không được quay lui (M1, M2, M3), hoặc hết điểm quay lui (M4).
    pub dead_end: bool,
    /// rc8: lợi nhuận biên tốt nhất `g(j*)` lúc chọn (`None` = `j*` bị chặn).
    pub target_g: Option<f64>,
    /// rc8: lợi nhuận biên của `j*` ở lần chèn gần nhất trong lõi (kể cả lần về sau bị quay lui).
    pub target_margin: Option<f64>,
    /// rc8: số yêu cầu gỡ được `|Q(S)|`, cỡ dự kiến `q`, tập gỡ, số cam kết / đơn mới trong tập gỡ.
    pub pool: usize,
    pub q: usize,
    pub removed: Vec<usize>,
    /// rc8 (cơ chế bảo vệ; M2, M5 luôn 0): số lần forward check, số lần forward check từ chối, số lần chèn cam kết tới hạn,
    /// số checkpoint đã lưu, tổng và cực đại độ sâu ngăn xếp ngay sau mỗi lần lưu, số đơn bị đưa vào veto.
    pub forward_checks: usize,
    pub forward_rejects: usize,
    pub critical_insertions: usize,
    pub checkpoints_saved: usize,
    pub depth_sum: usize,
    pub depth_max: usize,
    pub veto_count: usize,
    /// rc8: số lần quay lui của lần gọi này.
    pub rollbacks: usize,
}

/// rc8: kết cục của lõi tái thiết (M1–M5), trước bước hoàn thiện. `Failed` = ngõ cụt (cam kết hết vị trí và không cứu được,
/// hết checkpoint, chèn thất bại); `TimedOut` = hết hạn chót giữa chừng.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CoreOutcome {
    Done,
    Failed,
    TimedOut,
}

#[cfg(test)]
pub fn jcar(state: &VRPState, rel: &Relatedness, params: &AlgoParams, rng: &mut Rng, rollbacks: &mut usize) -> Option<VRPState> {
    jcar_traced(state, rel, params, rng, rollbacks, &mut JcarTrace::default())
}

/// rc8: bước 1 (dòng 1) dùng chung: đơn mục tiêu `j*` = đơn bị chặn có giá trị cao nhất (hoà thì mã nhỏ hơn), không có đơn bị chặn
/// thì đơn có lợi nhuận biên đạt được tốt nhất (hoà giữ đơn gặp trước). Trả `(j*, g(j*))`, `g = None` khi `j*` bị chặn.
pub fn select_target(state: &VRPState) -> Option<(usize, Option<f64>)> {
    let (mut blocked, mut best_open): (Vec<usize>, Option<(usize, f64)>) = (Vec::new(), None);
    for i in state.unassigned_new() {
        match best_single_profit(state, i) {
            None => blocked.push(i),
            Some(p) if best_open.is_none_or(|(_, b)| p > b) => best_open = Some((i, p)),
            Some(_) => {}
        }
    }
    blocked
        .iter()
        .copied()
        .max_by(|&a, &b| state.requests[a].value.partial_cmp(&state.requests[b].value).unwrap_or(Ordering::Equal).then_with(|| b.cmp(&a)))
        .map(|i| (i, None))
        .or(best_open.map(|(i, p)| (i, Some(p))))
}

/// rc8: bước 2 (dòng 2) dùng chung: phá huỷ hỗn hợp quanh `j*`: duyệt láng giềng của `j*` theo `ρ` tăng dần, gỡ yêu cầu điều chỉnh
/// được (cam kết Flexible hoặc đơn mới đã chèn tạm) cho tới khi đủ `max{2, q̂}`; nếu đủ cỡ mà chưa có cam kết thì chỉ nhận thêm cam
/// kết. Trả `(tập gỡ, |Q(S)|, q)`; tập gỡ `None` khi không gỡ được cam kết nào (JCAR không có gì để tái thiết).
pub fn removal_set(state: &VRPState, rel: &Relatedness, target: usize, gamma: f64) -> (Option<Vec<usize>>, usize, usize) {
    let size = usize::max(2, destroy::removal_target(state, gamma));
    let removable: HashSet<usize> = state.removable_requests().into_iter().collect();
    let mut to_remove: Vec<usize> = Vec::new();
    let mut has_commitment = false;
    for &n in rel.neighbours_of(target) {
        if to_remove.len() >= size && has_commitment {
            break;
        }
        let is_commitment = state.class[n] == RequestClass::Flexible;
        if !removable.contains(&n) || (to_remove.len() >= size && !is_commitment) {
            continue;
        }
        has_commitment |= is_commitment;
        to_remove.push(n);
    }
    let pool = removable.len();
    (if has_commitment { Some(to_remove) } else { None }, pool, size)
}

/// `jcar` kèm bộ đếm `trace`.
pub fn jcar_traced(state: &VRPState, rel: &Relatedness, params: &AlgoParams, rng: &mut Rng, rollbacks: &mut usize, trace: &mut JcarTrace) -> Option<VRPState> {
    let (target, g) = select_target(state)?;
    trace.target = Some(target);
    trace.target_g = g;
    let (to_remove, pool, q) = removal_set(state, rel, target, params.gamma);
    trace.pool = pool;
    trace.q = q;
    let to_remove = to_remove?;
    let mut work = state.clone();
    if !work.detach(&to_remove.iter().copied().collect()) {
        return None;
    }
    trace.removed = to_remove;
    let variant = params.jcar_variant;
    let before = trace.rollbacks;
    let outcome = repair_core(&mut work, target, rel, params, variant, rng, trace);
    *rollbacks += trace.rollbacks - before;
    if outcome != CoreOutcome::Done {
        return None;
    }
    // Bước 4 (dòng 24): PAR-SP-R trên lời giải đã phủ đủ cam kết (M1, M5 như rc7 không kiểm lại; M2–M4 kiểm đủ cam kết).
    if !matches!(variant.mode, JcarMode::MandatoryFirst | JcarMode::EqualPriority) && !work.is_complete() {
        return None;
    }
    super::par::par(&mut work, rel, params);
    Some(work)
}

/// rc8: lõi tái thiết (bước 3, dòng 3–23) trên `work` đã gỡ tập hỗn hợp, theo cơ chế `variant.mode`; dừng khi hết cam kết chưa xếp,
/// **không** gọi bước hoàn thiện (PAR ở CP-HLNS, greedy completion ở nhánh ALNS). Giữ nguyên thứ tự gọi RNG của rc7.1.
pub fn repair_core(work: &mut VRPState, target: usize, rel: &Relatedness, params: &AlgoParams, variant: JcarVariant, rng: &mut Rng, trace: &mut JcarTrace) -> CoreOutcome {
    use CoreOutcome::{Done, Failed, TimedOut};
    // `checkpoints`: ngăn xếp điểm quay lui, mỗi phần tử là lời giải ngay trước một lần chèn đơn mới (cùng mã đơn đó); gần nhất ở cuối.
    // `veto`: các đơn đã bị quay lui, không xét lại cho tới khi `U^com` thay đổi thêm một lần nữa sau bước ép chèn, tức là cho tới
    // khi chèn thêm một cam kết. (Đọc theo nghĩa đen, "cho tới khi U^com thay đổi" sẽ hết hiệu lực ngay, vì chính bước ép chèn đã
    // làm U^com thay đổi; veto phải sống qua bước đó thì mới ngăn được việc thử lại ngay lập tức.) `veto.1` là `U^com` lúc đặt veto.
    // Tính dừng: dãy (|U^com| tại mỗi điểm quay lui, |U^com| hiện tại) giảm chặt theo thứ tự từ điển (một dãy kéo dài thêm được coi
    // là nhỏ hơn) và có độ dài không quá |U^new| + 1.
    let mut checkpoints: Vec<(VRPState, Vec<usize>)> = Vec::new();
    let mut veto: (HashSet<usize>, Vec<usize>) = (HashSet::new(), Vec::new());
    let mode = variant.mode;
    // rc6 M1 (mandatory-first): chèn lại hết cam kết theo R3 (cam kết tới hạn trước, rồi ít vị trí nhất, vào chỗ rẻ nhất), rồi PAR.
    if mode == JcarMode::MandatoryFirst {
        loop {
            if crate::deadline::expired("jcar") {
                return TimedOut;
            }
            let pending = work.unassigned_committed();
            if pending.is_empty() {
                break;
            }
            let counts: Vec<usize> = pending.iter().map(|&i| feasible_positions(work, i).len()).collect();
            if counts.contains(&0) {
                trace.dead_end = true;
                return Failed;
            }
            let Some(k) = min_alternative(&counts, rng) else { return Failed };
            if !insert_cheapest(work, pending[k]) {
                return Failed;
            }
        }
        return Done;
    }
    // rc7 M5 (Equal-priority repair, thích nghi từ RIPP-1 + ITSR-2 của Li et al. 2016): cam kết và đơn mới nằm chung một tập ứng
    // viên, xếp theo cùng điểm `v_i − ΔC_i` (vị trí rẻ nhất của mỗi yêu cầu). Cam kết luôn được xét (điểm âm cũng vậy), đơn mới chỉ
    // khi điểm vượt `ε_P`. Mỗi bước chèn ứng viên điểm cao nhất (hoà thì mã nhỏ). Không ưu tiên cam kết tới hạn, không forward
    // checking, không quay lui, không veto. Có cam kết hết vị trí thì huỷ. Chèn hết cam kết thì sang bước hoàn thiện.
    // `v_i` của cam kết chỉ là điểm xếp hạng cho bước tái thiết, không phải doanh thu mới.
    if mode == JcarMode::EqualPriority {
        loop {
            if crate::deadline::expired("jcar") {
                return TimedOut;
            }
            let pending = work.unassigned_committed();
            if pending.is_empty() {
                break;
            }
            let mut best: Option<(f64, usize, crate::insertion::Position)> = None;
            let consider = |score: f64, id: usize, pos: crate::insertion::Position, best: &mut Option<(f64, usize, crate::insertion::Position)>| {
                if best.as_ref().is_none_or(|(b, bid, _)| score > *b || (score == *b && id < *bid)) {
                    *best = Some((score, id, pos));
                }
            };
            for &i in &pending {
                let Some(pos) = feasible_positions(work, i).into_iter().next() else {
                    trace.dead_end = true;
                    return Failed;
                };
                consider(work.requests[i].value - pos.delta_cost, i, pos, &mut best);
            }
            for i in work.unassigned_new() {
                if let Some(pos) = feasible_positions(work, i).into_iter().next() {
                    let score = work.requests[i].value - pos.delta_cost;
                    if score > params.eps_profit {
                        consider(score, i, pos, &mut best);
                    }
                }
            }
            let Some((score, id, pos)) = best else { return Failed };
            if !apply(work, id, &pos) {
                return Failed;
            }
            if work.class[id] == RequestClass::New {
                work.admission[id] = Admission::Single;
                if id == target {
                    trace.target_inserted = true;
                    trace.target_margin = Some(score);
                }
            }
        }
        return Done;
    }
    // M2 bỏ forward checking (không kiểm cam kết còn chỗ, không ưu tiên cam kết tới hạn).
    let forward_check = mode != JcarMode::NoForwardCheck;
    // rc7: chỉ M4 (có quay lui) mới lưu điểm quay lui; M2, M3 bỏ hẳn chi phí này (kết quả không đổi vì chúng không quay lui).
    let keep_checkpoints = mode == JcarMode::Full;
    let advance = |work: &mut VRPState, probe: VRPState, reqs: Vec<usize>, checkpoints: &mut Vec<(VRPState, Vec<usize>)>, trace: &mut JcarTrace| {
        let old = std::mem::replace(work, probe);
        if keep_checkpoints {
            checkpoints.push((old, reqs));
            trace.checkpoints_saved += 1;
            trace.depth_sum += checkpoints.len();
            trace.depth_max = trace.depth_max.max(checkpoints.len());
        }
    };
    // B6: thử chèn `j*` ngay sau bước gỡ, trước mọi cam kết (kèm điểm quay lui).
    if variant.target_first {
        if let Some(probe) = try_insert_target(work, target, &veto.0, params, forward_check) {
            advance(work, probe, vec![target], &mut checkpoints, trace);
            trace.target_inserted = true;
        }
    }
    'outer: loop {
        // A2: hết giờ thì huỷ lần gọi JCAR này.
        if crate::deadline::expired("jcar") {
            return TimedOut;
        }
        let pending = work.unassigned_committed();
        if pending.is_empty() {
            break;
        }
        if veto.1 != pending {
            veto.0.clear();
        }
        let counts: Vec<usize> = pending.iter().map(|&i| feasible_positions(work, i).len()).collect();
        if counts.contains(&0) {
            // rc6 M2, M3: không quay lui; lần tái thiết bị huỷ.
            if mode != JcarMode::Full || checkpoints.is_empty() {
                trace.dead_end = true;
                return Failed;
            }
            // Dòng 5–11: có cam kết hết chỗ. Quay lui lần chèn đơn mới gần nhất (không còn điểm quay lui thì thất bại), cấm xét lại
            // đơn đó, rồi ép chèn một cam kết theo luật `R3` vào vị trí rẻ nhất của nó.
            let Some((saved, reqs)) = checkpoints.pop() else { return Failed };
            trace.rollbacks += 1;
            *work = saved;
            let pending = work.unassigned_committed();
            if veto.1 != pending {
                veto.0.clear();
            }
            trace.veto_count += reqs.len();
            veto.0.extend(reqs);
            let counts: Vec<usize> = pending.iter().map(|&i| feasible_positions(work, i).len()).collect();
            let Some(k) = min_alternative(&counts, rng) else { return Failed };
            if !insert_cheapest(work, pending[k]) {
                return Failed;
            }
            veto.1 = work.unassigned_committed();
            continue;
        }
        // Dòng 12–13: cam kết chỉ còn đúng một vị trí (cam kết tới hạn) được chèn ngay.
        if let Some(k) = counts.iter().position(|&n| n == 1).filter(|_| forward_check) {
            if !insert_cheapest(work, pending[k]) {
                return Failed;
            }
            trace.critical_insertions += 1;
            continue;
        }
        // Dòng 15–21: không có gì gấp. Cam kết xếp đầu theo `R3` cạnh tranh với đơn mới xếp đầu theo PAR. Đơn mới được chèn trước
        // (kèm một điểm quay lui) nếu có lãi vượt `ε_P` và sau khi chèn mọi cam kết còn lại vẫn còn chỗ; ngược lại chèn cam kết.
        // Lưu ý: cam kết được chọn (rút một số từ `rng`) trước khi xét đơn mới, kể cả khi rốt cuộc chèn đơn mới.
        let Some(k) = min_alternative(&counts, rng) else { return Failed };
        let commitment = pending[k];
        if variant.original_selection() {
            if let Some((new_req, pos, profit)) = par::best_single_admission(work, params, &veto.0) {
                if profit > params.eps_profit {
                    if !forward_check {
                        // M2: không kiểm gì trước khi chèn nên chèn thẳng (apply nguyên tử: thất bại thì `work` không đổi).
                        if apply(work, new_req, &pos) {
                            work.admission[new_req] = Admission::Single;
                            if new_req == target {
                                trace.target_inserted = true;
                                trace.target_margin = Some(profit);
                            }
                            continue;
                        }
                    } else {
                        let mut probe = work.clone();
                        let applied = apply(&mut probe, new_req, &pos);
                        let passes = applied && {
                            trace.forward_checks += 1;
                            let ok = all_commitments_still_placeable(&probe);
                            trace.forward_rejects += usize::from(!ok);
                            ok
                        };
                        if passes {
                            probe.admission[new_req] = Admission::Single;
                            advance(work, probe, vec![new_req], &mut checkpoints, trace);
                            if new_req == target {
                                trace.target_inserted = true;
                                trace.target_margin = Some(profit);
                            }
                            continue;
                        }
                    }
                }
            }
        } else {
            // B6: `j*` (nếu chưa chèn và chưa bị cấm) được thử trước mọi đơn mới khác.
            if variant.target_first {
                if let Some(probe) = try_insert_target(work, target, &veto.0, params, forward_check) {
                    advance(work, probe, vec![target], &mut checkpoints, trace);
                    trace.target_inserted = true;
                    continue;
                }
            }
            // B7, B8: thử lần lượt tối đa `top_k` ứng viên theo thứ tự PAR (đơn lẻ, và cặp nếu bật B8); ứng viên đầu tiên có lãi
            // mà sau khi chèn mọi cam kết còn chỗ thì được chèn (kèm một điểm quay lui cấm cả nhóm nếu phải quay lui).
            for cand in par::ranked_admissions(work, rel, params, &veto.0, variant.top_k.max(1), variant.pairs) {
                if cand.marginal_profit <= params.eps_profit {
                    continue;
                }
                let members = cand.members();
                let inserted = if forward_check {
                    let mut probe = work.clone();
                    let ok = cand.apply(&mut probe) && all_commitments_still_placeable(&probe);
                    if ok {
                        advance(work, probe, members.clone(), &mut checkpoints, trace);
                    }
                    ok
                } else {
                    cand.apply(work)
                };
                if inserted {
                    trace.target_inserted |= members.contains(&target);
                    trace.pair_insertions += usize::from(members.len() == 2);
                    continue 'outer;
                }
            }
        }
        if !insert_cheapest(work, commitment) {
            return Failed;
        }
    }
    Done
}

// -----------------------------------------------------------------------------
// Hàm phụ: chèn rẻ nhất, luật R3, kiểm tra cam kết còn chỗ
// -----------------------------------------------------------------------------

/// Chèn `req_id` vào vị trí khả thi rẻ nhất; `false` nếu không còn vị trí nào hoặc chèn thất bại.
fn insert_cheapest(state: &mut VRPState, req_id: usize) -> bool {
    match feasible_positions(state, req_id).first() {
        Some(best) => apply(state, req_id, best),
        None => false,
    }
}

/// Luật `R3`: chỉ số của cam kết có ít vị trí khả thi nhất (nhưng ít nhất một), hoà thì chọn đều ngẫu nhiên.
fn min_alternative(counts: &[usize], rng: &mut Rng) -> Option<usize> {
    let min = counts.iter().copied().filter(|&n| n > 0).min()?;
    let tied: Vec<usize> = (0..counts.len()).filter(|&k| counts[k] == min).collect();
    Some(tied[rng.randint(tied.len())])
}

/// B6: chèn thử đơn mục tiêu `target` (nếu chưa chèn, còn là đơn mới và không bị cấm) vào lần lượt các vị trí từ rẻ nhất; trả bản
/// sao đã chèn ở vị trí đầu tiên có lãi vượt `ε_P` mà mọi cam kết chưa chèn vẫn còn chỗ, hoặc `None`.
fn try_insert_target(work: &VRPState, target: usize, veto: &HashSet<usize>, params: &AlgoParams, forward_check: bool) -> Option<VRPState> {
    if work.class[target] != RequestClass::New || work.is_served(target) || veto.contains(&target) {
        return None;
    }
    let value = work.requests[target].value;
    for pos in feasible_positions(work, target) {
        // A2 (Fixed-Time): mỗi vị trí thử phải đánh giá lại mọi cam kết, nên kiểm hạn chót ở từng vị trí.
        if crate::deadline::expired("jcar") {
            return None;
        }
        if value - pos.delta_cost <= params.eps_profit {
            break;
        }
        let mut probe = work.clone();
        if apply(&mut probe, target, &pos) && (!forward_check || all_commitments_still_placeable(&probe)) {
            probe.admission[target] = Admission::Single;
            return Some(probe);
        }
    }
    None
}

/// Mọi cam kết chưa chèn vẫn còn ít nhất một vị trí khả thi (điều kiện để chèn đơn mới trước, dòng 17).
fn all_commitments_still_placeable(state: &VRPState) -> bool {
    state.unassigned_committed().into_iter().all(|i| !feasible_positions(state, i).is_empty())
}

// Test: điều kiện áp dụng, và mọi kết quả của JCAR phủ đủ cam kết, không trùng, khả thi.
#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::RawInput;

    fn params() -> AlgoParams {
        AlgoParams { gamma: 0.5, eps_profit: 1e-9, ..Default::default() }
    }

    fn one_request_state() -> VRPState {
        let input = RawInput {
            requests: vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 100.0, 0.0]],
            truck_vel: 1.0,
            truck_cap: 100.0,
            truck_num: 1,
            close: Some(1e6),
            ..Default::default()
        };
        VRPState::new(&input, f64::INFINITY)
    }

    #[test]
    fn not_applicable_without_new_requests() {
        let mut st = one_request_state();
        st.class[0] = RequestClass::Flexible;
        assert!(!applicable(&st));
    }

    #[test]
    fn not_applicable_without_a_flexible_commitment() {
        assert!(!applicable(&one_request_state()));
    }

    /// Ba yêu cầu trên trục hoành: A (0) ở x = 10, B (1) ở x = −10, N (2) ở x = 1 (giá trị cao). Hai xe tải sức chứa `cap`,
    /// mỗi yêu cầu nặng 1; `T = 45` và `δ = 60` nên mỗi xe chỉ chạy được một chuyến. A và B là cam kết Flexible,
    /// mỗi đơn nằm một mình trên một xe; N là đơn mới chưa chèn.
    fn two_truck_state(cap: f64) -> VRPState {
        let input = RawInput {
            requests: vec![
                vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![-10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 1_000.0, 0.0],
            ],
            truck_vel: 1.0,
            truck_cap: cap,
            truck_num: 2,
            close: Some(45.0),
            ..Default::default()
        };
        let mut st = VRPState::new(&input, f64::INFINITY);
        st.current_time = 0.0;
        for (req, truck) in [(0usize, 0usize), (1, 1)] {
            let pos = feasible_positions(&st, req).into_iter().find(|p| p.vehicle_idx == truck).expect("vị trí chuyến mới");
            assert!(apply(&mut st, req, &pos));
        }
        st.class[0] = RequestClass::Flexible;
        st.class[1] = RequestClass::Flexible;
        st.class[2] = RequestClass::New;
        st
    }

    fn lanes(st: &VRPState) -> Vec<Vec<usize>> {
        st.vehicles().flat_map(|(_, _, trips)| trips.iter().map(|t| t.stops.clone())).collect()
    }

    /// A7: ca thành công. N có lãi và chèn được; JCAR phải thật sự được gọi, trả `Some`, phục vụ N cùng mọi cam kết,
    /// và không sửa lời giải đầu vào.
    #[test]
    fn jcar_admits_the_target_and_keeps_every_commitment() {
        let st = two_truck_state(2.0);
        assert!(applicable(&st), "ca test phải gọi được JCAR");
        let before = lanes(&st);
        let rel = Relatedness::build(&st);
        let mut rollbacks = 0;
        let result = jcar(&st, &rel, &params(), &mut Rng::new(3), &mut rollbacks).expect("JCAR phải thành công");
        assert_eq!(lanes(&st), before, "JCAR không được sửa lời giải đầu vào");
        assert!(result.is_complete() && result.has_unique_assignments() && result.validate_global());
        assert!(result.is_served(0) && result.is_served(1), "mọi cam kết phải được phục vụ");
        assert!(result.is_served(2), "đơn mục tiêu N phải được nhận");
        assert_eq!(rollbacks, 0);
    }

    /// A7: ca quay lui. Sức chứa 1: chèn N trước thì A và B từng đơn vẫn còn chỗ (xe còn lại) nhưng không đủ chỗ cho cả hai.
    /// JCAR phải quay lui đúng một lần, cấm N (veto), chèn lại cả hai cam kết và trả `Some` không có N.
    #[test]
    fn jcar_rolls_back_a_new_request_that_starves_a_commitment() {
        let st = two_truck_state(1.0);
        assert!(applicable(&st));
        assert!(feasible_positions(&st, 2).is_empty(), "N phải đang bị chặn để trở thành đơn mục tiêu");
        let rel = Relatedness::build(&st);
        let mut rollbacks = 0;
        let result = jcar(&st, &rel, &params(), &mut Rng::new(3), &mut rollbacks).expect("JCAR phải trả lời giải hoàn chỉnh");
        assert_eq!(rollbacks, 1, "phải quay lui đúng một lần");
        assert!(result.is_complete() && result.has_unique_assignments() && result.validate_global());
        assert!(result.is_served(0) && result.is_served(1));
        assert!(!result.is_served(2), "N bị veto và không còn chỗ ở PAR cuối");
    }

    /// Ba cam kết A, B, C (x = 10, −10, 0 / y = 10) và hai đơn mới N1, N2 gần kho, giá trị cao; ba xe tải sức chứa 1, mỗi xe
    /// chỉ một chuyến (`T = 45`, `δ = 60`). Mỗi cam kết đang nằm một mình trên một xe; N1, N2 bị chặn.
    fn three_truck_state() -> VRPState {
        let input = RawInput {
            requests: vec![
                vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![-10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![0.0, 10.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 1_000.0, 0.0],
                vec![0.0, 1.0, 1.0, 0.0, 0.0, 0.0, 1e6, 900.0, 0.0],
            ],
            truck_vel: 1.0,
            truck_cap: 1.0,
            truck_num: 3,
            close: Some(45.0),
            ..Default::default()
        };
        let mut st = VRPState::new(&input, f64::INFINITY);
        st.current_time = 0.0;
        for (req, truck) in [(0usize, 0usize), (1, 1), (2, 2)] {
            let pos = feasible_positions(&st, req).into_iter().find(|p| p.vehicle_idx == truck).expect("vị trí chuyến mới");
            assert!(apply(&mut st, req, &pos));
        }
        for c in 0..3 {
            st.class[c] = RequestClass::Flexible;
        }
        st.class[3] = RequestClass::New;
        st.class[4] = RequestClass::New;
        st
    }

    /// A7: quay lui nhiều lần. N1 rồi N2 được chèn trước (mỗi lần cam kết vẫn còn chỗ từng đơn một) nhưng không đủ chỗ cho cả ba
    /// cam kết; JCAR phải quay lui ít nhất hai lần và vẫn trả lời giải phủ đủ cam kết, không còn chỗ cho đơn mới nào.
    #[test]
    fn jcar_rolls_back_several_times_and_still_covers_every_commitment() {
        let st = three_truck_state();
        assert!(applicable(&st));
        assert!(feasible_positions(&st, 3).is_empty() && feasible_positions(&st, 4).is_empty());
        let rel = Relatedness::build(&st);
        let p = AlgoParams { gamma: 1.0, ..params() };
        for seed in 0..10 {
            let mut rollbacks = 0;
            let result = jcar(&st, &rel, &p, &mut Rng::new(seed), &mut rollbacks).expect("JCAR phải trả lời giải hoàn chỉnh");
            assert!(rollbacks >= 2, "seed {}: chỉ quay lui {} lần", seed, rollbacks);
            assert!(result.is_complete() && result.has_unique_assignments() && result.validate_global());
            assert!((0..3).all(|c| result.is_served(c)));
            assert!(!result.is_served(3) && !result.is_served(4));
        }
    }

    /// A7: hết điểm quay lui. Một cam kết chưa xếp và không còn vị trí khả thi nào ngay từ đầu (không có lần chèn đơn mới nào để
    /// quay lui): JCAR trả `None` và lời giải đầu vào giữ nguyên.
    #[test]
    fn jcar_returns_none_when_no_checkpoint_is_left() {
        // thêm một cam kết linh hoạt D ở xa, không xe nào kịp phục vụ trước T = 45 (đi 100 rồi về 100)
        let input = RawInput {
            requests: vec![
                vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![-10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 1_000.0, 0.0],
                vec![100.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
            ],
            truck_vel: 1.0,
            truck_cap: 1.0,
            truck_num: 2,
            close: Some(45.0),
            ..Default::default()
        };
        let mut big = VRPState::new(&input, f64::INFINITY);
        big.current_time = 0.0;
        for (req, truck) in [(0usize, 0usize), (1, 1)] {
            let pos = feasible_positions(&big, req).into_iter().find(|p| p.vehicle_idx == truck).unwrap();
            assert!(apply(&mut big, req, &pos));
        }
        big.class[0] = RequestClass::Flexible;
        big.class[1] = RequestClass::Flexible;
        big.class[2] = RequestClass::New;
        big.class[3] = RequestClass::Flexible;
        assert!(feasible_positions(&big, 3).is_empty());
        let st = big;
        let before = lanes(&st);
        let rel = Relatedness::build(&st);
        let mut rollbacks = 0;
        assert!(jcar(&st, &rel, &AlgoParams { gamma: 1.0, ..params() }, &mut Rng::new(1), &mut rollbacks).is_none());
        assert_eq!(rollbacks, 0);
        assert_eq!(lanes(&st), before, "thất bại không được sửa lời giải đầu vào");
    }

    /// A7: hết hạn chót (Fixed-Time) giữa chừng: JCAR trả `None`, lời giải đầu vào giữ nguyên.
    #[test]
    fn jcar_returns_none_when_the_deadline_has_passed() {
        let st = two_truck_state(2.0);
        let before = lanes(&st);
        let rel = Relatedness::build(&st);
        let _deadline = crate::deadline::start(std::time::Instant::now(), 0.0);
        assert!(jcar(&st, &rel, &params(), &mut Rng::new(3), &mut 0).is_none());
        assert_eq!(crate::deadline::tripped(), Some("jcar"));
        assert_eq!(lanes(&st), before);
    }

    /// Hai cam kết A (x = 10), B (x = −10) mỗi đơn một mình trên một xe; hai đơn mới N1 (giá trị 1 000, xa, lãi 100) và N2
    /// (giá trị 600, gần, lãi 570), mỗi đơn nặng bằng cả sức chứa xe nên đều bị chặn. Chi phí 30 trên một đơn vị quãng đường.
    fn competing_targets_state() -> VRPState {
        let input = RawInput {
            requests: vec![
                vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![-10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![0.0, 15.0, 2.0, 0.0, 0.0, 0.0, 1e6, 1_000.0, 0.0],
                vec![0.0, -0.5, 2.0, 0.0, 0.0, 0.0, 1e6, 600.0, 0.0],
            ],
            truck_vel: 1.0,
            truck_cap: 2.0,
            truck_num: 2,
            close: Some(45.0),
            truck_cost_coeff: Some(30.0),
            ..Default::default()
        };
        let mut st = VRPState::new(&input, f64::INFINITY);
        st.current_time = 0.0;
        for (req, truck) in [(0usize, 0usize), (1, 1)] {
            let pos = feasible_positions(&st, req).into_iter().find(|p| p.vehicle_idx == truck).unwrap();
            assert!(apply(&mut st, req, &pos));
        }
        st.class[0] = RequestClass::Flexible;
        st.class[1] = RequestClass::Flexible;
        st.class[2] = RequestClass::New;
        st.class[3] = RequestClass::New;
        st
    }

    /// B6: đơn mục tiêu là N1 (bị chặn, giá trị cao nhất). Bản gốc chèn N2 trước vì N2 có lãi biên cao hơn, nên N1 không còn chỗ;
    /// bản ưu tiên `j*` nhận được N1. Cả hai đều phủ đủ cam kết.
    #[test]
    fn target_first_admits_the_blocked_target_that_the_original_misses() {
        let st = competing_targets_state();
        assert!(feasible_positions(&st, 2).is_empty() && feasible_positions(&st, 3).is_empty());
        let rel = Relatedness::build(&st);
        let base = AlgoParams { gamma: 1.0, ..params() };
        let original = jcar(&st, &rel, &base, &mut Rng::new(1), &mut 0).expect("bản gốc phải thành công");
        assert!(original.is_served(0) && original.is_served(1));
        assert!(original.is_served(3) && !original.is_served(2), "bản gốc chèn N2 (lãi biên cao hơn), bỏ lỡ N1");
        let b6 = AlgoParams { jcar_variant: crate::config::JcarVariant { target_first: true, ..Default::default() }, ..base };
        let improved = jcar(&st, &rel, &b6, &mut Rng::new(1), &mut 0).expect("B6 phải thành công");
        assert!(improved.is_complete() && improved.validate_global());
        assert!(improved.is_served(0) && improved.is_served(1));
        assert!(improved.is_served(2), "B6 phải nhận đơn mục tiêu N1");
    }

    /// Nhóm B: mọi tổ hợp biến thể đều trả lời giải phủ đủ cam kết, không trùng, khả thi, trên cả bốn ca dựng sẵn và nhiều seed.
    #[test]
    fn every_variant_keeps_every_commitment() {
        use crate::config::JcarVariant;
        let variants = [
            JcarVariant::default(),
            JcarVariant { target_first: true, ..Default::default() },
            JcarVariant { top_k: 3, ..Default::default() },
            JcarVariant { pairs: true, ..Default::default() },
            JcarVariant { target_first: true, top_k: 3, pairs: true, ..Default::default() },
        ];
        let states = [two_truck_state(1.0), two_truck_state(2.0), three_truck_state(), competing_targets_state()];
        for st in &states {
            let rel = Relatedness::build(st);
            let committed: Vec<usize> = (0..st.requests.len()).filter(|&i| st.class[i] == RequestClass::Flexible).collect();
            // rc6: mỗi tổ hợp nhóm B chạy với cả bốn cơ chế M1–M4.
            let all = variants.iter().flat_map(|v| [JcarMode::MandatoryFirst, JcarMode::NoForwardCheck, JcarMode::NoRollback, JcarMode::Full].map(|m| JcarVariant { mode: m, ..*v }));
            for v in all {
                for seed in 0..5 {
                    let p = AlgoParams { gamma: 1.0, jcar_variant: v, ..params() };
                    if let Some(r) = jcar(st, &rel, &p, &mut Rng::new(seed), &mut 0) {
                        assert!(r.is_complete() && r.has_unique_assignments() && r.validate_global(), "{:?}", v);
                        assert!(committed.iter().all(|&c| r.is_served(c)), "{:?}", v);
                    }
                }
            }
        }
    }

    /// rc6: chỉ M4 được quay lui; M1–M3 gặp cam kết hết chỗ thì huỷ (ghi `dead_end`). Có ít nhất một ca M4 cứu được nhờ quay lui
    /// mà M3 (cùng forward checking, không quay lui) phải huỷ.
    #[test]
    fn only_m4_rolls_back_and_rollback_rescues_some_reconstruction() {
        use crate::config::JcarVariant;
        let states = [two_truck_state(1.0), two_truck_state(2.0), three_truck_state(), competing_targets_state()];
        let mut rescued = 0;
        for st in &states {
            let rel = Relatedness::build(st);
            for seed in 0..10 {
                let mut outcome = Vec::new();
                for m in [JcarMode::MandatoryFirst, JcarMode::NoForwardCheck, JcarMode::NoRollback, JcarMode::Full] {
                    let p = AlgoParams { gamma: 1.0, jcar_variant: JcarVariant { mode: m, ..Default::default() }, ..params() };
                    let (mut rollbacks, mut trace) = (0, JcarTrace::default());
                    let r = jcar_traced(st, &rel, &p, &mut Rng::new(seed), &mut rollbacks, &mut trace);
                    if m != JcarMode::Full {
                        assert_eq!(rollbacks, 0, "{:?} không được quay lui", m);
                    }
                    assert!(r.is_some() || trace.dead_end || trace.target.is_none() || m == JcarMode::Full);
                    outcome.push(r.is_some());
                }
                rescued += usize::from(outcome[3] && !outcome[2]);
            }
        }
        assert!(rescued > 0, "không ca nào cho thấy quay lui có tác dụng");
    }

    /// rc7 M5: không quay lui; cam kết hết chỗ thì huỷ (ghi `dead_end`); kết quả (nếu có) phủ đủ cam kết, không trùng, khả thi.
    #[test]
    fn equal_priority_never_rolls_back_and_keeps_commitments() {
        use crate::config::JcarVariant;
        let states = [two_truck_state(1.0), two_truck_state(2.0), three_truck_state(), competing_targets_state()];
        let mut some = 0;
        for st in &states {
            let rel = Relatedness::build(st);
            let committed: Vec<usize> = (0..st.requests.len()).filter(|&i| st.class[i] == RequestClass::Flexible).collect();
            for seed in 0..5 {
                let p = AlgoParams { gamma: 1.0, jcar_variant: JcarVariant { mode: JcarMode::EqualPriority, ..Default::default() }, ..params() };
                let (mut rb, mut trace) = (0, JcarTrace::default());
                match jcar_traced(st, &rel, &p, &mut Rng::new(seed), &mut rb, &mut trace) {
                    Some(r) => {
                        some += 1;
                        assert!(r.is_complete() && r.has_unique_assignments() && r.validate_global());
                        assert!(committed.iter().all(|&c| r.is_served(c)));
                    }
                    None => {}
                }
                assert_eq!(rb, 0);
            }
        }
        assert!(some > 0);
    }

    /// rc6 M1: không chèn đơn mới nào trước khi phủ đủ cam kết, nên không bao giờ có điểm quay lui và đơn mục tiêu chỉ vào ở bước PAR.
    #[test]
    fn mandatory_first_never_interleaves() {
        use crate::config::JcarVariant;
        let st = competing_targets_state();
        let rel = Relatedness::build(&st);
        let p = AlgoParams { gamma: 1.0, jcar_variant: JcarVariant { mode: JcarMode::MandatoryFirst, target_first: true, ..Default::default() }, ..params() };
        let mut trace = JcarTrace::default();
        let _ = jcar_traced(&st, &rel, &p, &mut Rng::new(3), &mut 0, &mut trace);
        assert!(!trace.target_inserted && trace.pair_insertions == 0);
    }

    /// B6 + Fixed-Time: hết hạn chót thì `try_insert_target` dừng ngay (trước vòng chèn xen kẽ) và JCAR trả `None`.
    #[test]
    fn target_first_respects_the_deadline() {
        let st = competing_targets_state();
        let rel = Relatedness::build(&st);
        let p = AlgoParams { gamma: 1.0, jcar_variant: crate::config::JcarVariant { target_first: true, ..Default::default() }, ..params() };
        let before = lanes(&st);
        let _deadline = crate::deadline::start(std::time::Instant::now(), 0.0);
        let mut trace = JcarTrace::default();
        assert!(jcar_traced(&st, &rel, &p, &mut Rng::new(1), &mut 0, &mut trace).is_none());
        assert_eq!(crate::deadline::tripped(), Some("jcar"));
        assert!(!trace.target_inserted);
        assert_eq!(lanes(&st), before);
    }

    /// Bộ đếm: B6 trên ca dựng sẵn ghi nhận đã chèn và giữ được đơn mục tiêu N1; bản gốc thì không.
    #[test]
    fn trace_reports_target_insertion() {
        let st = competing_targets_state();
        let rel = Relatedness::build(&st);
        let base = AlgoParams { gamma: 1.0, ..params() };
        let mut t0 = JcarTrace::default();
        let r0 = jcar_traced(&st, &rel, &base, &mut Rng::new(1), &mut 0, &mut t0).unwrap();
        assert_eq!(t0.target, Some(2));
        assert!(!t0.target_inserted && !r0.is_served(2));
        let b6 = AlgoParams { jcar_variant: crate::config::JcarVariant { target_first: true, ..Default::default() }, ..base };
        let mut t1 = JcarTrace::default();
        let r1 = jcar_traced(&st, &rel, &b6, &mut Rng::new(1), &mut 0, &mut t1).unwrap();
        assert!(t1.target_inserted && r1.is_served(2));
    }

    /// Ablation `jcar_enabled = false`: Full không bao giờ gọi JCAR.
    #[test]
    fn disabling_jcar_means_no_jcar_calls() {
        let st = two_truck_state(1.0);
        let p = AlgoParams { jcar_enabled: false, n_jcar: 1, max_iterations: 50, epoch_time_limit: f64::INFINITY, ..params() };
        let (_, stats) = crate::cphlns::solve_epoch(&st, &p, crate::cphlns::Method::Full, 1);
        assert_eq!(stats.jcar_invocations, 0);
        let p_on = AlgoParams { jcar_enabled: true, ..p };
        let (_, stats_on) = crate::cphlns::solve_epoch(&st, &p_on, crate::cphlns::Method::Full, 1);
        assert!(stats_on.jcar_invocations > 0);
    }

    /// A7: kết quả không phụ thuộc hạt giống ở cả hai ca (mọi lần chạy đều phủ đủ cam kết).
    #[test]
    fn jcar_result_always_covers_every_commitment() {
        for cap in [1.0, 2.0] {
            for seed in 0..20 {
                let st = two_truck_state(cap);
                assert!(applicable(&st));
                let rel = Relatedness::build(&st);
                let result = jcar(&st, &rel, &params(), &mut Rng::new(seed), &mut 0).expect("JCAR phải thành công");
                assert!(result.is_complete() && result.validate_global());
                assert!(result.is_served(0) && result.is_served(1));
            }
        }
    }
}
