// Created by Nguyễn Tùng Dương on 10/08/2026.
//! Cải thiện cục bộ có giới hạn (`LocalImprove`, Problem.pdf §2.8; luận văn Chương 3, mục "Cải thiện cục bộ có giới hạn").
//!
//! Chạy trên mọi ứng viên hoàn chỉnh của cả hai nhánh trong `solve_epoch`, tối đa `max_passes` lượt, mỗi lượt gồm:
//! - relocate (trong cùng operation, sang operation khác, đổi phương thức): gỡ một yêu cầu và chèn lại vào chỗ rẻ nhất;
//! - swap (trong cùng operation, giữa hai operation, đổi phương thức): đổi chỗ hai yêu cầu;
//! - merge: hợp nhất hai operation tương lai cùng phương thức; operation rỗng bị xoá khi `reconcile`.
//!
//! Tập đơn đã nhận cố định trong pha này, nên tăng `P_h` tương đương giảm chi phí: chỉ nhận nước đi làm tổng chi phí giảm chặt.
//! Chỉ đụng yêu cầu trong `Q(S)` (New đã chèn tạm hoặc Flexible), không bao giờ đụng `E_h`, chuyến drone đã cất cánh hay phần dư.
//! Không dùng số ngẫu nhiên.

use crate::common::{Trip, VRPState, VehicleType};
use crate::insertion::{apply, feasible_positions};
use std::collections::HashSet;

// -----------------------------------------------------------------------------
// Hàm phụ: vị trí của yêu cầu, nút trước/sau, quãng đường và chi phí tiết kiệm
// -----------------------------------------------------------------------------

/// Vị trí hiện tại của một yêu cầu: loại xe, chỉ số xe, chỉ số chuyến, vị trí trong dãy điểm dừng.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Slot {
    v: VehicleType,
    v_idx: usize,
    t_idx: usize,
    pos: usize,
}

/// Nút ngay trước `pos` (`start_node` khi `pos = 0`: kho, hoặc nút biên `v` của phần dư). Nút của yêu cầu `i` là `i + 1`.
fn prev_node(trip: &Trip, pos: usize) -> usize {
    if pos == 0 {
        trip.start_node
    } else {
        trip.stops[pos - 1] + 1
    }
}

/// Nút ngay sau `pos` (kho với điểm dừng cuối).
fn next_node(trip: &Trip, pos: usize) -> usize {
    if pos + 1 == trip.stops.len() {
        0
    } else {
        trip.stops[pos + 1] + 1
    }
}

/// Quãng đường `start_node → stops → kho`, cùng quy ước với `Trip::eval` (không cộng chặng về nếu chuyến không về kho).
fn path_dist(state: &VRPState, trip: &Trip, stops: &[usize]) -> f64 {
    let d = &state.dist_matrix;
    let Some(&first) = stops.first() else {
        return if trip.returns_to_depot { d[trip.start_node][0] } else { 0.0 };
    };
    let mut total = d[trip.start_node][first + 1];
    for w in stops.windows(2) {
        total += d[w[0] + 1][w[1] + 1];
    }
    if trip.returns_to_depot {
        total += d[stops[stops.len() - 1] + 1][0];
    }
    total
}

/// Vị trí của mọi yêu cầu nằm trong phần còn sửa được (theo `first_modifiable_pos`); yêu cầu khác là `None`.
fn locate_all(state: &VRPState) -> Vec<Option<Slot>> {
    let now = state.current_time;
    let mut slots = vec![None; state.requests.len()];
    for (v, v_idx, trips) in state.vehicles() {
        for (t_idx, trip) in trips.iter().enumerate() {
            let Some(from) = trip.first_modifiable_pos(now) else { continue };
            for (pos, &r) in trip.stops.iter().enumerate().skip(from) {
                slots[r] = Some(Slot { v, v_idx, t_idx, pos });
            }
        }
    }
    slots
}

/// Chi phí tiết kiệm được khi gỡ yêu cầu tại `slot`: `c^m [d(p,i) + d(i,n) − d(p,n)]`.
fn removal_saving(state: &VRPState, req_id: usize, slot: &Slot) -> f64 {
    let trip = &state.lane(slot.v, slot.v_idx)[slot.t_idx];
    let d = &state.dist_matrix;
    let (p, n, i) = (prev_node(trip, slot.pos), next_node(trip, slot.pos), req_id + 1);
    state.mode(slot.v).cost_coeff * (d[p][i] + d[i][n] - d[p][n])
}

/// Các yêu cầu di chuyển được (`Q(S)`), tăng dần theo mã để thứ tự duyệt tất định.
fn movable_requests(state: &VRPState) -> Vec<usize> {
    let mut out = state.removable_requests();
    out.sort_unstable();
    out.dedup();
    out
}

// -----------------------------------------------------------------------------
// Điểm vào: tối đa max_passes lượt relocate → swap → merge
// -----------------------------------------------------------------------------

/// Chạy relocate, swap, merge tối đa `max_passes` lượt; dừng sớm khi một lượt không cải thiện gì. Toán tử `|` (không ngắt sớm)
/// bảo đảm cả ba nước đi đều chạy trong mỗi lượt. Trả `true` nếu có ít nhất một cải thiện.
pub fn local_improve(state: &mut VRPState, max_passes: usize) -> bool {
    let mut improved_any = false;
    for _ in 0..max_passes {
        if crate::deadline::expired("local_search") {
            break;
        }
        let improved = relocate_pass(state) | swap_pass(state) | merge_pass(state);
        if !improved {
            break;
        }
        improved_any = true;
    }
    improved_any
}

// -----------------------------------------------------------------------------
// Relocate và swap: di chuyển một yêu cầu, hoặc đổi chỗ hai yêu cầu
// -----------------------------------------------------------------------------

/// Relocate: gỡ từng yêu cầu và chèn lại vào vị trí rẻ nhất của nó (bất kỳ chuyến, xe hay phương thức nào) nếu tổng chi phí giảm.
/// Lọc nhanh bằng `delta_cost < saving` trước, rồi mới kiểm lại tổng chi phí thật trên bản sao `probe`.
fn relocate_pass(state: &mut VRPState) -> bool {
    let mut improved = false;
    let mut probe = state.clone();
    let mut slots = locate_all(state);
    for req_id in movable_requests(state) {
        // A2: dừng sau nước đi vừa áp dụng (lời giải luôn hoàn chỉnh giữa hai nước đi).
        if crate::deadline::expired("local_search") {
            break;
        }
        let Some(slot) = slots[req_id] else { continue };
        let saving = removal_saving(state, req_id, &slot);
        probe.reuse_from(state);
        if !probe.detach(&HashSet::from([req_id])) {
            continue;
        }
        let Some(best) = feasible_positions(&probe, req_id).into_iter().next() else { continue };
        if best.delta_cost < saving - 1e-9 && apply(&mut probe, req_id, &best) && probe.is_complete() && probe.total_cost() < state.total_cost() - 1e-9 {
            std::mem::swap(state, &mut probe);
            slots = locate_all(state);
            improved = true;
        }
    }
    improved
}

/// Chênh lệch chi phí khi đổi chỗ `a` và `b`: `O(1)` nếu hai yêu cầu ở hai operation khác nhau; tính lại cả operation nếu cùng
/// một operation (các cung có thể chồng nhau khi hai vị trí kề nhau).
fn swap_delta_cost(state: &VRPState, a: usize, sa: &Slot, b: usize, sb: &Slot) -> f64 {
    let d = &state.dist_matrix;
    let ta = &state.lane(sa.v, sa.v_idx)[sa.t_idx];
    if (sa.v, sa.v_idx, sa.t_idx) == (sb.v, sb.v_idx, sb.t_idx) {
        let mut stops = ta.stops.clone();
        stops.swap(sa.pos, sb.pos);
        return state.mode(sa.v).cost_coeff * (path_dist(state, ta, &stops) - ta.total_dist);
    }
    let tb = &state.lane(sb.v, sb.v_idx)[sb.t_idx];
    let (pa, na) = (prev_node(ta, sa.pos), next_node(ta, sa.pos));
    let (pb, nb) = (prev_node(tb, sb.pos), next_node(tb, sb.pos));
    let delta_a = d[pa][b + 1] + d[b + 1][na] - d[pa][a + 1] - d[a + 1][na];
    let delta_b = d[pb][a + 1] + d[a + 1][nb] - d[pb][b + 1] - d[b + 1][nb];
    state.mode(sa.v).cost_coeff * delta_a + state.mode(sb.v).cost_coeff * delta_b
}

/// Swap: đổi chỗ hai yêu cầu khi cả hai phương thức đều phục vụ được chúng và chi phí giảm. Bắt được những nước đi relocate bỏ lỡ
/// khi các chuyến đã đầy tải. `reconcile_vehicle_trips` không nguyên tử nên làn xe được sao lưu và khôi phục khi thất bại.
fn swap_pass(state: &mut VRPState) -> bool {
    let movable = movable_requests(state);
    let mut slots = locate_all(state);
    let mut improved = false;
    for i in 0..movable.len() {
        if crate::deadline::expired("local_search") {
            break;
        }
        for j in i + 1..movable.len() {
            let (a, b) = (movable[i], movable[j]);
            let (Some(sa), Some(sb)) = (slots[a], slots[b]) else { continue };
            if (sb.v == VehicleType::Drone && !state.requests[a].can_drone) || (sa.v == VehicleType::Drone && !state.requests[b].can_drone) {
                continue;
            }
            // rc6: chính sách cam kết.
            if !(state.vehicle_allowed(a, sb.v, sb.v_idx) && state.vehicle_allowed(b, sa.v, sa.v_idx)) {
                continue;
            }
            if swap_delta_cost(state, a, &sa, b, &sb) >= -1e-9 {
                continue;
            }
            let before = state.total_cost();
            let same_vehicle = (sa.v, sa.v_idx) == (sb.v, sb.v_idx);
            let backup_a = state.lane(sa.v, sa.v_idx).clone();
            let backup_b = (!same_vehicle).then(|| state.lane(sb.v, sb.v_idx).clone());
            for (slot, req) in [(sa, b), (sb, a)] {
                let trip = &mut state.lane_mut(slot.v, slot.v_idx)[slot.t_idx];
                trip.stops[slot.pos] = req;
            }
            let ok = state.reconcile_vehicle_trips(sa.v, sa.v_idx) && (same_vehicle || state.reconcile_vehicle_trips(sb.v, sb.v_idx));
            if ok && state.total_cost() < before - 1e-9 {
                improved = true;
                slots[a] = Some(sb);
                slots[b] = Some(sa);
            } else {
                *state.lane_mut(sa.v, sa.v_idx) = backup_a;
                if let Some(bk) = backup_b {
                    *state.lane_mut(sb.v, sb.v_idx) = bk;
                }
            }
        }
    }
    improved
}

// -----------------------------------------------------------------------------
// Merge: hợp nhất hai operation tương lai cùng phương thức
// -----------------------------------------------------------------------------

/// Merge: dồn hai operation chưa xuất phát, bắt đầu từ kho, cùng phương thức (cùng xe hoặc hai xe khác nhau) vào chỗ của một trong
/// hai, thử cả hai thứ tự nối, khi tổng chi phí giảm; lặp tới khi không còn cặp nào hợp nhất được.
fn merge_pass(state: &mut VRPState) -> bool {
    let now = state.current_time;
    let mut improved_any = false;
    'restart: loop {
        for v in [VehicleType::Truck, VehicleType::Drone] {
            let mergeable = |x: &Trip| !x.has_departed(now) && !x.is_residual() && !x.stops.is_empty();
            let ops: Vec<(usize, usize)> = (0..state.fleet(v).len())
                .flat_map(|k| (0..state.lane(v, k).len()).map(move |t| (k, t)))
                .filter(|&(k, t)| mergeable(&state.lane(v, k)[t]))
                .collect();
            for x in 0..ops.len() {
                if crate::deadline::expired("local_search") {
                    return improved_any;
                }
                for y in x + 1..ops.len() {
                    for (keep, drop) in [(ops[x], ops[y]), (ops[y], ops[x])] {
                        if try_merge(state, v, keep, drop) {
                            improved_any = true;
                            continue 'restart; // chỉ số chuyến đã dịch: quét lại từ đầu
                        }
                    }
                }
            }
        }
        return improved_any;
    }
}

/// Chuyển các yêu cầu của operation `drop` vào operation `keep` (thử cả hai thứ tự), giờ rời kho là giờ sớm hơn của hai chuyến;
/// chỉ giữ nếu chi phí giảm, ngược lại khôi phục cả hai làn xe.
fn try_merge(state: &mut VRPState, v: VehicleType, keep: (usize, usize), drop: (usize, usize)) -> bool {
    let (a, b) = (&state.lane(v, keep.0)[keep.1], &state.lane(v, drop.0)[drop.1]);
    // rc6: mọi yêu cầu của `drop` chuyển sang xe `keep.0`; chính sách cam kết phải cho phép.
    if keep.0 != drop.0 && !b.stops.iter().all(|&r| state.vehicle_allowed(r, v, keep.0)) {
        return false;
    }
    let orders = [[a.stops.clone(), b.stops.clone()].concat(), [b.stops.clone(), a.stops.clone()].concat()];
    let depart = f64::min(a.depart_time, b.depart_time);
    let before = state.total_cost();
    let backup = (state.lane(v, keep.0).clone(), state.lane(v, drop.0).clone());
    for stops in orders {
        state.lane_mut(v, keep.0)[keep.1].stops = stops;
        state.lane_mut(v, keep.0)[keep.1].depart_time = depart;
        state.lane_mut(v, drop.0)[drop.1].stops.clear(); // chuyến rỗng bị `reconcile` xoá
        let ok = state.reconcile_vehicle_trips(v, keep.0) && (keep.0 == drop.0 || state.reconcile_vehicle_trips(v, drop.0));
        if ok && state.total_cost() < before - 1e-9 {
            return true;
        }
        *state.lane_mut(v, keep.0) = backup.0.clone();
        *state.lane_mut(v, drop.0) = backup.1.clone();
    }
    false
}

// Test: relocate, swap (cả đổi phương thức, tôn trọng khả năng drone, trong cùng operation), merge (cùng xe, khác xe,
// không đụng phần dư), và lời giải đã tốt thì giữ nguyên.
#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::{RawInput, Trip};

    fn state(rows: Vec<Vec<f64>>, truck_num: usize, drone_num: usize, cap: f64) -> VRPState {
        let input = RawInput {
            requests: rows,
            truck_vel: 1.0,
            drone_vel: 1.0,
            truck_cap: cap,
            drone_cap: cap,
            drone_lim: f64::INFINITY,
            truck_num,
            drone_num,
            close: Some(1e6),
            ..Default::default()
        };
        VRPState::new(&input, f64::INFINITY)
    }

    fn row(x: f64, drone: bool, value: f64) -> Vec<f64> {
        vec![x, 0.0, 1.0, if drone { 1.0 } else { 0.0 }, 0.0, 0.0, 1e6, value, 0.0]
    }

    fn served_count(st: &VRPState) -> usize {
        st.trips().map(|t| t.stops.len()).sum()
    }

    #[test]
    fn relocate_moves_a_misplaced_request_to_a_cheaper_trip() {
        let mut st = state(vec![row(10.0, false, 100.0), row(12.0, false, 100.0), row(500.0, false, 100.0), row(502.0, false, 100.0)], 2, 0, 100.0);
        st.truck_trips[0] = vec![Trip::new(vec![0, 3], 0.0)];
        st.truck_trips[1] = vec![Trip::new(vec![1, 2], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        let before = st.total_cost();
        assert!(local_improve(&mut st, 8));
        assert!(st.total_cost() < before);
        assert!(st.has_unique_assignments() && st.validate_global());
        assert_eq!(served_count(&st), 4);
    }

    /// rc6: biến mọi yêu cầu đang được xếp thành cam kết Flexible với phương tiện được gán là xe hiện tại.
    fn commit_all(st: &mut VRPState, policy: crate::config::CommitmentPolicy) {
        st.policy = policy;
        st.home = st.assignment();
        for i in 0..st.requests.len() {
            if st.home[i].is_some() {
                st.class[i] = crate::epoch::RequestClass::Flexible;
            }
        }
    }

    /// rc6 Vehicle-fixed: relocate, swap, merge không chuyển cam kết sang xe khác; mọi đơn vẫn ở xe được gán.
    #[test]
    fn vehicle_fixed_keeps_every_commitment_on_its_vehicle() {
        let mut st = state(vec![row(10.0, false, 100.0), row(12.0, false, 100.0), row(500.0, false, 100.0), row(502.0, false, 100.0)], 2, 0, 100.0);
        st.truck_trips[0] = vec![Trip::new(vec![0, 3], 0.0)];
        st.truck_trips[1] = vec![Trip::new(vec![1, 2], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        commit_all(&mut st, crate::config::CommitmentPolicy::VehicleFixed);
        let home = st.home.clone();
        local_improve(&mut st, 8);
        assert_eq!(st.assignment(), home);
        assert!(st.validate_global() && served_count(&st) == 4);
    }

    /// rc6 Mode-fixed: vẫn được chuyển cam kết giữa hai xe tải (cùng ca với test relocate ở trên, chi phí giảm).
    #[test]
    fn mode_fixed_still_moves_commitments_between_trucks() {
        let mut st = state(vec![row(10.0, false, 100.0), row(12.0, false, 100.0), row(500.0, false, 100.0), row(502.0, false, 100.0)], 2, 0, 100.0);
        st.truck_trips[0] = vec![Trip::new(vec![0, 3], 0.0)];
        st.truck_trips[1] = vec![Trip::new(vec![1, 2], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        commit_all(&mut st, crate::config::CommitmentPolicy::ModeFixed);
        let before = st.total_cost();
        assert!(local_improve(&mut st, 8));
        assert!(st.total_cost() < before && st.validate_global());
    }

    /// rc6 Mode-fixed: swap đổi phương thức (ca dưới đây với Fully-flexible thì đổi được) bị chặn.
    #[test]
    fn mode_fixed_blocks_the_cross_mode_swap() {
        let mut st = state(vec![row(10.0, true, 100.0), row(500.0, true, 100.0)], 1, 1, 1.0);
        st.truck_trips[0] = vec![Trip::new(vec![1], 0.0)];
        st.drone_trips[0] = vec![Trip::new(vec![0], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        let mut flexible = st.clone();
        commit_all(&mut flexible, crate::config::CommitmentPolicy::Flexible);
        assert!(swap_pass(&mut flexible));
        commit_all(&mut st, crate::config::CommitmentPolicy::ModeFixed);
        assert!(!swap_pass(&mut st));
        assert!(!local_improve(&mut st, 8));
    }

    /// rc6: chính sách chỉ lọc vị trí của cam kết; đơn mới (chưa có phương tiện được gán) vẫn được xếp vào mọi xe.
    #[test]
    fn policy_filters_positions_of_commitments_only() {
        let mut st = state(vec![row(10.0, true, 100.0), row(20.0, true, 100.0)], 2, 2, 100.0);
        st.truck_trips[0] = vec![Trip::new(vec![0], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved = [1].into_iter().collect();
        commit_all(&mut st, crate::config::CommitmentPolicy::VehicleFixed);
        let new_vehicles: HashSet<(VehicleType, usize)> = feasible_positions(&st, 1).iter().map(|p| (p.mode, p.vehicle_idx)).collect();
        assert_eq!(new_vehicles.len(), 4);
        assert!(st.detach(&HashSet::from([0])));
        assert!(feasible_positions(&st, 0).iter().all(|p| (p.mode, p.vehicle_idx) == (VehicleType::Truck, 0)));
        st.policy = crate::config::CommitmentPolicy::ModeFixed;
        let modes: HashSet<VehicleType> = feasible_positions(&st, 0).iter().map(|p| p.mode).collect();
        assert_eq!(modes, HashSet::from([VehicleType::Truck]));
        assert!(feasible_positions(&st, 0).iter().any(|p| p.vehicle_idx == 1));
    }

    /// Cả hai chuyến đều đầy nên relocate bế tắc; swap chuyển đơn xa sang drone rẻ hơn.
    #[test]
    fn cross_mode_swap_moves_the_long_haul_request_to_the_cheaper_vehicle() {
        let mut st = state(vec![row(10.0, true, 100.0), row(500.0, true, 100.0)], 1, 1, 1.0);
        st.truck_trips[0] = vec![Trip::new(vec![1], 0.0)];
        st.drone_trips[0] = vec![Trip::new(vec![0], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        let before = st.total_cost();
        assert!(swap_pass(&mut st));
        assert!(st.total_cost() < before - 1e-9);
        assert!(st.drone_trips[0].iter().any(|t| t.stops.contains(&1)));
        assert!(st.validate_global());
    }

    #[test]
    fn swap_respects_mode_eligibility_even_when_the_move_would_be_cheaper() {
        let mut st = state(vec![row(500.0, false, 100.0), row(10.0, true, 100.0)], 1, 1, 1.0);
        st.truck_trips[0] = vec![Trip::new(vec![0], 0.0)];
        st.drone_trips[0] = vec![Trip::new(vec![1], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        let slots = locate_all(&st);
        assert!(swap_delta_cost(&st, 0, &slots[0].unwrap(), 1, &slots[1].unwrap()) < -1e-9, "nước đi bị cấm phải thực sự rẻ hơn");
        local_improve(&mut st, 4);
        assert!(!st.drone_trips[0].iter().any(|t| t.stops.contains(&0)));
        assert!(st.validate_global());
    }

    #[test]
    fn intra_operation_swap_repairs_a_reversed_visit_order() {
        let mut st = state(vec![row(10.0, false, 100.0), row(200.0, false, 100.0), row(210.0, false, 100.0)], 1, 0, 100.0);
        st.truck_trips[0] = vec![Trip::new(vec![1, 0, 2], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        let before = st.total_cost();
        assert!(local_improve(&mut st, 6));
        assert!(st.total_cost() < before - 1e-9);
        assert!(st.validate_global());
        assert_eq!(served_count(&st), 3);
    }

    #[test]
    fn merge_combines_two_future_trips_of_the_same_vehicle() {
        let mut st = state(vec![row(100.0, false, 500.0), row(110.0, false, 500.0)], 1, 0, 100.0);
        st.truck_trips[0] = vec![Trip::new(vec![0], 0.0), Trip::new(vec![1], 1000.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        let before = st.total_cost();
        assert!(merge_pass(&mut st));
        assert_eq!(st.truck_trips[0].len(), 1);
        assert!(st.total_cost() < before - 1e-9);
        assert!(st.validate_global());
    }

    /// Hai chuyến một khách trên hai xe tải, hai khách sát nhau: một chuyến là đủ.
    #[test]
    fn merge_combines_future_trips_of_different_vehicles() {
        let mut st = state(vec![row(100.0, false, 500.0), row(105.0, false, 500.0)], 2, 0, 100.0);
        st.truck_trips[0] = vec![Trip::new(vec![0], 0.0)];
        st.truck_trips[1] = vec![Trip::new(vec![1], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        let before = st.total_cost();
        assert!(merge_pass(&mut st));
        assert_eq!(st.trips().count(), 1);
        assert!(st.total_cost() < before - 1e-9);
        assert!(st.validate_global() && st.has_unique_assignments());
    }

    /// Phần dư không được hợp nhất: nút xuất phát `v` của nó là dữ liệu cố định.
    #[test]
    fn merge_never_touches_a_residual_operation() {
        let mut st = state(vec![row(100.0, false, 500.0), row(110.0, false, 500.0)], 1, 0, 100.0);
        let mut residual = Trip::new(vec![0], 0.0);
        residual.start_node = 2;
        st.truck_trips[0] = vec![residual, Trip::new(vec![1], 1000.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        merge_pass(&mut st);
        assert_eq!(st.truck_trips[0].len(), 2);
        assert!(st.truck_trips[0][0].is_residual());
    }

    #[test]
    fn already_good_solution_is_left_untouched() {
        let mut st = state(vec![row(10.0, false, 100.0), row(12.0, false, 100.0)], 1, 0, 100.0);
        st.truck_trips[0] = vec![Trip::new(vec![0, 1], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.clear();
        let before = st.total_cost();
        local_improve(&mut st, 4);
        assert!((st.total_cost() - before).abs() < 1e-9);
    }
}
