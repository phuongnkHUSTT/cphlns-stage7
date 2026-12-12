// Created by Nguyễn Tùng Dương on 10/08/2026.
//! Ba toán tử phá huỷ của nhánh chuẩn (Algorithm 5, dòng 16; luận văn Chương 3, mục "Ba toán tử phá huỷ").
//!
//! - `D1` (`d1_random_removal`): gỡ ngẫu nhiên đúng `q̂` yêu cầu trong `Q(S)`; đa dạng hoá rẻ, không định hướng.
//! - `D2` (`d2_guided_removal`): gỡ đúng `q̂` yêu cầu theo ba bảng xếp hạng kinh tế và độ tương đồng `ρ`.
//! - `D3` (`d3_operation_removal`): gỡ nguyên các operation tương lai cho tới khi đủ `q̂` yêu cầu (có thể vượt).
//!
//! Cả ba dùng chung một cỡ phá huỷ `q̂(S) = ⌈γ·|Q(S)|⌉` (`removal_target`), chỉ gỡ yêu cầu điều chỉnh được (New hoặc
//! Flexible, không bao giờ Locked) và không đụng `E_h`. `D1`, `D2` thuộc tầng cấp yêu cầu (tập `B`), `D3` thuộc tầng
//! cấp operation. Sau phá huỷ, yêu cầu bị gỡ nằm trong `unserved`: cam kết thành `U^com`, đơn mới thành `U^new`.

use crate::common::dissim::Relatedness;
use crate::common::{Rng, VRPState, VehicleType};
use crate::epoch::RequestClass;
use std::cmp::Ordering;
use std::collections::HashSet;

// -----------------------------------------------------------------------------
// Cỡ phá huỷ: q̂(S) dùng chung cho cả ba toán tử
// -----------------------------------------------------------------------------

/// `q̂(S) = ⌈γ·|Q(S)|⌉`; bằng 0 khi không còn gì gỡ được (điều kiện dừng ở dòng 12 của Algorithm 5).
pub fn removal_target(state: &VRPState, gamma: f64) -> usize {
    match state.removable_requests().len() {
        0 => 0,
        q => (gamma * q as f64).ceil() as usize,
    }
}

/// Thứ tự tăng dần theo điểm, hoà thì theo mã yêu cầu: sắp xếp tất định, không phụ thuộc thứ tự duyệt.
fn by_value_then_id(a: &(usize, f64), b: &(usize, f64)) -> Ordering {
    a.1.partial_cmp(&b.1).unwrap_or(Ordering::Equal).then_with(|| a.0.cmp(&b.0))
}

// -----------------------------------------------------------------------------
// D1 và D2: hai toán tử cấp yêu cầu, gỡ đúng q̂ yêu cầu lẻ
// -----------------------------------------------------------------------------

/// `D1`: gỡ đúng `target` yêu cầu, rút đều không hoàn lại từ `Q(S)`.
/// Sắp xếp `pool` trước khi xáo để kết quả chỉ phụ thuộc seed, không phụ thuộc thứ tự liệt kê.
pub fn d1_random_removal(state: &mut VRPState, rng: &mut Rng, target: usize) -> bool {
    let mut pool = state.removable_requests();
    if pool.is_empty() || target == 0 {
        return false;
    }
    pool.sort_unstable();
    rng.shuffle(&mut pool);
    state.detach(&pool.into_iter().take(target).collect())
}

/// `(id, gain_i, save_j)` cho mọi yêu cầu trong `Q(S)`, tính trên lời giải gốc `S` và giữ cố định suốt một lần gọi `D2`.
/// `save` là chi phí tiết kiệm được khi gỡ `x` khỏi vị trí giữa `p` và `n`, tính chính xác trong `O(1)`:
/// `c^m·(d(p,x) + d(x,n) − d(p,n))`; `gain = v_x − save` là lợi nhuận biên của `x` tại chỗ hiện tại.
/// Nút trước của điểm dừng đầu phần dư là nút biên `v` (`start_node`), không phải kho.
pub(crate) fn economic_scores(state: &VRPState) -> Vec<(usize, f64, f64)> {
    let now = state.current_time;
    let d = &state.dist_matrix;
    let mut out = Vec::new();
    for (v, _, trips) in state.vehicles() {
        let coeff = state.mode(v).cost_coeff;
        for trip in trips {
            let Some(from) = trip.first_modifiable_pos(now) else { continue };
            for pos in from..trip.stops.len() {
                let id = trip.stops[pos];
                if !state.class[id].is_removable() {
                    continue;
                }
                let prev = if pos == 0 { trip.start_node } else { trip.stops[pos - 1] + 1 };
                let next = if pos + 1 == trip.stops.len() { 0 } else { trip.stops[pos + 1] + 1 };
                let saved = coeff * (d[prev][id + 1] + d[id + 1][next] - d[prev][next]);
                out.push((id, state.requests[id].value - saved, saved));
            }
        }
    }
    out
}

/// `D2`: mỗi bước chọn đều một bảng xếp hạng khác rỗng trong ba bảng, rồi chọn đều một yêu cầu trong `min{q̂, n_c}` phần tử đầu:
/// - đơn mới theo `gain` tăng dần (đơn mới mang lại ít lãi nhất);
/// - cam kết Flexible theo `save` giảm dần (cam kết tốn kém nhất);
/// - mọi yêu cầu điều chỉnh được theo `ρ` tới tập đã gỡ, tăng dần (gần các yêu cầu vừa gỡ nhất; chỉ có từ bước thứ hai).
pub fn d2_guided_removal(state: &mut VRPState, rng: &mut Rng, rel: &Relatedness, target: usize) -> bool {
    if target == 0 {
        return false;
    }
    let scores = economic_scores(state);
    if scores.is_empty() {
        return false;
    }
    let mut by_gain: Vec<(usize, f64)> = scores.iter().filter(|s| state.class[s.0] == RequestClass::New).map(|s| (s.0, s.1)).collect();
    by_gain.sort_by(by_value_then_id);
    let mut by_save: Vec<(usize, f64)> = scores.iter().filter(|s| state.class[s.0] == RequestClass::Flexible).map(|s| (s.0, s.2)).collect();
    by_save.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(Ordering::Equal).then_with(|| a.0.cmp(&b.0)));
    let all: Vec<usize> = scores.iter().map(|s| s.0).collect();

    // Mỗi bước: lập lại ba bảng sau khi loại các yêu cầu đã gỡ, chọn bảng, chọn yêu cầu (hai lần rút số ngẫu nhiên).
    let mut removed: Vec<usize> = Vec::new();
    let mut removed_set: HashSet<usize> = HashSet::new();
    while removed.len() < target {
        let rank_gain: Vec<usize> = by_gain.iter().map(|s| s.0).filter(|id| !removed_set.contains(id)).collect();
        let rank_save: Vec<usize> = by_save.iter().map(|s| s.0).filter(|id| !removed_set.contains(id)).collect();
        let mut rank_related = Vec::new();
        if !removed.is_empty() {
            let mut scored: Vec<(usize, f64)> =
                all.iter().copied().filter(|id| !removed_set.contains(id)).map(|id| (id, rel.rho_to_set(id, &removed))).collect();
            scored.sort_by(by_value_then_id);
            rank_related = scored.into_iter().map(|s| s.0).collect();
        }
        let tables: Vec<&Vec<usize>> = [&rank_gain, &rank_save, &rank_related].into_iter().filter(|t| !t.is_empty()).collect();
        if tables.is_empty() {
            break;
        }
        let chosen = tables[rng.randint(tables.len())];
        let picked = chosen[rng.randint(usize::min(target, chosen.len()))];
        removed.push(picked);
        removed_set.insert(picked);
    }
    state.detach(&removed_set)
}

// -----------------------------------------------------------------------------
// D3: toán tử cấp operation, gỡ nguyên operation tương lai
// -----------------------------------------------------------------------------

/// `O_3(S)`: các operation chưa xuất phát, bắt đầu từ kho (không tính phần dư), khác rỗng và không chứa yêu cầu Locked.
/// Phần tử trả về: `(loại xe, chỉ số xe, chỉ số chuyến, số yêu cầu)`.
fn eligible_operations(state: &VRPState) -> Vec<(VehicleType, usize, usize, usize)> {
    let now = state.current_time;
    let mut out = Vec::new();
    for (v, v_idx, trips) in state.vehicles() {
        for (t_idx, trip) in trips.iter().enumerate() {
            if trip.has_departed(now) || trip.stops.is_empty() || trip.is_residual() {
                continue;
            }
            if trip.stops.iter().all(|&r| state.class[r].is_removable()) {
                out.push((v, v_idx, t_idx, trip.stops.len()));
            }
        }
    }
    out
}

/// `O_3(S) ≠ ∅`: còn ít nhất một operation để `D3` gỡ (dòng 13 và 32 của Algorithm 5).
pub fn d3_applicable(state: &VRPState) -> bool {
    !eligible_operations(state).is_empty()
}

/// `D3`: gỡ nguyên operation cho tới khi đủ `target` yêu cầu. Mỗi bước, trong các operation đủ lớn để đạt mục tiêu, chọn
/// operation vượt ít nhất; không có thì chọn operation lớn nhất; hoà thì chọn ngẫu nhiên. Số yêu cầu gỡ được có thể vượt `target`.
pub fn d3_operation_removal(state: &mut VRPState, rng: &mut Rng, target: usize) -> bool {
    if target == 0 {
        return false;
    }
    let mut ops = eligible_operations(state);
    if ops.is_empty() {
        return false;
    }
    let mut ids: HashSet<usize> = HashSet::new();
    let mut removed = 0;
    while removed < target && !ops.is_empty() {
        let remaining = target - removed;
        let big = ops.iter().filter(|o| o.3 >= remaining).map(|o| o.3 - remaining).min();
        let candidates: Vec<usize> = match big {
            Some(m) => (0..ops.len()).filter(|&i| ops[i].3 >= remaining && ops[i].3 - remaining == m).collect(),
            None => {
                let max = ops.iter().map(|o| o.3).max().unwrap();
                (0..ops.len()).filter(|&i| ops[i].3 == max).collect()
            }
        };
        let (v, v_idx, t_idx, count) = ops.swap_remove(candidates[rng.randint(candidates.len())]);
        ids.extend(&state.lane(v, v_idx)[t_idx].stops);
        removed += count;
    }
    state.detach(&ids)
}

// Test: cỡ phá huỷ, D1/D2 gỡ đúng số lượng và không gỡ Locked, điểm kinh tế của phần dư tính từ nút biên, D3 gỡ nguyên operation.
#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::{RawInput, Trip};

    fn state(n: usize) -> VRPState {
        let input = RawInput {
            requests: (1..=n).map(|i| vec![10.0 * i as f64, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 100.0, 0.0]).collect(),
            truck_vel: 1.0,
            truck_cap: 1000.0,
            truck_num: 2,
            close: Some(1e6),
            ..Default::default()
        };
        VRPState::new(&input, f64::INFINITY)
    }

    fn with_one_trip(n: usize) -> VRPState {
        let mut st = state(n);
        st.truck_trips[0] = vec![Trip::new((0..n).collect(), 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        st
    }

    fn with_two_trips() -> VRPState {
        let mut st = state(6);
        st.truck_trips[0] = vec![Trip::new(vec![0, 1, 2], 0.0)];
        st.truck_trips[1] = vec![Trip::new(vec![3, 4, 5], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        st
    }

    #[test]
    fn removal_target_is_ceiling_of_gamma_times_removable() {
        let st = with_one_trip(10);
        assert_eq!(removal_target(&st, 0.10), 1);
        assert_eq!(removal_target(&st, 0.15), 2);
        assert_eq!(removal_target(&st, 1.00), 10);
    }

    #[test]
    fn removal_target_is_zero_when_nothing_is_removable() {
        assert_eq!(removal_target(&state(5), 0.5), 0);
    }

    #[test]
    fn d1_removes_exactly_the_target_number_of_requests() {
        let mut st = with_one_trip(10);
        assert!(d1_random_removal(&mut st, &mut Rng::new(7), 3));
        assert_eq!(st.unserved.len(), 3);
        assert_eq!(st.removable_requests().len(), 7);
    }

    #[test]
    fn d1_never_removes_a_locked_request() {
        let mut st = with_one_trip(6);
        st.class[0] = RequestClass::Locked;
        d1_random_removal(&mut st, &mut Rng::new(11), 6);
        assert!(!st.unserved.contains(&0));
    }

    #[test]
    fn d2_removes_the_target_number_from_the_removable_set() {
        let mut st = with_one_trip(10);
        let rel = Relatedness::build(&st);
        assert!(d2_guided_removal(&mut st, &mut Rng::new(3), &rel, 4));
        assert_eq!(st.unserved.len(), 4);
        assert!(st.unserved.iter().all(|&id| st.class[id].is_removable()));
    }

    /// Điểm của điểm dừng đầu phần dư tính từ nút biên `v`, không phải từ kho.
    #[test]
    fn economic_scores_start_from_the_boundary_node_of_a_residual() {
        // Đặt khách 1 lệch trục để `save` tính từ kho và từ `v` khác nhau.
        let mut rows: Vec<Vec<f64>> = (1..=3).map(|i| vec![10.0 * i as f64, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 100.0, 0.0]).collect();
        rows[1][1] = 15.0;
        let mut st =
            VRPState::new(&RawInput { requests: rows, truck_vel: 1.0, truck_cap: 1000.0, truck_num: 2, close: Some(1e6), ..Default::default() }, f64::INFINITY);
        let mut residual = Trip::new(vec![1, 2], 0.0);
        residual.start_node = 1; // nút biên = khách 0 (x = 10)
        st.truck_trips[0] = vec![residual];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        let d = &st.dist_matrix;
        let expected = d[1][2] + d[2][3] - d[1][3];
        let (_, _, save) = economic_scores(&st).into_iter().find(|s| s.0 == 1).unwrap();
        assert!((save - expected).abs() < 1e-9, "save = {}, mong đợi {}", save, expected);
    }

    #[test]
    fn d3_removes_whole_operations_and_may_overshoot_the_target() {
        let mut st = with_two_trips();
        assert!(d3_operation_removal(&mut st, &mut Rng::new(5), 1));
        assert_eq!(st.unserved.len(), 3);
        assert_eq!(st.truck_trips.iter().map(|t| t.len()).sum::<usize>(), 1);
    }

    #[test]
    fn d3_skips_operations_containing_a_locked_request() {
        let mut st = with_two_trips();
        st.class[1] = RequestClass::Locked;
        let ops = eligible_operations(&st);
        assert_eq!(ops.len(), 1);
        assert_eq!(ops[0].1, 1);
        assert!(d3_operation_removal(&mut st, &mut Rng::new(9), 2));
        assert!(!st.unserved.contains(&1));
    }

    #[test]
    fn d3_is_inapplicable_when_no_future_operation_exists() {
        assert!(!d3_applicable(&state(3)));
    }
}
