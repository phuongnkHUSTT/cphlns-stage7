// Created by Nguyễn Tùng Dương on 10/08/2026.
//! Tham số của bài toán và của thuật toán.
//!
//! - Bài toán: `L^W` (`MAX_WAIT_TIME`), kinh tế `c^m`, `δ^m` (`Economics`), luật sinh `v_i`, `s_i` cho tệp gốc
//!   thiếu hai cột này (`SynthesisRule`). Đặc tả không cho các giá trị này; lựa chọn và cơ sở ở luận văn Chương 5,
//!   mục "Các tham số dữ liệu còn để mở".
//! - Thuật toán: `AlgoParams` (`γ`, `n_JCAR`, `n_anc`, `K`, `ε_P`, ngân sách mỗi lần họp, `H`, trần vòng lặp, `Δ` ghi đè).
//!   `Default` là cấu hình pilot của Experiment.pdf; `calibrated()` là bộ mặc định khi dòng lệnh không ghi đè.
//! - Lịch nhiệt SA (A1): `cooling_temperature` theo tiến độ ngân sách `budget_progress`; không còn hệ số `α`.
//! - Khối `CALIBRATED_*` của v1.0 được hiệu chỉnh khi SA gần như tắt (`α = 0,99`); v1.1 phải chạy lại Bảng 1–2.
//!   Các kịch bản luôn ghi rõ `γ`, `n_JCAR`, `n_anc`, `K` nên không phụ thuộc vào khối này.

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
    /// Ablation: `false` thì Full CP-HLNS không bao giờ gọi JCAR (giữ mọi phần khác của Full).
    pub jcar_enabled: bool,
    /// Nhóm B, các biến thể của JCAR (mặc định = Algorithm 4 nguyên bản).
    pub jcar_variant: JcarVariant,
    /// rc6: quyền tái phân công cam kết đã nhận (mặc định `Flexible` = cách làm hiện tại). Áp cho mọi phương pháp.
    pub commitment_policy: CommitmentPolicy,
    /// rc6 PAR-S-EXP: số lần chèn thử một đơn lỗ tối đa trong mỗi lần gọi PAR (`0` = tắt, đúng Algorithm 3).
    pub par_exp_trials: usize,
    /// rc7: tham số của baseline ALNS-DAOB-inspired (chỉ dùng ở `Method::AlnsDaob`).
    pub alns: AlnsParams,
}

/// rc7: tham số ALNS-DAOB-inspired; mặc định theo Bảng 3 của Li et al. (2016) cho cỡ trung bình (`ρ = 0,2`, 100 vòng mỗi phân đoạn,
/// `η = 0,8`, meta-destroy sau `δ = 100` vòng không cải thiện). Phải hiệu chỉnh trên 12 instance calibration trước khi so sánh.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct AlnsParams {
    /// `ρ`: tỉ lệ gỡ, mỗi toán tử phá huỷ gỡ `⌈ρ·n⌉` yêu cầu.
    pub rho: f64,
    /// `n_iters`: số vòng mỗi phân đoạn (cập nhật trọng số, tìm kiếm cục bộ chọn lọc, tính lại `P2`).
    pub segment: usize,
    /// `η`: hệ số phản ứng của trọng số toán tử.
    pub eta: f64,
    /// `δ`: số vòng liên tiếp không cải thiện `S^best` để chuyển sang meta-destroy.
    pub meta_delta: usize,
    /// rc7.1 (A4): bật/tắt meta-destroy (tắt thì không bao giờ dùng hai toán tử phá huỷ, bất kể `δ` và ngân sách).
    pub meta_enabled: bool,
    /// rc8: nhánh bổ sung "stagnation-triggered targeted reconstruction" (mặc định `Off` = ALNS-DAOB rc7.1).
    pub branch: AlnsBranchMode,
    /// rc8: ngưỡng `H` của bộ đếm bế tắc `b` để kích hoạt nhánh (chỉ dùng khi `branch != Off`).
    pub h: usize,
    /// Stage 6: cách tái thiết V0…V4 (mặc định `Daob` = ALNS-DAOB đóng băng).
    pub repair_mode: AlnsRepairMode,
}

impl Default for AlnsParams {
    fn default() -> Self {
        Self { rho: 0.2, segment: 100, eta: 0.8, meta_delta: 100, meta_enabled: true, branch: AlnsBranchMode::Off, h: 27, repair_mode: AlnsRepairMode::Daob }
    }
}

/// Stage 6 (đặc tả Stage 6 v1.0, Mục 3): cách tái thiết sau phá huỷ trong khung ALNS (cùng sáu toán tử phá huỷ, cùng chọn toán tử
/// thích nghi, cùng SA, meta-destroy, tìm kiếm cục bộ chọn lọc và `local_improve`). Mã CLI `alns_repair`: `0`…`4` ứng với V0…V4.
/// V1–V4 cố định RRP-1 (gỡ cả cam kết) và ITSR-2 (đơn mới chỉ khi có lãi); ba lượt rút ngẫu nhiên chính sách DAOB vẫn được thực hiện
/// rồi ghi đè, nên luồng số ngẫu nhiên của V0 không đổi.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum AlnsRepairMode {
    /// V0: DAOB gốc (RRP, RIPP, ITSR rút ngẫu nhiên theo `P2`); sửa chữa tham lam / regret-2. Đúng ALNS-DAOB đóng băng ở Stage 5.
    #[default]
    Daob,
    /// V1: chèn tích hợp. Tham lam / regret-2 với RRP-1, RIPP-1, ITSR-2: cam kết và đơn mới có lãi chung một tập ứng viên.
    Integrated,
    /// V2: chèn cam kết trước. Tham lam / regret-2 với RRP-1, RIPP-2, ITSR-2: hết cam kết chưa xếp mới xét đơn mới có lãi.
    CommitFirst,
    /// V3: tham lam / regret-2 chỉ khôi phục cam kết, sau đó PAR nhận đơn mới.
    CommitGreedyPar,
    /// V4: R1/R2/R3 của CP-HLNS khôi phục cam kết (chọn thích nghi trong ba luật), sau đó PAR nhận đơn mới.
    CommitRulesPar,
}

impl AlnsRepairMode {
    pub fn from_code(code: usize) -> Option<Self> {
        match code {
            0 => Some(Self::Daob),
            1 => Some(Self::Integrated),
            2 => Some(Self::CommitFirst),
            3 => Some(Self::CommitGreedyPar),
            4 => Some(Self::CommitRulesPar),
            _ => None,
        }
    }
    pub fn code(self) -> usize {
        match self {
            Self::Daob => 0,
            Self::Integrated => 1,
            Self::CommitFirst => 2,
            Self::CommitGreedyPar => 3,
            Self::CommitRulesPar => 4,
        }
    }
    /// Nhãn chuẩn trong báo cáo Stage 6.
    pub fn label(self) -> &'static str {
        match self {
            Self::Daob => "V0 ALNS-DAOB",
            Self::Integrated => "V1 Integrated",
            Self::CommitFirst => "V2 Commitment-first",
            Self::CommitGreedyPar => "V3 Greedy/Regret+PAR",
            Self::CommitRulesPar => "V4 R1/R2/R3+PAR",
        }
    }
    /// Số toán tử sửa chữa trong bánh xe roulette: hai (tham lam, regret-2) hoặc ba (R1, R2, R3) ở V4.
    pub fn repair_ops(self) -> usize {
        if self == Self::CommitRulesPar {
            3
        } else {
            2
        }
    }
    /// Đơn mới được nhận bởi PAR sau khi khôi phục cam kết (V3, V4), thay vì bởi chính toán tử sửa chữa.
    pub fn par_admits_new(self) -> bool {
        matches!(self, Self::CommitGreedyPar | Self::CommitRulesPar)
    }
}

/// rc8 (đặc tả RC8 v1.2.1): lõi tái thiết của nhánh bổ sung trong ALNS. Ba lõi dùng chung chọn đơn mục tiêu, tập gỡ hỗn hợp và
/// greedy completion; chỉ khác lõi. Mã CLI `alns_branch`: `0` Off, `5` M5, `2` M2, `4` M4.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum AlnsBranchMode {
    /// Không có nhánh: ALNS-DAOB rc7.1 nguyên vẹn.
    #[default]
    Off,
    /// ALNS-M5: lõi Equal-priority.
    EqualPriority,
    /// ALNS-M2: lõi chèn xen kẽ không bảo vệ.
    Unprotected,
    /// ALNS-JCAR: lõi JCAR gốc M4 (forward check, ưu tiên tới hạn, checkpoint/rollback, veto).
    ProtectedJcar,
}

impl AlnsBranchMode {
    pub fn from_code(code: usize) -> Option<Self> {
        match code {
            0 => Some(Self::Off),
            5 => Some(Self::EqualPriority),
            2 => Some(Self::Unprotected),
            4 => Some(Self::ProtectedJcar),
            _ => None,
        }
    }
    pub fn code(self) -> usize {
        match self {
            Self::Off => 0,
            Self::EqualPriority => 5,
            Self::Unprotected => 2,
            Self::ProtectedJcar => 4,
        }
    }
    /// Nhãn chuẩn trong báo cáo.
    pub fn label(self) -> &'static str {
        match self {
            Self::Off => "ALNS-DAOB",
            Self::EqualPriority => "ALNS-M5",
            Self::Unprotected => "ALNS-M2",
            Self::ProtectedJcar => "ALNS-JCAR",
        }
    }
    /// Biến thể JCAR tương ứng (B6, B7, B8 tắt); `None` khi `Off`.
    pub fn jcar_variant(self) -> Option<JcarVariant> {
        let mode = match self {
            Self::Off => return None,
            Self::EqualPriority => JcarMode::EqualPriority,
            Self::Unprotected => JcarMode::NoForwardCheck,
            Self::ProtectedJcar => JcarMode::Full,
        };
        Some(JcarVariant { target_first: false, top_k: 1, pairs: false, mode })
    }
}

/// rc6 (RQ1): quyền tái phân công một cam kết sau epoch nó được nhận. "Phương tiện được gán" là phương tiện phục vụ đơn trong
/// kế hoạch công bố cuối epoch đơn được nhận chính thức. Cả ba chính sách giữ nguyên quy tắc khoá trạng thái thực thi.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum CommitmentPolicy {
    /// Fully-flexible: đổi thứ tự, đổi chuyến, đổi xe cùng loại và đổi truck ↔ drone (như v1.1).
    #[default]
    Flexible,
    /// Mode-fixed: được đổi sang xe khác cùng loại, không đổi phương thức.
    ModeFixed,
    /// Vehicle-fixed: chỉ được đổi thứ tự và đổi chuyến trên chính phương tiện được gán.
    VehicleFixed,
}

impl CommitmentPolicy {
    /// Mã số dùng trên dòng lệnh và trong kịch bản: `0` Flexible, `1` Mode-fixed, `2` Vehicle-fixed.
    pub fn from_code(code: usize) -> Option<Self> {
        match code {
            0 => Some(Self::Flexible),
            1 => Some(Self::ModeFixed),
            2 => Some(Self::VehicleFixed),
            _ => None,
        }
    }
    pub fn label(self) -> &'static str {
        match self {
            Self::Flexible => "fully_flexible",
            Self::ModeFixed => "mode_fixed",
            Self::VehicleFixed => "vehicle_fixed",
        }
    }
}

/// rc6 (C1): cơ chế tái thiết của JCAR. Cả bốn dùng cùng đơn mục tiêu, cùng tập bị gỡ, cùng luật xếp hạng cam kết (R3) và đơn mới
/// (PAR), cùng cách đánh giá vị trí chèn; chỉ khác ở ba điểm: chèn xen kẽ, kiểm tra trước (forward checking), quay lui + veto.
/// Lần tái thiết không phủ đủ cam kết thì bị huỷ (không có ứng viên).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum JcarMode {
    /// M1 Mandatory-first (≈ RIPP-2 của Li et al. 2016): chèn lại hết cam kết theo R3 rồi mới PAR.
    MandatoryFirst,
    /// M2 Unprotected interleaved repair: chèn xen kẽ; đơn mới có lãi được chèn ngay, không kiểm cam kết còn chỗ, không ưu tiên cam kết tới
    /// hạn; có cam kết hết chỗ thì huỷ.
    NoForwardCheck,
    /// M3 Forward-checking: như M4 (kiểm cam kết còn chỗ trước khi chèn đơn mới, chèn ngay cam kết tới hạn) nhưng không quay lui:
    /// có cam kết hết chỗ thì huỷ.
    NoRollback,
    /// M4 JCAR gốc (Algorithm 4): chèn xen kẽ, forward checking, quay lui + veto.
    #[default]
    Full,
    /// M5 Equal-priority repair (rc7; thích nghi từ RIPP-1 + ITSR-2 của Li et al. 2016): cam kết và đơn mới chung một tập ứng viên,
    /// xếp theo cùng điểm `v_i − ΔC_i`; cam kết xét bất kể dấu, đơn mới chỉ khi điểm vượt `ε_P`; không ưu tiên cam kết tới hạn,
    /// không forward checking, không quay lui, không veto.
    EqualPriority,
}

impl JcarMode {
    /// Mã số dùng trên dòng lệnh và trong kịch bản: `1`…`5` ứng với M1…M5.
    pub fn from_code(code: usize) -> Option<Self> {
        match code {
            1 => Some(Self::MandatoryFirst),
            2 => Some(Self::NoForwardCheck),
            3 => Some(Self::NoRollback),
            4 => Some(Self::Full),
            5 => Some(Self::EqualPriority),
            _ => None,
        }
    }
    pub fn code(self) -> usize {
        match self {
            Self::MandatoryFirst => 1,
            Self::NoForwardCheck => 2,
            Self::NoRollback => 3,
            Self::Full => 4,
            Self::EqualPriority => 5,
        }
    }
}

/// Nhóm B: các thay đổi của JCAR, bật/tắt độc lập để chạy ablation. Mặc định (`false`, `1`, `false`) đúng là Algorithm 4.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct JcarVariant {
    /// B6: ưu tiên đơn mục tiêu `j*`: ngay sau bước gỡ và ở mỗi bước không gấp, thử chèn `j*` trước mọi đơn mới khác
    /// (lần lượt các vị trí từ rẻ nhất, có lãi, mọi cam kết còn chỗ), kèm điểm quay lui như mọi lần chèn đơn mới.
    pub target_first: bool,
    /// B7: số ứng viên đơn mới (theo thứ tự PAR) được thử ở mỗi bước không gấp; `1` = chỉ ứng viên tốt nhất.
    pub top_k: usize,
    /// B8: ứng viên ở bước chèn xen kẽ gồm cả cặp của PAR-SP-R (đơn neo × `K` đối tác), không chỉ đơn lẻ.
    pub pairs: bool,
    /// rc6 (C1): cơ chế tái thiết M1–M4 (mặc định M4 = Algorithm 4).
    pub mode: JcarMode,
}

impl Default for JcarVariant {
    fn default() -> Self {
        Self { target_first: false, top_k: 1, pairs: false, mode: JcarMode::Full }
    }
}

impl JcarVariant {
    /// Luật chọn đơn mới ở bước chèn xen kẽ là luật gốc (không bật B6, B7, B8), bất kể cơ chế M1–M4.
    pub fn original_selection(&self) -> bool {
        !self.target_first && self.top_k <= 1 && !self.pairs
    }
}

impl Default for AlgoParams {
    fn default() -> Self {
        Self { gamma: 0.10, n_jcar: 18, n_anc: 8, k_related: 4, eps_profit: 1e-6, epoch_time_limit: 0.2, epochs: 40, max_iterations: usize::MAX, simulated_annealing: true, delta_override: None, jcar_enabled: true, jcar_variant: JcarVariant::default(), commitment_policy: CommitmentPolicy::Flexible, par_exp_trials: 0, alns: AlnsParams { rho: 0.2, segment: 100, eta: 0.8, meta_delta: 100, meta_enabled: true, branch: AlnsBranchMode::Off, h: 27, repair_mode: AlnsRepairMode::Daob } }
    }
}

// Bộ tham số cuối cùng, chọn từ Bảng 1–3. `scripts/run_experiments.py` ghi lại khối này sau mỗi lần chạy giao thức
// (thay từng dòng `pub const CALIBRATED_* = …;`, nên giữ nguyên dạng một dòng); sau đó cập nhật tài liệu.
pub const CALIBRATED_GAMMA: f64 = 0.25;
pub const CALIBRATED_N_JCAR: usize = 27;
pub const CALIBRATED_N_ANC: usize = 8;
pub const CALIBRATED_K: usize = 4;

impl AlgoParams {
    /// Bộ tham số cuối cùng của Full CP-HLNS (khác cấu hình pilot `Default`); dùng cho `--solve`, Bảng 4 và độ nhạy H.
    pub fn calibrated() -> Self {
        Self {
            gamma: CALIBRATED_GAMMA,
            n_jcar: CALIBRATED_N_JCAR,
            n_anc: CALIBRATED_N_ANC,
            k_related: CALIBRATED_K,
            ..Default::default()
        }
    }

    /// Nhiệt độ đầu của SA: `θ_{0,h} = 0.05 B_h / ln 2`, `B_h = max{1, |P_h(S_h^0)|}`. Ý nghĩa: ứng viên kém lời giải
    /// ban đầu 5 % được chấp nhận với xác suất 50 %. Tính trên thang `P_h`, không phải `profit()`.
    pub fn initial_temperature(initial_profit: f64) -> f64 {
        0.05 * f64::max(1.0, initial_profit.abs()) / f64::ln(2.0)
    }
}

/// A1: tỉ lệ ngân sách đã dùng `p = min{1, max(p_iter, p_time)}`, với `p_iter = t / N` khi `N` hữu hạn và
/// `p_time = thời gian đã chạy / giới hạn thời gian` khi giới hạn hữu hạn (ngược lại mỗi tỉ lệ bằng 0).
pub fn budget_progress(iterations: usize, max_iterations: usize, elapsed: f64, time_limit: f64) -> f64 {
    let by_iter = if max_iterations == usize::MAX || max_iterations == 0 { 0.0 } else { iterations as f64 / max_iterations as f64 };
    let by_time = if time_limit.is_finite() && time_limit > 0.0 { elapsed / time_limit } else { 0.0 };
    f64::min(1.0, f64::max(by_iter, by_time))
}

/// A1: lịch giảm nhiệt theo tiến độ ngân sách, `θ = θ_0 · 0,01^p`: bằng `θ_0` lúc đầu, `0,1 θ_0` ở nửa ngân sách,
/// `0,01 θ_0` khi hết ngân sách, bất kể máy nhanh hay chậm. Thay cho hệ số `α` cố định của v1.0.
pub fn cooling_temperature(theta0: f64, progress: f64) -> f64 {
    theta0 * 0.01f64.powf(progress.clamp(0.0, 1.0))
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

    /// Giá trị phải nằm trên các lưới Experiment.pdf quy định (lưới `γ` mở rộng tới 0,35, `K` thêm 1 như ở v1.0).
    #[test]
    fn calibrated_values_lie_on_the_prescribed_grids() {
        let p = AlgoParams::calibrated();
        assert!([0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35].contains(&p.gamma));
        assert!([9, 18, 27].contains(&p.n_jcar));
        assert!([4, 8, 12].contains(&p.n_anc));
        assert!([1, 2, 4, 6].contains(&p.k_related));
    }

    #[test]
    fn cooling_reaches_ten_and_one_percent_at_half_and_full_budget() {
        let t0 = 123.0;
        assert!((cooling_temperature(t0, 0.0) - t0).abs() < 1e-12);
        assert!((cooling_temperature(t0, 0.5) - 0.1 * t0).abs() < 1e-12);
        assert!((cooling_temperature(t0, 1.0) - 0.01 * t0).abs() < 1e-12);
    }

    #[test]
    fn progress_follows_whichever_budget_is_finite_and_takes_the_larger() {
        assert_eq!(budget_progress(500, 1_000, 0.0, f64::INFINITY), 0.5);
        // N vô hạn: nhiệt độ vẫn giảm theo thời gian, không đứng yên
        assert_eq!(budget_progress(500, usize::MAX, 0.1, 0.2), 0.5);
        assert_eq!(budget_progress(900, 1_000, 0.1, 0.2), 0.9);
        assert_eq!(budget_progress(2_000, 1_000, 0.0, f64::INFINITY), 1.0);
        assert_eq!(budget_progress(10, usize::MAX, 1.0, f64::INFINITY), 0.0);
    }
}
