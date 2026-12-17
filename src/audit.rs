//! RC9.0 (đặc tả RC9.0 v1.0): khảo sát cơ hội tái phân công cam kết (Empirical reallocation opportunity audit).
//!
//! Chỉ chạy khi `audit=1`. Sau mỗi `solve_epoch` và TRƯỚC `finalize_admissions`, lời giải công bố `S0 = BEST` được nhân bản và
//! khảo sát trên bản sao; kế hoạch công bố, trạng thái mô phỏng và bộ sinh số ngẫu nhiên của solver không bị đụng tới, nên quỹ
//! đạo của lần chạy đúng là quỹ đạo của thuật toán gốc (A0). Khảo sát chạy ngoài hạn chót của lần họp (`deadline` đã được gỡ khi
//! `solve_epoch` trả về; khảo sát khẳng định điều đó) và không rút số ngẫu nhiên nào.
//!
//! Bốn lời giải trên mỗi trạng thái chụp:
//!   S0  BEST nguyên bản.
//!   S1  S0 + một lượt Greedy ITSR-2 (sửa chữa tham lam của ALNS đóng băng, chỉ chèn đơn mới có lãi).
//!   S2  từ S0, lặp {Greedy ITSR-2; `local_improve`} tới khi lợi nhuận tăng ≤ ε_P (tối đa `S2_MAX_ROUNDS` lượt).
//!   S3  từ S2, lặp {phép CRA tốt nhất; rồi vòng S2} tới khi không còn phép CRA nào tăng > ε_P (tối đa `CRA_MAX_MOVES` phép).
//! G_direct = P(S1) − P(S0); G_ordinary = P(S2) − P(S0); G_CRA = P(S3) − P(S2) = G_CRA,trực tiếp + G_CRA,tiếp theo.
//! Ngoài ra S3-FI: như S3 nhưng áp dụng phép CRA có lãi ĐẦU TIÊN theo thứ tự duyệt cố định, có mốc thời gian, cho đường cong
//! lợi ích theo thời gian (2, 5, 10, 20, 50 ms).
//!
//! Phép CRA (i, đích, j): gỡ cam kết linh hoạt i (đang được phục vụ, gỡ được), chèn lại i vào vị trí rẻ nhất trên một xe KHÁC xe
//! hiện tại (cùng loại hoặc khác loại; chính sách cam kết lọc qua `feasible_positions`), rồi chèn đơn mới chưa xếp j vào vị trí
//! rẻ nhất. Thứ tự duyệt: j theo giá trị giảm dần (hoà: ID tăng), i theo ID tăng, xe đích theo thứ tự (truck trước drone, chỉ số
//! tăng). Mỗi lời giải giả định được kiểm khả thi đầy đủ (`is_complete`, `validate_global`, chính sách cam kết, và lập lịch lại
//! từng chuyến độc lập).

use crate::common::{VRPState, VehicleType};
use crate::config::AlgoParams;
use crate::cphlns::{alns, localsearch, LOCAL_SEARCH_PASSES};
use crate::epoch::RequestClass;
use crate::insertion::{apply, feasible_positions, Position};
use serde_json::json;
use std::collections::{HashMap, HashSet};
use std::time::Instant;

pub const S2_MAX_ROUNDS: usize = 50;
pub const CRA_MAX_MOVES: usize = 100;
pub const ANYTIME_MS: [f64; 5] = [2.0, 5.0, 10.0, 20.0, 50.0];
/// Sai số chấp nhận giữa lợi nhuận dự đoán (công thức `v_j − ΔC`) và lợi nhuận tính lại sau khi áp dụng.
const PRED_TOL: f64 = 1e-6;

type Veh = (VehicleType, usize);

fn profit(s: &VRPState) -> f64 {
    s.profit().net()
}

fn veh_name(v: Veh) -> String {
    format!("{}{}", if v.0 == VehicleType::Truck { "T" } else { "D" }, v.1)
}

/// Loại tái phân công: 0 truck→drone, 1 drone→truck, 2 truck→truck, 3 drone→drone.
fn move_type(from: Veh, to: Veh) -> usize {
    match (from.0, to.0) {
        (VehicleType::Truck, VehicleType::Drone) => 0,
        (VehicleType::Drone, VehicleType::Truck) => 1,
        (VehicleType::Truck, VehicleType::Truck) => 2,
        (VehicleType::Drone, VehicleType::Drone) => 3,
    }
}
pub const TYPE_NAMES: [&str; 4] = ["T2D", "D2T", "T2T", "D2D"];
/// Nhóm cơ hội theo trạng thái của j trên lời giải trước phép: 0 mở khoá khả thi (j không chèn được), 1 mở khoá kinh tế (chèn
/// được nhưng không có lãi > ε_P), 2 tăng lợi nhuận (j đã có lãi trực tiếp).
pub const CAT_NAMES: [&str; 3] = ["feas_unlock", "econ_unlock", "profit_enh"];

/// Stage 7 (E2b): phân rã đơn mới bị từ chối trên S0 (= kế hoạch sắp công bố; mọi đơn chưa xếp sẽ bị từ chối vĩnh viễn ở
/// `finalize_admissions`). Ba trạng thái xe, từ chặt tới lỏng:
///   kế hoạch  — S0 nguyên vẹn;
///   thực thi  — giữ mọi phần đã khoá (chuyến đã khởi hành: chuyến drone đang bay, phần đã thực thi của xe tải); phần dư sửa được
///               của xe tải đang chạy (v, …, 0) được GIỮ nhưng bỏ hết điểm dừng (xe đi thẳng từ v về kho và vẫn nhận chèn dọc
///               đường như mô hình cho phép); bỏ mọi chuyến chưa khởi hành. Các cam kết bị bỏ theo không được xếp lại: đây là
///               trạng thái CHẨN ĐOÁN, không phải lời giải khả thi của bài toán gốc;
///   ở kho     — mọi xe rảnh ở kho tại thời điểm quyết định (đúng kiểu kiểm của bộ sinh dữ liệu, nhưng với cả truck và drone);
///               cũng là trạng thái chẩn đoán.
/// Nhóm (đơn rơi vào nhóm đầu tiên đúng):
///   0 plan_profitable   chèn được vào S0 và có lãi > ε_P (ALNS bỏ sót)
///   1 plan_unprofitable chèn được vào S0 nhưng không có lãi
///   2 blocked_by_plan   không chèn được vào S0, nhưng chèn được khi bỏ các chuyến chưa khởi hành
///   3 blocked_by_exec   không chèn được ở trạng thái thực thi (phần dư xe tải vẫn nhận chèn), nhưng chèn được khi xe rảnh ở kho
///   4 depot_infeasible  không phục vụ được kể cả khi mọi xe rảnh ở kho
/// Kèm theo: với mỗi nhóm, số đơn có lãi > ε_P nếu đi chuyến riêng từ kho (`depot_profitable`), tổng giá trị đơn và tổng lợi
/// nhuận chuyến riêng dương. Nhóm 4 còn tách: truck ở kho phục vụ được không (đối chiếu kiểm tra của bộ sinh dữ liệu).
pub const REJ_NAMES: [&str; 5] = ["plan_profitable", "plan_unprofitable", "blocked_by_plan", "blocked_by_exec", "depot_infeasible"];

#[derive(Default, Clone)]
pub struct Rejections {
    pub count: [u64; 5],
    pub depot_profitable: [u64; 5],
    pub value: [f64; 5],
    pub depot_profit_pos: [f64; 5],
    pub truck_depot_feasible: u64,
    pub truck_depot_checked: u64,
    /// Số trạng thái chụp mà trạng thái "thực thi" không lập lịch lại được (khi đó nhóm 2/3 không phân biệt được; phải bằng 0).
    pub exec_fail: u64,
}

/// Lợi nhuận biên tốt nhất của j trên `s` chỉ xét xe loại `only` (None = mọi xe).
fn best_gain_on(s: &VRPState, j: usize, only: Option<VehicleType>) -> Option<f64> {
    feasible_positions(s, j).into_iter().filter(|p| only.is_none_or(|v| p.mode == v)).map(|p| s.requests[j].value - p.delta_cost).reduce(f64::max)
}

/// Phân rã các đơn mới chưa xếp của `s0`; trả bộ đếm và danh sách (j, nhóm, lợi nhuận kế hoạch, thực thi, ở kho).
pub fn decompose_rejections(s0: &VRPState, eps: f64) -> (Rejections, Vec<serde_json::Value>) {
    let now = s0.current_time;
    let mut exec = s0.clone();
    let mut depot = s0.clone();
    let mut exec_ok = true;
    for v in [VehicleType::Truck, VehicleType::Drone] {
        for k in 0..s0.fleet(v).len() {
            let lane = exec.lane_mut(v, k);
            lane.retain(|t| t.has_departed(now) || t.is_residual());
            for t in lane.iter_mut().filter(|t| t.is_residual()) {
                t.stops.clear();
            }
            exec_ok &= exec.reconcile_vehicle_trips(v, k);
            depot.lane_mut(v, k).clear();
        }
    }
    let mut r = Rejections::default();
    let mut rows = Vec::new();
    for j in candidates(s0) {
        let plan = best_gain_on(s0, j, None);
        let ex = if exec_ok { best_gain_on(&exec, j, None) } else { None };
        let dep = best_gain_on(&depot, j, None);
        let cat = match (plan, ex, dep) {
            (Some(g), _, _) if g > eps => 0,
            (Some(_), _, _) => 1,
            (None, Some(_), _) => 2,
            (None, None, Some(_)) => 3,
            (None, None, None) => 4,
        };
        r.count[cat] += 1;
        r.value[cat] += s0.requests[j].value;
        if let Some(g) = dep.filter(|&g| g > eps) {
            r.depot_profitable[cat] += 1;
            r.depot_profit_pos[cat] += g;
        }
        if cat == 4 {
            r.truck_depot_checked += 1;
            r.truck_depot_feasible += u64::from(best_gain_on(&depot, j, Some(VehicleType::Truck)).is_some());
        }
        rows.push(json!({"j": j, "cat": REJ_NAMES[cat], "value": s0.requests[j].value, "plan": plan, "exec": ex, "depot": dep,
                         "can_drone": s0.requests[j].can_drone}));
    }
    r.exec_fail = u64::from(!exec_ok);
    (r, rows)
}

/// Biểu đồ tần suất theo thang log (biên dưới 0,1 µs, hệ số 1,25), gộp được giữa các lần chạy; giây.
#[derive(Clone)]
pub struct Hist {
    pub counts: Vec<u64>,
    pub n: u64,
    pub sum: f64,
    pub max: f64,
}
const H_BINS: usize = 96;
const H_BASE: f64 = 1e-7;
const H_FACTOR: f64 = 1.25;
impl Default for Hist {
    fn default() -> Self {
        Self { counts: vec![0; H_BINS], n: 0, sum: 0.0, max: 0.0 }
    }
}
impl Hist {
    pub fn add(&mut self, secs: f64) {
        let k = if secs <= H_BASE { 0 } else { (((secs / H_BASE).ln() / H_FACTOR.ln()).floor() as usize + 1).min(H_BINS - 1) };
        self.counts[k] += 1;
        self.n += 1;
        self.sum += secs;
        self.max = self.max.max(secs);
    }
    /// Phân vị theo cận trên của ô (bảo thủ).
    pub fn quantile(&self, q: f64) -> f64 {
        if self.n == 0 {
            return 0.0;
        }
        let target = (q * self.n as f64).ceil().max(1.0) as u64;
        let mut acc = 0;
        for (k, &c) in self.counts.iter().enumerate() {
            acc += c;
            if acc >= target {
                return (H_BASE * H_FACTOR.powi(k as i32)).min(self.max);
            }
        }
        self.max
    }
    pub fn to_json(&self) -> serde_json::Value {
        json!({"n": self.n, "sum": self.sum, "max": self.max, "mean": if self.n > 0 { self.sum / self.n as f64 } else { 0.0 },
               "p50": self.quantile(0.5), "p95": self.quantile(0.95), "p99": self.quantile(0.99),
               "base": H_BASE, "factor": H_FACTOR, "counts": self.counts})
    }
}

/// Lời giải giả định hợp lệ: đủ cam kết, nhất quán, đúng chính sách, và mọi chuyến lập lịch lại độc lập ra cùng lịch.
pub fn valid(s: &VRPState) -> bool {
    if !(s.is_complete() && s.validate_global() && s.validate_commitment_policy()) {
        return false;
    }
    for (v, _, trips) in s.vehicles() {
        let c = s.ctx(v);
        for t in trips {
            let mut u = t.clone();
            if !u.eval_fixed_dep(&c) || (u.return_time - t.return_time).abs() > 1e-6 || (u.total_dist - t.total_dist).abs() > 1e-6 {
                return false;
            }
        }
    }
    true
}

/// Một kết quả "đã dời i sang xe đích".
struct Moved {
    i: usize,
    from: Veh,
    to: Veh,
    d_i: f64,
    state: VRPState,
}

/// Bộ đếm của một trạng thái chụp (cộng dồn được).
#[derive(Default, Clone)]
pub struct Counters {
    pub anchors_evaluated: u64,
    pub anchor_moves: u64,
    pub anchor_moves_by_type: [u64; 4],
    pub pairs: u64,
    pub pairs_feasible: u64,
    pub pairs_positive: u64,
    pub pairs_positive_by_cat: [u64; 3],
    pub pairs_positive_by_type: [u64; 4],
    pub pairs_positive_syn: u64,
    pub detach_fail: u64,
    pub apply_fail: u64,
    pub invalid: u64,
    pub pred_mismatch: u64,
}
impl Counters {
    fn add(&mut self, o: &Counters) {
        self.anchors_evaluated += o.anchors_evaluated;
        self.anchor_moves += o.anchor_moves;
        self.pairs += o.pairs;
        self.pairs_feasible += o.pairs_feasible;
        self.pairs_positive += o.pairs_positive;
        self.pairs_positive_syn += o.pairs_positive_syn;
        self.detach_fail += o.detach_fail;
        self.apply_fail += o.apply_fail;
        self.invalid += o.invalid;
        self.pred_mismatch += o.pred_mismatch;
        for k in 0..4 {
            self.anchor_moves_by_type[k] += o.anchor_moves_by_type[k];
            self.pairs_positive_by_type[k] += o.pairs_positive_by_type[k];
        }
        for k in 0..3 {
            self.pairs_positive_by_cat[k] += o.pairs_positive_by_cat[k];
        }
    }
    fn to_json(&self) -> serde_json::Value {
        json!({"anchors_evaluated": self.anchors_evaluated, "anchor_moves": self.anchor_moves,
               "anchor_moves_by_type": self.anchor_moves_by_type, "pairs": self.pairs, "pairs_feasible": self.pairs_feasible,
               "pairs_positive": self.pairs_positive, "pairs_positive_by_cat": self.pairs_positive_by_cat,
               "pairs_positive_by_type": self.pairs_positive_by_type, "pairs_positive_syn": self.pairs_positive_syn,
               "detach_fail": self.detach_fail, "apply_fail": self.apply_fail, "invalid": self.invalid, "pred_mismatch": self.pred_mismatch})
    }
}

/// Phép CRA đã áp dụng.
#[derive(Clone)]
pub struct MoveRec {
    pub i: usize,
    pub j: usize,
    pub from: Veh,
    pub to: Veh,
    pub d_i: f64,
    pub d_j: Option<f64>,
    pub d_ij: f64,
    pub syn: f64,
    pub cat: usize,
    pub follow: f64,
    pub at_ms: f64,
}
impl MoveRec {
    fn to_json(&self) -> serde_json::Value {
        json!({"i": self.i, "j": self.j, "from": veh_name(self.from), "to": veh_name(self.to), "type": TYPE_NAMES[move_type(self.from, self.to)],
               "d_i": self.d_i, "d_j": self.d_j, "d_ij": self.d_ij, "syn": self.syn, "cat": CAT_NAMES[self.cat], "follow": self.follow,
               "at_ms": self.at_ms})
    }
}

/// Toàn bộ thống kê của lần chạy, cộng dồn qua các trạng thái chụp.
#[derive(Default)]
pub struct Auditor {
    /// Stage 7: `true` (audit=2) = chỉ phân rã đơn bị từ chối, bỏ S1–S3 và S3-FI (rẻ hơn); `false` (audit=1) = khảo sát RC9.0 đầy đủ.
    pub rejections_only: bool,
    pub snapshots: u64,
    pub rejected: u64,
    pub direct_inserted: u64,
    pub ordinary_inserted: u64,
    pub cra_inserted: u64,
    pub fi_inserted: u64,
    pub g_direct: f64,
    pub g_ordinary: f64,
    pub g_cra: f64,
    pub g_cra_direct: f64,
    pub g_cra_follow: f64,
    pub g_fi: f64,
    pub g_fi_at: [f64; 5],
    pub moves: u64,
    pub moves_by_cat: [u64; 3],
    pub moves_by_type: [u64; 4],
    pub gain_by_cat: [f64; 3],
    pub gain_by_type: [f64; 4],
    pub moves_syn_pos: u64,
    pub moves_single_unprofitable: u64,
    pub s2_limit_hits: u64,
    pub cra_limit_hits: u64,
    pub counters: Counters,
    pub h_anchor: Hist,
    pub h_pair: Hist,
    pub h_s1: Hist,
    pub h_s2: Hist,
    pub h_s3: Hist,
    pub h_fi: Hist,
    pub seconds: f64,
    pub log: Vec<serde_json::Value>,
    /// Stage 7 (E2b): phân rã đơn bị từ chối, cộng dồn qua các trạng thái chụp.
    pub rej: Rejections,
}

/// S2: lặp {Greedy ITSR-2; `local_improve`} tới khi lợi nhuận tăng ≤ ε_P. Trả (số lượt, chạm giới hạn).
pub fn ordinary(s: &mut VRPState, eps: f64) -> (usize, bool) {
    for r in 0..S2_MAX_ROUNDS {
        let p0 = profit(s);
        alns::greedy_itsr2(s, eps);
        localsearch::local_improve(s, LOCAL_SEARCH_PASSES);
        if profit(s) - p0 <= eps {
            return (r + 1, false);
        }
    }
    (S2_MAX_ROUNDS, true)
}

/// Cam kết linh hoạt đang phục vụ và gỡ được, ID tăng, không trùng.
fn movable(s: &VRPState) -> Vec<usize> {
    let mut v: Vec<usize> = s.removable_requests().into_iter().filter(|&i| s.class[i] == RequestClass::Flexible).collect();
    v.sort_unstable();
    v.dedup();
    v
}

/// Đơn mới chưa xếp theo giá trị giảm dần (hoà: ID tăng).
fn candidates(s: &VRPState) -> Vec<usize> {
    let mut u = s.unassigned_new();
    u.sort_by(|&a, &b| s.requests[b].value.partial_cmp(&s.requests[a].value).unwrap_or(std::cmp::Ordering::Equal).then(a.cmp(&b)));
    u
}

/// Vị trí rẻ nhất của j (đã sắp theo `delta_cost`, phá hoà tất định) và lợi nhuận biên `v_j − ΔC`.
fn best_insert(s: &VRPState, j: usize) -> Option<(Position, f64)> {
    feasible_positions(s, j).into_iter().next().map(|p| {
        let g = s.requests[j].value - p.delta_cost;
        (p, g)
    })
}

/// Dời i sang vị trí rẻ nhất trên từng xe đích khác xe hiện tại; mỗi kết quả đã kiểm hợp lệ.
fn moves_of(s: &VRPState, i: usize, from: Veh, p0: f64, c: &mut Counters, h: &mut Hist) -> Vec<Moved> {
    let t0 = Instant::now();
    c.anchors_evaluated += 1;
    let mut t = s.clone();
    let mut out = Vec::new();
    if !t.detach(&HashSet::from([i])) || !t.unserved.contains(&i) {
        c.detach_fail += 1;
        h.add(t0.elapsed().as_secs_f64());
        return out;
    }
    let mut seen: HashSet<Veh> = HashSet::new();
    for p in feasible_positions(&t, i) {
        let to = (p.mode, p.vehicle_idx);
        if to == from || !seen.insert(to) {
            continue;
        }
        let mut u = t.clone();
        if !apply(&mut u, i, &p) {
            c.apply_fail += 1;
            continue;
        }
        if !valid(&u) {
            c.invalid += 1;
            continue;
        }
        c.anchor_moves += 1;
        c.anchor_moves_by_type[move_type(from, to)] += 1;
        out.push(Moved { i, from, to, d_i: profit(&u) - p0, state: u });
    }
    // Thứ tự xe đích tất định: truck trước drone, chỉ số tăng.
    out.sort_by_key(|m| (m.to.0 as usize, m.to.1));
    h.add(t0.elapsed().as_secs_f64());
    out
}

/// Lợi nhuận biên trực tiếp của mọi j trên s (None = không chèn được).
fn direct_gains(s: &VRPState, u: &[usize]) -> HashMap<usize, Option<f64>> {
    u.iter().map(|&j| (j, best_insert(s, j).map(|(_, g)| g))).collect()
}

fn category(d_j: Option<f64>, eps: f64) -> usize {
    match d_j {
        None => 0,
        Some(g) if g <= eps => 1,
        Some(_) => 2,
    }
}

fn synergy(d_ij: f64, d_i: f64, d_j: Option<f64>) -> f64 {
    d_ij - d_i.max(0.0) - d_j.unwrap_or(0.0).max(0.0)
}

/// Áp dụng phép (m, j) đã chọn trên bản sao của `m.state`; kiểm hợp lệ và khớp dự đoán.
fn realise(m: &Moved, j: usize, p0: f64, d_ij: f64, c: &mut Counters) -> Option<VRPState> {
    let (pos, _) = best_insert(&m.state, j)?;
    let mut y = m.state.clone();
    if !apply(&mut y, j, &pos) {
        c.apply_fail += 1;
        return None;
    }
    if !valid(&y) {
        c.invalid += 1;
        return None;
    }
    if (profit(&y) - p0 - d_ij).abs() > PRED_TOL {
        c.pred_mismatch += 1;
    }
    Some(y)
}

/// Một lượt "best-improvement": đánh giá mọi (i, đích, j); trả lời giải sau phép tốt nhất áp dụng được và bản ghi của nó.
fn best_move(x: &VRPState, eps: f64, c: &mut Counters, ha: &mut Hist, hp: &mut Hist) -> Option<(VRPState, MoveRec)> {
    let u = candidates(x);
    if u.is_empty() {
        return None;
    }
    let p0 = profit(x);
    let dj = direct_gains(x, &u);
    let assign = x.assignment();
    // (d_ij, thứ tự duyệt) của mọi phép dương; chọn lớn nhất, hoà thì phép duyệt trước.
    let mut pos_moves: Vec<(f64, usize, usize, usize)> = Vec::new(); // (d_ij, idx_i, idx_m, j)
    let mut moved_all: Vec<Vec<Moved>> = Vec::new();
    let anchors: Vec<(usize, Veh)> = movable(x).into_iter().filter_map(|i| assign[i].map(|f| (i, f))).collect();
    for (ii, &(i, from)) in anchors.iter().enumerate() {
        let ms = moves_of(x, i, from, p0, c, ha);
        for (mi, m) in ms.iter().enumerate() {
            for &j in &u {
                let t0 = Instant::now();
                let b = best_insert(&m.state, j);
                hp.add(t0.elapsed().as_secs_f64());
                c.pairs += 1;
                let Some((_, g)) = b else { continue };
                c.pairs_feasible += 1;
                let d_ij = m.d_i + g;
                if d_ij > eps {
                    c.pairs_positive += 1;
                    c.pairs_positive_by_cat[category(dj[&j], eps)] += 1;
                    c.pairs_positive_by_type[move_type(m.from, m.to)] += 1;
                    c.pairs_positive_syn += u64::from(synergy(d_ij, m.d_i, dj[&j]) > eps);
                    pos_moves.push((d_ij, ii, mi, j));
                }
            }
        }
        moved_all.push(ms);
    }
    // Sắp ổn định theo d_ij giảm dần: phép duyệt trước thắng khi hoà.
    pos_moves.sort_by(|a, b| b.0.partial_cmp(&a.0).unwrap_or(std::cmp::Ordering::Equal));
    for (d_ij, ii, mi, j) in pos_moves {
        let m = &moved_all[ii][mi];
        if let Some(y) = realise(m, j, p0, d_ij, c) {
            let d_j = dj[&j];
            let rec = MoveRec { i: m.i, j, from: m.from, to: m.to, d_i: m.d_i, d_j, d_ij, syn: synergy(d_ij, m.d_i, d_j), cat: category(d_j, eps), follow: 0.0, at_ms: 0.0 };
            return Some((y, rec));
        }
    }
    None
}

/// Một lượt "first-improvement" theo thứ tự cố định (j theo giá trị giảm dần, i theo ID, xe đích); cache dời i trong lượt.
fn first_move(x: &VRPState, eps: f64, c: &mut Counters, ha: &mut Hist, hp: &mut Hist) -> Option<(VRPState, MoveRec)> {
    let u = candidates(x);
    if u.is_empty() {
        return None;
    }
    let p0 = profit(x);
    let dj = direct_gains(x, &u);
    let assign = x.assignment();
    let mov = movable(x);
    let mut cache: HashMap<usize, Vec<Moved>> = HashMap::new();
    for &j in &u {
        for &i in &mov {
            let Some(from) = assign[i] else { continue };
            if !cache.contains_key(&i) {
                let ms = moves_of(x, i, from, p0, c, ha);
                cache.insert(i, ms);
            }
            for m in &cache[&i] {
                let t0 = Instant::now();
                let b = best_insert(&m.state, j);
                hp.add(t0.elapsed().as_secs_f64());
                c.pairs += 1;
                let Some((_, g)) = b else { continue };
                c.pairs_feasible += 1;
                let d_ij = m.d_i + g;
                if d_ij > eps {
                    c.pairs_positive += 1;
                    if let Some(y) = realise(m, j, p0, d_ij, c) {
                        let d_j = dj[&j];
                        let rec = MoveRec { i, j, from: m.from, to: m.to, d_i: m.d_i, d_j, d_ij, syn: synergy(d_ij, m.d_i, d_j), cat: category(d_j, eps), follow: 0.0, at_ms: 0.0 };
                        return Some((y, rec));
                    }
                }
            }
        }
    }
    None
}

impl Auditor {
    /// Khảo sát một trạng thái chụp `s0` (= BEST, trước `finalize_admissions`). Không sửa `s0`.
    pub fn audit_epoch(&mut self, s0: &VRPState, params: &AlgoParams, epoch: usize) {
        assert!(!crate::deadline::expired("audit"), "RC9.0: khảo sát phải chạy ngoài hạn chót của lần họp");
        let started = Instant::now();
        let eps = params.eps_profit;
        let p_s0 = profit(s0);
        let n_u0 = s0.unassigned_new().len();

        // Stage 7 (E2b): phân rã đơn bị từ chối trên S0 (chỉ đọc bản sao).
        let (rej, rej_rows) = decompose_rejections(s0, eps);
        for k in 0..5 {
            self.rej.count[k] += rej.count[k];
            self.rej.depot_profitable[k] += rej.depot_profitable[k];
            self.rej.value[k] += rej.value[k];
            self.rej.depot_profit_pos[k] += rej.depot_profit_pos[k];
        }
        self.rej.truck_depot_checked += rej.truck_depot_checked;
        self.rej.truck_depot_feasible += rej.truck_depot_feasible;
        self.rej.exec_fail += rej.exec_fail;
        if self.rejections_only {
            self.snapshots += 1;
            self.rejected += n_u0 as u64;
            let secs = started.elapsed().as_secs_f64();
            self.seconds += secs;
            self.log.push(json!({"epoch": epoch, "t": s0.current_time, "u0": n_u0, "p_s0": p_s0, "sec": secs, "rejections": rej_rows}));
            return;
        }

        // S1
        let t = Instant::now();
        let mut s1 = s0.clone();
        alns::greedy_itsr2(&mut s1, eps);
        self.h_s1.add(t.elapsed().as_secs_f64());
        let (p_s1, n_u1) = (profit(&s1), s1.unassigned_new().len());
        let ok1 = valid(&s1);

        // S2
        let t = Instant::now();
        let mut s2 = s0.clone();
        let (r2, lim2) = ordinary(&mut s2, eps);
        let s2_sec = t.elapsed().as_secs_f64();
        self.h_s2.add(s2_sec);
        let (p_s2, n_u2) = (profit(&s2), s2.unassigned_new().len());
        let ok2 = valid(&s2);

        // S3 (best-improvement)
        let mut c3 = Counters::default();
        let t = Instant::now();
        let mut x = s2.clone();
        let mut moves3: Vec<MoveRec> = Vec::new();
        let mut lim3 = true;
        for _ in 0..CRA_MAX_MOVES {
            let Some((y, mut rec)) = best_move(&x, eps, &mut c3, &mut self.h_anchor, &mut self.h_pair) else {
                lim3 = false;
                break;
            };
            let py = profit(&y);
            x = y;
            ordinary(&mut x, eps);
            rec.follow = profit(&x) - py;
            rec.at_ms = 1e3 * t.elapsed().as_secs_f64();
            moves3.push(rec);
        }
        let s3_sec = t.elapsed().as_secs_f64();
        self.h_s3.add(s3_sec);
        let (p_s3, n_u3) = (profit(&x), x.unassigned_new().len());
        let ok3 = valid(&x);

        // S3-FI (first-improvement, có mốc thời gian)
        let mut cf = Counters::default();
        let t = Instant::now();
        let mut z = s2.clone();
        let mut curve: Vec<(f64, f64)> = Vec::new();
        let mut moves_fi = 0u64;
        for _ in 0..CRA_MAX_MOVES {
            let mut hp = Hist::default();
            let mut ha = Hist::default();
            let Some((y, _)) = first_move(&z, eps, &mut cf, &mut ha, &mut hp) else { break };
            z = y;
            ordinary(&mut z, eps);
            moves_fi += 1;
            curve.push((1e3 * t.elapsed().as_secs_f64(), profit(&z) - p_s2));
        }
        let fi_sec = t.elapsed().as_secs_f64();
        self.h_fi.add(fi_sec);
        let p_fi = profit(&z);
        let n_ufi = z.unassigned_new().len();
        let ok_fi = valid(&z);
        let at: Vec<f64> = ANYTIME_MS.iter().map(|&ms| curve.iter().filter(|(tm, _)| *tm <= ms).map(|&(_, g)| g).next_back().unwrap_or(0.0)).collect();

        // Cộng dồn
        let g_cra = p_s3 - p_s2;
        let g_cra_direct: f64 = moves3.iter().map(|m| m.d_ij).sum();
        self.snapshots += 1;
        self.rejected += n_u0 as u64;
        self.direct_inserted += (n_u0 - n_u1) as u64;
        self.ordinary_inserted += (n_u0 - n_u2) as u64;
        self.cra_inserted += (n_u2 - n_u3) as u64;
        self.fi_inserted += (n_u2 - n_ufi) as u64;
        self.g_direct += p_s1 - p_s0;
        self.g_ordinary += p_s2 - p_s0;
        self.g_cra += g_cra;
        self.g_cra_direct += g_cra_direct;
        self.g_cra_follow += g_cra - g_cra_direct;
        self.g_fi += p_fi - p_s2;
        for k in 0..5 {
            self.g_fi_at[k] += at[k];
        }
        for m in &moves3 {
            self.moves += 1;
            self.moves_by_cat[m.cat] += 1;
            self.moves_by_type[move_type(m.from, m.to)] += 1;
            self.gain_by_cat[m.cat] += m.d_ij;
            self.gain_by_type[move_type(m.from, m.to)] += m.d_ij;
            self.moves_syn_pos += u64::from(m.syn > eps);
            self.moves_single_unprofitable += u64::from(m.d_i <= eps && m.d_j.is_none_or(|g| g <= eps));
        }
        self.s2_limit_hits += u64::from(lim2);
        self.cra_limit_hits += u64::from(lim3);
        self.counters.add(&c3);
        let invalid = u64::from(!ok1) + u64::from(!ok2) + u64::from(!ok3) + u64::from(!ok_fi);
        self.counters.invalid += invalid;
        let secs = started.elapsed().as_secs_f64();
        self.seconds += secs;
        self.log.push(json!({
            "epoch": epoch, "t": s0.current_time, "u0": n_u0, "u1": n_u1, "u2": n_u2, "u3": n_u3, "u_fi": n_ufi,
            "p_s0": p_s0, "p_s1": p_s1, "p_s2": p_s2, "p_s3": p_s3, "p_fi": p_fi, "s2_rounds": r2, "s2_limit": lim2, "cra_limit": lim3,
            "moves": moves3.iter().map(MoveRec::to_json).collect::<Vec<_>>(), "moves_fi": moves_fi,
            "curve_fi": curve, "g_fi_at": at, "counters_s3": c3.to_json(), "pairs_fi": cf.pairs,
            "s2_sec": s2_sec, "s3_sec": s3_sec, "fi_sec": fi_sec, "sec": secs, "valid": invalid == 0, "rejections": rej_rows
        }));
    }

    /// Các khoá `audit_*` thêm vào summary (chỉ khi `audit=1`).
    pub fn summary_fields(&self) -> Vec<(String, serde_json::Value)> {
        let mut v: Vec<(String, serde_json::Value)> = vec![
            ("audit".into(), json!(if self.rejections_only { 2 } else { 1 })),
            ("audit_snapshots".into(), json!(self.snapshots)),
            ("audit_rejected".into(), json!(self.rejected)),
            ("audit_direct_inserted".into(), json!(self.direct_inserted)),
            ("audit_ordinary_inserted".into(), json!(self.ordinary_inserted)),
            ("audit_cra_inserted".into(), json!(self.cra_inserted)),
            ("audit_fi_inserted".into(), json!(self.fi_inserted)),
            ("audit_g_direct".into(), json!(self.g_direct)),
            ("audit_g_ordinary".into(), json!(self.g_ordinary)),
            ("audit_g_cra".into(), json!(self.g_cra)),
            ("audit_g_cra_direct".into(), json!(self.g_cra_direct)),
            ("audit_g_cra_follow".into(), json!(self.g_cra_follow)),
            ("audit_g_fi".into(), json!(self.g_fi)),
            ("audit_moves".into(), json!(self.moves)),
            ("audit_moves_syn_pos".into(), json!(self.moves_syn_pos)),
            ("audit_moves_single_unprofitable".into(), json!(self.moves_single_unprofitable)),
            ("audit_s2_limit_hits".into(), json!(self.s2_limit_hits)),
            ("audit_cra_limit_hits".into(), json!(self.cra_limit_hits)),
            ("audit_pairs".into(), json!(self.counters.pairs)),
            ("audit_pairs_feasible".into(), json!(self.counters.pairs_feasible)),
            ("audit_pairs_positive".into(), json!(self.counters.pairs_positive)),
            ("audit_anchors_evaluated".into(), json!(self.counters.anchors_evaluated)),
            ("audit_anchor_moves".into(), json!(self.counters.anchor_moves)),
            ("audit_invalid".into(), json!(self.counters.invalid)),
            ("audit_pred_mismatch".into(), json!(self.counters.pred_mismatch)),
            ("audit_detach_fail".into(), json!(self.counters.detach_fail)),
            ("audit_apply_fail".into(), json!(self.counters.apply_fail)),
            ("audit_seconds".into(), json!(self.seconds)),
        ];
        for k in 0..5 {
            v.push((format!("audit_g_fi_{}ms", ANYTIME_MS[k] as u32), json!(self.g_fi_at[k])));
        }
        for k in 0..3 {
            v.push((format!("audit_moves_{}", CAT_NAMES[k]), json!(self.moves_by_cat[k])));
            v.push((format!("audit_gain_{}", CAT_NAMES[k]), json!(self.gain_by_cat[k])));
            v.push((format!("audit_pairs_pos_{}", CAT_NAMES[k]), json!(self.counters.pairs_positive_by_cat[k])));
        }
        for k in 0..4 {
            v.push((format!("audit_moves_{}", TYPE_NAMES[k]), json!(self.moves_by_type[k])));
            v.push((format!("audit_gain_{}", TYPE_NAMES[k]), json!(self.gain_by_type[k])));
            v.push((format!("audit_pairs_pos_{}", TYPE_NAMES[k]), json!(self.counters.pairs_positive_by_type[k])));
            v.push((format!("audit_anchor_moves_{}", TYPE_NAMES[k]), json!(self.counters.anchor_moves_by_type[k])));
        }
        for k in 0..5 {
            v.push((format!("audit_rej_{}", REJ_NAMES[k]), json!(self.rej.count[k])));
            v.push((format!("audit_rej_{}_depot_profitable", REJ_NAMES[k]), json!(self.rej.depot_profitable[k])));
            v.push((format!("audit_rej_{}_value", REJ_NAMES[k]), json!(self.rej.value[k])));
            v.push((format!("audit_rej_{}_depot_profit", REJ_NAMES[k]), json!(self.rej.depot_profit_pos[k])));
        }
        v.push(("audit_rej_depot_infeasible_truck_ok".into(), json!(self.rej.truck_depot_feasible)));
        v.push(("audit_rej_exec_fail".into(), json!(self.rej.exec_fail)));
        for (name, h) in [("anchor", &self.h_anchor), ("pair", &self.h_pair), ("s3", &self.h_s3), ("fi", &self.h_fi), ("s2", &self.h_s2)] {
            v.push((format!("audit_t_{}_mean", name), json!(if h.n > 0 { h.sum / h.n as f64 } else { 0.0 })));
            v.push((format!("audit_t_{}_p50", name), json!(h.quantile(0.5))));
            v.push((format!("audit_t_{}_p95", name), json!(h.quantile(0.95))));
            v.push((format!("audit_t_{}_p99", name), json!(h.quantile(0.99))));
        }
        v
    }

    /// Phần `audit` của tệp lời giải: nhật ký từng trạng thái chụp và các biểu đồ thời gian.
    pub fn detail_json(&self) -> serde_json::Value {
        json!({"version": "rc9.0-v1.0", "s2_max_rounds": S2_MAX_ROUNDS, "cra_max_moves": CRA_MAX_MOVES, "anytime_ms": ANYTIME_MS,
               "snapshots": self.log, "hist": {"anchor": self.h_anchor.to_json(), "pair": self.h_pair.to_json(), "s1": self.h_s1.to_json(),
               "s2": self.h_s2.to_json(), "s3": self.h_s3.to_json(), "fi": self.h_fi.to_json()}})
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::{RawInput, Trip};
    use crate::config::CommitmentPolicy;

    fn row(x: f64, y: f64, demand: f64, can_drone: bool, value: f64) -> Vec<f64> {
        vec![x, y, demand, if can_drone { 1.0 } else { 0.0 }, 0.0, 0.0, 1e6, value, 0.0]
    }

    /// Một xe tải (sức chứa 2), một drone, chân trời 30. Xe tải đang chở cam kết k (10, 0) và i (11, 0): chuyến 22.
    /// Đơn mới j (12, 1) chỉ đi xe tải, giá trị 100: không chèn được (quá sức chứa; chuyến thứ hai không kịp chân trời).
    /// Dời riêng i sang drone thì lỗ (tiết kiệm 2, tốn 0,4·22 = 8,8), nhưng dời i rồi chèn j thì lãi khoảng 88,9:
    /// trường hợp "mở khoá khả thi" có cộng hưởng dương mà đồng nghiệp muốn đo.
    fn unlock_state(policy: CommitmentPolicy) -> VRPState {
        let input = RawInput {
            requests: vec![row(10.0, 0.0, 1.0, false, 50.0), row(11.0, 0.0, 1.0, true, 50.0), row(12.0, 1.0, 1.0, false, 100.0)],
            truck_cap: 2.0,
            drone_cap: 1.0,
            truck_num: 1,
            drone_num: 1,
            close: Some(30.0),
            ..Default::default()
        };
        let mut st = VRPState::new(&input, f64::INFINITY);
        st.current_time = 0.0;
        st.truck_trips[0] = vec![Trip::new(vec![0, 1], 0.0)];
        assert!(st.reconcile_all_trips());
        st.unserved = [2].into_iter().collect();
        st.class[0] = RequestClass::Flexible;
        st.class[1] = RequestClass::Flexible;
        st.class[2] = RequestClass::New;
        st.home = st.assignment();
        st.policy = policy;
        assert!(valid(&st));
        st
    }

    fn fingerprint(s: &VRPState) -> String {
        let mut un: Vec<usize> = s.unserved.iter().copied().collect();
        un.sort_unstable();
        format!("{:?}|{:?}|{:?}|{:x}", s.assignment(), un, s.admission, s.total_cost().to_bits())
    }

    #[test]
    fn finds_the_feasibility_unlocking_move_with_positive_synergy() {
        let st = unlock_state(CommitmentPolicy::Flexible);
        let before = fingerprint(&st);
        let mut a = Auditor::default();
        a.audit_epoch(&st, &AlgoParams::calibrated(), 1);
        assert_eq!(fingerprint(&st), before, "khảo sát không được sửa BEST");
        assert_eq!((a.snapshots, a.rejected, a.direct_inserted, a.ordinary_inserted), (1, 1, 0, 0));
        assert_eq!((a.moves, a.moves_by_cat, a.moves_by_type), (1, [1, 0, 0], [1, 0, 0, 0]), "một phép T2D mở khoá khả thi");
        assert_eq!((a.moves_syn_pos, a.moves_single_unprofitable, a.cra_inserted, a.fi_inserted), (1, 1, 1, 1));
        let m = &a.log[0]["moves"][0];
        assert_eq!((m["i"].as_u64(), m["j"].as_u64(), m["type"].as_str()), (Some(1), Some(2), Some("T2D")));
        assert!(m["d_i"].as_f64().unwrap() < 0.0 && m["d_j"].is_null());
        // giá trị kỳ vọng: −(0,4·22 − 2) + 100 − (Δ quãng đường chèn j sau k) ≈ 88,9
        let want = -(0.4 * 22.0 - 2.0) + 100.0 - (10.0 + 5f64.sqrt() + 145f64.sqrt() - 20.0);
        assert!((a.g_cra - want).abs() < 1e-6 && (a.g_cra_direct - want).abs() < 1e-6, "G_CRA = {} ≠ {}", a.g_cra, want);
        assert!((a.g_fi - a.g_cra).abs() < 1e-9 && a.g_fi_at[4] <= a.g_fi + 1e-9);
        assert_eq!((a.counters.invalid, a.counters.pred_mismatch, a.counters.apply_fail, a.counters.detach_fail), (0, 0, 0, 0));
        assert_eq!(a.log[0]["valid"].as_bool(), Some(true));
    }

    /// Mở khoá kinh tế: chân trời dài nên j chèn được bằng chuyến thứ hai (lỗ: giá trị 20 < 24,08), nhưng dời i sang drone rồi
    /// chèn j cạnh k thì lãi khoảng 8,9.
    #[test]
    fn finds_the_economic_unlocking_move() {
        let mut st = unlock_state(CommitmentPolicy::Flexible);
        st.close_time = 1e4;
        let mut reqs = (*st.requests).clone();
        reqs[2].value = 20.0;
        st.requests = std::sync::Arc::new(reqs);
        let mut a = Auditor::default();
        a.audit_epoch(&st, &AlgoParams::calibrated(), 1);
        assert_eq!((a.direct_inserted, a.moves, a.moves_by_cat), (0, 1, [0, 1, 0]));
        let d_j = a.log[0]["moves"][0]["d_j"].as_f64().unwrap();
        assert!(d_j < 0.0, "j chèn được trực tiếp nhưng lỗ: {}", d_j);
        let want = -(0.4 * 22.0 - 2.0) + 20.0 - (10.0 + 5f64.sqrt() + 145f64.sqrt() - 20.0);
        assert!((a.g_cra - want).abs() < 1e-6, "{} ≠ {}", a.g_cra, want);
        assert_eq!((a.counters.invalid, a.counters.pred_mismatch), (0, 0));
    }

    /// E2b: ở trạng thái dựng tay, j không chèn được vào kế hoạch (quá sức chứa), nhưng chuyến duy nhất CHƯA khởi hành (t = 0 =
    /// lúc quyết định), nên bỏ chuyến chưa khởi hành là chèn được: nhóm "blocked_by_plan"; chuyến riêng từ kho có lãi 100 − 24,08.
    #[test]
    fn rejection_decomposition_classifies_blocked_by_plan() {
        let st = unlock_state(CommitmentPolicy::Flexible);
        let (r, rows) = decompose_rejections(&st, 1e-6);
        assert_eq!((r.count, r.depot_profitable), ([0, 0, 1, 0, 0], [0, 0, 1, 0, 0]));
        assert!((r.depot_profit_pos[2] - (100.0 - 2.0 * 145f64.sqrt())).abs() < 1e-6, "{:?}", rows);
        // Khi chuyến của xe tải đã khởi hành (lúc quyết định muộn hơn), xe tải vẫn bận: j bị chặn bởi xe đang thực thi.
        let mut st2 = st.clone();
        st2.current_time = 1.0;
        let (r2, _) = decompose_rejections(&st2, 1e-6);
        assert_eq!(r2.count, [0, 0, 0, 1, 0]);
    }

    #[test]
    fn mode_fixed_policy_forbids_the_cross_mode_move() {
        let st = unlock_state(CommitmentPolicy::ModeFixed);
        let mut a = Auditor::default();
        a.audit_epoch(&st, &AlgoParams::calibrated(), 1);
        assert_eq!((a.moves, a.counters.anchor_moves_by_type[0], a.g_cra), (0, 0, 0.0));
    }

    #[test]
    fn ordinary_stage_takes_direct_opportunities_before_cra() {
        // j có lãi trực tiếp (nới sức chứa): G_direct > 0, S3 không còn gì cho CRA.
        let mut st = unlock_state(CommitmentPolicy::Flexible);
        st.truck.cap = 3.0;
        let mut a = Auditor::default();
        a.audit_epoch(&st, &AlgoParams::calibrated(), 1);
        assert_eq!((a.direct_inserted, a.ordinary_inserted, a.moves), (1, 1, 0));
        assert!(a.g_direct > 0.0 && (a.g_ordinary - a.g_direct).abs() < 1e-9 && a.g_cra == 0.0);
    }

    #[test]
    fn helpers() {
        assert_eq!(move_type((VehicleType::Truck, 0), (VehicleType::Drone, 0)), 0);
        assert_eq!(move_type((VehicleType::Drone, 1), (VehicleType::Truck, 0)), 1);
        assert_eq!(move_type((VehicleType::Truck, 0), (VehicleType::Truck, 1)), 2);
        assert_eq!(move_type((VehicleType::Drone, 0), (VehicleType::Drone, 1)), 3);
        assert_eq!((category(None, 1e-6), category(Some(0.0), 1e-6), category(Some(5.0), 1e-6)), (0, 1, 2));
        assert!((synergy(80.0, 30.0, Some(50.0)) - 0.0).abs() < 1e-12);
        assert!((synergy(100.0, -20.0, None) - 100.0).abs() < 1e-12);
        let mut h = Hist::default();
        for k in 1..=1000 {
            h.add(k as f64 * 1e-6);
        }
        assert!(h.quantile(0.5) <= h.quantile(0.95) && h.quantile(0.95) <= h.quantile(0.99) && h.quantile(0.99) <= h.max);
        assert!((h.quantile(0.5) - 5e-4).abs() < 2e-4);
    }

    /// Bật khảo sát không đổi quỹ đạo: cùng instance pilot, cùng seed, fixed-iteration, audit=0 và audit=1 cho cùng mọi kế hoạch
    /// công bố, cùng lời giải cuối và cùng bộ đếm tìm kiếm.
    #[test]
    fn audit_does_not_change_the_trajectory() {
        let data = crate::convert::load_input("dataset/pilot_v3/RC201_s1_d60_P1_t2_d2_e300_c0.4_L1800.json").expect("pilot V3");
        let params = AlgoParams { max_iterations: 60, epoch_time_limit: f64::INFINITY, ..AlgoParams::calibrated() };
        let run = |audit: u8| {
            let mut sim = crate::simulator::Simulator::new(&data, crate::cphlns::Method::AlnsDaob, params, 5);
            sim.plan_log = Some(Vec::new());
            if audit > 0 {
                sim.audit = Some(Auditor { rejections_only: audit == 2, ..Default::default() });
            }
            sim.run();
            let snaps = sim.audit.as_ref().map_or(0, |a| a.snapshots);
            let inval = sim.audit.as_ref().map_or(0, |a| a.counters.invalid + a.counters.pred_mismatch);
            (serde_json::to_string(&sim.plan_log).unwrap(), fingerprint(&sim.state), sim.stats.search.iterations, sim.stats.accepted, snaps, inval)
        };
        let (a, b, c) = (run(0), run(1), run(2));
        assert_eq!((&a.0, &a.1, a.2, a.3), (&b.0, &b.1, b.2, b.3));
        assert_eq!((&a.0, &a.1, a.2, a.3), (&c.0, &c.1, c.2, c.3), "audit=2 cũng không đổi quỹ đạo");
        assert_eq!((a.4, b.4, b.5, c.4), (0, 49, 0, 49));
    }
}
