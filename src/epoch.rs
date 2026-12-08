// Created by Nguyễn Tùng Dương on 10/08/2026.
//! Phân lớp yêu cầu theo từng thời điểm quyết định (epoch) và các tập suy ra từ lớp.
//!
//! - Lớp của một yêu cầu: `Unrevealed` → `New` (`N^new`) → `Flexible` (`N^flex`) → `Locked` (`N^lock`),
//!   hoặc `New` → `Rejected`. Cam kết `N^com = N^flex ⊍ N^lock` không bao giờ bị bỏ.
//! - Các tập dùng trong thuật toán: `Q(S)` (`removable_requests`), `U^new(S)` (`unassigned_new`),
//!   `U^com(S̄)` (`unassigned_committed`), lợi nhuận gia tăng `P_h(S)` (`incremental_profit`).
//! - Sổ sách đầu/cuối epoch: hé lộ đơn (`reveal_request`), khoá cam kết nằm trong `E_h`
//!   (`lock_executed_requests`), chốt nhận/từ chối (`finalize_admissions`).
//!
//! Vị trí trong luồng chạy (mustread/guide.md, mục 3): `Simulator::run_epoch` gọi `reveal_request`; `optimize` gọi
//! `lock_executed_requests` sau khi cắt `E_h` và `finalize_admissions` sau `solve_epoch`.
//! Đặc tả: Problem.pdf §1.3 (cam kết và ba lớp yêu cầu); luận văn Chương 2, mục "Cam kết và ba lớp yêu cầu"
//! và "Kế hoạch tiếp diễn và lợi nhuận gia tăng".

use crate::common::VRPState;

// -----------------------------------------------------------------------------
// Lớp yêu cầu: trạng thái của một yêu cầu tại epoch hiện tại
// -----------------------------------------------------------------------------

/// Lớp của một yêu cầu tại epoch hiện tại; lưu trong `VRPState::class`, chỉ số theo id yêu cầu.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RequestClass {
    /// Chưa hé lộ: `t_i^rel > t_h`; thuật toán chưa biết tới yêu cầu này.
    Unrevealed,
    /// `N^new`: vừa hé lộ, tuỳ chọn trong epoch này (được xếp vào lời giải cuối epoch nghĩa là được nhận).
    New,
    /// `N^flex`: đã nhận, chưa thực thi; toán tử được gỡ ra và chèn lại, nhưng bắt buộc phải được phục vụ.
    Flexible,
    /// `N^lock`: đã nhận và bị `E_h` phủ (hàng đã lấy, hoặc nằm trên chuyến đã khởi hành); không toán tử nào đụng tới.
    Locked,
    /// Bị từ chối vĩnh viễn, rời khỏi hệ thống.
    Rejected,
}

impl RequestClass {
    /// Là cam kết: `N^com = N^flex ⊍ N^lock`.
    #[inline]
    pub fn is_committed(self) -> bool {
        matches!(self, RequestClass::Flexible | RequestClass::Locked)
    }

    /// Thuộc `Q(S) = A_h(S) ⊍ N^flex` nếu nằm trong phần sửa được của kế hoạch (`removable_requests` kiểm thêm vị trí).
    #[inline]
    pub fn is_removable(self) -> bool {
        matches!(self, RequestClass::New | RequestClass::Flexible)
    }
}

// -----------------------------------------------------------------------------
// Các tập suy ra từ lớp: Q(S), U^new(S), U^com(S̄), tính hoàn chỉnh và lợi nhuận gia tăng
// -----------------------------------------------------------------------------

impl VRPState {
    /// Mọi id có lớp `class`, tăng dần.
    fn ids_in_class(&self, class: RequestClass) -> Vec<usize> {
        (0..self.requests.len()).filter(|&i| self.class[i] == class).collect()
    }

    /// Các id chưa được xếp (`unserved`) có lớp `class`, sắp tăng dần để thứ tự duyệt (và do đó kết quả) tất định.
    fn unserved_in_class(&self, class: RequestClass) -> Vec<usize> {
        let mut out: Vec<usize> = self.unserved.iter().copied().filter(|&i| self.class[i] == class).collect();
        out.sort_unstable();
        out
    }

    /// `Q(S)`: yêu cầu được phép gỡ, tức nằm sau biên `E_h` (từ `first_modifiable_pos` trở đi) và không bị khoá.
    /// Dùng chung vị từ `first_modifiable_pos` với `lock_executed_requests`, nên hai bên không thể lệch nhau.
    pub fn removable_requests(&self) -> Vec<usize> {
        let now = self.current_time;
        let mut out = Vec::new();
        for (_, _, trips) in self.vehicles() {
            for trip in trips {
                let Some(from) = trip.first_modifiable_pos(now) else { continue };
                out.extend(trip.stops[from..].iter().copied().filter(|&r| self.class[r].is_removable()));
            }
        }
        out
    }

    /// `U^new(S)`: yêu cầu mới chưa được xếp, id tăng dần; là tập ứng viên của PAR-SP-R.
    pub fn unassigned_new(&self) -> Vec<usize> {
        self.unserved_in_class(RequestClass::New)
    }

    /// `U^com(S̄)`: cam kết linh hoạt chưa được xếp; chỉ khác rỗng ở lời giải dở dang (sau phá huỷ, trước sửa chữa).
    pub fn unassigned_committed(&self) -> Vec<usize> {
        self.unserved_in_class(RequestClass::Flexible)
    }

    /// Hoàn chỉnh khi mọi cam kết đều được phục vụ; yêu cầu mới không được xếp không tính (chúng sẽ bị từ chối).
    #[inline]
    pub fn is_complete(&self) -> bool {
        !self.unserved.iter().any(|&i| self.class[i] == RequestClass::Flexible)
    }

    /// `Σ_{i ∈ A_h(S)} v_i`: tổng giá trị các yêu cầu mới đang được xếp trong lời giải.
    pub fn admitted_new_value(&self) -> f64 {
        let mut value = 0.0;
        for &r in self.trips().flat_map(|t| &t.stops) {
            if self.class[r] == RequestClass::New {
                value += self.requests[r].value;
            }
        }
        value
    }

    /// `P_h(S) = Σ_{A_h(S)} v_i − (C_h(S) − C_h(S^cont))`, với `cont_cost = C_h(S^cont)` đo lúc đầu epoch.
    /// Khác `profit().net()`: cùng thứ tự so sánh nhưng khác thang đo, và `θ_{0,h}` của SA được định nghĩa trên thang `P_h`.
    pub fn incremental_profit(&self, cont_cost: f64) -> f64 {
        self.admitted_new_value() - (self.total_cost() - cont_cost)
    }

    /// Yêu cầu đang hoạt động: `N^act = N^com ∪ N^new` (đặc tả §1.3, §2.2). `N^com` chỉ gồm cam kết *chưa hoàn tất*:
    /// yêu cầu đã phục vụ xong và hàng đã về kho không còn trong `N^com`, dù vẫn mang lớp `Locked`.
    pub fn active_requests(&self) -> Vec<usize> {
        let finished = self.finished_requests();
        (0..self.requests.len())
            .filter(|&i| match self.class[i] {
                RequestClass::New | RequestClass::Flexible => true,
                RequestClass::Locked => !finished[i],
                _ => false,
            })
            .collect()
    }

    /// `finished[i]`: hàng của `i` đã về kho trước `t_h`. Phần đã thực thi của xe tải đang chạy không có chặng về;
    /// hàng của nó về kho cùng chuyến kế tiếp có quay về kho trên cùng làn (phần dư), nên lấy giờ về của chuyến đó.
    fn finished_requests(&self) -> Vec<bool> {
        let now = self.current_time;
        let mut finished = vec![false; self.requests.len()];
        for (_, _, trips) in self.vehicles() {
            for (k, trip) in trips.iter().enumerate() {
                let returned_at = trips[k..].iter().find(|t| t.returns_to_depot).map_or(f64::INFINITY, |t| t.return_time);
                if returned_at <= now {
                    for &r in &trip.stops {
                        finished[r] = true;
                    }
                }
            }
        }
        finished
    }

    /// Hé lộ một yêu cầu (`Unrevealed` → `New`, đưa vào `unserved`); không bao giờ hồi sinh đơn đã từ chối hay đã cam kết.
    pub fn reveal_request(&mut self, req_id: usize) {
        if self.class[req_id] == RequestClass::Unrevealed {
            self.class[req_id] = RequestClass::New;
            self.unserved.insert(req_id);
        }
    }

    /// Cuối epoch: yêu cầu mới đang được phục vụ thành cam kết (`Flexible`), phần còn lại bị từ chối vĩnh viễn
    /// và rời `unserved`. Trả về `(số nhận, số từ chối)`; `Simulator::optimize` cộng dồn vào thống kê.
    pub fn finalize_admissions(&mut self) -> (usize, usize) {
        let (mut accepted, mut rejected) = (0, 0);
        for id in self.ids_in_class(RequestClass::New) {
            if self.is_served(id) {
                self.class[id] = RequestClass::Flexible;
                accepted += 1;
            } else {
                self.class[id] = RequestClass::Rejected;
                self.unserved.remove(&id);
                rejected += 1;
            }
        }
        (accepted, rejected)
    }

    /// `N^lock`: cam kết nằm ngoài phần sửa được, tức được `E_h` phủ (đặc tả §1.3). Phải gọi sau khi cắt `E_h`:
    /// khách biên `v` của xe tải đang chạy chưa được phục vụ tại `t_h` nhưng đã cố định, nên cũng bị khoá.
    /// Dùng cùng vị từ `first_modifiable_pos` với `Q(S)`, nên lớp yêu cầu và `removable_requests` không thể lệch nhau.
    pub fn lock_executed_requests(&mut self) {
        let now = self.current_time;
        let mut to_lock = Vec::new();
        for (_, _, trips) in self.vehicles() {
            for trip in trips {
                let from = trip.first_modifiable_pos(now).unwrap_or(trip.stops.len());
                to_lock.extend_from_slice(&trip.stops[..from]);
            }
        }
        for r in to_lock {
            if self.class[r].is_committed() {
                self.class[r] = RequestClass::Locked;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::{RawInput, Trip};

    // Kiểm vòng đời lớp yêu cầu: chốt nhận/từ chối, khoá loại khỏi Q(S), tính hoàn chỉnh, hé lộ không hồi sinh đơn.

    /// Hai yêu cầu, một xe tải, cửa sổ rộng; mọi đơn ban đầu ở lớp `New` (mặc định của `VRPState::new`).
    fn two_request_state() -> VRPState {
        let input = RawInput {
            requests: vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 10_000.0, 500.0, 0.0], vec![20.0, 0.0, 1.0, 0.0, 0.0, 0.0, 10_000.0, 500.0, 0.0]],
            truck_vel: 1.0,
            truck_cap: 100.0,
            truck_num: 1,
            close: Some(10_000.0),
            ..Default::default()
        };
        VRPState::new(&input, f64::INFINITY)
    }

    #[test]
    fn finalize_admissions_commits_the_served_and_permanently_rejects_the_rest() {
        let mut state = two_request_state();
        state.truck_trips[0] = vec![Trip::new(vec![0], 0.0)];
        assert!(state.reconcile_all_trips());
        state.unserved.remove(&0);
        assert_eq!(state.finalize_admissions(), (1, 1));
        assert_eq!(state.class[0], RequestClass::Flexible);
        assert_eq!(state.class[1], RequestClass::Rejected);
        assert!(!state.unserved.contains(&1));
    }

    #[test]
    fn locked_requests_are_excluded_from_the_removable_set() {
        let mut state = two_request_state();
        state.truck_trips[0] = vec![Trip::new(vec![0], 0.0)];
        assert!(state.reconcile_all_trips());
        state.unserved.clear();
        state.finalize_admissions();
        state.current_time = state.truck_trips[0][0].arrival_times[0] + 1.0;
        state.lock_executed_requests();
        assert_eq!(state.class[0], RequestClass::Locked);
        assert!(!state.removable_requests().contains(&0));
    }

    /// Đặc tả §2.2: `ρ` chuẩn hoá trên `N^act`, mà `N^com` chỉ gồm yêu cầu chưa hoàn tất. Yêu cầu nằm trên chuyến đã về kho
    /// rời `N^act`; yêu cầu bị khoá nhưng hàng chưa về kho thì vẫn ở lại.
    #[test]
    fn requests_whose_items_returned_to_the_depot_leave_the_active_set() {
        let mut state = two_request_state();
        state.truck_trips[0] = vec![Trip::new(vec![0], 0.0), Trip::new(vec![1], 0.0)];
        assert!(state.reconcile_all_trips());
        state.unserved.clear();
        state.finalize_admissions();
        let (first, second) = (state.truck_trips[0][0].clone(), state.truck_trips[0][1].clone());
        // giữa chuyến thứ hai: chuyến đầu đã về kho, chuyến thứ hai đã khởi hành nhưng chưa về
        state.current_time = 0.5 * (second.depart_time + second.return_time);
        assert!(first.return_time <= state.current_time && second.depart_time < state.current_time);
        state.lock_executed_requests();
        assert_eq!((state.class[0], state.class[1]), (RequestClass::Locked, RequestClass::Locked));
        assert_eq!(state.active_requests(), vec![1]);
    }

    /// Phần đã thực thi (không có chặng về) hoàn tất khi phần dư nối tiếp nó về kho, không phải ngay khi xe rời nút cuối.
    #[test]
    fn an_executed_prefix_finishes_only_when_its_residual_returns() {
        let mut state = two_request_state();
        let mut prefix = Trip::new(vec![0], 0.0);
        prefix.returns_to_depot = false;
        let mut residual = Trip::new(vec![], 0.0);
        residual.start_node = 1;
        residual.start_time = 20.0;
        state.truck_trips[0] = vec![prefix, residual];
        assert!(state.reconcile_all_trips());
        state.class[0] = RequestClass::Locked;
        let ret = state.truck_trips[0][1].return_time;
        state.current_time = ret - 1.0;
        assert!(state.active_requests().contains(&0));
        state.current_time = ret + 1.0;
        assert!(!state.active_requests().contains(&0));
    }

    #[test]
    fn completeness_ignores_unassigned_new_requests_but_not_commitments() {
        let mut state = two_request_state();
        assert!(state.is_complete());
        assert_eq!(state.unassigned_new().len(), 2);
        state.class[1] = RequestClass::Flexible;
        assert!(!state.is_complete());
        assert_eq!(state.unassigned_committed(), vec![1]);
    }

    #[test]
    fn revealing_does_not_resurrect_a_rejected_or_committed_request() {
        let mut state = two_request_state();
        state.class[0] = RequestClass::Rejected;
        state.class[1] = RequestClass::Flexible;
        state.reveal_request(0);
        state.reveal_request(1);
        assert_eq!(state.class[0], RequestClass::Rejected);
        assert_eq!(state.class[1], RequestClass::Flexible);
    }
}
