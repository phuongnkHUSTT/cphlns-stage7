// Created by Nguyễn Tùng Dương on 24/05/2026.
//! Tầng DỮ LIỆU của bộ giải: mọi thứ mô tả một instance và một lời giải, chưa có thuật toán.
//! Các tầng trên (`epoch`, `insertion`, `cphlns`, `simulator`) chỉ dùng những gì được xuất ra ở đây.
//!
//! Chia theo khái niệm:
//! - `model`: `Request`, `Mode`, `RawInput`, `Profit` — một instance gồm những gì;
//! - `trip`: `Trip` và lịch trình của nó — một operation, kiểm khả thi, chèn thử, độ trễ cho phép;
//! - `state`: `VRPState` — lời giải `S = (E_h, R)` kèm tham số instance;
//! - `dissim`: độ không tương đồng `ρ_ij` và danh sách láng giềng;
//! - `rng`: bộ sinh số ngẫu nhiên tái lập được trên mọi máy.

pub mod dissim;
mod model;
mod rng;
mod state;
mod trip;

pub use model::{RawInput, Request, VehicleType};
pub use rng::Rng;
pub use state::{Admission, VRPState};
pub use trip::{check_downstream_feasibility, earliest_next_departure, Ctx, Trip};

/// Các instance nhỏ dùng chung cho unit test của `trip` và `state`.
#[cfg(test)]
pub mod test_support {
    use super::{RawInput, VRPState};

    /// Một xe tải (vận tốc 1, sức chứa 100), không drone; mỗi dòng của `rows` là một yêu cầu theo định dạng tệp JSON gốc.
    pub fn state_from_rows(rows: Vec<Vec<f64>>, max_wait: f64, close: f64) -> VRPState {
        let input = RawInput { requests: rows, truck_vel: 1.0, truck_cap: 100.0, truck_num: 1, close: Some(close), ..Default::default() };
        VRPState::new(&input, max_wait)
    }

    /// Hai yêu cầu drone phục vụ được ở `x = 10` và `x = 20`, một xe tải và đội drone mặc định, `L^W = 3600`.
    pub fn test_state() -> VRPState {
        let input = RawInput {
            requests: vec![vec![10.0, 0.0, 1.0, 1.0, 0.0, 0.0, 100.0], vec![20.0, 0.0, 1.0, 1.0, 0.0, 0.0, 1_000.0]],
            truck_vel: 1.0,
            drone_vel: 1.0,
            truck_cap: 10.0,
            drone_cap: 10.0,
            drone_lim: 10_000.0,
            truck_num: 1,
            close: Some(2_000.0),
            ..Default::default()
        };
        VRPState::new(&input, 3_600.0)
    }
}
