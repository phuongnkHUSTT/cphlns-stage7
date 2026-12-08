// Created by Nguyễn Tùng Dương on 10/08/2026.
//! Tham số của bài toán và của thuật toán.
//!
//! - Bài toán: `L^W` (`MAX_WAIT_TIME`), kinh tế `c^m`, `δ^m` (`Economics`), luật sinh `v_i`, `s_i` cho tệp gốc
//!   thiếu hai cột này (`SynthesisRule`). Đặc tả không cho các giá trị này; lựa chọn và cơ sở ở luận văn Chương 5,
//!   mục "Các tham số dữ liệu còn để mở".
//! - Thuật toán: `AlgoParams` (`γ`, `n_JCAR`, `n_anc`, `K`, `α`, `ε_P`, ngân sách mỗi epoch, `H`, trần vòng lặp).
//!   `Default` là cấu hình pilot của Experiment.pdf; `calibrated()` là bộ đã chốt.
//! - Khối `CALIBRATED_*` là nguồn chân lý của bộ tham số cuối cùng; `scripts/run_experiments.py` tự ghi lại khối này
//!   sau Bảng 3. Tệp này được loại khỏi `git_rev` (xem `experiment::git_rev`) vì giao thức tự sửa nó.

use crate::common::{Request, Rng};

// -----------------------------------------------------------------------------
// Tham số bài toán: giới hạn L^W, kinh tế c^m / δ^m, luật sinh v_i, s_i
// -----------------------------------------------------------------------------

/// `L^W` (giây): hàng nằm trên xe tối đa 60 phút kể từ lúc phục vụ xong tới khi về kho (guide_for_data.txt).
pub const MAX_WAIT_TIME: f64 = 3_600.0;

/// Seed cố định để sinh `v_i`, `s_i` cho tệp gốc 7 cột (không có hai cột này); cùng tệp luôn cho cùng giá trị.
const SYNTH_SEED: u32 = 0x5EED_1234;

/// Kinh tế của instance: hệ số chi phí theo quãng đường `c^T`, `c^D` và thời gian quay vòng tại kho `δ^T`, `δ^D` (giây).
#[derive(Debug, Clone, Copy)]
pub struct Economics {
    pub truck_cost_coeff: f64,
    pub drone_cost_coeff: f64,
    pub truck_turnaround: f64,
    pub drone_turnaround: f64,
}

impl Default for Economics {
    /// Lựa chọn thiết kế của luận văn (đặc tả không cho giá trị). Quay vòng cỡ một phút cho tương xứng với quy mô chân trời
    /// của bộ dữ liệu; drone rẻ hơn và quay vòng nhanh hơn xe tải.
    fn default() -> Self {
        Self { truck_cost_coeff: 1.0, drone_cost_coeff: 0.4, truck_turnaround: 60.0, drone_turnaround: 30.0 }
    }
}

/// Luật sinh: `s_i = base + per_demand · q_i`, `v_i = value_ratio · c^T · 2 d(0, i) · U[1 − jitter, 1 + jitter]`,
/// tức giá trị tỉ lệ với chi phí một chuyến xe tải riêng `0 → i → 0`, có nhiễu.
#[derive(Debug, Clone, Copy)]
pub struct SynthesisRule {
    pub service_base: f64,
    pub service_per_demand: f64,
    /// `> 1` để một phần đáng kể yêu cầu có lãi ngay cả khi phục vụ riêng.
    pub value_ratio: f64,
    pub value_jitter: f64,
}

impl Default for SynthesisRule {
    fn default() -> Self {
        Self { service_base: 30.0, service_per_demand: 20.0, value_ratio: 1.35, value_jitter: 0.35 }
    }
}

impl SynthesisRule {
    /// Điền `value`, `service_dur` cho các yêu cầu thiếu (`needs_synth`). Rút số ngẫu nhiên đúng một lần cho MỌI yêu cầu,
    /// kể cả yêu cầu không cần sinh, để dãy số không phụ thuộc vào yêu cầu nào thiếu cột.
    pub fn apply(&self, requests: &mut [Request], needs_synth: &[bool], dist: &[Vec<f64>], econ: &Economics) {
        let mut rng = Rng::new(SYNTH_SEED);
        for (i, req) in requests.iter_mut().enumerate() {
            let jitter = 1.0 + (rng.uniform() * 2.0 - 1.0) * self.value_jitter;
            if !needs_synth.get(i).copied().unwrap_or(false) {
                continue;
            }
            req.service_dur = self.service_base + self.service_per_demand * req.demand;
            let round_trip_cost = econ.truck_cost_coeff * 2.0 * dist[0][req.id + 1];
            req.value = self.value_ratio * round_trip_cost * jitter;
        }
    }
}

// -----------------------------------------------------------------------------
// Tham số thuật toán CP-HLNS: cấu hình pilot (Default) và bộ đã hiệu chỉnh (CALIBRATED_*)
// -----------------------------------------------------------------------------

/// Tham số CP-HLNS; mỗi lần chạy ghi lại toàn bộ vào các cột của CSV. `Default` là cấu hình pilot của Experiment.pdf.
#[derive(Debug, Clone, Copy)]
pub struct AlgoParams {
    /// `γ`: tỉ lệ phá huỷ, cỡ phá huỷ `q̂(S) = ⌈γ |Q(S)|⌉` dùng chung cho D1, D2, D3.
    pub gamma: f64,
    /// `n_JCAR`: ngưỡng số vòng không cải thiện (`n_stall`) để gọi JCAR (chỉ ở phương pháp Full).
    pub n_jcar: usize,
    /// `n_anc`: số anchor tối đa mỗi vòng dựng lại của PAR-SP-R.
    pub n_anc: usize,
    /// `K`: số đối tác gần nhất (theo độ không tương đồng `ρ`) tối đa cho mỗi anchor.
    pub k_related: usize,
    /// `α`: hệ số làm nguội của SA, `θ ← αθ` sau mỗi vòng lặp.
    pub alpha: f64,
    /// `ε_P`: dung sai lợi nhuận; hai ứng viên chênh không quá `ε_P` coi là bằng nhau.
    pub eps_profit: f64,
    /// Ngân sách thời gian mỗi epoch (giây, theo đồng hồ thực, nên kết quả phụ thuộc máy).
    pub epoch_time_limit: f64,
    /// `H`: số khoảng của lưới `t_h = hT/H`, chung cho mọi instance; chạy `H + 1` thời điểm quyết định.
    pub epochs: usize,
    /// Trần số vòng lặp mỗi epoch (`usize::MAX` = chỉ dừng theo thời gian). Đặt `iters=N` để tái lập từng bit,
    /// dùng khi kiểm một thay đổi không đổi hành vi, không dùng cho số liệu công bố.
    pub max_iterations: usize,
    /// Luật chấp nhận SA của Algorithm 5 (mặc định `true`, đúng đặc tả). `false` chỉ dùng cho ablation REV-10 "Full không SA"
    /// (`θ = 0`: chỉ nhận ứng viên không kém hơn); khi đó không rút số ngẫu nhiên cho luật chấp nhận.
    pub simulated_annealing: bool,
    /// `Δ` ghi đè từ dòng lệnh (giây); ưu tiên hơn `decision_interval` trong tệp instance. `None` = không ghi đè.
    pub delta_override: Option<f64>,
}

impl Default for AlgoParams {
    fn default() -> Self {
        Self { gamma: 0.10, n_jcar: 18, n_anc: 8, k_related: 4, alpha: 0.999, eps_profit: 1e-6, epoch_time_limit: 0.2, epochs: 40, max_iterations: usize::MAX, simulated_annealing: true, delta_override: None }
    }
}

// Bộ tham số cuối cùng, chọn từ Bảng 1–3. `scripts/run_experiments.py` ghi lại khối này sau mỗi lần chạy giao thức
// (thay từng dòng `pub const CALIBRATED_* = …;`, nên giữ nguyên dạng một dòng); sau đó cập nhật tài liệu.
pub const CALIBRATED_GAMMA: f64 = 0.25;
pub const CALIBRATED_N_JCAR: usize = 27;
pub const CALIBRATED_N_ANC: usize = 8;
pub const CALIBRATED_K: usize = 4;
pub const CALIBRATED_ALPHA: f64 = 0.9900;

impl AlgoParams {
    /// Bộ tham số cuối cùng của Full CP-HLNS (khác cấu hình pilot `Default`); dùng cho `--solve`, Bảng 4 và độ nhạy H.
    pub fn calibrated() -> Self {
        Self {
            gamma: CALIBRATED_GAMMA,
            n_jcar: CALIBRATED_N_JCAR,
            n_anc: CALIBRATED_N_ANC,
            k_related: CALIBRATED_K,
            alpha: CALIBRATED_ALPHA,
            ..Default::default()
        }
    }

    /// Nhiệt độ đầu của SA: `θ_{0,h} = 0.05 B_h / ln 2`, `B_h = max{1, |P_h(S_h^0)|}`. Ý nghĩa: ứng viên kém lời giải
    /// ban đầu 5 % được chấp nhận với xác suất 50 %. Tính trên thang `P_h`, không phải `profit()`.
    pub fn initial_temperature(initial_profit: f64) -> f64 {
        0.05 * f64::max(1.0, initial_profit.abs()) / f64::ln(2.0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // Kiểm nhiệt độ đầu của SA và bộ tham số đã hiệu chỉnh nằm trên lưới của Experiment.pdf.

    #[test]
    fn initial_temperature_accepts_five_percent_worse_at_half_probability() {
        let theta = AlgoParams::initial_temperature(1_000.0);
        assert!((f64::exp(-0.05 * 1_000.0 / theta) - 0.5).abs() < 1e-12);
    }

    #[test]
    fn initial_temperature_floors_scale_at_one() {
        assert_eq!(AlgoParams::initial_temperature(0.0), AlgoParams::initial_temperature(0.5));
    }

    #[test]
    fn calibrated_set_is_distinct_from_the_pilot_configuration() {
        let (p, c) = (AlgoParams::default(), AlgoParams::calibrated());
        assert_ne!((p.gamma, p.n_jcar, p.n_anc, p.k_related), (c.gamma, c.n_jcar, c.n_anc, c.k_related));
    }

    /// Giá trị phải nằm trên các lưới Experiment.pdf quy định, riêng ba lưới đã mở rộng (lệch có ghi chú so với đặc tả, xem
    /// `scripts/run_experiments.py`): `γ` tới 0,35 ở Bảng 1, `K` thêm 1 ở Bảng 2, `α` thêm 0,95 và 0,97 ở Bảng 3.
    #[test]
    fn calibrated_values_lie_on_the_prescribed_grids() {
        let p = AlgoParams::calibrated();
        assert!([0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35].contains(&p.gamma));
        assert!([9, 18, 27].contains(&p.n_jcar));
        assert!([4, 8, 12].contains(&p.n_anc));
        assert!([1, 2, 4, 6].contains(&p.k_related));
        assert!([0.95, 0.97, 0.990, 0.995, 0.999, 0.9995].contains(&p.alpha));
    }
}
