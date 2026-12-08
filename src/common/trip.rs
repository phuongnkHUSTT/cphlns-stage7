// Created by Nguyễn Tùng Dương on 24/05/2026.
//! Một operation (`Trip`) và lịch trình của nó: kiểm khả thi, chèn thử, độ trễ cho phép.
//! Đây là nơi mọi ràng buộc trên một chuyến được kiểm: cửa sổ thời gian, sức chứa `Q^m`, thời lượng `L^D`,
//! hạn `L^W`, cuối chân trời `T`, thời điểm xuất hiện `t^rel`, và hạn thừa kế từ `E_h`.
//! Ứng với mục "Lập lịch một operation" ở Chương 3 luận văn.
//!
//! Ba dạng chuyến (mustread/guide.md, mục 8, ý 1):
//! - chuyến thường `(0, i_1, …, i_m, 0)`: `start_node = 0`, `returns_to_depot = true`;
//! - phần dư của xe tải đang chạy `(v, i_1, …, i_m, 0)`: `start_node = v ≠ 0`, mang theo tải và hạn `L^W` của hàng đã lấy;
//! - phần đã thực thi: `returns_to_depot = false`, không có chặng về, luôn thuộc `E_h`.
//!
//! Đường nóng (gọi nhiều nhất): `Trip::check_sequence` (chèn thử, không sửa chuyến) và `Trip::eval_inner` (tính lại cả lịch).

use super::model::{Mode, Request};
use std::sync::Arc;

// -----------------------------------------------------------------------------
// Ngữ cảnh đánh giá và kiểu `Trip`
// -----------------------------------------------------------------------------

/// Ngữ cảnh đánh giá một operation; giữ `Arc` nên không mượn `VRPState` (cho phép vừa đọc ngữ cảnh vừa sửa làn xe).
#[derive(Clone)]
pub struct Ctx {
    pub dist: Arc<Vec<Vec<f64>>>,
    pub requests: Arc<Vec<Request>>,
    /// Tham số của phương thức đang xét (xe tải hoặc drone).
    pub mode: Mode,
    /// `L^W`.
    pub max_wait: f64,
    /// `T`.
    pub close_time: f64,
}

/// Cỡ bộ đệm trên stack cho các phép kiểm khả thi (đường nhanh). Operation dài hơn dùng bộ đệm động tái sử dụng
/// (`with_buffers`), không còn bị coi là không khả thi (v1.0 âm thầm loại chuyến trên 64 điểm dừng).
const MAX_STOPS: usize = 64;

thread_local! {
    /// Bộ đệm động tái sử dụng cho chuyến dài hơn `MAX_STOPS` điểm dừng (chỉ cấp phát lại khi cần lớn hơn).
    static LONG_BUF_A: std::cell::RefCell<Vec<f64>> = const { std::cell::RefCell::new(Vec::new()) };
    static LONG_BUF_B: std::cell::RefCell<Vec<f64>> = const { std::cell::RefCell::new(Vec::new()) };
}

/// Gọi `f` với hai bộ đệm độ dài `n`: trên stack khi `n ≤ MAX_STOPS` (đường nhanh, không cấp phát),
/// ngược lại dùng bộ đệm động tái sử dụng của luồng. Hàm `f` không được gọi lại `with_buffers` (không lồng nhau).
fn with_buffers<T>(n: usize, f: impl FnOnce(&mut [f64], &mut [f64]) -> T) -> T {
    if n <= MAX_STOPS {
        let (mut a, mut b) = ([0.0; MAX_STOPS], [0.0; MAX_STOPS]);
        f(&mut a[..n], &mut b[..n])
    } else {
        LONG_BUF_A.with_borrow_mut(|a| {
            LONG_BUF_B.with_borrow_mut(|b| {
                a.clear();
                a.resize(n, 0.0);
                b.clear();
                b.resize(n, 0.0);
                f(a, b)
            })
        })
    }
}

/// Một operation kèm lịch trình đã tính. Phần dư của xe tải đang chạy bắt đầu tại `start_node`;
/// phần đã thực thi của nó có `returns_to_depot = false`. Các mốc giờ chỉ đúng sau lần `eval`/`eval_fixed_dep` gần nhất.
#[derive(Debug, Clone)]
pub struct Trip {
    /// Mã các yêu cầu theo thứ tự phục vụ (không gồm kho và nút biên).
    pub stops: Vec<usize>,
    /// Giờ rời `start_node` (với chuyến thường là giờ rời kho, đã lùi theo `departure_shift`).
    pub depart_time: f64,
    /// Giờ về kho; `0` nghĩa là chưa được đánh giá (hoặc chuyến rỗng).
    pub return_time: f64,
    /// Quãng đường của chuyến, kể cả chặng về kho; nhân `c^m` ra chi phí.
    pub total_dist: f64,
    /// Tải khi về kho, gồm cả `inherited_load`.
    pub total_load: f64,
    /// Giờ đến từng điểm dừng (có thể sớm hơn `e_i`, khi đó phải chờ).
    pub arrival_times: Vec<f64>,
    /// `a_i`: giờ bắt đầu phục vụ tại từng điểm dừng.
    pub service_times: Vec<f64>,
    /// Độ trễ cho phép: `slack[i]` là lượng trễ tối đa tại điểm dừng `i` mà chuyến vẫn khả thi; `slack[n]` cho chặng về.
    pub forward_slacks: Vec<f64>,
    /// `0` = kho; khác 0 là nút biên `v` của một phần dư (chỉ số nút, tức mã yêu cầu + 1).
    pub start_node: usize,
    /// Giờ sớm nhất được rời `start_node`; với phần dư là lúc xe rời được nút biên `v` (đã tới và phục vụ xong ở đó), thừa kế từ `E_h`.
    pub start_time: f64,
    /// Tải đã có trên xe tại `start_node` (hàng lấy ở phần đã thực thi).
    pub inherited_load: f64,
    /// Giờ về kho muộn nhất do hàng đã lấy trong phần đã thực thi áp đặt (theo `L^W`).
    pub inherited_deadline: f64,
    /// `false` chỉ với phần đã thực thi của một xe tải đang chạy: không có chặng về, chi phí chặng về tính ở phần dư.
    pub returns_to_depot: bool,
}

impl Default for Trip {
    fn default() -> Self {
        Self {
            stops: Vec::new(),
            depart_time: 0.0,
            return_time: 0.0,
            total_dist: 0.0,
            total_load: 0.0,
            arrival_times: Vec::new(),
            service_times: Vec::new(),
            forward_slacks: vec![f64::INFINITY],
            start_node: 0,
            start_time: 0.0,
            inherited_load: 0.0,
            inherited_deadline: f64::INFINITY,
            returns_to_depot: true,
        }
    }
}

impl Trip {
    /// Chuyến thường từ kho, chưa được đánh giá (phải gọi `eval` để có lịch).
    pub fn new(stops: Vec<usize>, depart_time: f64) -> Self {
        Self { stops, depart_time, ..Default::default() }
    }

    /// Ghi đè `self` bằng `src`, tái dùng bộ nhớ thay vì `clone`; destructure để không sót trường khi thêm trường mới.
    pub fn reuse_from(&mut self, src: &Trip) {
        let Trip {
            stops,
            depart_time,
            return_time,
            total_dist,
            total_load,
            arrival_times,
            service_times,
            forward_slacks,
            start_node,
            start_time,
            inherited_load,
            inherited_deadline,
            returns_to_depot,
        } = src;
        self.depart_time = *depart_time;
        self.return_time = *return_time;
        self.total_dist = *total_dist;
        self.total_load = *total_load;
        self.start_node = *start_node;
        self.start_time = *start_time;
        self.inherited_load = *inherited_load;
        self.inherited_deadline = *inherited_deadline;
        self.returns_to_depot = *returns_to_depot;
        self.stops.clone_from(stops);
        self.arrival_times.clone_from(arrival_times);
        self.service_times.clone_from(service_times);
        self.forward_slacks.clone_from(forward_slacks);
    }

    // -------------------------------------------------------------------------
    // Ranh giới `E_h` và giờ rời sớm nhất
    // -------------------------------------------------------------------------

    /// Có phải phần dư của một xe tải đang chạy không (bắt đầu tại nút biên thay vì kho).
    #[inline]
    pub fn is_residual(&self) -> bool {
        self.start_node != 0
    }

    /// Đã xuất phát trước `now` chưa. So sánh chặt: chuyến có `depart_time = t_h` coi là chưa đi, vẫn sửa được.
    #[inline]
    pub fn has_departed(&self, now: f64) -> bool {
        self.depart_time < now - 1e-9
    }

    /// Chỉ số điểm dừng đầu tiên sửa được; `None` nếu cả chuyến thuộc `E_h`. Đây là vị từ DUY NHẤT tách `E_h` khỏi phần còn lại.
    /// Sau bước cắt `E_h` (`simulator::split_lane`), mọi chuyến đã xuất phát đều bị khoá: chuyến bay drone đã cất cánh,
    /// phần đã thực thi của xe tải, hoặc chuyến đang chạy không tách được. Phần sửa được của xe tải đang chạy là phần dư
    /// `(v, …, 0)`, mà phần dư được coi là chưa xuất phát, nên vị từ chỉ cần trả `0` hoặc `None`.
    pub fn first_modifiable_pos(&self, now: f64) -> Option<usize> {
        (self.returns_to_depot && !self.has_departed(now)).then_some(0)
    }

    /// Giờ rời sớm nhất: phần dư đi tiếp từ `v` không cần quay vòng; chuyến thường phải chờ `δ^m` sau lần về kho trước.
    #[inline]
    pub fn earliest_start(&self, prev_return: f64, turnaround: f64) -> f64 {
        if self.is_residual() {
            self.start_time
        } else {
            earliest_next_departure(prev_return, turnaround)
        }
    }

    // -------------------------------------------------------------------------
    // Kiểm khả thi một dãy điểm dừng (đường nóng)
    // -------------------------------------------------------------------------

    /// Lượt duyệt ngược: `u[i]` là giờ bắt đầu phục vụ muộn nhất tại điểm dừng `i` mà mọi điểm sau và chặng về
    /// vẫn kịp (theo `ℓ_i` và `T`). Dùng để loại sớm một giờ rời quá muộn.
    fn latest_starts(&self, n: usize, stop: &impl Fn(usize) -> usize, c: &Ctx, u: &mut [f64]) {
        let (d, v, r) = (&c.dist, c.mode.vel, &c.requests);
        let last = stop(n - 1);
        let back = if self.returns_to_depot { d[last + 1][0] / v } else { 0.0 };
        u[n - 1] = f64::min(r[last].time_window_end, c.close_time - back - r[last].service_dur);
        for i in (0..n - 1).rev() {
            let (cur, next) = (stop(i), stop(i + 1));
            u[i] = f64::min(r[cur].time_window_end, u[i + 1] - d[cur + 1][next + 1] / v - r[cur].service_dur);
        }
    }

    /// Có thể lùi giờ rời kho `depart` thêm bao lâu mà giờ về không đổi: phần chờ ở khách được hấp thụ (độ trễ cho phép
    /// của Savelsbergh, chặn trên bởi chính tổng thời gian chờ). Rời muộn như vậy cho operation ngắn nhất, nên `L^D`
    /// (tính cả thời gian chờ) và `L^W` được kiểm trên lịch thuận lợi nhất; rời sớm nhất sẽ loại oan những chuyến bay
    /// khả thi nếu cất cánh muộn hơn. Trả `0` với phần dư: giờ bắt đầu tại `v` thừa kế từ `E_h`.
    /// Giờ về không đổi nên chi phí và các chuyến sau không bị ảnh hưởng (mustread/guide.md, mục 8, ý 9).
    fn departure_shift(&self, n: usize, stop: &impl Fn(usize) -> usize, depart: f64, c: &Ctx) -> f64 {
        if self.is_residual() {
            return 0.0;
        }
        let (d, v, r) = (&c.dist, c.mode.vel, &c.requests);
        let (mut prev, mut time) = (self.start_node, depart);
        let (mut waited, mut limit) = (0.0, f64::INFINITY);
        for i in 0..n {
            let id = stop(i);
            let req = &r[id];
            let arrival = time + d[prev][id + 1] / v;
            // trễ `x` lúc rời kho tới điểm dừng `i` chỉ còn `x − (tổng chờ trước i)`; không được làm lỡ `ℓ_i`
            limit = f64::min(limit, waited + req.time_window_end - arrival);
            let start = f64::max(arrival, req.time_window_start);
            waited += start - arrival;
            time = start + req.service_dur;
            prev = id + 1;
        }
        // lùi tối đa bằng tổng thời gian chờ (lùi hơn thì giờ về bị đẩy muộn theo)
        f64::max(0.0, f64::min(waited, limit))
    }

    /// Kiểm một dãy điểm dừng (cho bởi hàm `stop(i)`) mà không sửa `self`; trả `Some((Δquãng đường, giờ về, giờ rời))` hoặc `None`.
    /// `min_dep` là giờ rời sớm nhất do làn xe áp đặt (ví dụ chuyến trước + `δ^m`, hoặc `t_h`). Cùng các ràng buộc với `eval_inner`
    /// nhưng không cấp phát và không tính độ trễ cho phép; sức chứa do phía gọi (`check_insertion`, `check_joint`) kiểm.
    fn check_sequence(&self, n: usize, stop: impl Fn(usize) -> usize, min_dep: f64, c: &Ctx) -> Option<(f64, f64, f64)> {
        debug_assert!(n > 0, "check_sequence không xử lý dãy rỗng");
        with_buffers(n, |u, collected| self.check_sequence_buf(n, &stop, min_dep, c, u, collected))
    }

    fn check_sequence_buf(&self, n: usize, stop: &impl Fn(usize) -> usize, min_dep: f64, c: &Ctx, u: &mut [f64], collected: &mut [f64]) -> Option<(f64, f64, f64)> {
        let (d, v, r) = (&c.dist, c.mode.vel, &c.requests);
        // Bước 1: giờ rời muộn nhất còn kịp mọi cửa sổ.
        self.latest_starts(n, stop, c, u);
        let latest_dep = u[0] - d[self.start_node][stop(0) + 1] / v;

        // Bước 2: giờ rời sớm nhất; chuyến từ kho không được rời trước khi mọi yêu cầu trong chuyến đã xuất hiện.
        // ràng buộc `t^rel` chỉ áp cho chuyến rời kho; giờ rời `v` của phần dư đã là quá khứ
        let depart = if self.is_residual() {
            f64::max(min_dep, self.start_time)
        } else {
            let released = (0..n).fold(0.0, |m, i| f64::max(m, r[stop(i)].request_time));
            f64::max(min_dep, released)
        };
        if depart > latest_dep + 1e-9 {
            return None;
        }
        // Bước 3: lùi giờ rời để hấp thụ thời gian chờ (giờ về không đổi).
        let depart = depart + self.departure_shift(n, stop, depart, c);

        // Bước 4: duyệt xuôi, kiểm `ℓ_i` và `L^D`; ghi lại lúc phục vụ xong từng khách để kiểm `L^W`.
        let (mut prev, mut time, mut dist) = (self.start_node, depart, 0.0);
        for (i, slot) in collected.iter_mut().enumerate().take(n) {
            let id = stop(i);
            let req = &r[id];
            let leg = d[prev][id + 1];
            dist += leg;
            let arrival = time + leg / v;
            if arrival > req.time_window_end + 1e-9 {
                return None;
            }
            time = f64::max(arrival, req.time_window_start) + req.service_dur;
            *slot = time;
            prev = id + 1;
            if time - depart > c.mode.duration_lim + 1e-9 {
                return None;
            }
        }
        // Bước 5: chặng về; kiểm `T`, `L^D`, `L^W` của từng món hàng và hạn thừa kế từ `E_h`.
        let back = d[prev][0];
        dist += back;
        let ret = time + back / v;
        if ret > c.close_time + 1e-9 || ret - depart > c.mode.duration_lim + 1e-9 {
            return None;
        }
        if collected[..n].iter().any(|&t| ret - t > c.max_wait + 1e-9) {
            return None;
        }
        if ret > self.inherited_deadline + 1e-9 {
            return None;
        }
        Some((dist - self.total_dist, ret, depart))
    }

    /// Chèn thử `req_id` vào vị trí `pos` (kiểm trùng và sức chứa trước, rồi `check_sequence`).
    pub fn check_insertion(&self, req_id: usize, pos: usize, min_dep: f64, c: &Ctx) -> Option<(f64, f64, f64)> {
        if self.stops.contains(&req_id) || self.total_load + c.requests[req_id].demand > c.mode.cap + 1e-9 {
            return None;
        }
        let stop = |i: usize| match i.cmp(&pos) {
            std::cmp::Ordering::Less => self.stops[i],
            std::cmp::Ordering::Equal => req_id,
            std::cmp::Ordering::Greater => self.stops[i - 1],
        };
        self.check_sequence(self.stops.len() + 1, stop, min_dep, c)
    }

    /// Chèn thử một cặp: `x` vào vị trí `p` của dãy gốc, `y` vào vị trí `q` của dãy gốc (`p ≤ q`, `x` đứng trước `y`).
    /// Dùng cho ứng viên ghép cặp của PAR-SP-R (`P_ij(S)`).
    pub fn check_joint(&self, x: usize, y: usize, p: usize, q: usize, min_dep: f64, c: &Ctx) -> Option<(f64, f64, f64)> {
        if x == y || self.stops.contains(&x) || self.stops.contains(&y) {
            return None;
        }
        if self.total_load + c.requests[x].demand + c.requests[y].demand > c.mode.cap + 1e-9 {
            return None;
        }
        let stop = |i: usize| {
            if i < p {
                self.stops[i]
            } else if i == p {
                x
            } else if i <= q {
                self.stops[i - 1]
            } else if i == q + 1 {
                y
            } else {
                self.stops[i - 2]
            }
        };
        self.check_sequence(self.stops.len() + 2, stop, min_dep, c)
    }

    // -------------------------------------------------------------------------
    // Tính lại toàn bộ lịch của chuyến
    // -------------------------------------------------------------------------

    /// Tính lại toàn bộ lịch: giờ đến, giờ phục vụ, quãng đường, tải, giờ về và độ trễ cho phép; `false` nếu không khả thi.
    /// `fixed_departure = true` giữ nguyên `depart_time` (xe đã lên đường) và chỉ kiểm nó hợp lệ; ngược lại giờ rời là
    /// `max(depart_time, t^rel lớn nhất)` rồi lùi thêm theo `departure_shift`.
    fn eval_inner(&mut self, c: &Ctx, fixed_departure: bool) -> bool {
        let (d, v, r) = (&c.dist, c.mode.vel, &c.requests);
        self.return_time = 0.0;
        self.total_dist = 0.0;
        self.total_load = 0.0;
        self.arrival_times.clear();
        self.service_times.clear();
        self.forward_slacks.clear();

        if self.stops.is_empty() {
            self.forward_slacks.push(f64::INFINITY);
            if !self.is_residual() {
                return true;
            }
            // phần dư rỗng `(v, 0)`: chỉ còn chặng từ `v` về kho, vẫn tốn chi phí và phải kịp `T` lẫn hạn thừa kế
            let back = d[self.start_node][0];
            self.depart_time = f64::max(self.depart_time, self.start_time);
            self.return_time = self.depart_time + back / v;
            self.total_dist = back;
            self.total_load = self.inherited_load;
            return self.return_time <= c.close_time + 1e-9 && self.return_time <= self.inherited_deadline + 1e-9;
        }
        // Bước 1: loại dãy quá dài, mã không hợp lệ hoặc yêu cầu trùng.
        let n = self.stops.len();
        if self.stops.iter().any(|&s| s >= r.len()) {
            return false;
        }
        if (0..n).any(|i| self.stops[i + 1..].contains(&self.stops[i])) {
            return false;
        }

        // Bước 2: chọn giờ rời (giữ nguyên hoặc sớm nhất rồi lùi), như trong `check_sequence`.
        let latest_dep = with_buffers(n, |u, _| {
            self.latest_starts(n, &|i| self.stops[i], c, u);
            u[0] - d[self.start_node][self.stops[0] + 1] / v
        });
        let released = if self.is_residual() { self.start_time } else { self.stops.iter().fold(0.0, |m, &s| f64::max(m, r[s].request_time)) };
        if fixed_departure {
            if self.depart_time < released - 1e-9 || self.depart_time > latest_dep + 1e-9 {
                return false;
            }
        } else {
            let earliest = f64::max(self.depart_time, released);
            self.depart_time = earliest + self.departure_shift(n, &|i| self.stops[i], earliest, c);
        }

        // Bước 3: duyệt xuôi, kiểm sức chứa (kể cả tải thừa kế), `ℓ_i` và `L^D`.
        self.arrival_times.reserve(n);
        self.service_times.resize(n, 0.0);
        self.forward_slacks.resize(n + 1, 0.0);
        let (mut prev, mut time, mut dist, mut load) = (self.start_node, self.depart_time, 0.0, self.inherited_load);
        for i in 0..n {
            let req = &r[self.stops[i]];
            load += req.demand;
            if load > c.mode.cap + 1e-9 {
                return false;
            }
            let cur = self.stops[i] + 1;
            let leg = d[prev][cur];
            dist += leg;
            let arrival = time + leg / v;
            self.arrival_times.push(arrival);
            if arrival > req.time_window_end + 1e-9 {
                return false;
            }
            let start = f64::max(arrival, req.time_window_start);
            self.service_times[i] = start;
            prev = cur;
            time = start + req.service_dur;
            if time - self.depart_time > c.mode.duration_lim + 1e-9 {
                return false;
            }
        }
        // Bước 4: chặng về và các hạn ở kho. Phần đã thực thi không có chặng về; chặng đó thuộc phần dư.
        let back = if self.returns_to_depot { d[prev][0] } else { 0.0 };
        dist += back;
        let ret = time + back / v;
        if ret > c.close_time + 1e-9 || ret - self.depart_time > c.mode.duration_lim + 1e-9 {
            return false;
        }
        if self.returns_to_depot && ret > self.inherited_deadline + 1e-9 {
            return false;
        }
        // `L^W` tính từ lúc phục vụ xong `a_i + s_i`; hàng của phần đã thực thi được kiểm qua `inherited_deadline` của phần dư
        if self.returns_to_depot {
            for i in 0..n {
                if ret - (self.service_times[i] + r[self.stops[i]].service_dur) > c.max_wait + 1e-9 {
                    return false;
                }
            }
        }
        self.return_time = ret;
        self.total_dist = dist;
        self.total_load = load;

        // Bước 5: độ trễ cho phép, duyệt ngược: trễ tại `i` được thời gian chờ ở `i` hấp thụ một phần,
        // phần còn lại truyền tiếp xuống các điểm sau; chặng về bị chặn bởi `T`.
        self.forward_slacks[n] = f64::max(0.0, c.close_time - ret);
        for i in (0..n).rev() {
            let req = &r[self.stops[i]];
            let arrival = self.arrival_times[i];
            let wait = f64::max(0.0, req.time_window_start - arrival);
            self.forward_slacks[i] = f64::min(req.time_window_end - arrival, wait + self.forward_slacks[i + 1]);
        }
        // siết thêm theo `L^W`: làm trễ điểm dừng `i` thì giờ về trễ đúng bấy nhiêu
        for i in 0..n {
            let collected = self.service_times[i] + r[self.stops[i]].service_dur;
            self.forward_slacks[i] = f64::min(self.forward_slacks[i], collected + c.max_wait - ret);
        }
        true
    }

    /// Tính lại lịch với giờ rời tự do (sớm nhất rồi lùi theo `departure_shift`).
    pub fn eval(&mut self, c: &Ctx) -> bool {
        self.eval_inner(c, false)
    }

    /// Như `eval` nhưng giữ nguyên `depart_time`; `false` nếu giờ đó không hợp lệ. Dùng cho phần đã thực thi khi cắt `E_h` (`simulator::split_lane`).
    pub fn eval_fixed_dep(&mut self, c: &Ctx) -> bool {
        self.eval_inner(c, true)
    }
}

// -----------------------------------------------------------------------------
// Ràng buộc giữa các chuyến của cùng một xe
// -----------------------------------------------------------------------------

/// `depart(k+1) ≥ return(k) + δ^m`; `prev_return = 0` nghĩa là chưa có chuyến trước (rời từ 0).
#[inline]
pub fn earliest_next_departure(prev_return: f64, turnaround: f64) -> f64 {
    if prev_return <= 0.0 {
        0.0
    } else {
        prev_return + turnaround
    }
}

/// Các chuyến từ `start` trở đi có hấp thụ được việc chuyến trước về kho lúc `required_return` không.
/// Mỗi chuyến bị dời được lập lịch lại chính xác từ giờ rời mới (cùng `check_sequence` mà phép chèn dùng, nên khớp với
/// `insertion::propagate_delay` khi ghi thật): thời gian chờ ở khách hấp thụ một phần độ trễ, giờ về chỉ trễ phần còn lại.
/// Trả giờ về cuối cùng phải đáp ứng, hoặc `None` nếu một chuyến không còn khả thi. Dừng sớm khi độ trễ đã bị hấp thụ hết.
pub fn check_downstream_feasibility(trips: &[Trip], start: usize, mut required_return: f64, c: &Ctx) -> Option<f64> {
    for t in &trips[start..] {
        let new_dep = f64::max(t.depart_time, t.earliest_start(required_return, c.mode.turnaround));
        if new_dep - t.depart_time <= 1e-9 {
            break;
        }
        // chuyến rỗng chỉ có thể là phần dư `(v, 0)`, mà phần dư không bao giờ đứng sau một chỗ chèn được
        if t.stops.is_empty() || t.forward_slacks.is_empty() || new_dep - t.depart_time > t.forward_slacks[0] + 1e-9 {
            return None;
        }
        let (_, ret, _) = t.check_sequence(t.stops.len(), |i| t.stops[i], new_dep, c)?;
        required_return = ret;
    }
    Some(required_return)
}

// Test: từng ràng buộc của một chuyến (`s_i`, `L^D`, `L^W`), tách chuyến đang chạy, phần dư không chờ quay vòng,
// yêu cầu trùng, và việc lùi giờ rời kho (`departure_shift`).
#[cfg(test)]
mod tests {
    use super::*;
    use crate::common::test_support::*;
    use crate::common::{RawInput, VRPState, VehicleType};

    /// A7: chuyến trên 64 điểm dừng vẫn được đánh giá đúng (v1.0 coi là không khả thi) và cho cùng kết quả với cách tính tay.
    #[test]
    fn trips_longer_than_the_stack_buffer_are_evaluated() {
        let n = 80;
        let rows = (0..=n).map(|i| vec![(i + 1) as f64, 0.0, 1.0, 0.0, 0.0, 0.0, 100_000.0, 0.0, 1.0]).collect();
        let mut state = state_from_rows(rows, f64::INFINITY, 100_000.0);
        state.truck.cap = 1_000.0;
        let c = state.ctx(VehicleType::Truck);
        let mut trip = Trip::new((0..n).collect(), 0.0);
        assert!(trip.eval(&c), "chuyến {} điểm dừng phải khả thi", n);
        // đi thẳng ra x = n (n đơn vị), phục vụ n lần 1 đơn vị, quay về n đơn vị
        assert!((trip.return_time - 3.0 * n as f64).abs() < 1e-9);
        // chèn thêm điểm thứ 81 ở cuối: vẫn khả thi, tăng quãng đường đúng 2 đơn vị
        let (d_dist, ret, _) = trip.check_insertion(n, n, 0.0, &c).expect("chèn vào chuyến dài phải khả thi");
        assert!((d_dist - 2.0).abs() < 1e-9);
        assert!((ret - (3.0 * n as f64 + 3.0)).abs() < 1e-9);
    }

    /// Điều kiện (9) ở mục "Tính khả thi": `s_i` làm trễ điểm dừng sau và giờ về (25 và 50 thay vì 20 và 40).
    #[test]
    fn service_duration_delays_the_following_stop_and_the_return() {
        let state = state_from_rows(
            vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 10_000.0, 0.0, 5.0], vec![20.0, 0.0, 1.0, 0.0, 0.0, 0.0, 10_000.0, 0.0, 5.0]],
            f64::INFINITY,
            10_000.0,
        );
        let mut trip = Trip::new(vec![0, 1], 0.0);
        assert!(trip.eval(&state.ctx(VehicleType::Truck)));
        assert!((trip.arrival_times[0] - 10.0).abs() < 1e-9);
        assert!((trip.arrival_times[1] - 25.0).abs() < 1e-9);
        assert!((trip.return_time - 50.0).abs() < 1e-9);
    }

    /// `L^D` giới hạn thời lượng, không phải quãng bay: quãng đường 20 nhưng thời lượng 35 (`s_i = 15`).
    #[test]
    fn drone_endurance_counts_service_time_not_just_distance() {
        let input = RawInput {
            requests: vec![vec![10.0, 0.0, 1.0, 1.0, 0.0, 0.0, 10_000.0, 0.0, 15.0]],
            drone_vel: 1.0,
            drone_cap: 100.0,
            drone_lim: 30.0,
            drone_num: 1,
            close: Some(10_000.0),
            ..Default::default()
        };
        let state = VRPState::new(&input, f64::INFINITY);
        let mut c = state.ctx(VehicleType::Drone);
        assert!((c.mode.duration_lim - 30.0).abs() < 1e-9);
        assert!(!Trip::new(vec![0], 0.0).eval(&c), "thời lượng 35 phải bị L^D = 30 loại");
        c.mode.duration_lim = 40.0;
        let mut ok = Trip::new(vec![0], 0.0);
        assert!(ok.eval(&c));
        assert!((ok.return_time - 35.0).abs() < 1e-9);
    }

    /// `L^W` tính từ lúc phục vụ xong `a_i + s_i`, không phải từ `a_i`.
    #[test]
    fn pickup_to_depot_limit_is_measured_from_service_completion() {
        let state = state_from_rows(vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 10_000.0, 0.0, 20.0]], 20.0, 10_000.0);
        let mut trip = Trip::new(vec![0], 0.0);
        let mut c = state.ctx(VehicleType::Truck);
        assert!(trip.eval(&c), "hàng chỉ nằm trên xe 10 đơn vị, thoả L^W = 20");
        assert!((trip.return_time - (trip.service_times[0] + 20.0) - 10.0).abs() < 1e-9);
        c.max_wait = 5.0;
        assert!(!Trip::new(vec![0], 0.0).eval(&c));
    }

    /// Tách một chuyến thành phần đã thực thi và phần dư không làm đổi tổng quãng đường.
    #[test]
    fn splitting_a_running_trip_preserves_total_distance() {
        let state = state_from_rows((1..=3).map(|i| vec![10.0 * i as f64, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 0.0, 0.0]).collect(), f64::INFINITY, 1e6);
        let c = state.ctx(VehicleType::Truck);
        let mut full = Trip::new(vec![0, 1, 2], 0.0);
        assert!(full.eval(&c));
        assert!((full.total_dist - 60.0).abs() < 1e-9);

        let mut prefix = Trip::new(vec![0], 0.0);
        prefix.returns_to_depot = false;
        assert!(prefix.eval_fixed_dep(&c));
        let mut residual = Trip::new(vec![1, 2], prefix.return_time);
        residual.start_node = 1;
        residual.start_time = prefix.return_time;
        assert!(residual.eval(&c));

        assert!((prefix.total_dist - 10.0).abs() < 1e-9);
        assert!((residual.total_dist - 50.0).abs() < 1e-9);
        assert!((prefix.total_dist + residual.total_dist - full.total_dist).abs() < 1e-9);
    }

    #[test]
    fn a_residual_continues_without_waiting_for_turnaround() {
        let mut residual = Trip::new(Vec::new(), 100.0);
        residual.start_node = 1;
        residual.start_time = 100.0;
        assert!((residual.earliest_start(100.0, 500.0) - 100.0).abs() < 1e-9);
        assert!((Trip::new(vec![0], 0.0).earliest_start(100.0, 500.0) - 600.0).abs() < 1e-9);
    }

    #[test]
    fn trip_evaluation_and_insertion_reject_duplicate_requests() {
        let state = test_state();
        let c = state.ctx(VehicleType::Truck);
        let mut trip = Trip::new(vec![0, 0], 0.0);
        assert!(!trip.eval(&c));
        trip.stops = vec![0];
        assert!(trip.eval(&c));
        assert!(trip.check_insertion(0, 1, trip.depart_time, &c).is_none());
    }

    /// Cửa sổ mở muộn được đáp ứng bằng cách cất cánh muộn, không phải bay chờ: rời lúc 0 thì phải chờ 490 và vượt
    /// `L^D = 100`, rời lúc 490 thì khả thi; giờ về như nhau trong cả hai trường hợp.
    #[test]
    fn a_late_window_is_reached_by_delaying_the_departure() {
        let input = RawInput {
            requests: vec![vec![10.0, 0.0, 0.1, 1.0, 0.0, 500.0, 600.0, 0.0, 5.0]],
            drone_vel: 1.0,
            drone_cap: 10.0,
            drone_lim: 100.0,
            drone_num: 1,
            close: Some(10_000.0),
            ..Default::default()
        };
        let state = VRPState::new(&input, f64::INFINITY);
        let c = state.ctx(VehicleType::Drone);
        let empty = Trip::new(Vec::new(), 0.0);
        let (_, ret, dep) = empty.check_insertion(0, 0, 0.0, &c).expect("cất cánh muộn là khả thi");
        assert!((dep - 490.0).abs() < 1e-9 && (ret - 515.0).abs() < 1e-9);
        let mut trip = Trip::new(vec![0], 0.0);
        assert!(trip.eval(&c));
        assert!((trip.depart_time - dep).abs() < 1e-9 && (trip.return_time - ret).abs() < 1e-9);
    }

    /// Chờ ở khách thứ hai (cửa sổ mở muộn) sẽ giữ hàng của khách đầu trên xe quá lâu; rời kho muộn hơn thì không.
    #[test]
    fn delaying_the_departure_shortens_time_on_board() {
        let rows = vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1e6, 0.0, 0.0], vec![20.0, 0.0, 1.0, 0.0, 0.0, 500.0, 600.0, 0.0, 0.0]];
        let state = state_from_rows(rows, 100.0, 10_000.0);
        let c = state.ctx(VehicleType::Truck);
        let mut trip = Trip::new(vec![0, 1], 0.0);
        assert!(trip.eval(&c), "rời depot lúc 480 thì hàng của khách 0 chỉ nằm trên xe 30 đơn vị");
        assert!((trip.depart_time - 480.0).abs() < 1e-9 && (trip.return_time - 520.0).abs() < 1e-9);
    }

    /// Việc lùi giờ rời không bao giờ đổi giờ về và không đẩy lần phục vụ nào ra ngoài cửa sổ.
    #[test]
    fn the_postponement_keeps_return_time_and_windows() {
        let rows = vec![vec![10.0, 0.0, 1.0, 0.0, 0.0, 0.0, 15.0, 0.0, 0.0], vec![20.0, 0.0, 1.0, 0.0, 0.0, 500.0, 600.0, 0.0, 0.0]];
        let state = state_from_rows(rows, f64::INFINITY, 10_000.0);
        let c = state.ctx(VehicleType::Truck);
        let mut trip = Trip::new(vec![0, 1], 0.0);
        assert!(trip.eval(&c));
        assert!((trip.depart_time - 5.0).abs() < 1e-9, "khách 0 đóng lúc 15 nên chỉ lùi được 5");
        assert!((trip.return_time - 520.0).abs() < 1e-9);
    }
}
