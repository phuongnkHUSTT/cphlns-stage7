// Created by Nguyễn Tùng Dương on 10/08/2026.
//! CP-HLNS trong một epoch = Algorithm 5 của Problem.pdf (luận văn, Chương 3, mục "Vòng lặp điều khiển",
//! "Cơ chế phân cấp hai tầng", "Chấp nhận theo tôi luyện mô phỏng").
//!
//! Đầu vào là kế hoạch tiếp diễn `S^cont` (đã hoàn chỉnh, khả thi); đầu ra là `S^best` của epoch. Trình tự:
//! - khởi tạo: `S ← PAR-SP-R(S^cont)`, `S^best ← S`, `θ ← θ_0`;
//! - mỗi vòng lặp chạy MỘT trong hai nhánh:
//!   - nhánh JCAR (chỉ ở `Method::Full`) khi `n_stall ≥ n_JCAR` và JCAR áp dụng được;
//!   - nhánh chuẩn: phá huỷ `D_d` (`destroy.rs`) → sửa chữa `R_r` (`repair.rs`) → PAR-SP-R (`par.rs`);
//! - ứng viên hoàn chỉnh của cả hai nhánh đi qua cùng một khối: `local_improve` (`localsearch.rs`),
//!   chấp nhận theo SA, cập nhật `S^best`;
//! - con trỏ toán tử `(d, r)` tiến một nấc khi thất bại, về đầu khi `S^best` cải thiện; `θ = θ_0 · 0,01^p` với `p` là tỉ lệ ngân sách đã dùng (A1).
//!
//! Kiểu và hàm chính: `solve_epoch`, `Method` (ba phương pháp của Bảng 4), `EpochStats`, `RequestLevelSet` (tập `B`).

pub mod alns;
pub mod destroy;
pub mod jcar;
pub mod localsearch;
pub mod par;
pub mod repair;

use crate::common::dissim::Relatedness;
use crate::common::{Rng, VRPState};
use crate::config::AlgoParams;
use repair::{RepairOutcome, RepairRule};
use std::time::Instant;

/// Số lượt tìm kiếm cục bộ tối đa mỗi vòng lặp (đặc tả: "bounded local search").
pub(crate) const LOCAL_SEARCH_PASSES: usize = 3;

// -----------------------------------------------------------------------------
// Thống kê và phương pháp: bộ đếm của một epoch và ba cấu hình của Bảng 4
// -----------------------------------------------------------------------------

/// Lý do một lần họp kết thúc tìm kiếm (A8).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, serde::Serialize)]
#[serde(rename_all = "snake_case")]
pub enum StopReason {
    /// Greedy-PAR: chỉ khởi tạo, không tìm kiếm.
    #[default]
    Greedy,
    /// Đủ ngân sách số vòng lặp tối đa.
    Iterations,
    /// Hết ngân sách thời gian.
    Time,
    /// `q̂(S) = 0`: không còn yêu cầu nào gỡ được, không phá huỷ nào áp dụng được.
    NoDestroy,
}

/// Thống kê tìm kiếm của một epoch; bộ mô phỏng cộng dồn qua cả chân trời (thành các cột CSV).
#[derive(Debug, Clone, Default)]
pub struct EpochStats {
    /// Lý do kết thúc (chỉ có nghĩa cho một epoch; `add` giữ giá trị cuối).
    pub stop_reason: StopReason,
    /// Vòng lặp (đếm từ 1) của lần cải thiện `S^best` cuối cùng; 0 nếu không cải thiện (chỉ có nghĩa cho một epoch).
    pub last_improvement_iter: usize,
    /// Thời gian thực của cả lần họp (khởi tạo + tìm kiếm), giây (chỉ có nghĩa cho một epoch).
    pub seconds: f64,
    /// A2: thành phần đang chạy khi hết giờ (chỉ ở chế độ Fixed-Time; chỉ có nghĩa cho một epoch).
    pub timeout_in: Option<&'static str>,
    /// Số vòng lặp của vòng `while` trong `solve_epoch`.
    pub iterations: usize,
    /// Số lần gọi JCAR (thành công hay không).
    pub jcar_invocations: usize,
    /// Số lần cải thiện chặt `S^best` (vượt quá `ε_P`).
    pub improvements: usize,
    /// Số ứng viên hoàn chỉnh, khả thi đã được đánh giá.
    pub candidates: usize,
    /// Số ứng viên có `P_h` khác lời giải hiện tại; bằng 0 nghĩa là lân cận là một điểm bất động.
    pub distinct_candidates: usize,
    /// `|Q(S)|` sau khởi tạo (không cộng dồn: bộ mô phỏng giữ giá trị cuối).
    pub q_size: usize,
    // Bộ đếm hoạt động của JCAR (REV-3): chỉ đọc trạng thái, không rút số ngẫu nhiên, không đổi thứ tự tính.
    /// Số lần JCAR trả về một lời giải hoàn chỉnh (`Some`).
    pub jcar_success: usize,
    /// Số ứng viên của JCAR được luật SA chấp nhận.
    pub jcar_accepted: usize,
    /// Số ứng viên JCAR được chấp nhận có ít nhất một đơn mới mà lời giải hiện tại (kết quả của nhánh chuẩn + PAR) chưa chèn được.
    pub jcar_new_gain: usize,
    /// Số ứng viên JCAR trở thành `S^best` mới (cải thiện chặt vượt `ε_P`).
    pub jcar_best: usize,
    /// Số lần quay lui (lấy một điểm quay lui khỏi ngăn xếp) bên trong JCAR.
    pub jcar_rollback: usize,
    // Bộ đếm chi tiết của JCAR (đánh giá nhóm B; chỉ đọc, không đổi lựa chọn).
    /// Số lần gọi mà đơn mục tiêu `j*` từng được chèn trong vòng chèn xen kẽ.
    pub jcar_target_inserted: usize,
    /// Số lần JCAR trả lời giải có phục vụ `j*`.
    pub jcar_target_kept: usize,
    /// Số ứng viên JCAR được SA chấp nhận có phục vụ `j*`.
    pub jcar_target_accepted: usize,
    /// Số lần chèn cặp trong vòng chèn xen kẽ (kể cả cặp về sau bị quay lui).
    pub jcar_pair_insertions: usize,
    /// Tổng thay đổi số đơn được phục vụ của ứng viên JCAR so với lời giải hiện tại (mọi ứng viên hoàn chỉnh).
    pub jcar_net_served: i64,
    /// Như trên nhưng chỉ cộng các ứng viên được SA chấp nhận.
    pub jcar_net_served_accepted: i64,
    /// Tổng thay đổi lợi nhuận `P_h` của ứng viên JCAR so với lời giải hiện tại (mọi ứng viên hoàn chỉnh).
    pub jcar_profit_gain: f64,
    /// Như trên nhưng chỉ cộng các ứng viên được SA chấp nhận.
    pub jcar_profit_gain_accepted: f64,
    /// Thời gian thực trong các lần gọi JCAR (giây, không gồm cải thiện cục bộ và đánh giá SA).
    pub jcar_seconds: f64,
    // Bộ đếm rc6 (chỉ đọc, không đổi lựa chọn).
    /// Số lần JCAR bị huỷ vì một cam kết hết chỗ (M1–M3 không quay lui; M4 hết điểm quay lui).
    pub jcar_dead_end: usize,
    /// Tái phân công trong tìm kiếm: ở mỗi ứng viên được SA chấp nhận, số cam kết Flexible đổi sang xe khác cùng loại so với lời giải
    /// hiện tại ngay trước đó (cộng dồn theo lần chấp nhận, không phải số cam kết khác nhau).
    pub search_reassign_vehicle: usize,
    /// Như trên, số cam kết đổi từ xe tải sang drone.
    pub search_truck_to_drone: usize,
    /// Như trên, số cam kết đổi từ drone sang xe tải.
    pub search_drone_to_truck: usize,
    /// Riêng các ứng viên JCAR được chấp nhận: số cam kết đổi xe cùng loại / đổi phương thức so với lời giải hiện tại.
    pub jcar_reassign_vehicle: usize,
    pub jcar_reassign_mode: usize,
    /// PAR: số cặp được đánh giá chính xác và số lần chèn cặp (mọi lời giải trung gian).
    pub par_pair_evals: usize,
    pub par_pair_insertions: usize,
    /// PAR-S-EXP: số lần chèn thử đơn lỗ và số lần được giữ lại.
    pub exp_trials: usize,
    pub exp_success: usize,
    /// rc7: thống kê giải thích cơ chế JCAR, tách theo ứng viên JCAR có giữ đơn mục tiêu (`[0]`) hay không (`[1]`). Mọi thay đổi
    /// so với lời giải hiện tại ngay trước khi xét chấp nhận; doanh thu = tổng `v_i` các đơn mới đang được xếp, chi phí = tổng chi phí.
    pub jcar_mech: [JcarMech; 2],
    /// rc7: ứng viên vi phạm chính sách cam kết bị loại trước khi xét chấp nhận (phải bằng 0).
    pub policy_violations: usize,
    // rc7 ALNS-DAOB-inspired (chỉ có nghĩa ở `Method::AlnsDaob`).
    /// Số lần sửa chữa không xếp lại được mọi cam kết (ứng viên không khả thi, bị loại).
    pub alns_infeasible: usize,
    /// Số vòng dùng meta-destroy (hai toán tử phá huỷ).
    pub alns_meta_destroy: usize,
    /// Số lần gọi từng toán tử phá huỷ (random, least profit, least paid, most expensive, Shaw, price similarity) và sửa chữa
    /// (greedy, regret-2).
    pub alns_destroy_calls: [usize; 6],
    pub alns_repair_calls: [usize; 2],
    /// Số vòng dùng chính sách mã 1 của từng nhóm (RRP1, RIPP1, ITSR1).
    pub alns_code1: [usize; 3],
    /// Số vòng RRP2 rỗng (không có đơn mới đang được xếp) nên chuyển sang RRP1.
    pub alns_rrp_fallback: usize,
    // rc7.1 (A3, A5, A6, A7, B3): bộ đếm chung cho CP-HLNS (nhánh chuẩn) và ALNS; chỉ đọc, không đổi lựa chọn.
    /// Số vòng thực sự bắt đầu một lần tìm kiếm (gọi phá huỷ, hoặc gọi JCAR); khác `iterations` ở vòng kiểm tra rỗng cuối epoch.
    pub search_iterations: usize,
    /// Số lần gọi phá huỷ / phá huỷ thất bại / hết giờ trong phá huỷ.
    pub destroy_attempts: usize,
    pub destroy_failures: usize,
    pub destroy_timeout: usize,
    /// Số lần gọi sửa chữa / sửa chữa không phủ đủ cam kết / hết giờ trong sửa chữa (không tính là không khả thi).
    pub repair_attempts: usize,
    pub repair_infeasible: usize,
    pub repair_timeout: usize,
    /// Ứng viên hoàn chỉnh nhưng bị bỏ vì đã hết ngân sách trước bước hoàn thiện (fixed-time).
    pub candidate_timeout: usize,
    /// Ứng viên được SA chấp nhận / tạo `S^best` mới.
    pub accepted_candidates: usize,
    pub new_best_candidates: usize,
    /// Kích thước lân cận: tổng số yêu cầu gỡ được lúc phá huỷ, tổng số thực bị gỡ, trong đó cam kết / đơn mới.
    pub nb_removable: usize,
    pub nb_removed: usize,
    pub nb_removed_commit: usize,
    pub nb_removed_new: usize,
    /// ALNS: số vòng meta-destroy thực sự dùng hai toán tử (toán tử thứ hai còn yêu cầu để gỡ).
    pub alns_meta_two_ops: usize,
    /// ALNS: số vòng thực sự dùng RRP1 (kể cả chuyển từ RRP2 rỗng).
    pub alns_rrp1_effective: usize,
    /// ALNS: số phân đoạn hoàn thành.
    pub alns_segments: usize,
    /// Thời gian khởi tạo của lần họp (độ tương đồng + PAR khởi tạo), giây.
    pub init_seconds: f64,
    /// rc8: tập gỡ của nhánh JCAR trong CP-HLNS (thiếu ở rc7.1): tổng `|Q(S)|` lúc gọi, tổng số bị gỡ (detach thành công), trong
    /// đó cam kết / đơn mới; số lần detach thành công.
    pub jcar_pool: usize,
    pub jcar_removed: usize,
    pub jcar_removed_commit: usize,
    pub jcar_removed_new: usize,
    pub jcar_destroyed: usize,
    /// rc8: thống kê nhánh bổ sung của ALNS (chỉ có nghĩa khi `alns_branch ≠ Off`).
    pub branch: BranchStats,
    // Stage 6 (đặc tả Stage 6 v1.0, Mục 6): bộ đếm cơ chế tái thiết, chỉ ở vòng phá huỷ–sửa chữa thường (không tính JCAR, nhánh rc8,
    // tìm kiếm cục bộ chọn lọc). Chỉ đọc: không rút số ngẫu nhiên, không đổi thứ tự duyệt ứng viên.
    /// Số lần tái thiết thành công (mọi cam kết bị gỡ đã được khôi phục; ở V3, V4 và CP-HLNS tính cả bước PAR).
    pub s6_reconstructions: usize,
    /// Tổng số đơn mới được xếp thêm trong các lần tái thiết thành công: số đơn mới đang được xếp ngay sau tái thiết (trước
    /// `local_improve`) trừ số đó ngay sau phá huỷ.
    pub s6_new_admitted: usize,
    /// Số lần sửa chữa chèn một đơn mới khi vẫn còn cam kết chưa được khôi phục (chỉ có thể khác 0 khi RIPP-1).
    pub s6_new_before_com: usize,
    /// Thời gian thực trong tái thiết (sửa chữa, cộng PAR ở V3, V4 và CP-HLNS), mọi lần gọi kể cả thất bại; giây.
    pub s6_reconstruct_seconds: f64,
    /// V4: số lần gọi R1, R2, R3.
    pub s6_rule_calls: [usize; 3],
}

/// rc8: thống kê kinh tế của một nhóm ứng viên nhánh (so với lời giải hiện tại ngay trước vòng đó). Doanh thu = tổng `v_i` đơn mới
/// đang được xếp, chi phí = tổng chi phí định tuyến; `Δprofit = Δrevenue − Δcost` (có dấu).
#[derive(Debug, Clone, Copy, Default)]
pub struct EconGroup {
    pub n: usize,
    pub drev: f64,
    pub dcost: f64,
    pub dprofit: f64,
    pub dprofit_sq: f64,
    /// Thay đổi ròng số đơn mới được phục vụ; số đơn mới khác (không phải mục tiêu) được thêm; số đơn mới bị mất.
    pub new_net: i64,
    pub other_new_added: usize,
    pub new_lost: usize,
}

impl EconGroup {
    pub fn add(&mut self, o: &EconGroup) {
        self.n += o.n;
        self.drev += o.drev;
        self.dcost += o.dcost;
        self.dprofit += o.dprofit;
        self.dprofit_sq += o.dprofit_sq;
        self.new_net += o.new_net;
        self.other_new_added += o.other_new_added;
        self.new_lost += o.new_lost;
    }
}

/// Tên ba nhóm kinh tế lồng nhau (`ứng viên khả thi ⊇ SA nhận ⊇ best mới`) và hai nhóm con (giữ / không giữ đơn mục tiêu).
pub const ECON_GROUPS: [&str; 3] = ["cand", "acc", "best"];
pub const ECON_KEPT: [&str; 2] = ["tk", "nt"];

/// rc8: bộ đếm nhánh bổ sung của ALNS (đặc tả RC8 v1.2.1, Mục 10). Mỗi lần gọi nhánh có đúng một kết cục.
#[derive(Debug, Clone, Default)]
pub struct BranchStats {
    /// Số lần gọi nhánh (mỗi lần = một vòng tìm kiếm); số lần `b ≥ H` nhưng nhánh không áp dụng được.
    pub attempts: usize,
    pub ineligible: usize,
    // Kết cục (cộng lại bằng `attempts`).
    pub completed: usize,
    pub target_failed: usize,
    pub destroy_failed: usize,
    pub repair_failed: usize,
    pub timeout_target: usize,
    pub timeout_destroy: usize,
    pub timeout_repair: usize,
    pub timeout_before_completion: usize,
    pub completion_timeout: usize,
    pub timeout_before_ls: usize,
    pub invariant_failed: usize,
    // Greedy completion.
    pub completion_done: usize,
    /// Phải bằng 0 trong mọi lần chạy hợp lệ (lỗi bất biến).
    pub completion_failed: usize,
    pub completion_inserted: usize,
    // Ứng viên (sau local search, đã qua kiểm tra chính sách).
    pub candidates: usize,
    pub accepted: usize,
    pub new_best: usize,
    pub policy_violations: usize,
    // Lân cận.
    pub pool_sum: usize,
    pub q_sum: usize,
    pub removed: usize,
    pub removed_commit: usize,
    pub removed_new: usize,
    // Bảo vệ cam kết (M4; M2, M5 bằng 0).
    pub forward_checks: usize,
    pub forward_rejects: usize,
    pub critical_insertions: usize,
    pub rollbacks: usize,
    pub veto_count: usize,
    pub checkpoints_saved: usize,
    pub depth_sum: usize,
    pub depth_max: usize,
    // Đơn mục tiêu.
    pub target_blocked: usize,
    pub target_g_sum: f64,
    pub target_g_n: usize,
    pub target_inserted_core: usize,
    pub target_margin_sum: f64,
    pub target_margin_n: usize,
    pub target_kept_after_completion: usize,
    pub target_kept_candidate: usize,
    pub target_accepted: usize,
    pub target_new_best: usize,
    // Tái phân công cam kết của ứng viên so với lời giải hiện tại: mọi ứng viên / ứng viên được SA nhận.
    pub reassign_vehicle_cand: usize,
    pub reassign_mode_cand: usize,
    pub reassign_vehicle_acc: usize,
    pub reassign_mode_acc: usize,
    // Thời gian (giây): toàn bộ lần gọi tới khi có ứng viên (không gồm local search), từng thành phần, local search của ứng viên nhánh.
    pub seconds: f64,
    pub seconds_target: f64,
    pub seconds_destroy: f64,
    pub seconds_core: f64,
    pub seconds_completion: f64,
    pub seconds_ls: f64,
    /// Kinh tế: `[nhóm: ứng viên / SA nhận / best mới][giữ mục tiêu / không giữ]`.
    pub econ: [[EconGroup; 2]; 3],
}

impl BranchStats {
    pub fn add(&mut self, o: &BranchStats) {
        macro_rules! sum {
            ($($f:ident),*) => { $( self.$f += o.$f; )* };
        }
        sum!(attempts, ineligible, completed, target_failed, destroy_failed, repair_failed, timeout_target, timeout_destroy, timeout_repair,
            timeout_before_completion, completion_timeout, timeout_before_ls, invariant_failed, completion_done, completion_failed,
            completion_inserted, candidates, accepted, new_best, policy_violations, pool_sum, q_sum, removed, removed_commit, removed_new,
            forward_checks, forward_rejects, critical_insertions, rollbacks, veto_count, checkpoints_saved, depth_sum, target_blocked,
            target_g_sum, target_g_n, target_inserted_core, target_margin_sum, target_margin_n, target_kept_after_completion,
            target_kept_candidate, target_accepted, target_new_best, reassign_vehicle_cand, reassign_mode_cand, reassign_vehicle_acc,
            reassign_mode_acc, seconds, seconds_target, seconds_destroy, seconds_core, seconds_completion, seconds_ls);
        self.depth_max = self.depth_max.max(o.depth_max);
        for g in 0..3 {
            for k in 0..2 {
                self.econ[g][k].add(&o.econ[g][k]);
            }
        }
    }

    /// Tổng các kết cục; bằng `attempts` (bất biến kế toán, Mục 10.2).
    pub fn outcomes(&self) -> usize {
        self.completed
            + self.target_failed
            + self.destroy_failed
            + self.repair_failed
            + self.timeout_target
            + self.timeout_destroy
            + self.timeout_repair
            + self.timeout_before_completion
            + self.completion_timeout
            + self.invariant_failed
    }
}

/// rc7: bộ đếm cơ chế JCAR của một nhóm ứng viên (có / không giữ đơn mục tiêu).
#[derive(Debug, Clone, Copy, Default)]
pub struct JcarMech {
    /// Số ứng viên hoàn chỉnh JCAR trả về.
    pub candidates: usize,
    /// Số ứng viên được SA chấp nhận.
    pub accepted: usize,
    /// Số ứng viên tạo lời giải tốt nhất mới.
    pub best: usize,
    /// Tổng thay đổi doanh thu (`Σ v_i` đơn mới được xếp) và chi phí định tuyến của các ứng viên được chấp nhận.
    pub drev_accepted: f64,
    pub dcost_accepted: f64,
    /// Như trên, của các ứng viên tạo lời giải tốt nhất mới.
    pub drev_best: f64,
    pub dcost_best: f64,
    /// Tổng số đơn mới khác (không phải đơn mục tiêu) được xếp thêm so với lời giải hiện tại, ở các ứng viên được chấp nhận.
    pub other_new_accepted: usize,
}

impl JcarMech {
    fn add(&mut self, o: &JcarMech) {
        self.candidates += o.candidates;
        self.accepted += o.accepted;
        self.best += o.best;
        self.drev_accepted += o.drev_accepted;
        self.dcost_accepted += o.dcost_accepted;
        self.drev_best += o.drev_best;
        self.dcost_best += o.dcost_best;
        self.other_new_accepted += o.other_new_accepted;
    }
}

/// rc7.1: các yêu cầu bị gỡ khi đi từ `before` tới lời giải dở dang `after`: `(tổng, cam kết, đơn mới)`.
/// Stage 6: số đơn mới chưa được xếp (`|U^new(S)|`), đếm trực tiếp trên `unserved`; chỉ đọc.
pub(crate) fn unserved_new_count(state: &VRPState) -> usize {
    state.unserved.iter().filter(|&&i| state.class[i] == crate::epoch::RequestClass::New).count()
}

pub fn removed_counts(before: &VRPState, after: &VRPState) -> (usize, usize, usize) {
    let (mut c, mut n) = (0, 0);
    for &r in after.unserved.iter().filter(|r| !before.unserved.contains(r)) {
        if after.class[r] == crate::epoch::RequestClass::Flexible {
            c += 1;
        } else {
            n += 1;
        }
    }
    (c + n, c, n)
}

/// rc6: số cam kết Flexible của `after` nằm trên xe khác so với `before`: `(đổi xe cùng loại, xe tải → drone, drone → xe tải)`.
/// Chỉ xét cam kết có mặt trên lộ trình ở cả hai lời giải.
pub fn reassignments(before: &[Option<(crate::common::VehicleType, usize)>], after: &VRPState) -> (usize, usize, usize) {
    use crate::common::VehicleType::{Drone, Truck};
    let now = after.assignment();
    let (mut veh, mut t2d, mut d2t) = (0, 0, 0);
    for (r, (b, a)) in before.iter().zip(&now).enumerate() {
        if after.class[r] != crate::epoch::RequestClass::Flexible {
            continue;
        }
        match (b, a) {
            (Some((bm, bi)), Some((am, ai))) if bm == am && bi != ai => veh += 1,
            (Some((Truck, _)), Some((Drone, _))) => t2d += 1,
            (Some((Drone, _)), Some((Truck, _))) => d2t += 1,
            _ => {}
        }
    }
    (veh, t2d, d2t)
}

impl EpochStats {
    /// Số ứng viên hoàn chỉnh, khả thi (tên trong bảng kết quả: `feasible_candidates`).
    #[cfg(test)]
    pub fn feasible_candidates(&self) -> usize {
        self.candidates
    }

    /// rc6: chuyển bộ đếm luồng của PAR vào thống kê của lần họp.
    fn take_par_counters(&mut self) {
        let c = par::take_counters();
        self.par_pair_evals += c.pair_evals;
        self.par_pair_insertions += c.pair_insertions;
        self.exp_trials += c.exp_trials;
        self.exp_success += c.exp_success;
    }

    /// Cộng bộ đếm của thêm một epoch.
    pub fn add(&mut self, o: &EpochStats) {
        self.stop_reason = o.stop_reason;
        self.last_improvement_iter = o.last_improvement_iter;
        self.seconds += o.seconds;
        self.timeout_in = o.timeout_in;
        self.iterations += o.iterations;
        self.jcar_invocations += o.jcar_invocations;
        self.improvements += o.improvements;
        self.candidates += o.candidates;
        self.distinct_candidates += o.distinct_candidates;
        self.q_size = o.q_size;
        self.jcar_success += o.jcar_success;
        self.jcar_accepted += o.jcar_accepted;
        self.jcar_new_gain += o.jcar_new_gain;
        self.jcar_best += o.jcar_best;
        self.jcar_rollback += o.jcar_rollback;
        self.jcar_target_inserted += o.jcar_target_inserted;
        self.jcar_target_kept += o.jcar_target_kept;
        self.jcar_target_accepted += o.jcar_target_accepted;
        self.jcar_pair_insertions += o.jcar_pair_insertions;
        self.jcar_net_served += o.jcar_net_served;
        self.jcar_net_served_accepted += o.jcar_net_served_accepted;
        self.jcar_profit_gain += o.jcar_profit_gain;
        self.jcar_profit_gain_accepted += o.jcar_profit_gain_accepted;
        self.jcar_seconds += o.jcar_seconds;
        self.jcar_dead_end += o.jcar_dead_end;
        self.search_reassign_vehicle += o.search_reassign_vehicle;
        self.search_truck_to_drone += o.search_truck_to_drone;
        self.search_drone_to_truck += o.search_drone_to_truck;
        self.jcar_reassign_vehicle += o.jcar_reassign_vehicle;
        self.jcar_reassign_mode += o.jcar_reassign_mode;
        self.par_pair_evals += o.par_pair_evals;
        self.par_pair_insertions += o.par_pair_insertions;
        self.exp_trials += o.exp_trials;
        self.exp_success += o.exp_success;
        for k in 0..2 {
            self.jcar_mech[k].add(&o.jcar_mech[k]);
        }
        self.policy_violations += o.policy_violations;
        self.alns_infeasible += o.alns_infeasible;
        self.alns_meta_destroy += o.alns_meta_destroy;
        for k in 0..6 {
            self.alns_destroy_calls[k] += o.alns_destroy_calls[k];
        }
        for k in 0..2 {
            self.alns_repair_calls[k] += o.alns_repair_calls[k];
        }
        for k in 0..3 {
            self.alns_code1[k] += o.alns_code1[k];
        }
        self.alns_rrp_fallback += o.alns_rrp_fallback;
        self.s6_reconstructions += o.s6_reconstructions;
        self.s6_new_admitted += o.s6_new_admitted;
        self.s6_new_before_com += o.s6_new_before_com;
        self.s6_reconstruct_seconds += o.s6_reconstruct_seconds;
        for k in 0..3 {
            self.s6_rule_calls[k] += o.s6_rule_calls[k];
        }
        self.search_iterations += o.search_iterations;
        self.destroy_attempts += o.destroy_attempts;
        self.destroy_failures += o.destroy_failures;
        self.destroy_timeout += o.destroy_timeout;
        self.repair_attempts += o.repair_attempts;
        self.repair_infeasible += o.repair_infeasible;
        self.repair_timeout += o.repair_timeout;
        self.candidate_timeout += o.candidate_timeout;
        self.accepted_candidates += o.accepted_candidates;
        self.new_best_candidates += o.new_best_candidates;
        self.nb_removable += o.nb_removable;
        self.nb_removed += o.nb_removed;
        self.nb_removed_commit += o.nb_removed_commit;
        self.nb_removed_new += o.nb_removed_new;
        self.alns_meta_two_ops += o.alns_meta_two_ops;
        self.alns_rrp1_effective += o.alns_rrp1_effective;
        self.alns_segments += o.alns_segments;
        self.init_seconds += o.init_seconds;
        self.jcar_pool += o.jcar_pool;
        self.jcar_removed += o.jcar_removed;
        self.jcar_removed_commit += o.jcar_removed_commit;
        self.jcar_removed_new += o.jcar_removed_new;
        self.jcar_destroyed += o.jcar_destroyed;
        self.branch.add(&o.branch);
    }
}

/// Ba phương pháp của Bảng 4; khác nhau ở thành phần nào được bật.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Method {
    /// Giữ `S^cont`, gọi PAR-SP-R đúng một lần; không phá huỷ, không JCAR.
    GreedyPar,
    /// Đủ nhánh chuẩn (phá huỷ, sửa chữa, PAR, tìm kiếm cục bộ, SA) nhưng không bao giờ gọi JCAR.
    Standard,
    /// Nhánh chuẩn cộng JCAR khi bế tắc: CP-HLNS đầy đủ theo đặc tả.
    Full,
    /// Biến thể đo (ablation REV-10, không thuộc đặc tả): Greedy-PAR rồi một lượt cải thiện cục bộ `local_improve`.
    GreedyParLs,
    /// rc7: baseline ALNS-DAOB-inspired (Li et al. 2016), xem `alns.rs`.
    AlnsDaob,
}

impl Method {
    /// Nhãn in vào cột `config` của CSV Bảng 4.
    pub fn label(self) -> &'static str {
        match self {
            Method::GreedyPar => "Greedy-PAR",
            Method::Standard => "CP-HLNS-Std",
            Method::Full => "Full CP-HLNS",
            Method::GreedyParLs => "Greedy-PAR+LS",
            Method::AlnsDaob => "ALNS-DAOB",
        }
    }
}

// -----------------------------------------------------------------------------
// Tập B: các toán tử phá huỷ cấp yêu cầu (D1, D2) chưa thử trong vòng hiện tại
// -----------------------------------------------------------------------------

/// Tập `B ⊆ {D1, D2}` của Algorithm 5. Chỉ `remove` một toán tử khi cả `R1, R2, R3` đều thất bại với nó;
/// `B` rỗng thì chuyển sang `D3`. Mảng cố định hai phần tử để không cấp phát trong vòng lặp nóng.
#[derive(Clone, Copy)]
struct RequestLevelSet {
    items: [u8; 2],
    len: usize,
}

impl RequestLevelSet {
    /// `B ← {1, 2}`: đầu một vòng cấp yêu cầu mới.
    fn full() -> Self {
        Self { items: [1, 2], len: 2 }
    }
    fn is_empty(&self) -> bool {
        self.len == 0
    }
    /// `B ← B \ {d}`, giữ nguyên thứ tự các phần tử còn lại.
    fn remove(&mut self, d: u8) {
        let mut out = 0;
        for i in 0..self.len {
            if self.items[i] != d {
                self.items[out] = self.items[i];
                out += 1;
            }
        }
        self.len = out;
    }
    /// `d ∼ Unif(B)`: rút một số từ `rng` (là một phần của dòng số ngẫu nhiên, đổi thứ tự gọi là đổi kết quả).
    /// `B` rỗng thì trả `D1` mà không rút số; phía gọi không để xảy ra trường hợp này.
    fn pick(&self, rng: &mut Rng) -> u8 {
        if self.len == 0 {
            1
        } else {
            self.items[rng.randint(self.len)]
        }
    }
}

// -----------------------------------------------------------------------------
// Vòng lặp chính: Algorithm 5 trên một epoch
// -----------------------------------------------------------------------------

/// Giải một epoch từ `S^cont` hoàn chỉnh, khả thi; trả `S^best` và thống kê.
///
/// Dừng khi hết ngân sách thời gian `epoch_time_limit` hoặc đủ `max_iterations` vòng (`iters=N`, chỉ dùng để
/// kiểm bit-chính-xác), hoặc khi `q̂(S) = 0`. Mọi so sánh lợi nhuận trong epoch dùng `P_h` (`incremental_profit`),
/// không dùng `profit()`, vì `θ_0` được định nghĩa trên thang `P_h`.
pub fn solve_epoch(state: &VRPState, params: &AlgoParams, method: Method, seed: u32) -> (VRPState, EpochStats) {
    if method == Method::AlnsDaob {
        return alns::solve_epoch_alns(state, params, seed);
    }
    let started = Instant::now();
    // A2: hạn chót cho mọi thành phần của lần họp này (kể cả PAR khởi tạo); vô hạn ở chế độ Fixed-Iteration.
    let _deadline = crate::deadline::start(started, params.epoch_time_limit);
    let mut rng = Rng::new(seed);
    let mut stats = EpochStats::default();
    // Danh sách láng giềng theo `ρ_ij`, dựng một lần cho cả epoch (D2, PAR-SP-R, JCAR dùng chung).
    let rel = Relatedness::build(state);
    // `C_h(S^cont)`: mốc của mọi phép so sánh `P_h` trong epoch.
    let cont_cost = state.total_cost();

    // Dòng 1 (Algorithm 5): `S ← PAR(S^cont)`, `S^best ← S`.
    let mut current = state.clone();
    // rc6: bộ đếm của PAR (cặp, PAR-S-EXP) tính riêng cho lần họp này.
    let _ = par::take_counters();
    par::par(&mut current, &rel, params);
    stats.init_seconds = started.elapsed().as_secs_f64();
    if method == Method::GreedyParLs {
        localsearch::local_improve(&mut current, LOCAL_SEARCH_PASSES);
    }
    let mut best = current.clone();
    stats.q_size = current.removable_requests().len();
    // Greedy-PAR (và biến thể Greedy-PAR+LS) dừng ngay sau khởi tạo.
    if matches!(method, Method::GreedyPar | Method::GreedyParLs) {
        stats.take_par_counters();
        stats.stop_reason = StopReason::Greedy;
        stats.seconds = started.elapsed().as_secs_f64();
        stats.timeout_in = crate::deadline::tripped();
        return (best, stats);
    }
    let mut stop_reason: Option<StopReason> = None;

    // Dòng 2: `B ← {1, 2}`, `d ∼ Unif(B)`, `(r, n_stall, θ) ← (1, 0, θ_0)`.
    // A1: θ_0 giữ riêng; nhiệt độ mỗi vòng tính lại theo tiến độ ngân sách (không còn hệ số α).
    let theta0 = AlgoParams::initial_temperature(best.incremental_profit(cont_cost));
    let mut theta = theta0;
    let mut b_set = RequestLevelSet::full();
    let mut d = b_set.pick(&mut rng);
    let mut r = 1usize;
    let mut n_stall = 0usize;
    // `work` là bộ đệm ứng viên `S'`, ghi đè bằng `reuse_from` thay vì `clone()` mỗi vòng.
    let mut work = current.clone();
    let mut current_profit = current.incremental_profit(cont_cost);
    let mut current_assign = current.assignment();
    let mut best_profit = best.incremental_profit(cont_cost);
    // Đặt lại con trỏ về đầu một vòng cấp yêu cầu mới: `B ← {1, 2}`, `d ∼ Unif(B)`, `r ← 1` (rút một số từ `rng`).
    let reset = |b: &mut RequestLevelSet, d: &mut u8, r: &mut usize, rng: &mut Rng| {
        *b = RequestLevelSet::full();
        *d = b.pick(rng);
        *r = 1;
    };

    // Dòng 3: lặp đến hết ngân sách.
    while started.elapsed().as_secs_f64() < params.epoch_time_limit && stats.iterations < params.max_iterations {
        stats.iterations += 1;
        // Dòng 4: JCAR khi bế tắc đủ lâu và áp dụng được (còn đơn mới chưa nhận, có cam kết Flexible gỡ được).
        let jcar_ready = method == Method::Full && params.jcar_enabled && n_stall >= params.n_jcar && jcar::applicable(&current);
        // JCAR tự kết thúc bằng PAR; PAR luỹ đẳng nên khối chung bỏ qua bước PAR cho ứng viên của JCAR.
        let mut needs_par = true;
        let mut jcar_target: Option<usize> = None;
        // Stage 6: thời điểm bắt đầu sửa chữa và `|U^new|` ngay sau phá huỷ (chỉ ở nhánh phá huỷ–sửa chữa thường).
        let mut rec: Option<(Instant, usize)> = None;
        let has_candidate = if jcar_ready {
            // Dòng 5–10: nhánh JCAR. Thành công hay không, con trỏ và `n_stall` đều được đặt lại.
            stats.jcar_invocations += 1;
            stats.search_iterations += 1;
            let mut trace = jcar::JcarTrace::default();
            let t0 = Instant::now();
            let result = jcar::jcar_traced(&current, &rel, params, &mut rng, &mut stats.jcar_rollback, &mut trace);
            stats.jcar_seconds += t0.elapsed().as_secs_f64();
            stats.jcar_target_inserted += usize::from(trace.target_inserted);
            stats.jcar_pair_insertions += trace.pair_insertions;
            stats.jcar_dead_end += usize::from(trace.dead_end);
            // rc8: tập gỡ của JCAR (chỉ đọc trace).
            stats.jcar_pool += trace.pool;
            if !trace.removed.is_empty() {
                stats.jcar_destroyed += 1;
                stats.jcar_removed += trace.removed.len();
                let c = trace.removed.iter().filter(|&&i| current.class[i] == crate::epoch::RequestClass::Flexible).count();
                stats.jcar_removed_commit += c;
                stats.jcar_removed_new += trace.removed.len() - c;
            }
            jcar_target = trace.target;
            if let (Some(s), Some(t)) = (result.as_ref(), trace.target) {
                stats.jcar_target_kept += usize::from(s.is_served(t));
            }
            n_stall = 0;
            reset(&mut b_set, &mut d, &mut r, &mut rng);
            match result {
                Some(s) => {
                    stats.jcar_success += 1;
                    work = s;
                    needs_par = false;
                    true
                }
                None => false,
            }
        } else {
            // Dòng 12: `q̂(S) = ⌈γ·|Q(S)|⌉`; bằng 0 thì không phá huỷ được gì, dừng epoch.
            let target = destroy::removal_target(&current, params.gamma);
            if target == 0 {
                stop_reason = Some(StopReason::NoDestroy);
                break;
            }
            // Dòng 13–15: `D3` không áp dụng được (không còn operation tương lai gỡ được) thì bắt đầu vòng mới.
            if d == 3 && !destroy::d3_applicable(&current) {
                reset(&mut b_set, &mut d, &mut r, &mut rng);
            }
            // Dòng 16: `S' ← R_r(D_d(S))`. Phá huỷ thất bại hoặc sửa chữa không phủ đủ cam kết thì không có ứng viên.
            stats.search_iterations += 1;
            stats.destroy_attempts += 1;
            stats.nb_removable += current.removable_requests().len();
            work.reuse_from(&current);
            let destroyed = match d {
                1 => destroy::d1_random_removal(&mut work, &mut rng, target),
                2 => destroy::d2_guided_removal(&mut work, &mut rng, &rel, target),
                _ => destroy::d3_operation_removal(&mut work, &mut rng, target),
            };
            if destroyed {
                let (all, c, n) = removed_counts(&current, &work);
                stats.nb_removed += all;
                stats.nb_removed_commit += c;
                stats.nb_removed_new += n;
                let rule = [RepairRule::Cheapest, RepairRule::Regret2, RepairRule::MinAlternative][r - 1];
                stats.repair_attempts += 1;
                // Stage 6: bộ đếm tái thiết (chỉ đọc); tái thiết của CP-HLNS = sửa chữa R_r rồi PAR ở khối chung.
                rec = Some((Instant::now(), unserved_new_count(&work)));
                match repair::repair(&mut work, &mut rng, rule) {
                    RepairOutcome::Complete => true,
                    RepairOutcome::Failed => {
                        stats.repair_infeasible += 1;
                        false
                    }
                    RepairOutcome::TimedOut => {
                        stats.repair_timeout += 1;
                        false
                    }
                }
            } else {
                stats.destroy_failures += 1;
                false
            }
        };

        // Khối chung cho cả hai nhánh (dòng 7–8 và 17–21): PAR, cải thiện cục bộ, chấp nhận SA, cập nhật `S^best`.
        let mut new_best = false;
        let mut has_candidate = has_candidate;
        // rc7.1 (A2): hết ngân sách trước bước hoàn thiện thì bỏ ứng viên, không bắt đầu công đoạn mới (chỉ xảy ra ở fixed-time).
        if has_candidate && crate::deadline::expired("candidate") {
            stats.candidate_timeout += 1;
            has_candidate = false;
        }
        // Stage 6: sửa chữa thất bại, hết giờ, hoặc ứng viên bị bỏ trước PAR: chỉ cộng thời gian tái thiết.
        if !has_candidate {
            if let Some((t_rec, _)) = rec.take() {
                stats.s6_reconstruct_seconds += t_rec.elapsed().as_secs_f64();
            }
        }
        if has_candidate {
            if needs_par {
                par::par(&mut work, &rel, params);
            }
            if let Some((t_rec, new_open)) = rec.take() {
                stats.s6_reconstructions += 1;
                stats.s6_new_admitted += new_open.saturating_sub(unserved_new_count(&work));
                stats.s6_reconstruct_seconds += t_rec.elapsed().as_secs_f64();
            }
            localsearch::local_improve(&mut work, LOCAL_SEARCH_PASSES);
            // rc7: lưới an toàn cho chính sách cam kết; ứng viên vi phạm bị loại (bộ đếm phải bằng 0).
            if !work.validate_commitment_policy() {
                debug_assert!(false, "ứng viên vi phạm chính sách cam kết");
                stats.policy_violations += 1;
                has_candidate = false;
            }
        }
        if has_candidate {
            stats.candidates += 1;
            debug_assert!(work.is_complete(), "ứng viên phải phủ đủ cam kết");
            debug_assert!(work.validate_global(), "ứng viên vi phạm ràng buộc toàn cục");

            let cand_profit = work.incremental_profit(cont_cost);
            let delta = cand_profit - current_profit;
            if delta.abs() > 1e-9 {
                stats.distinct_candidates += 1;
            }
            // Luật SA: luôn nhận nếu không kém hơn, ngược lại nhận với xác suất `exp(Δ/θ)`.
            // Chỉ rút số từ `rng` khi `Δ < 0` (nhờ `||` ngắt sớm) để dòng số ngẫu nhiên tái lập được.
            // Ablation "không SA" (`simulated_annealing = false`): chỉ nhận ứng viên không kém hơn, không rút số.
            let accept = delta >= 0.0 || (params.simulated_annealing && rng.uniform() < f64::exp(delta / theta));
            // Cải thiện chặt vượt `ε_P`: nhiễu dấu phẩy động từ một phép sắp xếp lại cùng chi phí không được đặt lại
            // con trỏ toán tử và `n_stall` (nếu không, JCAR sẽ bị hoãn vô thời hạn).
            if cand_profit > best_profit + params.eps_profit {
                best.reuse_from(&work);
                best_profit = cand_profit;
                stats.improvements += 1;
                stats.last_improvement_iter = stats.iterations;
                new_best = true;
            }
            // Bộ đếm JCAR (chỉ đọc `current` và `work`, trước khi hoán đổi).
            if jcar_ready {
                stats.jcar_best += usize::from(new_best);
                let served = |st: &VRPState| (0..st.requests.len()).filter(|&i| st.is_served(i)).count() as i64;
                let net = served(&work) - served(&current);
                stats.jcar_net_served += net;
                stats.jcar_profit_gain += delta;
                // rc7: thống kê cơ chế, tách theo ứng viên có giữ đơn mục tiêu hay không.
                let kept = jcar_target.is_some_and(|t| work.is_served(t));
                let m = &mut stats.jcar_mech[usize::from(!kept)];
                let drev = work.admitted_new_value() - current.admitted_new_value();
                let dcost = work.total_cost() - current.total_cost();
                m.candidates += 1;
                if new_best {
                    m.best += 1;
                    m.drev_best += drev;
                    m.dcost_best += dcost;
                }
                if accept {
                    m.accepted += 1;
                    m.drev_accepted += drev;
                    m.dcost_accepted += dcost;
                    m.other_new_accepted +=
                        current.unassigned_new().into_iter().filter(|&i| Some(i) != jcar_target && work.is_served(i)).count();
                }
                if accept {
                    stats.jcar_accepted += 1;
                    stats.jcar_new_gain += usize::from(current.unassigned_new().into_iter().any(|i| work.is_served(i)));
                    stats.jcar_net_served_accepted += net;
                    stats.jcar_profit_gain_accepted += delta;
                    stats.jcar_target_accepted += usize::from(jcar_target.is_some_and(|t| work.is_served(t)));
                }
            }
            stats.new_best_candidates += usize::from(new_best);
            if accept {
                stats.accepted_candidates += 1;
                // rc6: tái phân công trong tìm kiếm, so với lời giải hiện tại ngay trước khi chấp nhận.
                let (veh, t2d, d2t) = reassignments(&current_assign, &work);
                stats.search_reassign_vehicle += veh;
                stats.search_truck_to_drone += t2d;
                stats.search_drone_to_truck += d2t;
                if jcar_ready {
                    stats.jcar_reassign_vehicle += veh;
                    stats.jcar_reassign_mode += t2d + d2t;
                }
                std::mem::swap(&mut current, &mut work);
                current_profit = cand_profit;
                current_assign = current.assignment();
            }
        }

        // Con trỏ toán tử `(d, r)` (dòng 20–41), tiến một nấc mỗi lần thất bại: `r = 1 → 2 → 3`; hết `R3` thì bỏ `d`
        // khỏi `B` và thử toán tử còn lại; `B` rỗng thì sang `D3`; `D3` thất bại thì bắt đầu vòng mới.
        // Một lần cải thiện chặt `S^best` đưa con trỏ về đầu.
        if new_best {
            n_stall = 0;
            reset(&mut b_set, &mut d, &mut r, &mut rng);
        } else if !jcar_ready {
            // Vòng JCAR đã tự đặt lại con trỏ và `n_stall`; không tính vòng đó là một lần bế tắc.
            n_stall += 1;
            if r < 3 {
                r += 1;
            } else {
                r = 1;
                if d == 3 {
                    reset(&mut b_set, &mut d, &mut r, &mut rng);
                } else {
                    b_set.remove(d);
                    if !b_set.is_empty() {
                        d = b_set.pick(&mut rng);
                    } else if destroy::d3_applicable(&current) {
                        d = 3;
                    } else {
                        reset(&mut b_set, &mut d, &mut r, &mut rng);
                    }
                }
            }
        }
        // Dòng 43: hạ nhiệt sau mỗi vòng lặp.
        theta = crate::config::cooling_temperature(
            theta0,
            crate::config::budget_progress(stats.iterations, params.max_iterations, started.elapsed().as_secs_f64(), params.epoch_time_limit),
        );
    }
    stats.take_par_counters();
    stats.stop_reason = stop_reason.unwrap_or(if stats.iterations >= params.max_iterations { StopReason::Iterations } else { StopReason::Time });
    stats.seconds = started.elapsed().as_secs_f64();
    stats.timeout_in = crate::deadline::tripped().or(if stats.stop_reason == StopReason::Time { Some("loop") } else { None });
    (best, stats)
}

// Test: ba phương pháp cho lời giải hợp lệ, tái lập theo seed, nhánh Std không gọi JCAR, PAR luỹ đẳng,
// và tìm kiếm không bao giờ bỏ một cam kết.
#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::RawInput;
    use crate::epoch::RequestClass;

    /// `n` khách thẳng hàng trên trục x, cửa sổ rộng, giá trị tăng dần; chỉ có xe tải.
    fn instance(n: usize, truck_num: usize) -> VRPState {
        let input = RawInput {
            requests: (1..=n).map(|i| vec![20.0 * i as f64, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 80.0 * i as f64, 0.0]).collect(),
            truck_vel: 1.0,
            truck_cap: 100.0,
            truck_num,
            close: Some(1e6),
            ..Default::default()
        };
        VRPState::new(&input, f64::INFINITY)
    }

    fn quick_params() -> AlgoParams {
        AlgoParams { epoch_time_limit: 0.20, ..Default::default() }
    }

    #[test]
    fn all_three_methods_return_a_valid_profitable_solution() {
        for method in [Method::GreedyPar, Method::Standard, Method::Full] {
            let (best, _) = solve_epoch(&instance(8, 2), &quick_params(), method, 42);
            assert!(best.is_complete() && best.has_unique_assignments() && best.validate_global(), "{:?}", method);
            assert!(best.profit().net() > 0.0, "{:?}", method);
        }
    }

    /// Cùng seed cho cùng lời giải, trên instance đủ nhỏ để hội tụ trong ngân sách.
    #[test]
    fn same_seed_gives_the_same_solution() {
        let p = AlgoParams { epoch_time_limit: 0.30, ..Default::default() };
        let (a, _) = solve_epoch(&instance(6, 2), &p, Method::Standard, 7);
        let (b, _) = solve_epoch(&instance(6, 2), &p, Method::Standard, 7);
        assert!((a.profit().net() - b.profit().net()).abs() < 1e-9);
    }

    /// rc7.1 (A3, A7): bộ đếm của CP-HLNS khớp nhau; `search_iterations` chỉ khác `iterations` ở vòng kiểm tra rỗng cuối epoch.
    #[test]
    fn counters_account_for_every_iteration() {
        for method in [Method::Standard, Method::Full] {
            let p = AlgoParams { max_iterations: 300, epoch_time_limit: f64::INFINITY, n_jcar: 5, ..Default::default() };
            let (_, s) = solve_epoch(&instance(10, 2), &p, method, 11);
            assert_eq!(s.search_iterations, s.jcar_invocations + s.destroy_attempts);
            assert!(s.iterations - s.search_iterations <= 1);
            assert_eq!(s.repair_attempts, s.destroy_attempts - s.destroy_failures);
            assert_eq!(s.candidates, s.jcar_success + s.repair_attempts - s.repair_infeasible - s.repair_timeout - s.candidate_timeout - s.policy_violations);
            assert!(s.nb_removed <= s.nb_removable && s.nb_removed == s.nb_removed_commit + s.nb_removed_new);
            assert!(s.accepted_candidates <= s.candidates && s.new_best_candidates <= s.candidates);
        }
    }

    #[test]
    fn greedy_par_performs_no_search_iterations() {
        let (_, stats) = solve_epoch(&instance(6, 2), &quick_params(), Method::GreedyPar, 3);
        assert_eq!((stats.iterations, stats.jcar_invocations), (0, 0));
    }

    /// PAR luỹ đẳng: lượt thứ hai không nhận thêm gì; nhờ vậy nhánh JCAR được bỏ qua bước PAR.
    #[test]
    fn a_second_par_pass_admits_nothing_more() {
        let mut st = instance(12, 2);
        let rel = Relatedness::build(&st);
        let p = AlgoParams::default();
        assert!(par::par_sp_r(&mut st, &rel, &p) > 0);
        let before = st.profit().net();
        assert_eq!(par::par_sp_r(&mut st, &rel, &p), 0);
        assert!((st.profit().net() - before).abs() < 1e-9);
    }

    /// Ablation REV-10: Greedy-PAR+LS không có vòng lặp tìm kiếm và không kém Greedy-PAR (cải thiện cục bộ chỉ nhận nước đi tốt hơn);
    /// Full không SA vẫn cho lời giải hợp lệ.
    #[test]
    fn ablation_variants_return_valid_solutions() {
        let (greedy, _) = solve_epoch(&instance(10, 2), &quick_params(), Method::GreedyPar, 3);
        let (ls, stats) = solve_epoch(&instance(10, 2), &quick_params(), Method::GreedyParLs, 3);
        assert_eq!(stats.iterations, 0);
        assert!(ls.profit().net() >= greedy.profit().net() - 1e-9);
        let p = AlgoParams { simulated_annealing: false, ..quick_params() };
        let (best, _) = solve_epoch(&instance(10, 2), &p, Method::Full, 3);
        assert!(best.is_complete() && best.has_unique_assignments() && best.validate_global());
    }

    #[test]
    fn standard_branch_never_invokes_jcar() {
        let p = AlgoParams { epoch_time_limit: 0.30, n_jcar: 1, ..Default::default() };
        let (_, stats) = solve_epoch(&instance(10, 2), &p, Method::Standard, 5);
        assert!(stats.iterations > 0);
        assert_eq!(stats.jcar_invocations, 0);
    }

    /// A2: hết giờ ngay từ đầu (ngân sách 0 giây), mọi phương pháp vẫn trả lời giải hoàn chỉnh, khả thi, phủ đủ cam kết.
    #[test]
    fn zero_time_budget_still_returns_a_complete_feasible_solution() {
        for method in [Method::GreedyPar, Method::Standard, Method::Full] {
            let p = AlgoParams { epoch_time_limit: 0.0, max_iterations: usize::MAX, ..quick_params() };
            let (best, stats) = solve_epoch(&instance(10, 2), &p, method, 3);
            assert!(best.is_complete() && best.has_unique_assignments() && best.validate_global());
            assert!(stats.iterations <= 1);
        }
    }

    #[test]
    fn search_never_drops_a_commitment() {
        let mut st = instance(8, 2);
        crate::insertion::construct_cheapest(&mut st);
        for id in 0..st.requests.len() {
            if !st.unserved.contains(&id) {
                st.class[id] = RequestClass::Flexible;
            }
        }
        let committed: Vec<usize> = (0..st.requests.len()).filter(|&i| st.class[i].is_committed()).collect();
        assert!(!committed.is_empty());
        let (best, _) = solve_epoch(&st, &quick_params(), Method::Full, 11);
        assert!(committed.iter().all(|&id| best.is_served(id)), "cam kết bị bỏ rơi");
    }

    /// Stage 6: bộ đếm tái thiết của CP-HLNS chỉ đọc và nhất quán: một lần tái thiết thành công cho mỗi sửa chữa R_r thành công (ở
    /// fixed-iteration), không bao giờ chèn đơn mới trước khi đủ cam kết, thời gian không âm; không đổi lời giải.
    #[test]
    fn stage6_counters_are_consistent() {
        for method in [Method::Standard, Method::Full] {
            let (_, s) = solve_epoch(&instance(10, 2), &quick_params(), method, 3);
            assert_eq!(s.s6_reconstructions, s.repair_attempts - s.repair_infeasible - s.repair_timeout - s.candidate_timeout);
            assert_eq!(s.s6_new_before_com, 0);
            assert_eq!(s.s6_rule_calls, [0, 0, 0]);
            assert!(s.s6_reconstruct_seconds >= 0.0);
        }
    }
}
