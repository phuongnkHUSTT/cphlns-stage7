// Created by Nguyễn Tùng Dương on 10/08/2026.
//! PAR-SP-R = Algorithm 3 của Problem.pdf, giải thích từng bước trong PAR.pdf (luận văn Chương 3, mục "PAR-SP-R").
//!
//! Nơi DUY NHẤT nhận đơn mới, và nơi duy nhất tiêu chí là lợi nhuận biên chứ không phải chi phí. Được gọi ở dòng 1 của
//! Algorithm 5 (khởi tạo), sau mỗi lần sửa chữa thành công (dòng 18) và ở cuối JCAR. Mỗi vòng tái thiết:
//! 1. liệt kê mọi ứng viên đơn lẻ (mọi đơn mới chưa nhận × mọi vị trí khả thi), `ΔP = v_i − ΔC`;
//! 2. dựng tập đơn neo `A(S)` (`build_anchor_set`) và với mỗi đơn neo lấy tối đa `K` đối tác gần nhất theo `ρ`
//!    (`build_restricted_pairs`); mỗi cặp được đánh giá chính xác trên mọi kế hoạch chèn chung `P_ij(S)`;
//! 3. đơn lẻ và cặp cạnh tranh bình đẳng; chọn theo khoá từ điển `(ΔP, V^keep, N^keep, −A, −|G|)` (`select_best`, `cmp_key`);
//! 4. dừng khi ứng viên tốt nhất có `ΔP ≤ ε_P`: khả thi chưa đủ, phải có lãi; ngược lại chèn nó (cặp chèn nguyên tử) và lập lại.
//!
//! Lợi nhuận đơn lẻ âm không loại một đơn khỏi cặp: hai đơn cùng hướng có thể cùng lỗ khi đi riêng nhưng có lãi khi chung chuyến.
//! Không dùng số ngẫu nhiên. `best_single_admission` cho JCAR dùng chung luật xếp hạng này.

use crate::common::dissim::Relatedness;
use crate::common::{Admission, VRPState};
use crate::config::AlgoParams;
use crate::insertion::{apply, apply_joint, feasible_positions, joint_positions, pair_compatible, JointPlan, Position};
use std::cmp::Ordering;
use std::collections::HashSet;

// -----------------------------------------------------------------------------
// Ứng viên: nhóm yêu cầu G_c (một đơn hoặc một cặp) cùng kế hoạch chèn ξ_c
// -----------------------------------------------------------------------------

/// `G_c` kèm kế hoạch chèn: một đơn và vị trí của nó, hoặc một cặp và kế hoạch chèn chung vào cùng một operation.
enum Group {
    Single(usize, Position),
    Pair(usize, usize, JointPlan),
}

impl Group {
    /// Các yêu cầu trong nhóm; `|G_c|` là độ dài.
    fn members(&self) -> Vec<usize> {
        match self {
            Group::Single(i, _) => vec![*i],
            Group::Pair(i, j, _) => vec![*i, *j],
        }
    }

    /// Chèn nhóm vào `state`; cặp được chèn nguyên tử (cả hai hoặc không đơn nào).
    fn apply(&self, state: &mut VRPState) -> bool {
        match self {
            Group::Single(i, p) => apply(state, *i, p),
            Group::Pair(i, j, plan) => apply_joint(state, plan, *i, *j),
        }
    }
}

/// Ứng viên `c = (G_c, ξ_c)` với lợi nhuận biên `ΔP_c = Σ_{G_c} v_i − ΔC_c`.
struct Candidate {
    group: Group,
    marginal_profit: f64,
}

// -----------------------------------------------------------------------------
// Bộ đếm rc6 (chỉ đọc, không đổi lựa chọn): cặp được đánh giá / được chèn và các lần chèn thử của PAR-S-EXP
// -----------------------------------------------------------------------------

/// Bộ đếm của PAR, cộng dồn theo luồng; `solve_epoch` lấy ra (và đặt lại) bằng `take_counters`.
#[derive(Debug, Clone, Copy, Default)]
pub struct ParCounters {
    /// Số cặp `(i, j)` được đánh giá chính xác (gọi `joint_positions`).
    pub pair_evals: usize,
    /// Số lần chèn một cặp (trong mọi lời giải trung gian).
    pub pair_insertions: usize,
    /// PAR-S-EXP: số lần chèn thử một đơn lỗ.
    pub exp_trials: usize,
    /// PAR-S-EXP: số lần chèn thử được giữ lại (tổng `P_h` tăng).
    pub exp_success: usize,
}

thread_local! {
    static COUNTERS: std::cell::Cell<ParCounters> = const { std::cell::Cell::new(ParCounters { pair_evals: 0, pair_insertions: 0, exp_trials: 0, exp_success: 0 }) };
}

fn bump(f: impl FnOnce(&mut ParCounters)) {
    COUNTERS.with(|c| {
        let mut v = c.get();
        f(&mut v);
        c.set(v);
    });
}

/// Lấy bộ đếm đã cộng dồn và đặt lại về 0.
pub fn take_counters() -> ParCounters {
    COUNTERS.with(|c| c.replace(ParCounters::default()))
}

// -----------------------------------------------------------------------------
// Điểm vào: PAR-SP-R, kèm PAR-S-EXP khi bật
// -----------------------------------------------------------------------------

/// Điểm vào của mọi nơi nhận đơn mới. `par_exp_trials = 0`: đúng `par_sp_r` (Algorithm 3).
///
/// rc6 PAR-S-EXP (`par_exp_trials = E > 0`), phỏng theo chính sách chèn đơn lỗ của Li et al. (2016): sau khi PAR-SP-R dừng
/// (không còn ứng viên có lãi), chèn thử lần lượt các đơn mới còn chèn được, đơn có lợi nhuận biên đơn lẻ tốt nhất trước (hoà
/// thì mã nhỏ), mỗi đơn vào vị trí tốt nhất của nó, rồi chạy lại PAR-SP-R trên bản sao. Chỉ giữ bản sao khi
/// `Σ v_i(đơn mới đã chèn) − C(S)` tăng vượt `ε_P`, tức lần chèn lỗ đã được các lần chèn sau bù lại; giữ được thì lặp lại từ đầu.
/// Tổng số lần chèn thử trong một lần gọi không quá `E`. Không bao giờ giữ một lời giải kém hơn chỉ vì đã chèn thử.
pub fn par(state: &mut VRPState, rel: &Relatedness, params: &AlgoParams) -> usize {
    let mut admitted = par_sp_r(state, rel, params);
    let mut trials_left = params.par_exp_trials;
    let gain = |st: &VRPState| st.admitted_new_value() - st.total_cost();
    'rounds: while trials_left > 0 {
        let mut ranked: Vec<(usize, Position, f64)> = Vec::new();
        for i in state.unassigned_new() {
            if crate::deadline::expired("par") {
                break 'rounds;
            }
            let value = state.requests[i].value;
            if let Some(p) = feasible_positions(state, i).into_iter().next() {
                let profit = value - p.delta_cost;
                ranked.push((i, p, profit));
            }
        }
        ranked.sort_by(|a, b| b.2.partial_cmp(&a.2).unwrap_or(Ordering::Equal).then_with(|| a.0.cmp(&b.0)));
        let base = gain(state);
        let mut kept = false;
        for (i, pos, _) in ranked {
            if trials_left == 0 || crate::deadline::expired("par") {
                break 'rounds;
            }
            trials_left -= 1;
            bump(|c| c.exp_trials += 1);
            let mut probe = state.clone();
            if !apply(&mut probe, i, &pos) {
                continue;
            }
            probe.admission[i] = Admission::Exploratory;
            let more = par_sp_r(&mut probe, rel, params);
            if more > 0 && gain(&probe) > base + params.eps_profit {
                *state = probe;
                admitted += 1 + more;
                bump(|c| c.exp_success += 1);
                kept = true;
                break;
            }
        }
        if !kept {
            break;
        }
    }
    admitted
}

// -----------------------------------------------------------------------------
// Vòng tái thiết chính: Algorithm 3
// -----------------------------------------------------------------------------

/// Lặp các vòng tái thiết cho tới khi không còn ứng viên có lãi; chỉ chèn yêu cầu trong `U^new(S)`. Trả số đơn đã nhận.
pub fn par_sp_r(state: &mut VRPState, rel: &Relatedness, params: &AlgoParams) -> usize {
    let mut admitted = 0;
    loop {
        // Dựng lại từ đầu mỗi vòng: một lần chèn làm dịch lịch, độ trễ cho phép và tải của mọi yêu cầu khác.
        let unassigned = state.unassigned_new();
        if unassigned.is_empty() {
            break;
        }
        // Dòng 3–4: mọi ứng viên đơn lẻ; ghi lại `ΔP^S_i` tốt nhất và `|P_i(S)|` của từng đơn cho bước chọn đơn neo.
        let mut candidates: Vec<Candidate> = Vec::new();
        let mut best_single: Vec<(usize, f64, usize)> = Vec::new();
        let mut pos_counts = vec![0usize; state.requests.len()];
        for &i in &unassigned {
            // A2: hết giờ thì dừng vòng tái thiết hiện tại; lời giải vẫn khả thi (chỉ chứa các ứng viên đã chèn trọn vẹn).
            if crate::deadline::expired("par") {
                return admitted;
            }
            let positions = feasible_positions(state, i);
            let value = state.requests[i].value;
            pos_counts[i] = positions.len();
            let mut best = f64::NEG_INFINITY;
            for p in positions {
                let profit = value - p.delta_cost;
                best = best.max(profit);
                candidates.push(Candidate { group: Group::Single(i, p), marginal_profit: profit });
            }
            best_single.push((i, best, pos_counts[i]));
        }
        // Dòng 5–14: ứng viên cặp, chỉ từ đơn neo và `K` đối tác gần nhất của nó; đánh giá chính xác, không xấp xỉ.
        let anchors = build_anchor_set(state, &best_single, params.n_anc);
        for (i, j) in build_restricted_pairs(state, rel, &anchors, params.k_related) {
            if crate::deadline::expired("par") {
                return admitted;
            }
            let value = state.requests[i].value + state.requests[j].value;
            bump(|c| c.pair_evals += 1);
            for plan in joint_positions(state, i, j) {
                candidates.push(Candidate { marginal_profit: value - plan.delta_cost, group: Group::Pair(i, j, plan) });
            }
        }
        // Dòng 18–24: chọn ứng viên tốt nhất và chèn. Ứng viên nào `apply` thất bại (kế hoạch đã cũ; không nên xảy ra) thì bị bỏ
        // và lấy ứng viên tốt kế tiếp, thay vì kết thúc PAR khi vẫn còn ứng viên có lãi.
        let applied = loop {
            let Some(best) = select_best(state, &candidates, &unassigned, &pos_counts, params) else { break None };
            let chosen = &candidates[best];
            // Dòng 21: khả thi chưa đủ, phải có lãi vượt `ε_P`. Đây là chỗ đơn mới bị từ chối.
            if chosen.marginal_profit <= params.eps_profit {
                break None;
            }
            if chosen.group.apply(state) {
                // Bộ đếm (không đổi lựa chọn): ghi cách đơn được nhận. Cặp "mở khả thi" khi ít nhất một đơn không có vị trí chèn riêng
                // khả thi; cặp "cộng hưởng kinh tế" khi cả hai chèn riêng khả thi nhưng đều lỗ; còn lại là cặp thường.
                let single_best = |i: usize| best_single.iter().find(|t| t.0 == i).map_or(f64::NEG_INFINITY, |t| t.1);
                match &chosen.group {
                    Group::Single(i, _) => state.admission[*i] = Admission::Single,
                    Group::Pair(i, j, _) => {
                        bump(|c| c.pair_insertions += 1);
                        let (bi, bj) = (single_best(*i), single_best(*j));
                        let tag = if bi == f64::NEG_INFINITY || bj == f64::NEG_INFINITY {
                            Admission::FeasibilityPair
                        } else if bi < 0.0 && bj < 0.0 {
                            Admission::NegativePair
                        } else {
                            Admission::Pair
                        };
                        (state.admission[*i], state.admission[*j]) = (tag, tag);
                    }
                }
                break Some(chosen.group.members().len());
            }
            debug_assert!(false, "PAR: ứng viên khả thi nhưng apply thất bại");
            candidates.swap_remove(best);
        };
        match applied {
            Some(n) => admitted += n,
            None => break,
        }
    }
    admitted
}

/// Lần nhận đơn lẻ tốt nhất theo luật PAR (khoá từ điển của `select_best`), bỏ qua các đơn trong `skip`; trả `(đơn, vị trí, ΔP)`.
/// JCAR xếp hạng các lần chèn đơn mới bằng hàm này, nên hai thủ tục dùng chung một luật. Không lọc theo `ΔP > 0`: phía gọi tự kiểm.
pub fn best_single_admission(state: &VRPState, params: &AlgoParams, skip: &HashSet<usize>) -> Option<(usize, Position, f64)> {
    let unassigned: Vec<usize> = state.unassigned_new().into_iter().filter(|i| !skip.contains(i)).collect();
    let mut candidates = Vec::new();
    let mut pos_counts = vec![0usize; state.requests.len()];
    for &i in &unassigned {
        if crate::deadline::expired("jcar") {
            return None;
        }
        let positions = feasible_positions(state, i);
        pos_counts[i] = positions.len();
        let value = state.requests[i].value;
        candidates.extend(positions.into_iter().map(|p| Candidate { marginal_profit: value - p.delta_cost, group: Group::Single(i, p) }));
    }
    let best = select_best(state, &candidates, &unassigned, &pos_counts, params)?;
    let Candidate { group: Group::Single(i, p), marginal_profit } = candidates.swap_remove(best) else { unreachable!() };
    Some((i, p, marginal_profit))
}

/// Nhóm B: một ứng viên nhận đơn mới cho bước chèn xen kẽ của JCAR (một đơn, hoặc một cặp khi bật B8).
pub struct AdmissionCandidate {
    group: Group,
    pub marginal_profit: f64,
    /// Cách nhận ghi vào `state.admission` khi chèn (đơn lẻ, hoặc loại cặp như ở PAR-SP-R).
    tag: Admission,
}

impl AdmissionCandidate {
    /// Các đơn trong nhóm.
    pub fn members(&self) -> Vec<usize> {
        self.group.members()
    }

    /// Chèn nhóm vào `state` (cặp chèn nguyên tử) và ghi cách nhận (`Single`, hoặc loại cặp theo `single_best`); `false` nếu thất bại.
    pub fn apply(&self, state: &mut VRPState) -> bool {
        if !self.group.apply(state) {
            return false;
        }
        for m in self.group.members() {
            state.admission[m] = self.tag;
        }
        true
    }
}

/// Nhóm B: tối đa `k` ứng viên nhận đơn mới theo đúng thứ tự PAR (khoá từ điển của `select_best`), mỗi ứng viên chứa các đơn
/// khác hẳn các ứng viên đứng trước; bỏ qua các đơn trong `skip`. `pairs = true` thì xét cả cặp (đơn neo × `K` đối tác) như PAR-SP-R.
/// Không lọc theo `ΔP > ε_P`: phía gọi tự kiểm. Với `k = 1`, `pairs = false`, ứng viên duy nhất trùng với `best_single_admission`.
pub fn ranked_admissions(state: &VRPState, rel: &Relatedness, params: &AlgoParams, skip: &HashSet<usize>, k: usize, pairs: bool) -> Vec<AdmissionCandidate> {
    let unassigned: Vec<usize> = state.unassigned_new().into_iter().filter(|i| !skip.contains(i)).collect();
    let mut candidates = Vec::new();
    let mut pos_counts = vec![0usize; state.requests.len()];
    let mut best_single: Vec<(usize, f64, usize)> = Vec::new();
    for &i in &unassigned {
        if crate::deadline::expired("jcar") {
            return Vec::new();
        }
        let positions = feasible_positions(state, i);
        pos_counts[i] = positions.len();
        let value = state.requests[i].value;
        let mut best = f64::NEG_INFINITY;
        for p in positions {
            let profit = value - p.delta_cost;
            best = best.max(profit);
            candidates.push(Candidate { marginal_profit: profit, group: Group::Single(i, p) });
        }
        best_single.push((i, best, pos_counts[i]));
    }
    if pairs {
        let anchors = build_anchor_set(state, &best_single, params.n_anc);
        let allowed: HashSet<usize> = unassigned.iter().copied().collect();
        for (i, j) in build_restricted_pairs(state, rel, &anchors, params.k_related) {
            if !allowed.contains(&i) || !allowed.contains(&j) {
                continue;
            }
            if crate::deadline::expired("jcar") {
                return Vec::new();
            }
            let value = state.requests[i].value + state.requests[j].value;
            for plan in joint_positions(state, i, j) {
                candidates.push(Candidate { marginal_profit: value - plan.delta_cost, group: Group::Pair(i, j, plan) });
            }
        }
    }
    let mut out = Vec::new();
    let mut remaining = unassigned.clone();
    while out.len() < k {
        let Some(best) = select_best(state, &candidates, &remaining, &pos_counts, params) else { break };
        let chosen = candidates.swap_remove(best);
        let members = chosen.group.members();
        candidates.retain(|c| c.group.members().iter().all(|m| !members.contains(m)));
        remaining.retain(|m| !members.contains(m));
        let single_best = |i: usize| best_single.iter().find(|t| t.0 == i).map_or(f64::NEG_INFINITY, |t| t.1);
        let tag = match &chosen.group {
            Group::Single(..) => Admission::Single,
            Group::Pair(i, j, _) => {
                let (bi, bj) = (single_best(*i), single_best(*j));
                if bi == f64::NEG_INFINITY || bj == f64::NEG_INFINITY {
                    Admission::FeasibilityPair
                } else if bi < 0.0 && bj < 0.0 {
                    Admission::NegativePair
                } else {
                    Admission::Pair
                }
            }
        };
        out.push(AdmissionCandidate { group: chosen.group, marginal_profit: chosen.marginal_profit, tag });
    }
    out
}

// -----------------------------------------------------------------------------
// Giới hạn cặp: tập đơn neo A(S) và tối đa K đối tác cho mỗi đơn neo
// -----------------------------------------------------------------------------

/// `A(S)`, `b = min{n_anc, |U^new|}` đơn neo: `⌈b/2⌉` đơn có `ΔP^S` đơn lẻ tốt nhất, rồi `⌊b/2⌋` đơn có `v_i` cao nhất trong phần còn lại.
/// Hoà thì ưu tiên đơn ít vị trí khả thi hơn, rồi mã nhỏ hơn. `ΔP^S` của đơn không có vị trí nào là `-∞`.
fn build_anchor_set(state: &VRPState, best_single: &[(usize, f64, usize)], n_anc: usize) -> Vec<usize> {
    let b = usize::min(n_anc, best_single.len());
    let first = b.div_ceil(2);
    let tie = |a: &(usize, f64, usize), b: &(usize, f64, usize)| a.2.cmp(&b.2).then_with(|| a.0.cmp(&b.0));
    let mut by_profit: Vec<&(usize, f64, usize)> = best_single.iter().collect();
    by_profit.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(Ordering::Equal).then_with(|| tie(a, b)));
    let mut anchors: Vec<usize> = by_profit.iter().take(first).map(|t| t.0).collect();
    let mut by_value: Vec<&(usize, f64, usize)> = best_single.iter().filter(|t| !anchors.contains(&t.0)).collect();
    by_value.sort_by(|a, b| state.requests[b.0].value.partial_cmp(&state.requests[a.0].value).unwrap_or(Ordering::Equal).then_with(|| tie(a, b)));
    anchors.extend(by_value.iter().take(b - first).map(|t| t.0));
    anchors
}

/// Với mỗi đơn neo, duyệt danh sách láng giềng theo `ρ` tăng dần và giữ `k` đối tác đầu tiên còn trong `U^new`, khác đơn neo và
/// tương thích (`pair_compatible`); trả các cặp không thứ tự, đã loại trùng (dòng 6–11 của Algorithm 3).
fn build_restricted_pairs(state: &VRPState, rel: &Relatedness, anchors: &[usize], k: usize) -> Vec<(usize, usize)> {
    let unassigned: HashSet<usize> = state.unassigned_new().into_iter().collect();
    let mut seen = HashSet::new();
    let mut out = Vec::new();
    for &a in anchors {
        let partners = rel.neighbours_of(a).iter().copied().filter(|&p| p != a && unassigned.contains(&p) && pair_compatible(state, a, p)).take(k);
        for p in partners {
            let key = (a.min(p), a.max(p));
            if seen.insert(key) {
                out.push(key);
            }
        }
    }
    out
}

// -----------------------------------------------------------------------------
// Chọn ứng viên: khoá từ điển của PAR, so ΔP với dung sai ε_P
// -----------------------------------------------------------------------------

/// `(ΔP_c, V^keep_c, N^keep_c, −A_c, −|G_c|)`.
type Key = (f64, f64, i64, i64, i64);

/// Chọn theo khoá từ điển `(ΔP_c, V^keep_c, N^keep_c, −A_c, −|G_c|)`, `ΔP_c` so với dung sai `ε_P`: các ứng viên có
/// `|ΔP_c − ΔP^max| ≤ ε_P` coi là hoà ở thành phần đầu, và chỉ chúng mới phải tính các thành phần `keep` tốn kém:
/// - `V^keep`: tổng giá trị các đơn mới khác vẫn còn chèn được sau khi chèn `c` (giữ lại nhiều giá trị cho các vòng sau);
/// - `N^keep`: tổng số vị trí khả thi còn lại của các đơn đó (giữ độ linh hoạt);
/// - `A_c`: tổng `|P_i(S)|` hiện tại của các đơn trong nhóm; tối đa `−A_c` nghĩa là ưu tiên nhóm khan hiếm lựa chọn;
/// - `−|G_c|`: hoà hết thì đơn lẻ trước cặp.
/// Không dùng số ngẫu nhiên. Trả `None` khi không có ứng viên.
fn select_best(state: &VRPState, candidates: &[Candidate], unassigned: &[usize], pos_counts: &[usize], params: &AlgoParams) -> Option<usize> {
    let max_profit = candidates.iter().map(|c| c.marginal_profit).fold(f64::NEG_INFINITY, f64::max);
    let contenders: Vec<usize> = (0..candidates.len()).filter(|&i| (candidates[i].marginal_profit - max_profit).abs() <= params.eps_profit).collect();
    if max_profit <= params.eps_profit || contenders.len() == 1 {
        return contenders.first().copied();
    }
    // Chèn thử từng ứng viên đang hoà vào bản sao `probe` để đo `V^keep`, `N^keep`.
    let mut best: Option<(usize, Key)> = None;
    let mut probe = state.clone();
    for idx in contenders {
        let cand = &candidates[idx];
        probe.reuse_from(state);
        if !cand.group.apply(&mut probe) {
            continue;
        }
        let members = cand.group.members();
        let (mut v_keep, mut n_keep) = (0.0, 0i64);
        for &j in unassigned.iter().filter(|j| !members.contains(j)) {
            let n = feasible_positions(&probe, j).len();
            if n > 0 {
                v_keep += probe.requests[j].value;
            }
            n_keep += n as i64;
        }
        let a_c: i64 = members.iter().map(|&i| pos_counts[i] as i64).sum();
        let key: Key = (cand.marginal_profit, v_keep, n_keep, -a_c, -(members.len() as i64));
        if best.as_ref().is_none_or(|(_, b)| cmp_key(&key, b) == Ordering::Greater) {
            best = Some((idx, key));
        }
    }
    // Mọi ứng viên dẫn đầu đều chèn thử thất bại: không còn gì để nhận, kết thúc vòng.
    best.map(|(idx, _)| idx)
}

/// Thứ tự từ điển có dung sai trên các ứng viên đang hoà: `ΔP_c` của chúng đều cách `ΔP^max` không quá `ε_P`, nên hoà ở
/// thành phần đầu và `V^keep`, `N^keep`, `−A_c`, `−|G_c|` quyết định; `ΔP_c` chính xác chỉ phá hoà khi mọi thành phần khác bằng nhau.
fn cmp_key(a: &Key, b: &Key) -> Ordering {
    a.1.partial_cmp(&b.1)
        .unwrap_or(Ordering::Equal)
        .then_with(|| a.2.cmp(&b.2))
        .then_with(|| a.3.cmp(&b.3))
        .then_with(|| a.4.cmp(&b.4))
        .then_with(|| a.0.partial_cmp(&b.0).unwrap_or(Ordering::Equal))
}

// Test: chỉ nhận đơn có lãi, nhận cặp mà từng đơn lẻ đều lỗ, cặp chèn nguyên tử, không đụng cam kết,
// `n_anc = 0` suy biến về PAR-S, và luật hoà theo `ε_P`.
#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::RawInput;
    use crate::epoch::RequestClass;

    fn params() -> AlgoParams {
        AlgoParams { n_anc: 8, k_related: 4, eps_profit: 1e-9, ..Default::default() }
    }

    fn state(rows: Vec<Vec<f64>>, truck_num: usize) -> VRPState {
        let input = RawInput { requests: rows, truck_vel: 1.0, truck_cap: 100.0, truck_num, close: Some(1e6), ..Default::default() };
        VRPState::new(&input, f64::INFINITY)
    }

    /// Hai khách gần nhau, xa kho: đi riêng thì mỗi đơn đều lỗ, đi chung thì có lãi.
    fn far_pair(truck_num: usize) -> VRPState {
        state(vec![vec![200.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 250.0, 0.0], vec![200.0, 5.0, 1.0, 0.0, 0.0, 0.0, 1e6, 250.0, 0.0]], truck_num)
    }

    fn run(st: &mut VRPState, p: &AlgoParams) -> usize {
        let rel = Relatedness::build(st);
        par_sp_r(st, &rel, p)
    }

    #[test]
    fn admits_profitable_requests_and_leaves_unprofitable_ones() {
        let mut st = state(vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 1000.0, 0.0], vec![100.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 5.0, 0.0]], 2);
        assert_eq!(run(&mut st, &params()), 1);
        assert!(st.unassigned_new().contains(&1));
        assert!(st.profit().net() > 0.0);
    }

    /// rc6 PAR-S-EXP: với `n_anc = 0` (PAR-S) cặp đi riêng đều lỗ bị bỏ; chèn thử một đơn lỗ rồi để PAR-S nhận đơn kia thì tổng có lãi.
    #[test]
    fn exploration_admits_what_par_s_misses() {
        let p0 = AlgoParams { n_anc: 0, ..params() };
        let mut st = far_pair(2);
        let rel = Relatedness::build(&st);
        assert_eq!(par(&mut st, &rel, &p0), 0);
        let _ = take_counters();
        let p1 = AlgoParams { par_exp_trials: 1, ..p0 };
        assert_eq!(par(&mut st, &rel, &p1), 2);
        assert!(st.profit().net() > 0.0);
        assert!((0..2).any(|i| st.admission[i] == Admission::Exploratory));
        let c = take_counters();
        assert_eq!((c.exp_trials, c.exp_success), (1, 1));
    }

    /// rc6 PAR-S-EXP: chèn thử không bù được thì bỏ, lời giải giữ nguyên; số lần thử không vượt ngân sách.
    #[test]
    fn exploration_never_keeps_a_worse_solution() {
        let mut st = state(vec![vec![300.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 10.0, 0.0], vec![-300.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 10.0, 0.0]], 2);
        let rel = Relatedness::build(&st);
        let _ = take_counters();
        let p = AlgoParams { n_anc: 0, par_exp_trials: 5, ..params() };
        assert_eq!(par(&mut st, &rel, &p), 0);
        assert_eq!(st.unassigned_new().len(), 2);
        assert!(st.trips().next().is_none());
        assert!(take_counters().exp_trials <= 5);
    }

    /// Lý do có ứng viên cặp: nhận một cặp mà từng đơn lẻ đều lỗ.
    #[test]
    fn admits_a_pair_that_is_unprofitable_as_two_singles() {
        let mut st = far_pair(2);
        for id in 0..2 {
            let best = feasible_positions(&st, id).iter().map(|p| st.requests[id].value - p.delta_cost).fold(f64::NEG_INFINITY, f64::max);
            assert!(best < 0.0, "đơn {} phải lỗ khi đi riêng", id);
        }
        assert_eq!(run(&mut st, &params()), 2);
        assert!(st.profit().net() > 0.0);
        assert!(st.truck_trips.iter().flatten().any(|t| t.stops.contains(&0) && t.stops.contains(&1)));
    }

    #[test]
    fn pair_admission_is_atomic() {
        let mut st = far_pair(1);
        run(&mut st, &params());
        let served: usize = st.truck_trips.iter().flatten().map(|t| t.stops.len()).sum();
        assert!(served == 0 || served == 2);
        assert!(st.has_unique_assignments());
    }

    /// A7: PAR không xét đơn chưa xuất hiện hay đã bị từ chối, dù chúng rất có lãi.
    #[test]
    fn par_ignores_unrevealed_and_rejected_requests() {
        let mut st = state((1..=3).map(|i| vec![10.0 * i as f64, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 1000.0, 0.0]).collect(), 2);
        st.class[0] = RequestClass::Unrevealed;
        st.class[1] = RequestClass::Rejected;
        assert_eq!(run(&mut st, &params()), 1);
        assert!(!st.is_served(0) && !st.is_served(1) && st.is_served(2));
    }

    /// A7: với ngưỡng `ε_P` lớn hơn lợi nhuận biên, PAR không nhận đơn (lợi nhuận phải vượt `ε_P` thật sự).
    #[test]
    fn par_requires_profit_above_the_tolerance() {
        let mut st = state(vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 25.0, 0.0]], 1);
        // chi phí chuyến mới = 20 (đi và về), lợi nhuận biên = 5
        assert_eq!(run(&mut st, &AlgoParams { eps_profit: 5.0, ..params() }), 0);
        assert_eq!(run(&mut st, &AlgoParams { eps_profit: 4.9, ..params() }), 1);
    }

    /// A7: lợi nhuận biên `v_i − ΔC` mà PAR dùng khớp với chênh lệch chi phí tính lại từ đầu sau khi chèn.
    #[test]
    fn marginal_cost_matches_the_recomputed_cost_difference() {
        let mut st = state((1..=5).map(|i| vec![7.0 * i as f64, (i % 2) as f64 * 9.0, 1.0, 0.0, 0.0, 0.0, 1e6, 1000.0, 0.0]).collect(), 2);
        st.current_time = 0.0;
        for id in 0..4 {
            let pos = feasible_positions(&st, id).into_iter().next().unwrap();
            assert!(crate::insertion::apply(&mut st, id, &pos));
        }
        for pos in feasible_positions(&st, 4) {
            let mut probe = st.clone();
            let before = probe.total_cost();
            assert!(crate::insertion::apply(&mut probe, 4, &pos));
            assert!((probe.total_cost() - before - pos.delta_cost).abs() < 1e-6, "ΔC {} khác chênh lệch thực {}", pos.delta_cost, probe.total_cost() - before);
        }
    }

    /// Nhóm B: với `k = 1`, không cặp, `ranked_admissions` trùng `best_single_admission`; với `k = 3` trả các đơn khác nhau theo
    /// thứ tự lợi nhuận biên không tăng.
    #[test]
    fn ranked_admissions_extends_best_single_admission() {
        let mut st = state((1..=5).map(|i| vec![15.0 * i as f64, 3.0 * i as f64, 1.0, 0.0, 0.0, 0.0, 1e6, 100.0 + 7.0 * i as f64, 0.0]).collect(), 1);
        st.current_time = 0.0;
        let rel = Relatedness::build(&st);
        let none = HashSet::new();
        let (i, _, p) = best_single_admission(&st, &params(), &none).unwrap();
        let one = ranked_admissions(&st, &rel, &params(), &none, 1, false);
        assert_eq!(one.len(), 1);
        assert_eq!((one[0].members(), one[0].marginal_profit), (vec![i], p));
        let three = ranked_admissions(&st, &rel, &params(), &none, 3, false);
        assert_eq!(three.len(), 3);
        let mut ids: Vec<usize> = three.iter().flat_map(|c| c.members()).collect();
        ids.dedup();
        assert_eq!(ids.len(), 3, "ba ứng viên phải là ba đơn khác nhau");
        assert!(three.windows(2).all(|w| w[0].marginal_profit >= w[1].marginal_profit - 1e-9));
        // bỏ qua đơn bị cấm
        let skip: HashSet<usize> = [i].into_iter().collect();
        assert!(ranked_admissions(&st, &rel, &params(), &skip, 5, false).iter().all(|c| !c.members().contains(&i)));
    }

    /// Nhóm B8: khi bật cặp, ứng viên tốt nhất là cặp mà từng đơn lẻ đều lỗ; chèn nó ghi nhận là cặp cộng hưởng kinh tế.
    #[test]
    fn ranked_admissions_with_pairs_offers_the_synergy_pair() {
        let st = far_pair(2);
        let rel = Relatedness::build(&st);
        let none = HashSet::new();
        assert!(ranked_admissions(&st, &rel, &params(), &none, 2, false).iter().all(|c| c.marginal_profit < 0.0));
        let with_pairs = ranked_admissions(&st, &rel, &params(), &none, 1, true);
        assert_eq!(with_pairs[0].members().len(), 2);
        assert!(with_pairs[0].marginal_profit > 0.0);
        let mut probe = st.clone();
        assert!(with_pairs[0].apply(&mut probe));
        assert_eq!(probe.admission[0], Admission::NegativePair);
        assert!(probe.is_served(0) && probe.is_served(1));
    }

    #[test]
    fn par_only_touches_new_requests() {
        let mut st = state((1..=3).map(|i| vec![10.0 * i as f64, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 1000.0, 0.0]).collect(), 2);
        st.class[0] = RequestClass::Flexible;
        run(&mut st, &params());
        assert!(st.unassigned_committed().contains(&0), "cam kết là việc của R_1/R_2/R_3");
    }

    /// `n_anc = 0` thì không có cặp nào: PAR suy biến về PAR-S.
    #[test]
    fn zero_anchors_degenerates_to_single_request_admission() {
        let mut st = far_pair(2);
        let p = AlgoParams { n_anc: 0, k_related: 0, eps_profit: 1e-9, ..Default::default() };
        assert_eq!(run(&mut st, &p), 0);
    }

    /// Trong phạm vi `ε_P`, lợi nhuận biên coi là hoà: giữ lại nhiều giá trị chèn được hơn thắng một `ΔP_c` lớn hơn 1e-9.
    #[test]
    fn marginal_profits_within_tolerance_tie_and_secondary_terms_decide() {
        let keeps_more: Key = (100.0, 50.0, 3, -2, -1);
        let slightly_richer: Key = (100.0 + 1e-9, 40.0, 9, 0, -1);
        assert_eq!(cmp_key(&keeps_more, &slightly_richer), Ordering::Greater);
        let single: Key = (100.0, 50.0, 3, -2, -1);
        let pair: Key = (100.0, 50.0, 3, -2, -2);
        assert_eq!(cmp_key(&single, &pair), Ordering::Greater, "hoà hết thì ưu tiên chèn đơn");
    }
}
