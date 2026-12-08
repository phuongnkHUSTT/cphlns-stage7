// Created by Nguyễn Tùng Dương on 24/05/2026.
//! Dữ liệu instance: yêu cầu, phương thức vận tải (xe tải/drone), tệp JSON thô, ma trận khoảng cách và hàm mục tiêu `Profit`.
//! Ứng với phần "Thuộc tính của một yêu cầu" và "Tham số cấp instance" ở Chương 2 luận văn.
//! Định dạng tệp gốc: `resources/docs/guide_for_data.txt`; bộ sinh dữ liệu `instancegen.rs` ghi thêm hai cột `v_i`, `s_i`.

// -----------------------------------------------------------------------------
// Yêu cầu: một khách cần lấy hàng, đọc từ một dòng của tệp instance
// -----------------------------------------------------------------------------

use serde::{Deserialize, Serialize};

/// Một yêu cầu lấy hàng; trong `dist_matrix` nút 0 là kho, nút `id + 1` là yêu cầu này.
#[derive(Debug, Clone, Default, Deserialize)]
pub struct Request {
    pub id: usize,
    pub x: f64,
    pub y: f64,
    /// `q_i`: khối lượng hàng.
    pub demand: f64,
    /// `D ∈ M_i`: drone phục vụ được (xe tải thì luôn được).
    pub can_drone: bool,
    /// `t_i^rel`: thời điểm yêu cầu xuất hiện (được hé lộ).
    pub request_time: f64,
    /// `e_i`: mở cửa sổ thời gian; đến sớm thì phải chờ.
    pub time_window_start: f64,
    /// `ℓ_i`: đóng cửa sổ thời gian; phải bắt đầu phục vụ không muộn hơn mốc này.
    pub time_window_end: f64,
    /// `v_i`: giá trị thu được nếu nhận và phục vụ yêu cầu.
    pub value: f64,
    /// `s_i`: thời gian phục vụ tại khách.
    pub service_dur: f64,
}

impl Request {
    /// Đọc một dòng 7 cột (định dạng gốc, chưa có `v_i`/`s_i`) hoặc 9 cột.
    /// Trả `(yêu cầu, có cần sinh v_i/s_i không)`; dòng 7 cột thì `v_i = s_i = 0` cho tới khi phía gọi sinh bù.
    pub fn from_row(id: usize, row: &[f64]) -> (Self, bool) {
        assert!(row.len() >= 7, "dòng {} chỉ có {} cột", id, row.len());
        let full = row.len() >= 9;
        let req = Request {
            id,
            x: row[0],
            y: row[1],
            demand: row[2],
            can_drone: row[3] != 0.0,
            request_time: row[4],
            time_window_start: row[5],
            time_window_end: row[6],
            value: if full { row[7] } else { 0.0 },
            service_dur: if full { row[8] } else { 0.0 },
        };
        (req, !full)
    }
}

// -----------------------------------------------------------------------------
// Phương thức vận tải và hàm mục tiêu
// -----------------------------------------------------------------------------

/// Loại phương tiện; tên khi ghi JSON là `truck`/`drone`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default, Serialize, Deserialize)]
pub enum VehicleType {
    #[default]
    #[serde(rename = "truck")]
    Truck,
    #[serde(rename = "drone")]
    Drone,
}

/// Tham số của một phương thức vận tải `m` (dùng chung cho mọi xe cùng loại).
#[derive(Debug, Clone, Copy)]
pub struct Mode {
    /// Vận tốc (đơn vị khoảng cách / giây).
    pub vel: f64,
    /// `Q^m`: sức chứa.
    pub cap: f64,
    /// `L^D`: thời lượng tối đa của một operation, tính cả chờ và phục vụ; xe tải là `INFINITY`.
    pub duration_lim: f64,
    /// `δ^m`: thời gian quay vòng tại kho giữa hai operation liên tiếp của cùng một xe.
    pub turnaround: f64,
    /// `c^m`: chi phí trên một đơn vị quãng đường.
    pub cost_coeff: f64,
}

/// Mục tiêu cần tối đa hoá `net = value − cost`; `Ordering::Greater` nghĩa là tốt hơn.
/// Đây là lợi nhuận toàn hệ thống dùng khi báo cáo, khác `P_h` dùng bên trong một epoch (mustread/guide.md, mục 8, ý 3).
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Profit {
    pub value: f64,
    pub cost: f64,
}

impl Profit {
    pub fn new(value: f64, cost: f64) -> Self {
        Self { value, cost }
    }
    #[inline]
    pub fn net(&self) -> f64 {
        self.value - self.cost
    }
}

// So sánh theo `net()`; NaN (không xảy ra với dữ liệu hợp lệ) được coi là bằng nhau.
impl Eq for Profit {}

impl Ord for Profit {
    fn cmp(&self, other: &Self) -> std::cmp::Ordering {
        self.net().partial_cmp(&other.net()).unwrap_or(std::cmp::Ordering::Equal)
    }
}

impl PartialOrd for Profit {
    fn partial_cmp(&self, other: &Self) -> Option<std::cmp::Ordering> {
        Some(self.cmp(other))
    }
}

// -----------------------------------------------------------------------------
// Tệp instance thô và ma trận khoảng cách
// -----------------------------------------------------------------------------

/// Tệp instance thô (JSON); bốn trường kinh tế là `Option` để vẫn đọc được tệp gốc, khi thiếu thì lấy `Economics::default()`.
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct RawInput {
    /// Mỗi dòng 7 cột (gốc) hoặc 9 cột: `x, y, q, can_drone, t_rel, e, ℓ, v, s`.
    pub requests: Vec<Vec<f64>>,
    pub truck_vel: f64,
    pub drone_vel: f64,
    pub truck_cap: f64,
    pub drone_cap: f64,
    /// `L^D` (giây).
    pub drone_lim: f64,
    pub truck_num: usize,
    pub drone_num: usize,
    /// `T`: cuối chân trời; mọi hoạt động phải xong trước mốc này.
    pub close: Option<f64>,
    #[serde(default)]
    pub truck_cost_coeff: Option<f64>,
    #[serde(default)]
    pub drone_cost_coeff: Option<f64>,
    #[serde(default)]
    pub truck_turnaround: Option<f64>,
    #[serde(default)]
    pub drone_turnaround: Option<f64>,
    /// `Δ` (giây): khoảng cách giữa hai lần họp. Thiếu thì dùng lưới cũ `t_h = hT/H` (chỉ để tương thích dữ liệu cũ).
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub decision_interval: Option<f64>,
    /// `L^W` (giây): hạn từ lúc phục vụ xong một khách đến lúc hàng về kho. Thiếu thì dùng `config::MAX_WAIT_TIME`.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub max_wait: Option<f64>,
}

impl RawInput {
    /// `L^W` hiệu lực: giá trị trong tệp, hoặc `config::MAX_WAIT_TIME` khi tệp thiếu trường.
    pub fn effective_max_wait(&self) -> f64 {
        self.max_wait.unwrap_or(crate::config::MAX_WAIT_TIME)
    }

    /// Kiểm tra dữ liệu trước khi giải; trả lỗi kèm tên trường. Cho phép 0 drone và `drone_lim`/sức chứa vô hạn.
    pub fn validate(&self) -> Result<(), String> {
        let pos = |name: &str, v: f64| if v.is_finite() && v > 0.0 { Ok(()) } else { Err(format!("{} phải dương và hữu hạn (đang là {})", name, v)) };
        pos("truck_vel", self.truck_vel)?;
        if self.drone_num > 0 {
            pos("drone_vel", self.drone_vel)?;
        }
        for (name, v) in [("truck_cap", self.truck_cap), ("drone_cap", self.drone_cap), ("drone_lim", self.drone_lim)] {
            if v.is_nan() || v <= 0.0 {
                return Err(format!("{} phải dương (đang là {})", name, v));
            }
        }
        if let Some(t) = self.close {
            pos("close", t)?;
        }
        if let Some(d) = self.decision_interval {
            pos("decision_interval", d)?;
        }
        if let Some(w) = self.max_wait {
            pos("max_wait", w)?;
        }
        for (name, v) in [("truck_cost_coeff", self.truck_cost_coeff), ("drone_cost_coeff", self.drone_cost_coeff), ("truck_turnaround", self.truck_turnaround), ("drone_turnaround", self.drone_turnaround)] {
            if let Some(x) = v {
                if !x.is_finite() || x < 0.0 {
                    return Err(format!("{} phải hữu hạn và không âm (đang là {})", name, x));
                }
            }
        }
        for (i, row) in self.requests.iter().enumerate() {
            if row.len() != 7 && row.len() != 9 {
                return Err(format!("yêu cầu {}: cần 7 hoặc 9 cột, có {}", i, row.len()));
            }
            if row.iter().any(|x| !x.is_finite()) {
                return Err(format!("yêu cầu {}: có giá trị không hữu hạn", i));
            }
            if row[2] < 0.0 {
                return Err(format!("yêu cầu {}: demand âm", i));
            }
            if row[5] > row[6] {
                return Err(format!("yêu cầu {}: e = {} > ℓ = {}", i, row[5], row[6]));
            }
            if row.len() == 9 && row[8] < 0.0 {
                return Err(format!("yêu cầu {}: thời gian phục vụ âm", i));
            }
        }
        Ok(())
    }

    /// Tham số kinh tế `c^m`, `δ^m` của instance; trường nào thiếu trong tệp thì lấy giá trị mặc định ở `config.rs`.
    pub fn economics(&self) -> crate::config::Economics {
        let d = crate::config::Economics::default();
        crate::config::Economics {
            truck_cost_coeff: self.truck_cost_coeff.unwrap_or(d.truck_cost_coeff),
            drone_cost_coeff: self.drone_cost_coeff.unwrap_or(d.drone_cost_coeff),
            truck_turnaround: self.truck_turnaround.unwrap_or(d.truck_turnaround),
            drone_turnaround: self.drone_turnaround.unwrap_or(d.drone_turnaround),
        }
    }
}

/// Mặc định cho test: vận tốc 1, sức chứa và `L^D` vô hạn, không xe nào.
impl Default for RawInput {
    fn default() -> Self {
        Self {
            requests: Vec::new(),
            truck_vel: 1.0,
            drone_vel: 1.0,
            truck_cap: f64::INFINITY,
            drone_cap: f64::INFINITY,
            drone_lim: f64::INFINITY,
            truck_num: 0,
            drone_num: 0,
            close: None,
            truck_cost_coeff: None,
            drone_cost_coeff: None,
            truck_turnaround: None,
            drone_turnaround: None,
            decision_interval: None,
            max_wait: None,
        }
    }
}

/// Ma trận khoảng cách Euclid; nút 0 là kho đặt tại gốc toạ độ, nút `i + 1` là yêu cầu `i`.
pub fn build_dist_matrix(requests: &[Request]) -> Vec<Vec<f64>> {
    let mut nodes = vec![(0.0, 0.0)];
    nodes.extend(requests.iter().map(|r| (r.x, r.y)));
    let n = nodes.len();
    let mut mat = vec![vec![0.0; n]; n];
    for i in 0..n {
        for j in i + 1..n {
            let (dx, dy) = (nodes[i].0 - nodes[j].0, nodes[i].1 - nodes[j].1);
            let d = (dx * dx + dy * dy).sqrt();
            mat[i][j] = d;
            mat[j][i] = d;
        }
    }
    mat
}
