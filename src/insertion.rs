// Created by Nguyễn Tùng Dương on 10/08/2026.
//! Liệt kê vị trí chèn khả thi và ghi một nước chèn vào lời giải.
//!
//! - `feasible_positions` = `P_i(S)`: mọi vị trí khả thi cho một yêu cầu, sắp theo `ΔC` tăng dần.
//! - `joint_positions` = `P_ij(S)`: mọi kế hoạch chèn cả cặp `{i, j}` vào cùng một operation (có sẵn hoặc mới).
//! - `apply` / `apply_joint`: ghi một vị trí vào lời giải một cách nguyên tử (thất bại thì trạng thái không đổi).
//!
//! Mỗi vị trí thuộc một trong bốn loại (luận văn Chương 3, mục "Ba luật sửa chữa bắt buộc"): chèn vào phần dư của
//! xe tải đang chạy, chèn vào một operation tương lai, tạo chuyến xe tải mới, tạo chuyến drone mới. Một vị trí chỉ
//! được giữ khi cả làn xe vẫn khả thi sau khi lan truyền độ trễ sang các chuyến sau.
//!
//! Người dùng: sửa chữa R1–R3 (`cphlns::repair`), PAR-SP-R (`cphlns::par`), JCAR (`cphlns::jcar`) và tìm kiếm
//! cục bộ (`cphlns::localsearch`). Vị trí luôn được liệt kê lại, không lưu đệm, vì `trip_idx` là chỉ số chứ không
//! phải định danh (mustread/guide.md, mục 8, bẫy 6).

use crate::common::{check_downstream_feasibility, earliest_next_departure, Ctx, Trip, VRPState, VehicleType};

// -----------------------------------------------------------------------------
// Kiểu dữ liệu: một vị trí chèn đơn lẻ và một kế hoạch chèn cặp
// -----------------------------------------------------------------------------

/// Một vị trí chèn khả thi: phương thức, xe, operation, chỗ trong dãy điểm dừng, giờ khởi hành và chi phí tăng thêm.
#[derive(Debug, Clone)]
pub struct Position {
    pub mode: VehicleType,
    pub vehicle_idx: usize,
    /// `≥ 0`: chèn vào operation có sẵn tại chỉ số này; `< 0`: tạo operation mới tại chỗ `-(trip_idx + 1)` của làn.
    pub trip_idx: isize,
    /// Chỗ chèn trong dãy điểm dừng (trước `stops[seq_pos]`); với operation mới thì bằng chỗ trong làn.
    pub seq_pos: usize,
    /// Giờ khởi hành lúc liệt kê; có thể đã cũ khi `apply` chạy, nên `commit` kẹp lại theo giờ về của chuyến trước.
    pub dep: f64,
    /// `ΔC_{i,p} = c^m · Δquãng đường`, khoá xếp hạng của mọi luật chèn.
    pub delta_cost: f64,
}

/// Một kế hoạch chèn cặp `ξ ∈ P_ij(S)`: lưu nguyên dãy điểm dừng sau khi chèn cả hai yêu cầu.
/// `trip_idx` theo cùng quy ước với `Position`; `dep` là giờ khởi hành thực sau khi lập lịch.
#[derive(Debug, Clone)]
pub struct JointPlan {
    pub mode: VehicleType,
    pub vehicle_idx: usize,
    pub trip_idx: isize,
    pub stops: Vec<usize>,
    pub dep: f64,
    pub delta_cost: f64,
}

// -----------------------------------------------------------------------------
// Mở operation: chỗ nào trên một làn xe còn nhận thêm khách, và khởi hành lúc nào
// -----------------------------------------------------------------------------

/// Chỗ `t_pos` (trước `trips[t_pos]`) nằm giữa phần đã thực thi và phần dư của xe tải đang chạy, tức xe đang trên đường.
/// Kiểm bằng cấu trúc: phần dư có `depart_time > now`, nên chỉ kiểm thời gian sẽ bỏ sót chỗ này.
fn gap_is_on_the_road(trips: &[Trip], t_pos: usize) -> bool {
    (t_pos > 0 && !trips[t_pos - 1].returns_to_depot) || trips.get(t_pos).is_some_and(|t| t.is_residual())
}

/// Chỗ chèn đầu tiên và giờ khởi hành của `trips[t_idx]`; `None` nếu chuyến không nhận thêm khách (đã về kho, thuộc `E_h`,
/// chưa lập lịch, hoặc quá tải với `extra_load`).
fn open_operation(trips: &[Trip], t_idx: usize, now: f64, c: &Ctx, extra_load: f64, release: f64) -> Option<(usize, f64)> {
    let trip = &trips[t_idx];
    if trip.return_time <= now {
        return None;
    }
    // Cùng vị từ biên `E_h` với mọi toán tử; chuyến đã khởi hành là cố định.
    let min_pos = trip.first_modifiable_pos(now)?;
    if (trip.arrival_times.is_empty() && !trip.stops.is_empty()) || trip.total_load + extra_load > c.mode.cap + 1e-9 {
        return None;
    }
    let prev_ret = if t_idx > 0 { trips[t_idx - 1].return_time } else { 0.0 };
    let dep = if trip.is_residual() {
        // Giờ rời `v` là thừa kế; không bị `t^rel` của đơn được chèn đẩy lùi.
        f64::max(trip.depart_time, trip.start_time)
    } else {
        // Chuyến tương lai: không sớm hơn `t_h`, `t^rel` của đơn chèn và giờ về chuyến trước cộng `δ^m`.
        f64::max(f64::max(now, release), earliest_next_departure(prev_ret, c.mode.turnaround))
    };
    Some((min_pos, dep))
}

/// Giờ khởi hành của một operation mới đặt ở chỗ `t_pos`; `None` nếu chỗ đó đã qua (chuyến sau đã khởi hành)
/// hoặc xe không ở kho (đang chạy giữa phần đã thực thi và phần dư).
fn open_gap(trips: &[Trip], t_pos: usize, now: f64, turnaround: f64, release: f64) -> Option<f64> {
    let next_dep = trips.get(t_pos).map_or(f64::INFINITY, |t| t.depart_time);
    if next_dep <= now || gap_is_on_the_road(trips, t_pos) {
        return None;
    }
    let prev_ret = if t_pos > 0 { trips[t_pos - 1].return_time } else { 0.0 };
    Some(f64::max(f64::max(now, release), earliest_next_departure(prev_ret, turnaround)))
}

// -----------------------------------------------------------------------------
// P_i(S): liệt kê mọi vị trí khả thi cho một yêu cầu
// -----------------------------------------------------------------------------

/// Mọi vị trí của `req_id` trên một xe: chèn vào operation có sẵn, hoặc tạo operation mới ở một chỗ trong làn.
/// Không lưu đệm theo xe (đã bỏ ở d948f43): `trip_idx` là chỉ số danh sách mà `reconcile_vehicle_trips` làm dịch
/// khi xoá chuyến rỗng, từng làm rơi cam kết. Muốn lưu đệm phải có định danh chuyến ổn định.
fn lane_positions(state: &VRPState, req_id: usize, mode: VehicleType, v_idx: usize, c: &Ctx) -> Vec<Position> {
    let (req, now, trips) = (&state.requests[req_id], state.current_time, &state.fleet(mode)[v_idx]);
    let mut out = Vec::new();
    // Loại 1: chèn vào operation có sẵn, thử mọi chỗ từ biên `E_h` tới cuối; giữ nếu chuyến và các chuyến sau còn khả thi.
    for (t_idx, trip) in trips.iter().enumerate() {
        let Some((min_pos, dep)) = open_operation(trips, t_idx, now, c, req.demand, req.request_time) else { continue };
        out.extend((min_pos..=trip.stops.len()).filter_map(|seq_pos| {
            let (delta_dist, ret, _) = trip.check_insertion(req_id, seq_pos, dep, c)?;
            check_downstream_feasibility(trips, t_idx + 1, ret, c)?;
            Some(Position { mode, vehicle_idx: v_idx, trip_idx: t_idx as isize, seq_pos, dep, delta_cost: c.mode.cost_coeff * delta_dist })
        }));
    }
    // Loại 2: operation mới `0 → i → 0` ở mỗi chỗ trống của làn (trước, giữa hoặc sau các chuyến có sẵn).
    for t_pos in 0..=trips.len() {
        let Some(dep) = open_gap(trips, t_pos, now, c.mode.turnaround, req.request_time) else { continue };
        let Some((delta_dist, ret, _)) = Trip::new(Vec::new(), dep).check_insertion(req_id, 0, dep, c) else { continue };
        if check_downstream_feasibility(trips, t_pos, ret, c).is_none() {
            continue;
        }
        out.push(Position { mode, vehicle_idx: v_idx, trip_idx: -(1 + t_pos as isize), seq_pos: t_pos, dep, delta_cost: c.mode.cost_coeff * delta_dist });
    }
    out
}

/// `P_i(S)`: mọi vị trí khả thi của `req_id` trên mọi xe của mọi phương thức đủ điều kiện, sắp theo `delta_cost` tăng dần.
/// Hoà thì xếp theo (phương thức, xe, operation, chỗ) để thứ tự tất định.
pub fn feasible_positions(state: &VRPState, req_id: usize) -> Vec<Position> {
    let req = &state.requests[req_id];
    let mut out = Vec::new();
    let modes: &[VehicleType] = if req.can_drone { &[VehicleType::Truck, VehicleType::Drone] } else { &[VehicleType::Truck] };

    for &mode in modes {
        let c = state.ctx(mode);
        if req.demand > c.mode.cap + 1e-9 {
            continue;
        }
        // Riêng chuyến khứ hồi drone tới khách này đã vượt `L^D`: không có vị trí nào, bỏ qua sớm.
        if mode == VehicleType::Drone && 2.0 * state.dist_matrix[0][req_id + 1] / c.mode.vel + req.service_dur > c.mode.duration_lim + 1e-9 {
            continue;
        }
        for v_idx in 0..state.fleet(mode).len() {
            // rc6: chính sách cam kết (Mode-fixed / Vehicle-fixed) loại các xe cam kết không được chuyển sang.
            if !state.vehicle_allowed(req_id, mode, v_idx) {
                continue;
            }
            out.append(&mut lane_positions(state, req_id, mode, v_idx, &c));
        }
    }
    out.sort_by(|a, b| {
        a.delta_cost
            .partial_cmp(&b.delta_cost)
            .unwrap_or(std::cmp::Ordering::Equal)
            .then_with(|| (a.mode as usize).cmp(&(b.mode as usize)))
            .then_with(|| a.vehicle_idx.cmp(&b.vehicle_idx))
            .then_with(|| a.trip_idx.cmp(&b.trip_idx))
            .then_with(|| a.seq_pos.cmp(&b.seq_pos))
    });
    out
}

// -----------------------------------------------------------------------------
// P_ij(S): liệt kê mọi kế hoạch chèn một cặp yêu cầu vào cùng một operation
// -----------------------------------------------------------------------------

/// Cặp tương thích: có một phương thức chung `m` mà cả hai đủ điều kiện và `q_i + q_j ≤ Q^m`.
pub fn pair_compatible(state: &VRPState, i: usize, j: usize) -> bool {
    let (ri, rj) = (&state.requests[i], &state.requests[j]);
    let q = ri.demand + rj.demand;
    q <= state.truck.cap + 1e-9 || (ri.can_drone && rj.can_drone && q <= state.drone.cap + 1e-9)
}

/// Dãy điểm dừng sau khi đặt `x` tại chỗ `p` rồi `y` tại chỗ `q` của `base` (`p ≤ q`, chỉ số theo `base` gốc).
fn splice(base: &[usize], x: usize, y: usize, p: usize, q: usize) -> Vec<usize> {
    let mut seq = Vec::with_capacity(base.len() + 2);
    seq.extend_from_slice(&base[..p]);
    seq.push(x);
    seq.extend_from_slice(&base[p..q]);
    seq.push(y);
    seq.extend_from_slice(&base[q..]);
    seq
}

/// Quãng đường tăng thêm chính xác, `O(1)`, khi chèn `x` tại `p` và `y` tại `q`; `p == q` nghĩa là `x, y` liền nhau.
/// Dùng để lọc trước khi lập lịch; `start_node ≠ 0` với phần dư của xe tải đang chạy.
fn joint_delta_dist(dist: &[Vec<f64>], base: &[usize], start_node: usize, x: usize, y: usize, p: usize, q: usize) -> f64 {
    let prev_of = |k: usize| if k == 0 { start_node } else { base[k - 1] + 1 };
    let at_of = |k: usize| if k == base.len() { 0 } else { base[k] + 1 };
    let (a, b) = (prev_of(p), at_of(p));
    if p == q {
        dist[a][x + 1] + dist[x + 1][y + 1] + dist[y + 1][b] - dist[a][b]
    } else {
        let (cc, e) = (prev_of(q), at_of(q));
        (dist[a][x + 1] + dist[x + 1][b] - dist[a][b]) + (dist[cc][y + 1] + dist[y + 1][e] - dist[cc][e])
    }
}

/// `P_ij(S)`: mọi kế hoạch chèn khả thi cho `{i, j}`, cả hai vào cùng một operation có sẵn hoặc một operation mới.
/// Kế hoạch có `c^m · Δd > v_i + v_j` chắc chắn lỗ nên bị loại trước khi lập lịch (lọc rẻ trước, kiểm đắt sau).
/// Giờ khởi hành không sớm hơn `t^rel` muộn hơn của hai đơn.
pub fn joint_positions(state: &VRPState, i: usize, j: usize) -> Vec<JointPlan> {
    let now = state.current_time;
    let (ri, rj) = (&state.requests[i], &state.requests[j]);
    let budget = ri.value + rj.value;
    let release = f64::max(ri.request_time, rj.request_time);
    let load = ri.demand + rj.demand;
    let mut out = Vec::new();
    let mut modes = vec![VehicleType::Truck];
    if ri.can_drone && rj.can_drone {
        modes.push(VehicleType::Drone);
    }

    for mode in modes {
        let c = state.ctx(mode);
        if load > c.mode.cap + 1e-9 {
            continue;
        }
        for (v_idx, trips) in state.fleet(mode).iter().enumerate() {
            if !(state.vehicle_allowed(i, mode, v_idx) && state.vehicle_allowed(j, mode, v_idx)) {
                continue;
            }
            // Loại 1: cả hai vào một operation có sẵn; thử cả hai thứ tự `(i, j)`, `(j, i)` và mọi cặp chỗ `p ≤ q`.
            for (t_idx, trip) in trips.iter().enumerate() {
                let Some((min_pos, dep)) = open_operation(trips, t_idx, now, &c, load, release) else { continue };
                let m = trip.stops.len();
                for (x, y) in [(i, j), (j, i)] {
                    for p in min_pos..=m {
                        for q in p..=m {
                            if c.mode.cost_coeff * joint_delta_dist(&state.dist_matrix, &trip.stops, trip.start_node, x, y, p, q) > budget {
                                continue;
                            }
                            let Some((delta_dist, ret, actual_dep)) = trip.check_joint(x, y, p, q, dep, &c) else { continue };
                            if check_downstream_feasibility(trips, t_idx + 1, ret, &c).is_none() {
                                continue;
                            }
                            out.push(JointPlan {
                                mode,
                                vehicle_idx: v_idx,
                                trip_idx: t_idx as isize,
                                stops: splice(&trip.stops, x, y, p, q),
                                dep: actual_dep,
                                delta_cost: c.mode.cost_coeff * delta_dist,
                            });
                        }
                    }
                }
            }
            // Loại 2: operation mới `0 → x → y → 0` ở mỗi chỗ trống của làn, cả hai thứ tự.
            for t_pos in 0..=trips.len() {
                let Some(dep) = open_gap(trips, t_pos, now, c.mode.turnaround, release) else { continue };
                let d = &state.dist_matrix;
                for (x, y) in [(i, j), (j, i)] {
                    if c.mode.cost_coeff * (d[0][x + 1] + d[x + 1][y + 1] + d[y + 1][0]) > budget {
                        continue;
                    }
                    let Some((delta_dist, ret, _)) = Trip::new(Vec::new(), dep).check_joint(x, y, 0, 0, dep, &c) else { continue };
                    if check_downstream_feasibility(trips, t_pos, ret, &c).is_none() {
                        continue;
                    }
                    out.push(JointPlan {
                        mode,
                        vehicle_idx: v_idx,
                        trip_idx: -(1 + t_pos as isize),
                        stops: vec![x, y],
                        dep,
                        delta_cost: c.mode.cost_coeff * delta_dist,
                    });
                }
            }
        }
    }
    out
}

// -----------------------------------------------------------------------------
// Ghi nước chèn: sửa làn xe nguyên tử rồi lan truyền độ trễ sang các chuyến sau
// -----------------------------------------------------------------------------

/// Thao tác trên operation đích: chèn một yêu cầu `(id, chỗ)`, hoặc thay cả dãy điểm dừng (kế hoạch cặp).
enum Edit<'a> {
    Insert(usize, usize),
    Replace(&'a [usize]),
}

/// Ghi nguyên tử vào xe `(mode, v_idx)`: tạo operation mới tại `-(trip_idx + 1)` hoặc sửa `trip_idx`, rồi lan truyền độ trễ.
/// Giờ khởi hành được kẹp dưới bởi giờ về chuyến trước cộng `δ^m`, vì `dep` lúc liệt kê có thể đã cũ.
/// Thành công thì gỡ `ids` khỏi `unserved`; thất bại thì khôi phục làn từ bản sao, `state` không đổi.
fn commit(state: &mut VRPState, mode: VehicleType, v_idx: usize, trip_idx: isize, dep: f64, edit: Edit, ids: &[usize]) -> bool {
    let c = state.ctx(mode);
    let Some(backup) = state.fleet(mode).get(v_idx).cloned() else { return false };
    let lane = state.lane_mut(mode, v_idx);

    // Bước 1: tạo operation mới, hoặc sửa operation có sẵn rồi lập lại lịch.
    let ok = if trip_idx < 0 {
        let at = -(trip_idx + 1) as usize;
        if at > lane.len() {
            return false;
        }
        let stops = match edit {
            Edit::Insert(req, _) => vec![req],
            Edit::Replace(s) => s.to_vec(),
        };
        let prev_ret = if at > 0 { lane[at - 1].return_time } else { 0.0 };
        let mut trip = Trip::new(stops, f64::max(dep, earliest_next_departure(prev_ret, c.mode.turnaround)));
        trip.eval(&c) && {
            lane.insert(at, trip);
            true
        }
    } else {
        let t = trip_idx as usize;
        if t >= lane.len() {
            return false;
        }
        let prev_ret = if t > 0 { lane[t - 1].return_time } else { 0.0 };
        let earliest = lane[t].earliest_start(prev_ret, c.mode.turnaround);
        let trip = &mut lane[t];
        match edit {
            Edit::Insert(req, pos) => {
                if pos > trip.stops.len() {
                    return false;
                }
                trip.stops.insert(pos, req);
            }
            Edit::Replace(s) => trip.stops = s.to_vec(),
        }
        trip.depart_time = f64::max(dep, earliest);
        trip.eval(&c)
    };
    // Bước 2: lan truyền độ trễ từ chuyến kế tiếp; bất kỳ bước nào thất bại thì khôi phục bản sao.
    let first = if trip_idx < 0 { -(trip_idx + 1) as usize + 1 } else { trip_idx as usize + 1 };
    let ok = ok && propagate_delay(lane, first, &c);
    if !ok {
        *lane = backup;
        return false;
    }
    for id in ids {
        state.unserved.remove(id);
    }
    true
}

/// Dời giờ khởi hành các chuyến từ `first` trở đi cho tới khi đủ khoảng cách `δ^m`; dừng sớm khi một chuyến đã khởi hành
/// đủ muộn (các chuyến sau nó không bị ảnh hưởng). Trả `false` nếu một chuyến bị dời không còn lập được lịch.
fn propagate_delay(lane: &mut [Trip], first: usize, c: &Ctx) -> bool {
    let mut required_return = lane[first - 1].return_time;
    for trip in &mut lane[first..] {
        let earliest = trip.earliest_start(required_return, c.mode.turnaround);
        if trip.depart_time >= earliest - 1e-9 {
            break;
        }
        trip.depart_time = earliest;
        if !trip.eval(c) {
            return false;
        }
        required_return = trip.return_time;
    }
    true
}

/// Chèn `req_id` vào `pos` một cách nguyên tử. Đơn đã nằm trên lộ trình thì chỉ gỡ khỏi `unserved` và coi là thành công.
pub fn apply(state: &mut VRPState, req_id: usize, pos: &Position) -> bool {
    if state.is_served(req_id) {
        state.unserved.remove(&req_id);
        return true;
    }
    commit(state, pos.mode, pos.vehicle_idx, pos.trip_idx, pos.dep, Edit::Insert(req_id, pos.seq_pos), &[req_id])
}

/// Áp một kế hoạch cặp: cả hai yêu cầu cùng vào, hoặc không yêu cầu nào.
pub fn apply_joint(state: &mut VRPState, plan: &JointPlan, i: usize, j: usize) -> bool {
    commit(state, plan.mode, plan.vehicle_idx, plan.trip_idx, plan.dep, Edit::Replace(&plan.stops), &[i, j])
}

/// Dựng tham lam: lặp chèn yêu cầu chưa xếp có vị trí rẻ nhất cho tới khi không chèn thêm được. Chỉ dùng trong test;
/// bỏ qua lợi nhuận.
#[cfg(test)]
pub fn construct_cheapest(state: &mut VRPState) {
    loop {
        let mut pending: Vec<usize> = state.unserved.iter().copied().collect();
        pending.sort_unstable();
        let best = pending
            .iter()
            .filter_map(|&r| feasible_positions(state, r).into_iter().next().map(|p| (r, p)))
            .min_by(|a, b| a.1.delta_cost.partial_cmp(&b.1.delta_cost).unwrap_or(std::cmp::Ordering::Equal));
        match best {
            Some((r, p)) if apply(state, r, &p) => {}
            _ => break,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::RawInput;

    // Kiểm bộ liệt kê vị trí: tôn trọng biên `E_h`, chỉ số chuyến luôn đúng, lọc `O(1)` khớp tính lại, và ghi nguyên tử.

    /// 1 xe tải + 1 drone, khách nằm dọc trục x, cửa sổ rộng.
    fn state(n: usize, can_drone: bool) -> VRPState {
        let flag = if can_drone { 1.0 } else { 0.0 };
        let input = RawInput {
            requests: (1..=n).map(|i| vec![10.0 * i as f64, 0.0, 1.0, flag, 0.0, 0.0, 100_000.0, 100.0, 0.0]).collect(),
            truck_vel: 1.0,
            drone_vel: 1.0,
            truck_cap: 100.0,
            drone_cap: 100.0,
            drone_lim: f64::INFINITY,
            truck_num: 1,
            drone_num: 1,
            close: Some(100_000.0),
            ..Default::default()
        };
        VRPState::new(&input, f64::INFINITY)
    }

    /// `Position::dep` đã cũ không được kéo một chuyến khởi hành trước khi chuyến trước về (nguồn gốc lỗi rơi cam kết).
    #[test]
    fn apply_never_pulls_a_trip_before_its_predecessor_returns() {
        let mut st = state(3, false);
        st.truck_trips[0] = vec![Trip::new(vec![0], 0.0), Trip::new(vec![2], 500.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.insert(1);
        let prev_return = st.truck_trips[0][0].return_time;
        let valid = earliest_next_departure(prev_return, st.truck.turnaround);
        let stale = Position { mode: VehicleType::Truck, vehicle_idx: 0, trip_idx: 1, seq_pos: 0, dep: valid - 100.0, delta_cost: 0.0 };
        assert!(stale.dep < prev_return);
        assert!(apply(&mut st, 1, &stale));
        assert!(st.truck_trips[0][1].depart_time >= valid - 1e-9);
        assert!(st.validate_global());
    }

    /// Không được tạo chuyến mới từ kho ở chỗ giữa phần đã thực thi và phần dư của xe tải đang chạy.
    #[test]
    fn no_depot_trip_may_be_placed_before_the_residual_of_a_moving_truck() {
        let mut st = state(4, false);
        let mut prefix = Trip::new(vec![0, 1], 0.0);
        prefix.returns_to_depot = false;
        let mut residual = Trip::new(vec![2], 20.0);
        residual.start_node = 2;
        residual.start_time = 20.0;
        residual.inherited_load = 2.0;
        st.truck_trips[0] = vec![prefix, residual];
        assert!(st.reconcile_all_trips());
        for id in 0..3 {
            st.unserved.remove(&id);
        }
        st.current_time = 12.0;
        let positions = feasible_positions(&st, 3);
        assert!(positions.iter().all(|p| p.trip_idx != -2), "chuyến mới từ depot trước phần dư");
        st.unserved.insert(2);
        st.truck_trips[0][1].stops.clear();
        assert!(st.reconcile_all_trips());
        assert!(joint_positions(&st, 2, 3).iter().all(|p| p.trip_idx != -2));
    }

    #[test]
    fn empty_schedule_offers_exactly_one_new_trip_per_eligible_mode() {
        let positions = feasible_positions(&state(1, false), 0);
        assert_eq!(positions.len(), 1);
        assert_eq!(positions[0].mode, VehicleType::Truck);
        assert!(positions[0].trip_idx < 0);
    }

    /// Yêu cầu drone phục vụ được có vị trí trên cả hai phương thức, mỗi bên tính giá theo `c^m` của mình.
    #[test]
    fn drone_eligible_request_gets_positions_on_both_modes_priced_per_mode() {
        let st = state(1, true);
        let positions = feasible_positions(&st, 0);
        assert_eq!(positions.len(), 2);
        let drone = positions.iter().find(|p| p.mode == VehicleType::Drone).unwrap();
        let truck = positions.iter().find(|p| p.mode == VehicleType::Truck).unwrap();
        assert!((drone.delta_cost / st.drone.cost_coeff - truck.delta_cost / st.truck.cost_coeff).abs() < 1e-9);
        assert!(drone.delta_cost < truck.delta_cost);
        assert_eq!(positions[0].mode, VehicleType::Drone);
    }

    #[test]
    fn existing_trip_exposes_every_sequence_position() {
        let mut st = state(3, false);
        st.truck_trips[0] = vec![Trip::new(vec![0, 1], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.remove(&0);
        st.unserved.remove(&1);
        let positions = feasible_positions(&st, 2);
        assert_eq!(positions.iter().filter(|p| p.trip_idx == 0).count(), 3);
        assert!(positions.iter().any(|p| p.trip_idx < 0));
    }

    /// Operation MỚI chèn trước một operation cũ làm mọi chỉ số phía sau dịch một; `trip_idx` phải được tính lại mỗi lần.
    /// Bẫy cho ai định thêm bộ đệm vị trí.
    #[test]
    fn positions_always_report_the_index_the_trip_actually_has_now() {
        let mut st = state(3, false);
        st.truck_trips[0] = vec![Trip::new(vec![1], 5_000.0)]; // khách xa, khởi hành muộn
        assert!(st.reconcile_all_trips());
        st.unserved.remove(&1);

        let before = feasible_positions(&st, 0);
        assert_eq!(before.iter().filter(|p| p.trip_idx == 0).count(), 2, "hai vị trí trong operation duy nhất");

        // Khách 2 thành operation mới ở chỗ 0: operation cũ dịch sang chỉ số 1.
        let gap = feasible_positions(&st, 2).into_iter().find(|p| p.trip_idx == -1).unwrap();
        assert!(apply(&mut st, 2, &gap));
        assert_eq!(st.truck_trips[0][1].stops, vec![1], "operation cũ nay ở chỉ số 1");

        let after = feasible_positions(&st, 0);
        let n0 = after.iter().filter(|p| p.trip_idx == 0).count();
        let n1 = after.iter().filter(|p| p.trip_idx == 1).count();
        assert_eq!((n0, n1), (2, 2), "chỉ số operation đã lệch: ({}, {})", n0, n1);
    }

    fn seq_dist(st: &VRPState, start_node: usize, stops: &[usize]) -> f64 {
        let d = &st.dist_matrix;
        let mut total = d[start_node][stops[0] + 1];
        for w in stops.windows(2) {
            total += d[w[0] + 1][w[1] + 1];
        }
        total + d[stops[stops.len() - 1] + 1][0]
    }

    /// Bộ lọc `O(1)` khớp với việc dựng lại dãy và đo lại quãng đường.
    #[test]
    fn joint_delta_dist_matches_an_exact_recomputation() {
        let st = state(5, false);
        let base = vec![0usize, 1, 2];
        let before = seq_dist(&st, 0, &base);
        for p in 0..=base.len() {
            for q in p..=base.len() {
                let exact = seq_dist(&st, 0, &splice(&base, 3, 4, p, q)) - before;
                let quick = joint_delta_dist(&st.dist_matrix, &base, 0, 3, 4, p, q);
                assert!((exact - quick).abs() < 1e-9, "p={} q={}", p, q);
            }
        }
    }

    /// Vẫn đúng với phần dư có chặng đầu xuất phát từ nút biên `v`.
    #[test]
    fn joint_delta_dist_is_correct_for_a_residual_operation() {
        let st = state(5, false);
        let base = vec![0usize, 1];
        let before = seq_dist(&st, 3, &base);
        for p in 0..=base.len() {
            for q in p..=base.len() {
                let exact = seq_dist(&st, 3, &splice(&base, 3, 4, p, q)) - before;
                assert!((exact - joint_delta_dist(&st.dist_matrix, &base, 3, 3, 4, p, q)).abs() < 1e-9);
            }
        }
    }

    /// Drone đã cất cánh bị đóng; xe tải đang chạy chỉ nhận vị trí trong phần dư `(v, …, 0)`.
    #[test]
    fn launched_drone_is_closed_but_moving_truck_still_accepts_later_positions() {
        let mut st = state(4, true);
        // Xe tải đã phục vụ khách 0 và đang trên cung tới khách 1 (`v`): phần đã thực thi cộng phần dư.
        let mut prefix = Trip::new(vec![0, 1], 0.0);
        prefix.returns_to_depot = false;
        let mut residual = Trip::new(Vec::new(), 21.0);
        residual.start_node = 2;
        residual.start_time = 21.0;
        st.truck_trips[0] = vec![prefix, residual];
        st.drone_trips[0] = vec![Trip::new(vec![2], 0.0)];
        assert!(st.reconcile_all_trips());
        for id in 0..3 {
            st.unserved.remove(&id);
        }
        st.current_time = 15.0;
        assert!(st.drone_trips[0][0].depart_time <= st.current_time);
        let positions = feasible_positions(&st, 3);
        assert!(!positions.iter().any(|p| p.mode == VehicleType::Drone && p.trip_idx >= 0));
        assert!(!positions.iter().any(|p| p.mode == VehicleType::Truck && p.trip_idx == 0), "phần đã thực thi thuộc E_h");
        assert!(positions.iter().any(|p| p.mode == VehicleType::Truck && p.trip_idx == 1), "phần dư vẫn nhận khách");
    }

    /// Xe tải đã qua khách cuối, đang về kho: cung đó thuộc `E_h`, không chèn được vào cuối.
    #[test]
    fn a_truck_on_its_final_leg_accepts_no_insertion() {
        let mut st = state(2, false);
        st.truck_trips[0] = vec![Trip::new(vec![0], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved.remove(&0);
        st.current_time = st.truck_trips[0][0].arrival_times[0] + 1.0; // đã qua khách 0, chưa về kho
        assert!(st.current_time < st.truck_trips[0][0].return_time);
        let positions = feasible_positions(&st, 1);
        assert!(positions.iter().all(|p| p.trip_idx < 0), "chỉ được tạo chuyến mới sau khi xe về");
    }

    /// `construct_cheapest` phục vụ hết khi sức chứa cho phép và cho lời giải hợp lệ.
    #[test]
    fn cheapest_construction_serves_everything_when_capacity_allows() {
        let mut st = state(4, false);
        construct_cheapest(&mut st);
        assert!(st.unserved.is_empty());
        assert!(st.validate_global());
    }

    /// Tìm được chuyến bay drone tới khách có cửa sổ mở muộn (cần cất cánh muộn để thoả `L^D`).
    #[test]
    fn a_drone_position_needing_a_delayed_take_off_is_feasible() {
        let input = RawInput {
            requests: vec![vec![10.0, 0.0, 0.1, 1.0, 0.0, 500.0, 600.0, 100.0, 0.0]],
            truck_vel: 1.0,
            drone_vel: 1.0,
            truck_cap: 100.0,
            drone_cap: 10.0,
            drone_lim: 100.0,
            drone_num: 1,
            close: Some(10_000.0),
            ..Default::default()
        };
        let mut st = VRPState::new(&input, f64::INFINITY);
        st.current_time = 0.0;
        let p = feasible_positions(&st, 0);
        assert!(p.iter().any(|p| p.mode == VehicleType::Drone));
        assert!(apply(&mut st, 0, &p[0]) && st.validate_global());
    }
}
