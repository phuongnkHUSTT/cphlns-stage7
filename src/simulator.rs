// Created by Nguyễn Tùng Dương on 24/05/2026.
//! Bộ điều khiển chân trời cuốn: chạy lần lượt các thời điểm quyết định `t_h = hT/H`, `h = 0, …, H`.
//!
//! Mỗi epoch (`run_epoch`): hé lộ đơn có `t^rel ≤ t_h` → cắt `E_h` khỏi kế hoạch (`split_lane`) → khoá cam kết
//! nằm trong `E_h` → gọi `cphlns::solve_epoch` tìm `S^best` → chốt nhận/từ chối đơn mới (`finalize_admissions`).
//! Kế hoạch đầu mỗi epoch là kế hoạch tiếp diễn `S^cont`: phần chưa chạy của lời giải epoch trước.
//!
//! Bất biến `S^cont ∈ F(X_h)` được đếm khi chạy (`commitment_violations`, `continuation_repairs`, `split_failures`,
//! in dòng `[BẤT BIẾN VỠ]`) vì bản `--release` bỏ `debug_assert!`; cả ba phải bằng 0.
//! Đây là tầng ngoài cùng của luồng chạy ở mustread/guide.md, mục 3; được gọi từ `main::solve` và `experiment::run_one`.
//! Đặc tả: Problem.pdf §1 (thời điểm quyết định, `E_h`, quy tắc khoá bất đối xứng xe tải/drone);
//! luận văn Chương 2 mục "Thời điểm quyết định và trạng thái thực thi cố định", Chương 3 mục "Vòng lặp điều khiển".

use crate::common::{Admission, Ctx, RawInput, Trip, VRPState, VehicleType};
use crate::config::{AlgoParams, MAX_WAIT_TIME};
use crate::cphlns::{self, EpochStats, Method};
use crate::epoch::RequestClass;

// -----------------------------------------------------------------------------
// Trạng thái và thống kê của một lần mô phỏng
// -----------------------------------------------------------------------------

/// Bộ đếm của cả chân trời; được ghi thành các cột của CSV thực nghiệm.
#[derive(Debug, Clone, Default)]
pub struct SimulatorStats {
    /// Bộ đếm tìm kiếm cộng dồn qua mọi epoch.
    pub search: EpochStats,
    /// Số thời điểm quyết định đã chạy (`H + 1` sau một lần `run`).
    pub epochs: usize,
    pub accepted: usize,
    pub rejected: usize,
    /// Cam kết rơi khỏi lộ trình khi cắt `E_h`: vi phạm bất biến `S^cont ∈ F(X_h)`. Phải bằng 0.
    pub commitment_violations: usize,
    /// Số epoch phải sửa chữa cứu hộ vì kế hoạch tiếp diễn thiếu cam kết. Phải bằng 0.
    pub continuation_repairs: usize,
    /// Số chuyến xe tải đang chạy không tách được khi cắt `E_h` nên bị khoá cả chuyến. Phải bằng 0.
    pub split_failures: usize,
    // Bộ đếm hoạt động (REV-3, REV-12): chỉ đọc trạng thái, không rút số ngẫu nhiên, không đổi thứ tự tính của tìm kiếm.
    // Mỗi đơn được quyết định đúng một lần, ở epoch nó được hé lộ; phân loại đo trên kế hoạch tiếp diễn `S^cont` của epoch đó.
    /// Đơn bị từ chối mà `S^cont` không có vị trí chèn đơn lẻ khả thi nào.
    pub rej_infeasible: usize,
    /// Đơn bị từ chối có vị trí khả thi trong `S^cont` nhưng `ΔP^S` tốt nhất `≤ ε_P` (không có lãi khi đi riêng).
    pub rej_unprofitable: usize,
    /// Đơn bị từ chối dù có chèn đơn lẻ có lãi vào `S^cont` (phần còn lại: tranh chấp năng lực / thời gian với đơn khác).
    pub rej_capacity: usize,
    /// Đơn được nhận mà lần chèn gần nhất là một nửa của cặp PAR-SP-R; `pair_neg_accepted` là phần trong đó cả hai đơn đều lỗ khi
    /// đi riêng (`Admission::NegativePair`). Đếm theo đơn, không theo cặp.
    pub pair_accepted: usize,
    pub pair_neg_accepted: usize,
    /// `Σ (t_h − t_i^rel)` trên mọi đơn đã quyết định: độ trễ quyết định do lưới `t_h = hT/H`.
    pub decision_delay_sum: f64,
    /// Số đơn được nhận theo tam phân vị khoảng cách tới kho `d(0, i)` (gần / giữa / xa; xếp hạng trong instance).
    pub accepted_by_tertile: [usize; 3],
}

/// Một lần chạy trọn chân trời của một instance với một phương pháp, một bộ tham số và một seed.
pub struct Simulator {
    /// Lời giải hiện tại `S = (E_h, R)`; giữa hai epoch nó chính là kế hoạch đang được thực thi.
    pub state: VRPState,
    pub method: Method,
    pub params: AlgoParams,
    /// Seed gốc; mỗi epoch suy ra seed riêng trong `optimize`.
    pub seed: u32,
    /// Nhãn `instance | config | seed`, in kèm các dòng chẩn đoán `[BẤT BIẾN VỠ]`.
    pub label: String,
    pub stats: SimulatorStats,
    /// Tam phân vị khoảng cách tới kho của từng yêu cầu (0 gần, 1 giữa, 2 xa), cho bộ đếm `accepted_by_tertile`.
    tertile: Vec<usize>,
}

impl Simulator {
    /// Dựng trạng thái ban đầu: mọi yêu cầu ở lớp `Unrevealed`, chưa có chuyến nào; `run_epoch(0)` hé lộ các đơn tĩnh.
    pub fn new(data: &RawInput, method: Method, params: AlgoParams, seed: u32) -> Self {
        let mut state = VRPState::new(data, MAX_WAIT_TIME);
        state.unserved.clear();
        state.class.iter_mut().for_each(|c| *c = RequestClass::Unrevealed);
        let tertile = Self::distance_tertiles(&state);
        Self { state, method, params, seed, label: String::new(), stats: SimulatorStats::default(), tertile }
    }

    /// Tam phân vị của `d(0, i)`: xếp hạng `k` (tăng dần, hoà thì mã nhỏ trước) thuộc nhóm `⌊3k/n⌋`.
    fn distance_tertiles(state: &VRPState) -> Vec<usize> {
        let n = state.requests.len();
        let mut order: Vec<usize> = (0..n).collect();
        order.sort_by(|&a, &b| state.dist_matrix[0][a + 1].total_cmp(&state.dist_matrix[0][b + 1]).then(a.cmp(&b)));
        let mut out = vec![0; n];
        for (rank, &i) in order.iter().enumerate() {
            out[i] = 3 * rank / n.max(1);
        }
        out
    }

    /// Số yêu cầu do drone phục vụ và tổng giá trị của chúng trong lời giải hiện tại (cuối chân trời: toàn bộ kế hoạch đã chạy).
    pub fn drone_service(&self) -> (usize, f64) {
        let stops = self.state.drone_trips.iter().flatten().flat_map(|t| &t.stops);
        stops.fold((0, 0.0), |(n, v), &r| (n + 1, v + self.state.requests[r].value))
    }

    /// `T`: trường `close` của instance; nếu thiếu thì lấy mốc muộn nhất trong dữ liệu (`ℓ_i` hoặc `t^rel`).
    pub fn horizon(&self) -> f64 {
        if self.state.close_time.is_finite() && self.state.close_time > 0.0 {
            return self.state.close_time;
        }
        self.state.requests.iter().map(|r| f64::max(r.time_window_end, r.request_time)).fold(0.0, f64::max)
    }

    // -----------------------------------------------------------------------------
    // Vòng chân trời cuốn: lặp qua các thời điểm quyết định
    // -----------------------------------------------------------------------------

    /// Chạy đủ `H + 1` thời điểm quyết định `t_0, …, t_H` (`H = params.epochs`, tối thiểu 1).
    pub fn run(&mut self) -> &VRPState {
        for h in 0..=self.params.epochs.max(1) {
            self.run_epoch(h);
        }
        &self.state
    }

    /// Một thời điểm quyết định: đặt `current_time = t_h`, hé lộ đơn có `t^rel ≤ t_h`, rồi `optimize`.
    pub fn run_epoch(&mut self, h: usize) {
        let big_h = self.params.epochs.max(1);
        self.state.current_time = self.horizon() * h as f64 / big_h as f64;
        let now = self.state.current_time;
        let due: Vec<usize> = self.state.requests.iter().filter(|r| r.request_time <= now).map(|r| r.id).collect();
        for id in due {
            self.state.reveal_request(id);
        }
        self.optimize();
    }

    // -----------------------------------------------------------------------------
    // Cắt E_h: tách mỗi làn xe thành phần cố định và phần sửa được
    // -----------------------------------------------------------------------------

    /// Tách xe tải đang đi cung `(u, v)`, `v = stops[idx]`, thành phần đã thực thi `(…, v)` thuộc `E_h`
    /// và phần dư sửa được `(v, i_1, …, 0)`. Phần dư mang theo tải, hạn `L^W` của hàng đã lấy và giờ rời `v`.
    /// Trả `None` nếu một trong hai phần không lập được lịch; khi đó phía gọi khoá cả chuyến thay vì bỏ khách.
    fn split_running_truck(trip: &Trip, idx: usize, c: &Ctx) -> Option<(Trip, Trip)> {
        let boundary = trip.stops[idx];
        // Bước 1: phần đã thực thi `(…, v)` giữ nguyên giờ khởi hành đã chạy, không quay về kho.
        let mut prefix = Trip { stops: trip.stops[..=idx].to_vec(), returns_to_depot: false, ..trip.clone() };
        if !prefix.eval_fixed_dep(c) {
            return None;
        }
        // Bước 2: giờ rời nút biên `v` = lúc phục vụ xong `v`.
        let leave_v = prefix.service_times.last().map_or(prefix.return_time, |&s| s + c.requests[boundary].service_dur);
        // Bước 3: hạn về kho: mọi món hàng đã lấy phải về kho trong `L^W` kể từ lúc phục vụ xong (`a_i + s_i`).
        let deadline =
            prefix.service_times.iter().zip(&prefix.stops).map(|(&s, &r)| s + c.requests[r].service_dur + c.max_wait).fold(prefix.inherited_deadline, f64::min);
        // Bước 4: phần dư bắt đầu từ `v` (nút `boundary + 1` trong ma trận khoảng cách), thừa kế tải và hạn.
        let mut residual = Trip::new(trip.stops[idx + 1..].to_vec(), leave_v);
        residual.start_node = boundary + 1;
        residual.start_time = leave_v;
        residual.inherited_load = prefix.total_load;
        residual.inherited_deadline = deadline;
        // Giữ phần dư cả khi rỗng `(v, 0)`: chặng `v → kho` là chi phí có thật.
        residual.eval(c).then_some((prefix, residual))
    }

    /// Chia các operation của một xe thành: phần cố định (`E_h`), phần sửa được, khách bị rơi (chỉ khác rỗng khi
    /// bất biến vỡ), và số chuyến đang chạy phải khoá cả chuyến vì không tách được.
    /// Ba trường hợp theo thứ tự: chuyến đã về kho; chuyến đã khởi hành (khoá, hoặc tách nếu là xe tải); chuyến tương lai.
    fn split_lane(&self, trips: &[Trip], v: VehicleType) -> (Vec<Trip>, Vec<Trip>, Vec<usize>, usize) {
        let now = self.state.current_time;
        let c = self.state.ctx(v);
        let (mut fixed, mut open, mut dropped): (Vec<Trip>, Vec<Trip>, Vec<usize>) = (Vec::new(), Vec::new(), Vec::new());
        let mut unsplit = 0;
        for trip in trips {
            if trip.return_time <= now {
                // Trường hợp 1: chuyến đã về kho trước `t_h`, hoàn toàn thuộc `E_h`.
                fixed.push(trip.clone());
            } else if trip.has_departed(now) {
                // Trường hợp 2: chuyến đã khởi hành.
                // Drone đã cất cánh: khoá cả chuyến. Phần đã thực thi tách ở epoch trước cũng giữ nguyên
                // (phần dư của nó đã là chuyến kế tiếp).
                // Nút biên `v`: điểm dừng đầu tiên chưa phục vụ xong. Nếu xe tải đã ở đó (đang phục vụ hoặc chờ
                // cửa sổ mở) thì hoạt động ấy thuộc `E_h` và kế hoạch tiếp tục từ `v`; ngược lại xe đang trên cung tới `v`.
                let heading = (0..trip.stops.len()).find(|&i| trip.service_times[i] + c.requests[trip.stops[i]].service_dur > now);
                let needs_split = v == VehicleType::Truck && trip.returns_to_depot && heading.is_some();
                match heading.filter(|_| needs_split).and_then(|idx| Self::split_running_truck(trip, idx, &c)) {
                    Some((prefix, residual)) => {
                        fixed.push(prefix);
                        open.push(residual);
                    }
                    // Không tách được (hoặc không cần tách): khoá cả chuyến. Lịch đang chạy vẫn khả thi;
                    // bỏ khách của nó sẽ phá cam kết.
                    None => {
                        unsplit += usize::from(needs_split);
                        fixed.push(trip.clone());
                    }
                }
            } else {
                // Trường hợp 3: chuyến chưa khởi hành. Giờ khởi hành sớm nhất là `max(t_h, giờ về chuyến trước + δ^m)`;
                // phần dư không quay vòng và không khởi hành sớm hơn giờ đã định. Lập lại lịch; thất bại thì khách rơi ra.
                let mut t = trip.clone();
                let prev_ret = open.last().or(fixed.last()).map_or(0.0, |p| p.return_time);
                let earliest = f64::max(now, t.earliest_start(prev_ret, c.mode.turnaround));
                t.depart_time = if t.is_residual() { f64::max(t.depart_time, earliest) } else { earliest };
                if t.eval(&c) {
                    open.push(t);
                } else {
                    dropped.extend(t.stops);
                }
            }
        }
        (fixed, open, dropped, unsplit)
    }

    // -----------------------------------------------------------------------------
    // Tối ưu một epoch: cắt E_h, khoá, kiểm bất biến, gọi CP-HLNS, chốt nhận/từ chối
    // -----------------------------------------------------------------------------

    /// Phần chính của một epoch, sau khi đã hé lộ đơn. Thứ tự các bước là bắt buộc: khoá phải sau khi cắt,
    /// kiểm hoàn chỉnh phải sau khi khoá, và chốt nhận/từ chối chỉ sau khi `solve_epoch` trả `S^best`.
    fn optimize(&mut self) {
        // Bước 1: cắt `E_h` trên từng làn xe; thay làn bằng phần cố định nối với phần sửa được.
        let mut dropped = Vec::new();
        for v in [VehicleType::Truck, VehicleType::Drone] {
            for i in 0..self.state.fleet(v).len() {
                let (fixed, open, d, unsplit) = self.split_lane(&self.state.fleet(v)[i], v);
                dropped.extend(d);
                if unsplit > 0 {
                    self.stats.split_failures += unsplit;
                    eprintln!(
                        "[BẤT BIẾN VỠ] [{}] t={:.1}: {} chuyến xe tải đang chạy không tách được, khoá cả chuyến",
                        self.label, self.state.current_time, unsplit
                    );
                }
                let lane = self.state.lane_mut(v, i);
                *lane = fixed;
                lane.extend(open);
            }
        }
        // Bước 2: khách bị rơi quay lại `unserved`; nếu là cam kết thì đếm là vi phạm bất biến.
        for &r in &dropped {
            if self.state.class[r].is_committed() {
                self.stats.commitment_violations += 1;
                eprintln!("[BẤT BIẾN VỠ] [{}] t={:.1}: cam kết {} rơi khỏi lộ trình khi cắt trạng thái", self.label, self.state.current_time, r);
            }
            self.state.unserved.insert(r);
        }
        // Bước 3: biên `E_h` đã cố định, cam kết nằm ngoài phần sửa được thành `N^lock`.
        self.state.lock_executed_requests();
        self.stats.epochs += 1;

        // Bước 4: lưới an toàn. Ở trạng thái đúng, kế hoạch tiếp diễn luôn hoàn chỉnh; nếu không thì sửa chữa cứu hộ.
        if !self.state.is_complete() {
            self.stats.continuation_repairs += 1;
            eprintln!(
                "[BẤT BIẾN VỠ] [{}] t={:.1}: kế hoạch tiếp diễn thiếu cam kết {:?}",
                self.label,
                self.state.current_time,
                self.state.unassigned_committed()
            );
            let mut rng = crate::common::Rng::new(self.seed ^ 0x9E37_79B9);
            let _ = cphlns::repair::repair(&mut self.state, &mut rng, cphlns::repair::RepairRule::Cheapest);
            self.stats.commitment_violations += self.state.unassigned_committed().len();
        }

        // Bộ đếm REV-3 (chỉ đọc `S^cont`, trước tìm kiếm): mỗi đơn mới được phân loại theo chèn đơn lẻ tốt nhất vào `S^cont`
        // (0 = không khả thi, 1 = khả thi nhưng không có lãi, 2 = có lãi), cộng độ trễ quyết định `t_h − t^rel`.
        let new_requests: Vec<(usize, u8)> = self
            .state
            .unassigned_new()
            .into_iter()
            .map(|i| {
                let value = self.state.requests[i].value;
                let best = crate::insertion::feasible_positions(&self.state, i).iter().map(|p| value - p.delta_cost).fold(f64::NEG_INFINITY, f64::max);
                self.stats.decision_delay_sum += self.state.current_time - self.state.requests[i].request_time;
                (i, if best == f64::NEG_INFINITY { 0 } else if best <= self.params.eps_profit { 1 } else { 2 })
            })
            .collect();

        // Bước 5: CP-HLNS trong epoch (Algorithm 5), seed riêng cho epoch suy ra từ seed gốc.
        let seed = self.seed.wrapping_add(self.stats.epochs as u32).wrapping_mul(2_654_435_761);
        let (best, s) = cphlns::solve_epoch(&self.state, &self.params, self.method, seed);
        self.state = best;
        self.stats.search.add(&s);

        // Bước 6: đơn mới nằm trong `S^best` thành cam kết, còn lại bị từ chối vĩnh viễn.
        let (accepted, rejected) = self.state.finalize_admissions();
        self.stats.accepted += accepted;
        self.stats.rejected += rejected;
        for (i, class) in new_requests {
            if self.state.class[i] == RequestClass::Rejected {
                *[&mut self.stats.rej_infeasible, &mut self.stats.rej_unprofitable, &mut self.stats.rej_capacity][class as usize] += 1;
            } else {
                self.stats.accepted_by_tertile[self.tertile[i]] += 1;
                self.stats.pair_accepted += usize::from(self.state.admission[i] != Admission::Single);
                self.stats.pair_neg_accepted += usize::from(self.state.admission[i] == Admission::NegativePair);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // Kiểm vòng chân trời cuốn: hé lộ đúng lúc, mọi đơn được quyết định, và quy tắc cắt `E_h` cho xe tải đang chạy.

    #[test]
    fn requests_are_revealed_on_time_and_all_are_decided_by_the_end() {
        let input = RawInput {
            requests: vec![
                vec![50.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1_000.0, 500.0, 0.0],
                vec![60.0, 0.0, 1.0, 0.0, 400.0, 0.0, 1_000.0, 500.0, 0.0],
                vec![70.0, 0.0, 1.0, 0.0, 900.0, 0.0, 1_000.0, 500.0, 0.0],
            ],
            truck_vel: 10.0,
            truck_cap: 100.0,
            truck_num: 1,
            close: Some(2_000.0),
            ..Default::default()
        };
        let params = AlgoParams { epochs: 4, epoch_time_limit: 0.05, ..Default::default() };
        let mut sim = Simulator::new(&input, Method::Full, params, 1);
        sim.run_epoch(0);
        assert_eq!(sim.state.class[1], RequestClass::Unrevealed, "đơn 1 chỉ xuất hiện lúc t = 400");
        sim.run_epoch(1); // t = 500
        assert_ne!(sim.state.class[1], RequestClass::Unrevealed);
        sim.run_epoch(2);
        sim.run_epoch(3);
        sim.run_epoch(4);
        assert!(sim.state.class.iter().all(|c| matches!(c, RequestClass::Flexible | RequestClass::Locked | RequestClass::Rejected)));
        assert_eq!(sim.stats.commitment_violations, 0);
        assert_eq!(sim.stats.accepted + sim.stats.rejected, 3);
    }

    /// Bộ đếm REV-3 chỉ ghi log: phân rã từ chối cộng lại bằng số từ chối, nhận theo tam phân vị cộng lại bằng số nhận.
    #[test]
    fn activity_counters_partition_the_decisions() {
        let input = RawInput {
            requests: (1..=12).map(|i| vec![60.0 * i as f64, 0.0, 30.0, 0.0, 100.0 * (i % 4) as f64, 0.0, 3_000.0, 150.0 * i as f64, 0.0]).collect(),
            truck_vel: 1.0,
            truck_cap: 100.0,
            truck_num: 1,
            close: Some(3_000.0),
            ..Default::default()
        };
        let params = AlgoParams { epochs: 4, epoch_time_limit: 1.0, max_iterations: 30, ..Default::default() };
        for method in [Method::GreedyPar, Method::Standard, Method::Full, Method::GreedyParLs] {
            let mut sim = Simulator::new(&input, method, params, 3);
            sim.run();
            let s = &sim.stats;
            assert_eq!(s.accepted + s.rejected, 12, "{:?}", method);
            assert!(s.rejected > 0, "instance phải có đơn bị từ chối");
            assert_eq!(s.rej_infeasible + s.rej_unprofitable + s.rej_capacity, s.rejected, "{:?}", method);
            assert_eq!(s.accepted_by_tertile.iter().sum::<usize>(), s.accepted, "{:?}", method);
            assert!(s.pair_neg_accepted <= s.pair_accepted && s.pair_accepted <= s.accepted);
            assert!(s.search.jcar_new_gain <= s.search.jcar_accepted && s.search.jcar_accepted <= s.search.jcar_success);
            assert!(s.search.jcar_success <= s.search.jcar_invocations);
            assert!(s.decision_delay_sum >= 0.0);
        }
    }

    /// Khách biên `v` của xe tải đang chạy chưa được phục vụ tại `t_h` nhưng bị phép cắt cố định, nên phải là `N^lock`;
    /// nếu không, lớp yêu cầu và `Q(S)` sẽ lệch nhau.
    #[test]
    fn the_boundary_customer_of_a_running_truck_is_locked_not_flexible() {
        let input = RawInput {
            requests: vec![vec![300.0, 0.0, 1.0, 0.0, 0.0, 0.0, 4_000.0, 50_000.0, 0.0], vec![1_500.0, 0.0, 1.0, 0.0, 0.0, 0.0, 4_000.0, 50_000.0, 0.0]],
            truck_vel: 1.0,
            truck_cap: 100.0,
            truck_num: 1,
            close: Some(4_000.0),
            ..Default::default()
        };
        let params = AlgoParams { epochs: 4, epoch_time_limit: 0.05, ..Default::default() };
        let mut sim = Simulator::new(&input, Method::Full, params, 1);
        sim.run_epoch(0);
        let trip = &sim.state.truck_trips[0][0];
        assert_eq!(trip.stops, vec![0, 1], "cả hai đơn vào cùng một chuyến");
        assert!(trip.arrival_times[1] > 1_000.0, "lúc t_1 xe vẫn đang trên cung tới khách 1");

        sim.run_epoch(1); // t_1 = 1 000
        assert!(!sim.state.truck_trips[0][0].returns_to_depot, "phần đã thực thi thuộc E_h");
        assert_eq!(sim.state.class[0], RequestClass::Locked);
        assert_eq!(sim.state.class[1], RequestClass::Locked, "khách biên v cũng bị E_h phủ");
        assert!(sim.state.removable_requests().is_empty());
        assert_eq!(sim.stats.commitment_violations, 0);
    }

    /// Xe tải đang phục vụ khách `u` tại `t_h` chưa lên cung kế tiếp: chỉ `u` bị cố định, phần sau vẫn sửa được.
    #[test]
    fn a_truck_serving_a_customer_keeps_the_following_stops_modifiable() {
        let input = RawInput {
            requests: (1..=3).map(|i| vec![100.0 * i as f64, 0.0, 1.0, 0.0, 0.0, 0.0, 10_000.0, 500.0, 50.0]).collect(),
            truck_vel: 1.0,
            truck_cap: 100.0,
            truck_num: 1,
            close: Some(10_000.0),
            ..Default::default()
        };
        let mut sim = Simulator::new(&input, Method::Full, AlgoParams::default(), 1);
        let mut trip = Trip::new(vec![0, 1, 2], 0.0);
        assert!(trip.eval(&sim.state.ctx(VehicleType::Truck)));
        sim.state.current_time = trip.service_times[1] + 10.0; // đang phục vụ khách 1 (tới lúc 250, rời lúc 300)
        let (fixed, open, dropped, unsplit) = sim.split_lane(&[trip], VehicleType::Truck);
        assert_eq!((dropped.len(), unsplit), (0, 0));
        assert_eq!(fixed[0].stops, vec![0, 1], "khách đang phục vụ thuộc E_h");
        assert_eq!(open[0].stops, vec![2], "khách sau đó vẫn điều chỉnh được");
        assert_eq!(open[0].start_node, 2);
        assert!((open[0].start_time - 300.0).abs() < 1e-9);
    }
}
