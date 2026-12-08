// Created by Nguyễn Tùng Dương on 10/08/2026.
//! Ba luật sửa chữa bắt buộc của nhánh chuẩn (Algorithm 5, dòng 16; luận văn Chương 3, mục "Ba luật sửa chữa bắt buộc").
//!
//! Sau phá huỷ, mọi cam kết bị gỡ (`U^com(S̄)`) phải được chèn lại: câu hỏi chỉ là chèn ở đâu, không phải có chèn hay không.
//! Giá trị của cam kết đã được tính lúc nhận nên tiêu chí là chi phí. Ba luật chỉ khác nhau ở việc chọn cam kết nào chèn trước:
//! - `R1` (`Cheapest`): cam kết có chi phí chèn rẻ nhất;
//! - `R2` (`Regret2`): ưu tiên cam kết chỉ còn một vị trí, ngược lại regret-2 lớn nhất;
//! - `R3` (`MinAlternative`): cam kết có ít vị trí khả thi nhất, hoà thì ngẫu nhiên.
//!
//! Sửa chữa được phép thất bại (khi đó con trỏ `(d, r)` tiến một nấc) và không bao giờ nhận đơn mới: đơn mới là việc của PAR-SP-R.

use crate::common::{Rng, VRPState};
use crate::insertion::{apply, feasible_positions, Position};

// -----------------------------------------------------------------------------
// Kiểu dữ liệu: kết quả sửa chữa, luật sửa chữa và ứng viên chèn
// -----------------------------------------------------------------------------

/// Kết quả của một lần sửa chữa.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RepairOutcome {
    /// Mọi cam kết đã được chèn lại: lời giải hoàn chỉnh.
    Complete,
    /// Một cam kết không còn vị trí khả thi nào; bỏ ứng viên này.
    Failed,
    /// A2: hết giờ giữa chừng; lời giải còn dở dang, bỏ ứng viên này.
    TimedOut,
}

/// Luật chọn thứ tự chèn: `R1`, `R2`, `R3` theo đúng thứ tự con trỏ `r = 1, 2, 3` trong `solve_epoch`.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RepairRule {
    Cheapest,
    Regret2,
    MinAlternative,
}

/// Một cam kết chưa được chèn: chi phí chèn rẻ nhất `ΔC^(1)`, rẻ nhì `ΔC^(2)` (`INFINITY` nếu chỉ có một vị trí),
/// số vị trí khả thi `|P_i|` và vị trí rẻ nhất.
struct Candidate {
    req_id: usize,
    best_cost: f64,
    second_cost: f64,
    num_positions: usize,
    best_position: Position,
}

// -----------------------------------------------------------------------------
// Sửa chữa: chèn lần lượt từng cam kết cho tới khi U^com rỗng
// -----------------------------------------------------------------------------

/// Chèn lại toàn bộ `U^com(S̄)`. Mỗi vòng: liệt kê lại vị trí khả thi của mọi cam kết còn chờ (một lần chèn làm thay đổi lịch
/// của các vị trí khác), chọn một cam kết theo `rule`, chèn nó vào vị trí rẻ nhất của nó. Cam kết nào không còn vị trí thì thất bại ngay.
pub fn repair(state: &mut VRPState, rng: &mut Rng, rule: RepairRule) -> RepairOutcome {
    loop {
        let pending = state.unassigned_committed();
        if pending.is_empty() {
            return RepairOutcome::Complete;
        }
        let mut candidates = Vec::with_capacity(pending.len());
        for req_id in pending {
            if crate::deadline::expired("repair") {
                return RepairOutcome::TimedOut;
            }
            let mut positions = feasible_positions(state, req_id);
            if positions.is_empty() {
                return RepairOutcome::Failed;
            }
            candidates.push(Candidate {
                req_id,
                best_cost: positions[0].delta_cost,
                second_cost: positions.get(1).map_or(f64::INFINITY, |p| p.delta_cost),
                num_positions: positions.len(),
                best_position: positions.swap_remove(0),
            });
        }
        let pick = match rule {
            RepairRule::Cheapest => select_cheapest(&candidates),
            RepairRule::Regret2 => select_regret2(&candidates, rng),
            RepairRule::MinAlternative => select_min_alternative(&candidates, rng),
        };
        let chosen = &candidates[pick];
        if !apply(state, chosen.req_id, &chosen.best_position) {
            return RepairOutcome::Failed;
        }
    }
}

// -----------------------------------------------------------------------------
// Ba luật chọn: R1, R2, R3
// -----------------------------------------------------------------------------

/// `argmax` theo `key` (dung sai `1e-12`); hoà thì lấy `req_id` nhỏ hơn để kết quả tất định.
fn argmax_by(candidates: &[Candidate], key: impl Fn(&Candidate) -> f64) -> usize {
    let mut best = 0;
    for i in 1..candidates.len() {
        let (k, kb) = (key(&candidates[i]), key(&candidates[best]));
        if k > kb + 1e-12 || ((k - kb).abs() <= 1e-12 && candidates[i].req_id < candidates[best].req_id) {
            best = i;
        }
    }
    best
}

/// `R1`: `argmin ΔC^(1)`, cam kết chèn rẻ nhất trước.
fn select_cheapest(candidates: &[Candidate]) -> usize {
    argmax_by(candidates, |c| -c.best_cost)
}

/// `R2`: nếu có cam kết chỉ còn một vị trí thì chọn đều một trong số đó (chèn trước khi vị trí ấy mất);
/// ngược lại `argmax [ΔC^(2) − ΔC^(1)]`, cam kết sẽ thiệt nhiều nhất nếu mất vị trí rẻ nhất.
fn select_regret2(candidates: &[Candidate], rng: &mut Rng) -> usize {
    let critical: Vec<usize> = (0..candidates.len()).filter(|&i| candidates[i].num_positions == 1).collect();
    if !critical.is_empty() {
        return critical[rng.randint(critical.len())];
    }
    argmax_by(candidates, |c| c.second_cost - c.best_cost)
}

/// `R3`: `argmin |P_i(S̄)|`, cam kết ít lựa chọn nhất trước; hoà thì chọn đều ngẫu nhiên (đặc tả: không phá hoà bằng regret).
fn select_min_alternative(candidates: &[Candidate], rng: &mut Rng) -> usize {
    let min = candidates.iter().map(|c| c.num_positions).min().unwrap();
    let tied: Vec<usize> = (0..candidates.len()).filter(|&i| candidates[i].num_positions == min).collect();
    tied[rng.randint(tied.len())]
}

// Test: mọi luật chèn lại đủ cam kết, thất bại đúng khi hết chỗ, bỏ qua đơn mới, R2 ưu tiên cam kết một vị trí, không phục vụ trùng.
#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::{RawInput, Trip};
    use crate::epoch::RequestClass;

    fn committed_state(n: usize, truck_num: usize, cap: f64) -> VRPState {
        let input = RawInput {
            requests: (1..=n).map(|i| vec![10.0 * i as f64, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 100.0, 0.0]).collect(),
            truck_vel: 1.0,
            truck_cap: cap,
            truck_num,
            close: Some(1e6),
            ..Default::default()
        };
        let mut st = VRPState::new(&input, f64::INFINITY);
        st.class.iter_mut().for_each(|c| *c = RequestClass::Flexible);
        st
    }

    fn run(st: &mut VRPState, seed: u32, rule: RepairRule) -> RepairOutcome {
        repair(st, &mut Rng::new(seed), rule)
    }

    #[test]
    fn every_rule_restores_all_commitments() {
        for rule in [RepairRule::Cheapest, RepairRule::Regret2, RepairRule::MinAlternative] {
            let mut st = committed_state(6, 2, 1000.0);
            assert_eq!(run(&mut st, 42, rule), RepairOutcome::Complete);
            assert!(st.is_complete());
            assert!(st.validate_global(), "{:?}", rule);
        }
    }

    /// Cam kết không còn chỗ thì phải báo thất bại, không được trả một lời giải giả.
    #[test]
    fn repair_fails_when_a_commitment_has_no_feasible_position() {
        let input = RawInput {
            requests: vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 15.0, 100.0, 0.0], vec![20.0, 0.0, 1.0, 0.0, 0.0, 0.0, 15.0, 100.0, 0.0]],
            truck_vel: 1.0,
            truck_cap: 1.0,
            truck_num: 1,
            close: Some(40.0),
            ..Default::default()
        };
        let mut st = VRPState::new(&input, f64::INFINITY);
        st.class.iter_mut().for_each(|c| *c = RequestClass::Flexible);
        assert_eq!(run(&mut st, 1, RepairRule::Cheapest), RepairOutcome::Failed);
    }

    #[test]
    fn repair_ignores_unassigned_new_requests() {
        let mut st = committed_state(4, 2, 1000.0);
        st.class[2] = RequestClass::New;
        st.class[3] = RequestClass::New;
        assert_eq!(run(&mut st, 8, RepairRule::Cheapest), RepairOutcome::Complete);
        assert!(st.unassigned_committed().is_empty());
        assert_eq!(st.unassigned_new(), vec![2, 3]);
    }

    #[test]
    fn regret2_prioritises_a_request_with_a_single_feasible_position() {
        let mut st = committed_state(3, 1, 1000.0);
        st.truck_trips[0] = vec![Trip::new(vec![0], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.remove(&0);
        assert_eq!(run(&mut st, 2, RepairRule::Regret2), RepairOutcome::Complete);
        assert!(st.is_complete());
    }

    #[test]
    fn repair_never_serves_a_request_twice() {
        let mut st = committed_state(8, 3, 1000.0);
        assert_eq!(run(&mut st, 99, RepairRule::MinAlternative), RepairOutcome::Complete);
        assert!(st.has_unique_assignments());
    }
}
