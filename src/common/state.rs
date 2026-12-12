// Created by Nguyễn Tùng Dương on 24/05/2026.
//! Lời giải `S = (E_h, R)` cùng instance của nó: các làn chuyến của từng xe, tập chưa phục vụ,
//! lớp của từng yêu cầu, chi phí và lợi nhuận, lập lại lịch và khôi phục khi một nước đi thất bại.
//!
//! `E_h` không phải một trường riêng: phần nào bất biến được quyết định bởi vị từ `Trip::first_modifiable_pos`
//! (mustread/guide.md, mục 5). Mọi toán tử ở `cphlns/` và `insertion.rs` sửa `VRPState` rồi gọi `reconcile_*` để
//! tính lại lịch; nếu thất bại thì phía gọi tự khôi phục bằng `snapshot`/`restore` hoặc bản sao làn xe.
//! Ứng với mục "Kế hoạch dư" và "Tính khả thi của một phương án" ở Chương 2 luận văn.

use super::model::{build_dist_matrix, Mode, Profit, RawInput, Request, VehicleType};
use super::trip::{Ctx, Trip};
use crate::config::CommitmentPolicy;
use crate::epoch::RequestClass;
use std::collections::HashSet;
use std::sync::Arc;

// -----------------------------------------------------------------------------
// Kiểu dữ liệu: lời giải và ảnh chụp để khôi phục
// -----------------------------------------------------------------------------

/// Cách một đơn mới được PAR-SP-R (hoặc JCAR) đưa vào lời giải lần gần nhất. Chỉ là bộ đếm REV-3 (ghi log, không thuật
/// toán nào đọc): `Simulator` đếm các đơn được nhận cuối epoch theo nhãn này.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Admission {
    /// Chèn đơn lẻ (hoặc chưa từng được chèn).
    Single,
    /// Một nửa của cặp PAR-SP-R mà ít nhất một đơn có `ΔP^S ≥ 0` khi đi riêng.
    Pair,
    /// Một nửa của cặp PAR-SP-R "cộng hưởng kinh tế": cả hai đơn đều chèn riêng khả thi nhưng `ΔP^S < 0`; ghép cặp thì có lãi.
    NegativePair,
    /// Một nửa của cặp PAR-SP-R "mở khả thi": ít nhất một đơn không có vị trí chèn riêng khả thi, nhưng cặp khả thi và có lãi.
    FeasibilityPair,
    /// rc6 PAR-S-EXP: đơn lỗ được chèn thử rồi giữ lại vì các lần chèn có lãi sau đó bù được (tổng `P_h` tăng).
    Exploratory,
}

impl Admission {
    /// Đơn được nhận như một nửa của cặp PAR-SP-R (ba loại cặp).
    pub fn is_pair(self) -> bool {
        matches!(self, Admission::Pair | Admission::NegativePair | Admission::FeasibilityPair)
    }
}

/// Lời giải `S = (E_h, R)` kèm tham số instance.
#[derive(Clone)]
pub struct VRPState {
    pub truck_num: usize,
    pub drone_num: usize,
    pub truck: Mode,
    pub drone: Mode,
    /// `L^W`: thời gian tối đa hàng nằm trên xe, tính từ lúc phục vụ xong tới lúc về kho.
    pub max_wait_time: f64,
    /// `T`: cuối chân trời.
    pub close_time: f64,
    /// Dữ liệu bất biến trong suốt lần chạy, dùng chung qua `Arc` để sao chép lời giải rẻ.
    pub requests: Arc<Vec<Request>>,
    pub dist_matrix: Arc<Vec<Vec<f64>>>,
    /// `truck_trips[k]`: "làn" của xe tải `k` — các operation theo thứ tự thời gian; `drone_trips` tương tự.
    pub truck_trips: Vec<Vec<Trip>>,
    pub drone_trips: Vec<Vec<Trip>>,
    /// Yêu cầu không nằm trong chuyến nào (không cho biết yêu cầu đó có bắt buộc hay không; xem `class`).
    pub unserved: HashSet<usize>,
    /// Lớp của từng yêu cầu ở epoch hiện tại (`Unrevealed`, `New`, `Flexible`, `Locked`, `Rejected`).
    pub class: Vec<RequestClass>,
    /// `t_h`: thời điểm quyết định hiện tại; chuyến có giờ rời kho trước mốc này là đã xuất phát.
    pub current_time: f64,
    /// Nhãn `Admission` của từng yêu cầu (chỉ có nghĩa với đơn mới đang được phục vụ); bộ đếm REV-3, không ảnh hưởng tìm kiếm.
    pub admission: Vec<Admission>,
    /// rc6: quyền tái phân công cam kết (`Flexible` = như v1.1); mọi phép liệt kê vị trí và nước đi cục bộ đều kiểm `vehicle_allowed`.
    pub policy: CommitmentPolicy,
    /// rc6: phương tiện được gán của từng cam kết, lấy từ kế hoạch công bố cuối epoch nó được nhận; `None` với đơn chưa nhận.
    pub home: Vec<Option<(VehicleType, usize)>>,
}

/// Ảnh chụp phần lời giải (không gồm tham số instance), để khôi phục khi một nước đi thất bại.
#[derive(Clone)]
pub struct Snapshot {
    truck_trips: Vec<Vec<Trip>>,
    drone_trips: Vec<Vec<Trip>>,
    unserved: HashSet<usize>,
}

// -----------------------------------------------------------------------------
// Khởi tạo, sao chép và truy cập làn xe
// -----------------------------------------------------------------------------

impl VRPState {
    /// Dựng trạng thái rỗng từ tệp instance: đọc yêu cầu, sinh bù `v_i`/`s_i` cho dòng 7 cột theo `SynthesisRule`,
    /// tạo ma trận khoảng cách và tham số hai phương thức; mọi yêu cầu bắt đầu ở tập chưa phục vụ.
    pub fn new(data: &RawInput, max_wait_time: f64) -> Self {
        let (mut requests, needs_synth): (Vec<Request>, Vec<bool>) = data.requests.iter().enumerate().map(|(i, row)| Request::from_row(i, row)).unzip();
        let dist_matrix = build_dist_matrix(&requests);
        let econ = data.economics();
        crate::config::SynthesisRule::default().apply(&mut requests, &needs_synth, &dist_matrix, &econ);
        let n = requests.len();
        Self {
            truck_num: data.truck_num,
            drone_num: data.drone_num,
            truck: Mode {
                vel: data.truck_vel,
                cap: data.truck_cap,
                duration_lim: f64::INFINITY,
                turnaround: econ.truck_turnaround,
                cost_coeff: econ.truck_cost_coeff,
            },
            drone: Mode {
                vel: data.drone_vel,
                cap: data.drone_cap,
                duration_lim: data.drone_lim,
                turnaround: econ.drone_turnaround,
                cost_coeff: econ.drone_cost_coeff,
            },
            max_wait_time,
            close_time: data.close.unwrap_or(f64::INFINITY),
            requests: Arc::new(requests),
            dist_matrix: Arc::new(dist_matrix),
            truck_trips: vec![vec![]; data.truck_num],
            drone_trips: vec![vec![]; data.drone_num],
            unserved: (0..n).collect(),
            // simulator đặt lại về `Unrevealed` rồi hé lộ dần theo thời gian
            class: vec![RequestClass::New; n],
            current_time: -1.0,
            admission: vec![Admission::Single; n],
            policy: CommitmentPolicy::Flexible,
            home: vec![None; n],
        }
    }

    /// Ghi đè `self` bằng `src` nhưng tái dùng bộ nhớ đã cấp phát; dùng `clone()` ở đây tốn 16–32 % số vòng lặp mỗi epoch.
    /// Destructure toàn bộ `src` để trình biên dịch báo lỗi nếu thêm trường mới mà quên sao chép.
    pub fn reuse_from(&mut self, src: &VRPState) {
        let VRPState {
            truck_num,
            drone_num,
            truck,
            drone,
            max_wait_time,
            close_time,
            requests,
            dist_matrix,
            truck_trips,
            drone_trips,
            unserved,
            class,
            current_time,
            admission,
            policy,
            home,
        } = src;
        self.truck_num = *truck_num;
        self.drone_num = *drone_num;
        self.truck = *truck;
        self.drone = *drone;
        self.max_wait_time = *max_wait_time;
        self.close_time = *close_time;
        self.current_time = *current_time;
        if !Arc::ptr_eq(&self.requests, requests) {
            self.requests = Arc::clone(requests);
        }
        if !Arc::ptr_eq(&self.dist_matrix, dist_matrix) {
            self.dist_matrix = Arc::clone(dist_matrix);
        }
        reuse_lanes(&mut self.truck_trips, truck_trips);
        reuse_lanes(&mut self.drone_trips, drone_trips);
        self.unserved.clear();
        self.unserved.extend(unserved.iter().copied());
        self.class.clone_from(class);
        self.admission.clone_from(admission);
        self.policy = *policy;
        self.home.clone_from(home);
    }

    /// rc6: yêu cầu `req_id` được phép nằm trên xe `(mode, v_idx)` theo chính sách cam kết. Đơn chưa nhận (`home = None`) thì luôn được.
    #[inline]
    pub fn vehicle_allowed(&self, req_id: usize, mode: VehicleType, v_idx: usize) -> bool {
        match (self.policy, self.home[req_id]) {
            (CommitmentPolicy::Flexible, _) | (_, None) => true,
            (CommitmentPolicy::ModeFixed, Some((m, _))) => m == mode,
            (CommitmentPolicy::VehicleFixed, Some(h)) => h == (mode, v_idx),
        }
    }

    /// rc7: mọi cam kết đang được xếp đều nằm trên xe chính sách cho phép (Fully-flexible luôn đúng).
    pub fn validate_commitment_policy(&self) -> bool {
        if self.policy == CommitmentPolicy::Flexible {
            return true;
        }
        self.assignment().iter().enumerate().all(|(r, a)| a.is_none_or(|(m, i)| self.vehicle_allowed(r, m, i)))
    }

    /// rc6: xe đang phục vụ từng yêu cầu (kể cả phần đã thực thi); `None` nếu không nằm trên chuyến nào.
    pub fn assignment(&self) -> Vec<Option<(VehicleType, usize)>> {
        let mut out = vec![None; self.requests.len()];
        for (v, idx, trips) in self.vehicles() {
            for t in trips {
                for &r in &t.stops {
                    out[r] = Some((v, idx));
                }
            }
        }
        out
    }

    /// Tham số của phương thức `v`.
    #[inline]
    pub fn mode(&self, v: VehicleType) -> Mode {
        match v {
            VehicleType::Truck => self.truck,
            VehicleType::Drone => self.drone,
        }
    }

    /// Ngữ cảnh đánh giá lịch cho phương thức `v` (khoảng cách, yêu cầu, tham số, `L^W`, `T`); `Trip::eval` cần nó.
    pub fn ctx(&self, v: VehicleType) -> Ctx {
        Ctx {
            dist: Arc::clone(&self.dist_matrix),
            requests: Arc::clone(&self.requests),
            mode: self.mode(v),
            max_wait: self.max_wait_time,
            close_time: self.close_time,
        }
    }

    /// Mọi làn của đội xe `v`.
    #[inline]
    pub fn fleet(&self, v: VehicleType) -> &Vec<Vec<Trip>> {
        match v {
            VehicleType::Truck => &self.truck_trips,
            VehicleType::Drone => &self.drone_trips,
        }
    }

    #[inline]
    pub fn fleet_mut(&mut self, v: VehicleType) -> &mut Vec<Vec<Trip>> {
        match v {
            VehicleType::Truck => &mut self.truck_trips,
            VehicleType::Drone => &mut self.drone_trips,
        }
    }

    /// Làn (danh sách operation) của xe thứ `idx` thuộc phương thức `v`.
    #[inline]
    pub fn lane(&self, v: VehicleType, idx: usize) -> &Vec<Trip> {
        &self.fleet(v)[idx]
    }

    #[inline]
    pub fn lane_mut(&mut self, v: VehicleType, idx: usize) -> &mut Vec<Trip> {
        &mut self.fleet_mut(v)[idx]
    }

    /// Mọi xe dưới dạng `(phương thức, chỉ số, các chuyến)`, xe tải trước.
    pub fn vehicles(&self) -> impl Iterator<Item = (VehicleType, usize, &Vec<Trip>)> {
        let trucks = self.truck_trips.iter().enumerate().map(|(i, t)| (VehicleType::Truck, i, t));
        let drones = self.drone_trips.iter().enumerate().map(|(i, t)| (VehicleType::Drone, i, t));
        trucks.chain(drones)
    }

    /// Mọi chuyến của mọi xe.
    pub fn trips(&self) -> impl Iterator<Item = &Trip> {
        self.truck_trips.iter().chain(&self.drone_trips).flatten()
    }

    /// Yêu cầu có nằm trong chuyến nào không (kể cả phần đã thực thi).
    pub fn is_served(&self, req_id: usize) -> bool {
        self.trips().any(|t| t.stops.contains(&req_id))
    }

    // -------------------------------------------------------------------------
    // Gỡ yêu cầu và lập lại lịch
    // -------------------------------------------------------------------------

    /// Gỡ `ids` khỏi phần sửa được của mọi chuyến rồi lập lại lịch; thất bại thì khôi phục và trả `false`.
    /// Khác `reconcile_vehicle_trips`, hàm này nguyên tử. Yêu cầu nằm trong `E_h` không bị gỡ dù có trong `ids`.
    pub fn detach(&mut self, ids: &HashSet<usize>) -> bool {
        if ids.is_empty() {
            return true;
        }
        let snapshot = self.snapshot();
        let now = self.current_time;
        let mut removed = Vec::new();
        // Bước 1: trong mỗi chuyến còn sửa được, giữ các điểm dừng trước `from` và các yêu cầu không nằm trong `ids`.
        for v in [VehicleType::Truck, VehicleType::Drone] {
            for lane in self.fleet_mut(v) {
                for trip in lane.iter_mut() {
                    let Some(from) = trip.first_modifiable_pos(now) else { continue };
                    let mut pos = 0;
                    trip.stops.retain(|r| {
                        let keep = pos < from || !ids.contains(r);
                        pos += 1;
                        if !keep {
                            removed.push(*r);
                        }
                        keep
                    });
                }
            }
        }
        // Bước 2: lập lại lịch toàn bộ; chỉ khi thành công mới đưa các yêu cầu đã gỡ vào tập chưa phục vụ.
        if self.reconcile_all_trips() {
            self.unserved.extend(removed);
            true
        } else {
            self.restore(snapshot);
            false
        }
    }

    /// Bỏ các chuyến rỗng (nhưng giữ phần dư rỗng `(v, 0)`, vì chặng `v → kho` vẫn có thật) và lập lại lịch một xe.
    /// KHÔNG nguyên tử: trả `false` thì làn xe có thể đã bị sửa dở, phía gọi phải tự khôi phục (mustread/guide.md, mục 8, ý 5).
    /// Chuyến chưa xuất phát từ kho được lập lịch lại từ giờ rời sớm nhất, nên lịch của nó chỉ phụ thuộc dãy điểm dừng
    /// và các chuyến trước, không phụ thuộc phiên bản cũ của kế hoạch đã cho nó rời kho muộn tới đâu.
    pub fn reconcile_vehicle_trips(&mut self, v: VehicleType, idx: usize) -> bool {
        let c = self.ctx(v);
        let now = self.current_time;
        let Some(trips) = self.fleet_mut(v).get_mut(idx) else { return false };
        trips.retain(|t| !t.stops.is_empty() || t.is_residual());
        let mut prev_return = 0.0;
        for trip in trips.iter_mut() {
            // Chuyến đã xuất phát hoặc phần dư giữ giờ rời đã có (không sớm hơn mốc cho phép);
            // chuyến chưa xuất phát rời không sớm hơn `t_h`. `eval` sau đó còn có thể lùi giờ rời (`departure_shift`).
            let earliest = trip.earliest_start(prev_return, c.mode.turnaround);
            trip.depart_time = if trip.has_departed(now) || trip.is_residual() { f64::max(trip.depart_time, earliest) } else { f64::max(now, earliest) };
            // Chuyến thuộc `E_h` (đã xuất phát, không phải phần dư) giữ nguyên giờ rời: lập lịch lại với giờ rời cố định,
            // không lùi theo `departure_shift`, để `E_h` không đổi trên đường `detach` → `reconcile` (Bất biến I1).
            let fixed = trip.has_departed(now) && !trip.is_residual();
            if !(if fixed { trip.eval_fixed_dep(&c) } else { trip.eval(&c) }) {
                return false;
            }
            prev_return = trip.return_time;
        }
        true
    }

    /// Kiểm không có yêu cầu trùng rồi lập lại lịch mọi xe; dừng ở xe đầu tiên thất bại (cũng không nguyên tử).
    pub fn reconcile_all_trips(&mut self) -> bool {
        self.has_unique_assignments()
            && (0..self.truck_num).all(|i| self.reconcile_vehicle_trips(VehicleType::Truck, i))
            && (0..self.drone_num).all(|i| self.reconcile_vehicle_trips(VehicleType::Drone, i))
    }

    /// Không yêu cầu nào được phục vụ quá một lần trong toàn lời giải (mã ngoài phạm vi cũng coi là lỗi).
    pub fn has_unique_assignments(&self) -> bool {
        let mut seen = vec![false; self.requests.len()];
        for trip in self.trips() {
            for &r in &trip.stops {
                if r >= seen.len() || seen[r] {
                    return false;
                }
                seen[r] = true;
            }
        }
        true
    }

    // -------------------------------------------------------------------------
    // Chi phí, lợi nhuận và kiểm tra toàn cục
    // -------------------------------------------------------------------------

    /// `C_h(S) = Σ c^m · quãng đường`, cộng trên mọi chuyến còn lưu trong lời giải.
    pub fn total_cost(&self) -> f64 {
        let mut cost = 0.0;
        for (v, _, lane) in self.vehicles() {
            let coeff = self.mode(v).cost_coeff;
            for t in lane {
                cost += coeff * t.total_dist;
            }
        }
        cost
    }

    /// `Σ v_i` trên các yêu cầu đang được phục vụ.
    pub fn accepted_value(&self) -> f64 {
        let mut value = 0.0;
        for &r in self.trips().flat_map(|t| &t.stops) {
            value += self.requests[r].value;
        }
        value
    }

    /// Lợi nhuận toàn hệ thống (cột `profit` của CSV); chỉ có nghĩa với lời giải hoàn chỉnh và khả thi.
    /// Bên trong một epoch thuật toán dùng `incremental_profit` (`P_h`), cùng thứ tự nhưng khác thang đo.
    pub fn profit(&self) -> Profit {
        Profit::new(self.accepted_value(), self.total_cost())
    }

    /// Kiểm tra toàn cục: không trùng yêu cầu, lịch từng chuyến nhất quán (đủ mốc giờ, không đi ngược thời gian),
    /// và hai chuyến liên tiếp của cùng một xe cách nhau ít nhất `δ^m`. Dùng trong test và `debug_assert!`.
    pub fn validate_global(&self) -> bool {
        if !self.has_unique_assignments() {
            return false;
        }
        for (v, _, trips) in self.vehicles() {
            let turnaround = self.mode(v).turnaround;
            for (i, trip) in trips.iter().enumerate() {
                if (trip.stops.is_empty() && !trip.is_residual())
                    || trip.return_time <= 0.0
                    || trip.arrival_times.len() != trip.stops.len()
                    || trip.service_times.len() != trip.stops.len()
                    || trip.return_time < trip.depart_time - 1e-9
                    || trip.arrival_times.windows(2).any(|w| w[1] < w[0] - 1e-9)
                {
                    return false;
                }
                if i > 0 && trip.depart_time < trip.earliest_start(trips[i - 1].return_time, turnaround) - 1e-9 {
                    return false;
                }
            }
        }
        true
    }

    /// Chụp lại các làn và tập chưa phục vụ.
    pub fn snapshot(&self) -> Snapshot {
        Snapshot { truck_trips: self.truck_trips.clone(), drone_trips: self.drone_trips.clone(), unserved: self.unserved.clone() }
    }

    /// Khôi phục đúng trạng thái lúc chụp.
    pub fn restore(&mut self, s: Snapshot) {
        self.truck_trips = s.truck_trips;
        self.drone_trips = s.drone_trips;
        self.unserved = s.unserved;
    }
}

/// Sao chép các làn từ `src` sang `dst`, tái dùng bộ nhớ của từng `Trip` đã có (phục vụ `reuse_from`).
fn reuse_lanes(dst: &mut Vec<Vec<Trip>>, src: &[Vec<Trip>]) {
    dst.truncate(src.len());
    dst.resize_with(src.len(), Vec::new);
    for (lane, src_lane) in dst.iter_mut().zip(src) {
        lane.truncate(src_lane.len());
        for (trip, s) in lane.iter_mut().zip(src_lane) {
            trip.reuse_from(s);
        }
        lane.extend(src_lane[lane.len()..].iter().cloned());
    }
}

// Test: sinh bù `v_i`/`s_i`, thời gian quay vòng, phần dư rỗng, hợp đồng không nguyên tử của `reconcile_vehicle_trips`,
// `detach` không đụng `E_h`, và hàm mục tiêu `profit`.
#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::test_support::*;

    #[test]
    fn legacy_rows_get_synthesized_economics_while_full_rows_are_kept() {
        let input = RawInput {
            requests: vec![vec![100.0, 0.0, 2.0, 1.0, 0.0, 0.0, 10_000.0], vec![200.0, 0.0, 3.0, 0.0, 0.0, 0.0, 10_000.0, 777.0, 42.0]],
            truck_num: 1,
            close: Some(20_000.0),
            ..Default::default()
        };
        let state = VRPState::new(&input, 3_600.0);
        let rule = crate::config::SynthesisRule::default();
        let econ = crate::config::Economics::default();
        let expected_s = rule.service_base + rule.service_per_demand * 2.0;
        assert!((state.requests[0].service_dur - expected_s).abs() < 1e-9);
        let round_trip = econ.truck_cost_coeff * 2.0 * 100.0;
        let ratio = state.requests[0].value / (rule.value_ratio * round_trip);
        assert!((1.0 - rule.value_jitter..=1.0 + rule.value_jitter).contains(&ratio));
        assert_eq!(state.requests[1].value, 777.0);
        assert_eq!(state.requests[1].service_dur, 42.0);
    }

    #[test]
    fn synthesis_is_deterministic_across_loads() {
        let input = RawInput {
            requests: (1..=5).map(|i| vec![100.0 * i as f64, 0.0, 1.0, 0.0, 0.0, 0.0, 10_000.0]).collect(),
            truck_num: 1,
            close: Some(50_000.0),
            ..Default::default()
        };
        let (a, b) = (VRPState::new(&input, 3_600.0), VRPState::new(&input, 3_600.0));
        for i in 0..5 {
            assert_eq!(a.requests[i].value, b.requests[i].value);
            assert_eq!(a.requests[i].service_dur, b.requests[i].service_dur);
        }
    }

    /// Điều kiện (6) ở mục "Tính khả thi": hai chuyến liên tiếp của cùng một xe cách nhau ít nhất `δ^m`.
    #[test]
    fn turnaround_separates_consecutive_trips_of_the_same_vehicle() {
        let input = RawInput {
            requests: vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 10_000.0, 0.0, 5.0], vec![20.0, 0.0, 1.0, 0.0, 0.0, 0.0, 10_000.0, 0.0, 5.0]],
            truck_vel: 1.0,
            truck_cap: 100.0,
            truck_num: 1,
            close: Some(10_000.0),
            truck_turnaround: Some(100.0),
            ..Default::default()
        };
        let mut state = VRPState::new(&input, f64::INFINITY);
        state.truck_trips[0] = vec![Trip::new(vec![0], 0.0), Trip::new(vec![1], 0.0)];
        assert!(state.reconcile_vehicle_trips(VehicleType::Truck, 0));
        assert!((state.truck_trips[0][0].return_time - 25.0).abs() < 1e-9);
        assert!((state.truck_trips[0][1].depart_time - 125.0).abs() < 1e-9);
        assert!(state.validate_global());
    }

    #[test]
    fn an_empty_residual_still_costs_the_leg_back_to_the_depot() {
        let mut state = state_from_rows(vec![vec![25.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 0.0, 0.0]], f64::INFINITY, 1e6);
        let mut residual = Trip::new(Vec::new(), 100.0);
        residual.start_node = 1;
        residual.start_time = 100.0;
        assert!(residual.eval(&state.ctx(VehicleType::Truck)));
        assert!((residual.total_dist - 25.0).abs() < 1e-9);
        assert!((residual.return_time - 125.0).abs() < 1e-9);
        state.truck_trips[0] = vec![residual];
        assert!(state.reconcile_vehicle_trips(VehicleType::Truck, 0));
        assert_eq!(state.truck_trips[0].len(), 1);
        assert!((state.total_cost() - 25.0).abs() < 1e-9);
    }

    #[test]
    fn reconcile_removes_empty_trips_and_orders_remaining_trips() {
        let mut state = test_state();
        state.truck_trips[0] = vec![Trip::new(Vec::new(), 0.0), Trip::new(vec![0], 0.0), Trip::new(vec![1], 0.0)];
        assert!(state.reconcile_vehicle_trips(VehicleType::Truck, 0));
        assert_eq!(state.truck_trips[0].len(), 2);
        assert!(state.truck_trips[0][1].depart_time >= state.truck_trips[0][0].return_time - 1e-9);
        assert!(state.validate_global());
    }

    /// Ghim hợp đồng: `reconcile_vehicle_trips` không nguyên tử khi thất bại.
    #[test]
    fn a_failed_reconcile_may_leave_the_vehicle_half_rescheduled() {
        let mut state = test_state();
        state.truck_trips[0] = vec![Trip::new(vec![1], 0.0), Trip::new(vec![0], 0.0)];
        assert!(!state.reconcile_vehicle_trips(VehicleType::Truck, 0));
        assert!(state.truck_trips[0][0].return_time > 0.0, "chuyến đầu đã bị eval lại");
    }

    #[test]
    fn validation_rejects_nonempty_trip_with_zero_return() {
        let mut state = test_state();
        state.truck_trips[0].push(Trip::new(vec![0], 0.0));
        assert!(!state.validate_global());
    }

    #[test]
    fn assignment_validation_rejects_cross_trip_duplicates() {
        let mut state = test_state();
        state.truck_trips[0] = vec![Trip::new(vec![0], 0.0), Trip::new(vec![0], 0.0)];
        assert!(!state.has_unique_assignments());
        assert!(!state.reconcile_all_trips());
    }

    #[test]
    fn detach_removes_only_modifiable_requests_and_returns_them_to_unserved() {
        let mut state = state_from_rows((1..=3).map(|i| vec![10.0 * i as f64, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 0.0, 0.0]).collect(), f64::INFINITY, 1e6);
        // Khách 0 đã được phục vụ: phần đã thực thi `(0, 1)` thuộc `E_h`, phần dư `(1, 2, 3, 0)` sửa được.
        let mut prefix = Trip::new(vec![0], 0.0);
        prefix.returns_to_depot = false;
        let mut residual = Trip::new(vec![1, 2], 10.0);
        residual.start_node = 1;
        residual.start_time = 10.0;
        state.truck_trips[0] = vec![prefix, residual];
        assert!(state.reconcile_all_trips());
        state.unserved.clear();
        state.current_time = 5.0;
        assert!(state.detach(&HashSet::from([0, 2])));
        assert_eq!(state.truck_trips[0][0].stops, vec![0], "khách 0 thuộc E_h, không gỡ được");
        assert_eq!(state.truck_trips[0][1].stops, vec![1]);
        assert_eq!(state.unserved, HashSet::from([2]));
    }

    fn served_vs_empty(dist: f64, value: f64) -> (VRPState, VRPState) {
        let empty = state_from_rows(vec![vec![dist, 0.0, 1.0, 0.0, 0.0, 0.0, 10_000.0, value, 0.0]], f64::INFINITY, 10_000.0);
        let mut served = empty.clone();
        served.truck_trips[0] = vec![Trip::new(vec![0], 0.0)];
        assert!(served.reconcile_all_trips());
        served.unserved.clear();
        (empty, served)
    }

    #[test]
    fn profit_prefers_serving_a_request_whose_value_exceeds_its_cost() {
        let (empty, served) = served_vs_empty(10.0, 1000.0);
        assert!((served.profit().value - 1000.0).abs() < 1e-9);
        assert!((served.profit().cost - 20.0).abs() < 1e-9);
        assert!(served.profit() > empty.profit());
    }

    #[test]
    fn profit_prefers_rejecting_a_request_whose_value_is_below_its_cost() {
        let (empty, served) = served_vs_empty(10.0, 5.0);
        assert!((served.profit().net() + 15.0).abs() < 1e-9);
        assert!(empty.profit() > served.profit());
    }

    #[test]
    fn clearing_the_unserved_set_alone_does_not_change_the_objective() {
        let (mut a, b) = (test_state(), test_state());
        a.unserved.clear();
        assert_eq!(a.profit(), b.profit());
    }

    #[test]
    fn cost_uses_per_mode_coefficients_not_raw_distance() {
        let input = RawInput {
            requests: vec![vec![10.0, 0.0, 1.0, 1.0, 0.0, 0.0, 10_000.0, 0.0, 0.0]],
            truck_vel: 1.0,
            drone_vel: 1.0,
            truck_cap: 100.0,
            drone_cap: 100.0,
            drone_lim: f64::INFINITY,
            truck_num: 1,
            drone_num: 1,
            close: Some(10_000.0),
            truck_cost_coeff: Some(1.0),
            drone_cost_coeff: Some(0.25),
            ..Default::default()
        };
        let mut by_truck = VRPState::new(&input, f64::INFINITY);
        by_truck.truck_trips[0] = vec![Trip::new(vec![0], 0.0)];
        assert!(by_truck.reconcile_all_trips());
        let mut by_drone = VRPState::new(&input, f64::INFINITY);
        by_drone.drone_trips[0] = vec![Trip::new(vec![0], 0.0)];
        assert!(by_drone.reconcile_all_trips());
        assert!((by_truck.total_cost() - 20.0).abs() < 1e-9);
        assert!((by_drone.total_cost() - 5.0).abs() < 1e-9);
        assert!(by_drone.profit() > by_truck.profit());
    }

    /// Chuyến đang được lưu với giờ rời muộn (300) được lập lịch lại từ giờ rời sớm nhất.
    #[test]
    fn reconcile_reschedules_an_undeparted_trip_from_its_earliest_start() {
        let mut state = state_from_rows(vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 0.0, 0.0]], f64::INFINITY, 1e6);
        state.current_time = 0.0;
        state.truck_trips[0] = vec![Trip::new(vec![0], 300.0)];
        assert!(state.reconcile_all_trips());
        assert!(state.truck_trips[0][0].depart_time.abs() < 1e-9);
    }

    /// Hồi quy M14: chuyến đã xuất phát thuộc `E_h`, nên `detach` (qua `reconcile_all_trips`) không được lùi giờ rời của nó
    /// để hấp thụ thời gian chờ, kể cả khi lịch đang lưu còn chờ ở khách. Trên mã cũ (`eval` cho mọi chuyến) giờ rời bị dời
    /// từ 0 sang 90 và giờ phục vụ đổi theo.
    #[test]
    fn detach_keeps_the_schedule_of_a_departed_trip_unchanged() {
        // Khách 0 ở x = 10, cửa sổ mở lúc 100: rời kho lúc 0 thì chờ 90 giây. Khách 1 ở x = 20 là chuyến sau, sửa được.
        let rows = vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 100.0, 1e6, 0.0, 0.0], vec![20.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 0.0, 0.0]];
        let mut state = state_from_rows(rows, f64::INFINITY, 1e6);
        let mut departed = Trip::new(vec![0], 0.0);
        assert!(departed.eval_fixed_dep(&state.ctx(VehicleType::Truck)));
        let next = Trip::new(vec![1], 500.0);
        state.truck_trips[0] = vec![departed, next];
        state.current_time = 50.0;
        let (dep, svc) = (state.truck_trips[0][0].depart_time, state.truck_trips[0][0].service_times.clone());
        assert!(dep.abs() < 1e-9 && (svc[0] - 100.0).abs() < 1e-9, "lịch dựng sẵn: rời 0, chờ tới 100");
        state.unserved.clear();
        assert!(state.detach(&HashSet::from([1])));
        let trip = &state.truck_trips[0][0];
        assert_eq!(trip.stops, vec![0]);
        assert!((trip.depart_time - dep).abs() < 1e-12, "giờ rời của chuyến E_h bị đổi: {}", trip.depart_time);
        assert_eq!(trip.service_times, svc);
        assert_eq!(state.unserved, HashSet::from([1]));
    }
}
