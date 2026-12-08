// Created by Nguyễn Tùng Dương on 10/08/2026.
//! Độ không tương đồng chuẩn hoá `ρ_ij ∈ [0, 1]` (càng nhỏ càng giống nhau) và danh sách láng giềng đã sắp xếp.
//! Dựng một lần mỗi epoch trên `N^act` (yêu cầu mới + cam kết), ở đầu `cphlns::solve_epoch`; dùng bởi
//! `D_2` (gỡ đơn gần các đơn đã gỡ), PAR-SP-R (chọn `K` đối tác gần nhất cho một anchor) và JCAR.
//! Ứng với mục "Độ không tương đồng chuẩn hoá" ở Chương 3 luận văn.
//!
//! `ρ_ij` là trung bình của bốn thành phần, mỗi thành phần đã chuẩn hoá về `[0, 1]`:
//! thời gian đi lại (xe tải), cửa sổ thời gian (trung bình độ lệch `e` và `ℓ`), thời gian phục vụ `s`,
//! và khác biệt khả năng drone (0 hoặc 1).

use crate::common::VRPState;

/// Bảng `ρ` của một epoch; chỉ số nội bộ là vị trí trong `N^act`, còn API nhận và trả mã yêu cầu.
pub struct Relatedness {
    /// `rho[a][b]` với `a`, `b` là chỉ số trong `N^act`.
    rho: Vec<Vec<f64>>,
    /// mã yêu cầu → chỉ số trong `N^act`; `usize::MAX` nếu yêu cầu không hoạt động.
    slot_of: Vec<usize>,
    /// `sorted[a]`: mã các yêu cầu khác, tăng dần theo `ρ`, hoà thì theo mã (để tất định).
    sorted: Vec<Vec<usize>>,
}

impl Relatedness {
    /// Dựng bảng `ρ` và danh sách láng giềng; `O(|N^act|² log|N^act|)`, một lần mỗi epoch.
    pub fn build(state: &VRPState) -> Self {
        let active = state.active_requests();
        let n = active.len();
        let mut slot_of = vec![usize::MAX; state.requests.len()];
        for (slot, &id) in active.iter().enumerate() {
            slot_of[id] = slot;
        }
        let req = |a: usize| &state.requests[active[a]];
        // Bước 1: thành phần khoảng cách, chuẩn hoá theo giá trị lớn nhất trên mọi cặp.
        // thời gian đi lại của xe tải, đối xứng hoá: mọi yêu cầu đều phục vụ được bằng xe tải
        let travel = |a: usize, b: usize| {
            let (ia, ib) = (active[a] + 1, active[b] + 1);
            (state.dist_matrix[ia][ib] + state.dist_matrix[ib][ia]) / (2.0 * state.truck.vel)
        };
        let mut max_travel = 0.0f64;
        for a in 0..n {
            for b in a + 1..n {
                max_travel = max_travel.max(travel(a, b));
            }
        }
        // Bước 2: biên độ (max − min) của `e`, `ℓ`, `s` trên `N^act`, dùng làm mẫu số chuẩn hoá.
        let range = |f: fn(&crate::common::Request) -> f64| -> f64 {
            if n == 0 {
                return 0.0;
            }
            let (lo, hi) = active.iter().fold((f64::INFINITY, f64::NEG_INFINITY), |(lo, hi), &id| {
                let x = f(&state.requests[id]);
                (lo.min(x), hi.max(x))
            });
            hi - lo
        };
        let (range_e, range_l, range_s) = (range(|r| r.time_window_start), range(|r| r.time_window_end), range(|r| r.service_dur));
        // biên độ bằng 0 nghĩa là thành phần đó không phân biệt được gì: quy ước bằng 0
        let ratio = |num: f64, den: f64| if den > 0.0 { num / den } else { 0.0 };

        // Bước 3: `ρ_ab` = trung bình bốn thành phần đã chuẩn hoá.
        let mut rho = vec![vec![0.0; n]; n];
        // clippy báo nhầm: mỗi bước ghi cả `rho[a][b]` lẫn `rho[b][a]`
        #[allow(clippy::needless_range_loop)]
        for a in 0..n {
            for b in a + 1..n {
                let (ra, rb) = (req(a), req(b));
                let dist = ratio(travel(a, b), max_travel);
                let d_e = ratio((ra.time_window_start - rb.time_window_start).abs(), range_e);
                let d_l = ratio((ra.time_window_end - rb.time_window_end).abs(), range_l);
                let tw = (d_e + d_l) / 2.0;
                let serv = ratio((ra.service_dur - rb.service_dur).abs(), range_s);
                let elig = if ra.can_drone == rb.can_drone { 0.0 } else { 1.0 };
                let v = (dist + tw + serv + elig) / 4.0;
                rho[a][b] = v;
                rho[b][a] = v;
            }
        }
        // Bước 4: với mỗi yêu cầu, sắp các yêu cầu còn lại theo `ρ` tăng dần.
        let sorted = (0..n)
            .map(|a| {
                let mut others: Vec<usize> = (0..n).filter(|&b| b != a).collect();
                others.sort_by(|&x, &y| rho[a][x].partial_cmp(&rho[a][y]).unwrap_or(std::cmp::Ordering::Equal).then_with(|| active[x].cmp(&active[y])));
                others.into_iter().map(|b| active[b]).collect()
            })
            .collect();
        Self { rho, slot_of, sorted }
    }

    /// `ρ_ij`; trả `1.0` (xa nhất) nếu một trong hai nằm ngoài `N^act`.
    pub fn rho(&self, i: usize, j: usize) -> f64 {
        let (a, b) = (self.slot_of[i], self.slot_of[j]);
        if a == usize::MAX || b == usize::MAX {
            1.0
        } else {
            self.rho[a][b]
        }
    }

    /// Các yêu cầu khác, tăng dần theo `ρ_{i·}`; rỗng nếu `i` nằm ngoài `N^act`.
    pub fn neighbours_of(&self, i: usize) -> &[usize] {
        match self.slot_of[i] {
            usize::MAX => &[],
            a => &self.sorted[a],
        }
    }

    /// `ρ_k(R) = min_{r ∈ R} ρ_kr`: độ gần của `k` tới tập đã gỡ `R` (dùng trong `D_2`); `INFINITY` nếu `R` rỗng.
    pub fn rho_to_set(&self, k: usize, removed: &[usize]) -> f64 {
        removed.iter().map(|&r| self.rho(k, r)).fold(f64::INFINITY, f64::min)
    }
}

// Test: tính chất của `ρ` (đối xứng, trong `[0, 1]`, bằng 0 trên đường chéo), trọng số từng thành phần và trường hợp suy biến.
#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::RawInput;

    fn state(rows: Vec<Vec<f64>>) -> VRPState {
        let input = RawInput { requests: rows, truck_vel: 1.0, truck_cap: 100.0, truck_num: 1, close: Some(100_000.0), ..Default::default() };
        VRPState::new(&input, f64::INFINITY)
    }

    #[test]
    fn rho_is_symmetric_normalised_and_zero_on_the_diagonal() {
        let rel = Relatedness::build(&state(vec![
            vec![10.0, 0.0, 1.0, 1.0, 0.0, 0.0, 100.0, 0.0, 5.0],
            vec![90.0, 0.0, 1.0, 0.0, 0.0, 50.0, 200.0, 0.0, 30.0],
            vec![50.0, 0.0, 1.0, 1.0, 0.0, 20.0, 150.0, 0.0, 10.0],
        ]));
        for i in 0..3 {
            assert!(rel.rho(i, i).abs() < 1e-12);
            for j in 0..3 {
                assert!((0.0..=1.0).contains(&rel.rho(i, j)));
                assert!((rel.rho(i, j) - rel.rho(j, i)).abs() < 1e-12);
            }
        }
    }

    #[test]
    fn identical_requests_are_maximally_related() {
        let rel = Relatedness::build(&state(vec![
            vec![10.0, 0.0, 1.0, 1.0, 0.0, 0.0, 100.0, 0.0, 5.0],
            vec![10.0, 0.0, 1.0, 1.0, 0.0, 0.0, 100.0, 0.0, 5.0],
            vec![500.0, 0.0, 1.0, 0.0, 0.0, 400.0, 900.0, 0.0, 90.0],
        ]));
        assert!(rel.rho(0, 1).abs() < 1e-12);
        assert!(rel.rho(0, 2) > rel.rho(0, 1));
        assert_eq!(rel.neighbours_of(0), &[1, 2]);
    }

    #[test]
    fn eligibility_mismatch_contributes_exactly_one_quarter() {
        let rel = Relatedness::build(&state(vec![vec![10.0, 0.0, 1.0, 1.0, 0.0, 0.0, 100.0, 0.0, 5.0], vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 100.0, 0.0, 5.0]]));
        assert!((rel.rho(0, 1) - 0.25).abs() < 1e-12);
    }

    #[test]
    fn rho_to_set_takes_the_minimum_over_the_removed_set() {
        let rel = Relatedness::build(&state(vec![
            vec![10.0, 0.0, 1.0, 1.0, 0.0, 0.0, 100.0, 0.0, 0.0],
            vec![20.0, 0.0, 1.0, 1.0, 0.0, 0.0, 100.0, 0.0, 0.0],
            vec![900.0, 0.0, 1.0, 1.0, 0.0, 0.0, 100.0, 0.0, 0.0],
        ]));
        assert_eq!(rel.rho_to_set(0, &[]), f64::INFINITY);
        assert!((rel.rho_to_set(0, &[1, 2]) - rel.rho(0, 1).min(rel.rho(0, 2))).abs() < 1e-12);
    }

    #[test]
    fn degenerate_single_request_epoch_does_not_produce_nan() {
        let rel = Relatedness::build(&state(vec![vec![10.0, 0.0, 1.0, 1.0, 0.0, 0.0, 100.0, 0.0, 5.0]]));
        assert!(rel.neighbours_of(0).is_empty());
        assert!(rel.rho(0, 0).is_finite());
    }
}
