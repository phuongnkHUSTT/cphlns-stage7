// Created by Nguyễn Tùng Dương on 10/08/2026.
//! JCAR = Algorithm 4 của Problem.pdf: tái thiết đồng thời cam kết và đơn mới (luận văn Chương 3, mục "JCAR").
//!
//! Chỉ chạy ở `Method::Full`, khi nhánh chuẩn bế tắc (`n_stall ≥ n_JCAR`). Nhánh chuẩn luôn theo thứ tự
//! "phá huỷ → chèn lại mọi cam kết → nhận đơn mới", nên một đơn mới có lãi có thể bị chặn vĩnh viễn vì cam kết chiếm sai chỗ.
//! JCAR phá thế đó:
//! 1. chọn đơn mục tiêu `j*`: đơn mới bị chặn có giá trị cao nhất, không có thì đơn có lợi nhuận biên tốt nhất;
//! 2. phá huỷ hỗn hợp quanh `j*` theo `ρ` (cả cam kết Flexible lẫn đơn mới đã chèn tạm), bắt buộc có ít nhất một cam kết;
//! 3. chèn đan xen: cam kết xếp theo luật `R3`, đơn mới xếp theo luật PAR; một đơn mới được chèn trước khi hết cam kết chỉ khi mọi
//!    cam kết còn lại vẫn còn chỗ. Trước mỗi lần chèn đơn mới, lưu một điểm quay lui vào ngăn xếp; khi một cam kết hết chỗ, quay lui
//!    lần chèn đơn mới gần nhất và ép chèn một cam kết;
//! 4. kết thúc bằng PAR-SP-R trên lời giải đã hoàn chỉnh.
//!
//! Trả `None` khi thất bại; `solve_epoch` vẫn đặt lại con trỏ toán tử và `n_stall` dù thành công hay không.

use super::par;
use crate::common::dissim::Relatedness;
use crate::common::{Admission, Rng, VRPState};
use crate::config::AlgoParams;
use crate::cphlns::destroy;
use crate::epoch::RequestClass;
use crate::insertion::{apply, feasible_positions};
use std::cmp::Ordering;
use std::collections::HashSet;

// -----------------------------------------------------------------------------
// Điều kiện áp dụng và chọn đơn mục tiêu
// -----------------------------------------------------------------------------

/// JCAR áp dụng được khi còn đơn mới chưa nhận và có ít nhất một cam kết Flexible gỡ được (Locked không gỡ được).
pub fn applicable(state: &VRPState) -> bool {
    !state.unassigned_new().is_empty() && state.removable_requests().iter().any(|&i| state.class[i] == RequestClass::Flexible)
}

/// Lợi nhuận biên đơn lẻ tốt nhất của `i`; `None` nếu `i` bị chặn (không có vị trí khả thi nào).
fn best_single_profit(state: &VRPState, i: usize) -> Option<f64> {
    let positions = feasible_positions(state, i);
    if positions.is_empty() {
        return None;
    }
    let value = state.requests[i].value;
    Some(positions.iter().map(|p| value - p.delta_cost).fold(f64::NEG_INFINITY, f64::max))
}

// -----------------------------------------------------------------------------
// JCAR: Algorithm 4
// -----------------------------------------------------------------------------

/// Trả `Some(lời giải hoàn chỉnh)`, hoặc `None` khi thất bại (vòng này không có ứng viên).
/// `rollbacks` cộng thêm số lần quay lui (bộ đếm REV-3, chỉ ghi log).
pub fn jcar(state: &VRPState, rel: &Relatedness, params: &AlgoParams, rng: &mut Rng, rollbacks: &mut usize) -> Option<VRPState> {
    // Bước 1 (dòng 1): đơn mục tiêu `j*` = đơn bị chặn có giá trị cao nhất (hoà thì mã nhỏ hơn),
    // không có đơn bị chặn thì đơn có lợi nhuận biên đạt được tốt nhất.
    let (mut blocked, mut best_open): (Vec<usize>, Option<(usize, f64)>) = (Vec::new(), None);
    for i in state.unassigned_new() {
        match best_single_profit(state, i) {
            None => blocked.push(i),
            Some(p) if best_open.is_none_or(|(_, b)| p > b) => best_open = Some((i, p)),
            Some(_) => {}
        }
    }
    let target = blocked
        .iter()
        .copied()
        .max_by(|&a, &b| state.requests[a].value.partial_cmp(&state.requests[b].value).unwrap_or(Ordering::Equal).then_with(|| b.cmp(&a)))
        .or(best_open.map(|(i, _)| i))?;

    // Bước 2 (dòng 2): phá huỷ hỗn hợp quanh `j*`: duyệt láng giềng của `j*` theo `ρ` tăng dần, gỡ yêu cầu điều chỉnh được
    // (cam kết Flexible hoặc đơn mới đã chèn tạm) cho tới khi đủ `max{2, q̂}`; nếu đủ cỡ mà chưa có cam kết thì chỉ nhận thêm cam kết.
    // Không gỡ được cam kết nào thì JCAR không có gì để tái thiết.
    let size = usize::max(2, destroy::removal_target(state, params.gamma));
    let removable: HashSet<usize> = state.removable_requests().into_iter().collect();
    let mut to_remove: Vec<usize> = Vec::new();
    let mut has_commitment = false;
    for &n in rel.neighbours_of(target) {
        if to_remove.len() >= size && has_commitment {
            break;
        }
        let is_commitment = state.class[n] == RequestClass::Flexible;
        if !removable.contains(&n) || (to_remove.len() >= size && !is_commitment) {
            continue;
        }
        has_commitment |= is_commitment;
        to_remove.push(n);
    }
    if !has_commitment {
        return None;
    }
    let mut work = state.clone();
    if !work.detach(&to_remove.iter().copied().collect()) {
        return None;
    }

    // Bước 3 (dòng 3–23): tái thiết đan xen.
    // `checkpoints`: ngăn xếp điểm quay lui, mỗi phần tử là lời giải ngay trước một lần chèn đơn mới (cùng mã đơn đó); gần nhất ở cuối.
    // `veto`: các đơn đã bị quay lui, không xét lại cho tới khi `U^com` thay đổi thêm một lần nữa sau bước ép chèn, tức là cho tới
    // khi chèn thêm một cam kết. (Đọc theo nghĩa đen, "cho tới khi U^com thay đổi" sẽ hết hiệu lực ngay, vì chính bước ép chèn đã
    // làm U^com thay đổi; veto phải sống qua bước đó thì mới ngăn được việc thử lại ngay lập tức.) `veto.1` là `U^com` lúc đặt veto.
    // Tính dừng: dãy (|U^com| tại mỗi điểm quay lui, |U^com| hiện tại) giảm chặt theo thứ tự từ điển (một dãy kéo dài thêm được coi
    // là nhỏ hơn) và có độ dài không quá |U^new| + 1.
    let mut checkpoints: Vec<(VRPState, usize)> = Vec::new();
    let mut veto: (HashSet<usize>, Vec<usize>) = (HashSet::new(), Vec::new());
    loop {
        // A2: hết giờ thì huỷ lần gọi JCAR này.
        if crate::deadline::expired("jcar") {
            return None;
        }
        let pending = work.unassigned_committed();
        if pending.is_empty() {
            break;
        }
        if veto.1 != pending {
            veto.0.clear();
        }
        let counts: Vec<usize> = pending.iter().map(|&i| feasible_positions(&work, i).len()).collect();
        if counts.contains(&0) {
            // Dòng 5–11: có cam kết hết chỗ. Quay lui lần chèn đơn mới gần nhất (không còn điểm quay lui thì thất bại), cấm xét lại
            // đơn đó, rồi ép chèn một cam kết theo luật `R3` vào vị trí rẻ nhất của nó.
            let (saved, req) = checkpoints.pop()?;
            *rollbacks += 1;
            work = saved;
            let pending = work.unassigned_committed();
            if veto.1 != pending {
                veto.0.clear();
            }
            veto.0.insert(req);
            let counts: Vec<usize> = pending.iter().map(|&i| feasible_positions(&work, i).len()).collect();
            let k = min_alternative(&counts, rng)?;
            if !insert_cheapest(&mut work, pending[k]) {
                return None;
            }
            veto.1 = work.unassigned_committed();
            continue;
        }
        // Dòng 12–13: cam kết chỉ còn đúng một vị trí (cam kết tới hạn) được chèn ngay.
        if let Some(k) = counts.iter().position(|&n| n == 1) {
            if !insert_cheapest(&mut work, pending[k]) {
                return None;
            }
            continue;
        }
        // Dòng 15–21: không có gì gấp. Cam kết xếp đầu theo `R3` cạnh tranh với đơn mới xếp đầu theo PAR. Đơn mới được chèn trước
        // (kèm một điểm quay lui) nếu có lãi vượt `ε_P` và sau khi chèn mọi cam kết còn lại vẫn còn chỗ; ngược lại chèn cam kết.
        // Lưu ý: cam kết được chọn (rút một số từ `rng`) trước khi xét đơn mới, kể cả khi rốt cuộc chèn đơn mới.
        let commitment = pending[min_alternative(&counts, rng)?];
        if let Some((new_req, pos, profit)) = par::best_single_admission(&work, params, &veto.0) {
            if profit > params.eps_profit {
                let mut probe = work.clone();
                if apply(&mut probe, new_req, &pos) && all_commitments_still_placeable(&probe) {
                    probe.admission[new_req] = Admission::Single;
                    checkpoints.push((std::mem::replace(&mut work, probe), new_req));
                    continue;
                }
            }
        }
        if !insert_cheapest(&mut work, commitment) {
            return None;
        }
    }

    // Bước 4 (dòng 24): PAR-SP-R trên lời giải đã phủ đủ cam kết.
    if !work.is_complete() {
        return None;
    }
    super::par::par_sp_r(&mut work, rel, params);
    Some(work)
}

// -----------------------------------------------------------------------------
// Hàm phụ: chèn rẻ nhất, luật R3, kiểm tra cam kết còn chỗ
// -----------------------------------------------------------------------------

/// Chèn `req_id` vào vị trí khả thi rẻ nhất; `false` nếu không còn vị trí nào hoặc chèn thất bại.
fn insert_cheapest(state: &mut VRPState, req_id: usize) -> bool {
    match feasible_positions(state, req_id).first() {
        Some(best) => apply(state, req_id, best),
        None => false,
    }
}

/// Luật `R3`: chỉ số của cam kết có ít vị trí khả thi nhất (nhưng ít nhất một), hoà thì chọn đều ngẫu nhiên.
fn min_alternative(counts: &[usize], rng: &mut Rng) -> Option<usize> {
    let min = counts.iter().copied().filter(|&n| n > 0).min()?;
    let tied: Vec<usize> = (0..counts.len()).filter(|&k| counts[k] == min).collect();
    Some(tied[rng.randint(tied.len())])
}

/// Mọi cam kết chưa chèn vẫn còn ít nhất một vị trí khả thi (điều kiện để chèn đơn mới trước, dòng 17).
fn all_commitments_still_placeable(state: &VRPState) -> bool {
    state.unassigned_committed().into_iter().all(|i| !feasible_positions(state, i).is_empty())
}

// Test: điều kiện áp dụng, và mọi kết quả của JCAR phủ đủ cam kết, không trùng, khả thi.
#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::RawInput;

    fn params() -> AlgoParams {
        AlgoParams { gamma: 0.5, eps_profit: 1e-9, ..Default::default() }
    }

    fn one_request_state() -> VRPState {
        let input = RawInput {
            requests: vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 100.0, 0.0]],
            truck_vel: 1.0,
            truck_cap: 100.0,
            truck_num: 1,
            close: Some(1e6),
            ..Default::default()
        };
        VRPState::new(&input, f64::INFINITY)
    }

    #[test]
    fn not_applicable_without_new_requests() {
        let mut st = one_request_state();
        st.class[0] = RequestClass::Flexible;
        assert!(!applicable(&st));
    }

    #[test]
    fn not_applicable_without_a_flexible_commitment() {
        assert!(!applicable(&one_request_state()));
    }

    /// Ba yêu cầu trên trục hoành: A (0) ở x = 10, B (1) ở x = −10, N (2) ở x = 1 (giá trị cao). Hai xe tải sức chứa `cap`,
    /// mỗi yêu cầu nặng 1; `T = 45` và `δ = 60` nên mỗi xe chỉ chạy được một chuyến. A và B là cam kết Flexible,
    /// mỗi đơn nằm một mình trên một xe; N là đơn mới chưa chèn.
    fn two_truck_state(cap: f64) -> VRPState {
        let input = RawInput {
            requests: vec![
                vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![-10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 1_000.0, 0.0],
            ],
            truck_vel: 1.0,
            truck_cap: cap,
            truck_num: 2,
            close: Some(45.0),
            ..Default::default()
        };
        let mut st = VRPState::new(&input, f64::INFINITY);
        st.current_time = 0.0;
        for (req, truck) in [(0usize, 0usize), (1, 1)] {
            let pos = feasible_positions(&st, req).into_iter().find(|p| p.vehicle_idx == truck).expect("vị trí chuyến mới");
            assert!(apply(&mut st, req, &pos));
        }
        st.class[0] = RequestClass::Flexible;
        st.class[1] = RequestClass::Flexible;
        st.class[2] = RequestClass::New;
        st
    }

    fn lanes(st: &VRPState) -> Vec<Vec<usize>> {
        st.vehicles().flat_map(|(_, _, trips)| trips.iter().map(|t| t.stops.clone())).collect()
    }

    /// A7: ca thành công. N có lãi và chèn được; JCAR phải thật sự được gọi, trả `Some`, phục vụ N cùng mọi cam kết,
    /// và không sửa lời giải đầu vào.
    #[test]
    fn jcar_admits_the_target_and_keeps_every_commitment() {
        let st = two_truck_state(2.0);
        assert!(applicable(&st), "ca test phải gọi được JCAR");
        let before = lanes(&st);
        let rel = Relatedness::build(&st);
        let mut rollbacks = 0;
        let result = jcar(&st, &rel, &params(), &mut Rng::new(3), &mut rollbacks).expect("JCAR phải thành công");
        assert_eq!(lanes(&st), before, "JCAR không được sửa lời giải đầu vào");
        assert!(result.is_complete() && result.has_unique_assignments() && result.validate_global());
        assert!(result.is_served(0) && result.is_served(1), "mọi cam kết phải được phục vụ");
        assert!(result.is_served(2), "đơn mục tiêu N phải được nhận");
        assert_eq!(rollbacks, 0);
    }

    /// A7: ca quay lui. Sức chứa 1: chèn N trước thì A và B từng đơn vẫn còn chỗ (xe còn lại) nhưng không đủ chỗ cho cả hai.
    /// JCAR phải quay lui đúng một lần, cấm N (veto), chèn lại cả hai cam kết và trả `Some` không có N.
    #[test]
    fn jcar_rolls_back_a_new_request_that_starves_a_commitment() {
        let st = two_truck_state(1.0);
        assert!(applicable(&st));
        assert!(feasible_positions(&st, 2).is_empty(), "N phải đang bị chặn để trở thành đơn mục tiêu");
        let rel = Relatedness::build(&st);
        let mut rollbacks = 0;
        let result = jcar(&st, &rel, &params(), &mut Rng::new(3), &mut rollbacks).expect("JCAR phải trả lời giải hoàn chỉnh");
        assert_eq!(rollbacks, 1, "phải quay lui đúng một lần");
        assert!(result.is_complete() && result.has_unique_assignments() && result.validate_global());
        assert!(result.is_served(0) && result.is_served(1));
        assert!(!result.is_served(2), "N bị veto và không còn chỗ ở PAR cuối");
    }

    /// Ba cam kết A, B, C (x = 10, −10, 0 / y = 10) và hai đơn mới N1, N2 gần kho, giá trị cao; ba xe tải sức chứa 1, mỗi xe
    /// chỉ một chuyến (`T = 45`, `δ = 60`). Mỗi cam kết đang nằm một mình trên một xe; N1, N2 bị chặn.
    fn three_truck_state() -> VRPState {
        let input = RawInput {
            requests: vec![
                vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![-10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![0.0, 10.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 1_000.0, 0.0],
                vec![0.0, 1.0, 1.0, 0.0, 0.0, 0.0, 1e6, 900.0, 0.0],
            ],
            truck_vel: 1.0,
            truck_cap: 1.0,
            truck_num: 3,
            close: Some(45.0),
            ..Default::default()
        };
        let mut st = VRPState::new(&input, f64::INFINITY);
        st.current_time = 0.0;
        for (req, truck) in [(0usize, 0usize), (1, 1), (2, 2)] {
            let pos = feasible_positions(&st, req).into_iter().find(|p| p.vehicle_idx == truck).expect("vị trí chuyến mới");
            assert!(apply(&mut st, req, &pos));
        }
        for c in 0..3 {
            st.class[c] = RequestClass::Flexible;
        }
        st.class[3] = RequestClass::New;
        st.class[4] = RequestClass::New;
        st
    }

    /// A7: quay lui nhiều lần. N1 rồi N2 được chèn trước (mỗi lần cam kết vẫn còn chỗ từng đơn một) nhưng không đủ chỗ cho cả ba
    /// cam kết; JCAR phải quay lui ít nhất hai lần và vẫn trả lời giải phủ đủ cam kết, không còn chỗ cho đơn mới nào.
    #[test]
    fn jcar_rolls_back_several_times_and_still_covers_every_commitment() {
        let st = three_truck_state();
        assert!(applicable(&st));
        assert!(feasible_positions(&st, 3).is_empty() && feasible_positions(&st, 4).is_empty());
        let rel = Relatedness::build(&st);
        let p = AlgoParams { gamma: 1.0, ..params() };
        for seed in 0..10 {
            let mut rollbacks = 0;
            let result = jcar(&st, &rel, &p, &mut Rng::new(seed), &mut rollbacks).expect("JCAR phải trả lời giải hoàn chỉnh");
            assert!(rollbacks >= 2, "seed {}: chỉ quay lui {} lần", seed, rollbacks);
            assert!(result.is_complete() && result.has_unique_assignments() && result.validate_global());
            assert!((0..3).all(|c| result.is_served(c)));
            assert!(!result.is_served(3) && !result.is_served(4));
        }
    }

    /// A7: hết điểm quay lui. Một cam kết chưa xếp và không còn vị trí khả thi nào ngay từ đầu (không có lần chèn đơn mới nào để
    /// quay lui): JCAR trả `None` và lời giải đầu vào giữ nguyên.
    #[test]
    fn jcar_returns_none_when_no_checkpoint_is_left() {
        // thêm một cam kết linh hoạt D ở xa, không xe nào kịp phục vụ trước T = 45 (đi 100 rồi về 100)
        let input = RawInput {
            requests: vec![
                vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![-10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
                vec![1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 1_000.0, 0.0],
                vec![100.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 50.0, 0.0],
            ],
            truck_vel: 1.0,
            truck_cap: 1.0,
            truck_num: 2,
            close: Some(45.0),
            ..Default::default()
        };
        let mut big = VRPState::new(&input, f64::INFINITY);
        big.current_time = 0.0;
        for (req, truck) in [(0usize, 0usize), (1, 1)] {
            let pos = feasible_positions(&big, req).into_iter().find(|p| p.vehicle_idx == truck).unwrap();
            assert!(apply(&mut big, req, &pos));
        }
        big.class[0] = RequestClass::Flexible;
        big.class[1] = RequestClass::Flexible;
        big.class[2] = RequestClass::New;
        big.class[3] = RequestClass::Flexible;
        assert!(feasible_positions(&big, 3).is_empty());
        let st = big;
        let before = lanes(&st);
        let rel = Relatedness::build(&st);
        let mut rollbacks = 0;
        assert!(jcar(&st, &rel, &AlgoParams { gamma: 1.0, ..params() }, &mut Rng::new(1), &mut rollbacks).is_none());
        assert_eq!(rollbacks, 0);
        assert_eq!(lanes(&st), before, "thất bại không được sửa lời giải đầu vào");
    }

    /// A7: hết hạn chót (Fixed-Time) giữa chừng: JCAR trả `None`, lời giải đầu vào giữ nguyên.
    #[test]
    fn jcar_returns_none_when_the_deadline_has_passed() {
        let st = two_truck_state(2.0);
        let before = lanes(&st);
        let rel = Relatedness::build(&st);
        let _deadline = crate::deadline::start(std::time::Instant::now(), 0.0);
        assert!(jcar(&st, &rel, &params(), &mut Rng::new(3), &mut 0).is_none());
        assert_eq!(crate::deadline::tripped(), Some("jcar"));
        assert_eq!(lanes(&st), before);
    }

    /// A7: kết quả không phụ thuộc hạt giống ở cả hai ca (mọi lần chạy đều phủ đủ cam kết).
    #[test]
    fn jcar_result_always_covers_every_commitment() {
        for cap in [1.0, 2.0] {
            for seed in 0..20 {
                let st = two_truck_state(cap);
                assert!(applicable(&st));
                let rel = Relatedness::build(&st);
                let result = jcar(&st, &rel, &params(), &mut Rng::new(seed), &mut 0).expect("JCAR phải thành công");
                assert!(result.is_complete() && result.validate_global());
                assert!(result.is_served(0) && result.is_served(1));
            }
        }
    }
}
