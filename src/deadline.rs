//! A2: hạn chót thời gian của một lần họp (chế độ Fixed-Time).
//!
//! Hạn chót được đặt cho luồng hiện tại khi `solve_epoch` bắt đầu và gỡ khi nó kết thúc (`Guard`). Các vòng lặp tốn kém
//! (duyệt ứng viên đơn lẻ và cặp của PAR-SP-R, vòng chèn của sửa chữa, các lượt tìm kiếm cục bộ, vòng chèn xen kẽ của JCAR)
//! gọi `expired(thành_phần)` sau mỗi lần đánh giá một yêu cầu hay một cặp. Khi hết giờ, mỗi thành phần dừng ở một trạng thái
//! hoàn chỉnh: PAR giữ các đơn đã chèn xong, sửa chữa bỏ ứng viên, tìm kiếm cục bộ dừng sau nước đi vừa áp dụng, JCAR trả `None`.
//!
//! Ở chế độ Fixed-Iteration (giới hạn thời gian vô hạn) không có hạn chót: `expired` trả `false` mà không đọc đồng hồ,
//! không rút số ngẫu nhiên và không đổi thứ tự duyệt, nên kết quả tái lập được từng chữ số.

use std::cell::Cell;
use std::time::{Duration, Instant};

thread_local! {
    static DEADLINE: Cell<Option<Instant>> = const { Cell::new(None) };
    static TRIPPED: Cell<Option<&'static str>> = const { Cell::new(None) };
}

/// Gỡ hạn chót khi ra khỏi phạm vi.
pub struct Guard;

impl Drop for Guard {
    fn drop(&mut self) {
        DEADLINE.with(|d| d.set(None));
    }
}

/// Đặt hạn chót `limit_secs` giây kể từ `start` cho luồng hiện tại; vô hạn (hoặc không hợp lệ) thì không đặt.
pub fn start(start: Instant, limit_secs: f64) -> Guard {
    let at = (limit_secs.is_finite() && limit_secs >= 0.0).then(|| start + Duration::from_secs_f64(limit_secs));
    DEADLINE.with(|d| d.set(at));
    TRIPPED.with(|t| t.set(None));
    Guard
}

/// `true` nếu đã quá hạn chót; lần đầu phát hiện thì ghi lại tên thành phần đang chạy.
pub fn expired(component: &'static str) -> bool {
    let Some(at) = DEADLINE.with(|d| d.get()) else { return false };
    if Instant::now() < at {
        return false;
    }
    TRIPPED.with(|t| {
        if t.get().is_none() {
            t.set(Some(component));
        }
    });
    true
}

/// Thành phần đang chạy khi hết giờ trong lần họp hiện tại (nếu có).
pub fn tripped() -> Option<&'static str> {
    TRIPPED.with(|t| t.get())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn infinite_budget_never_expires() {
        let _g = start(Instant::now(), f64::INFINITY);
        assert!(!expired("x"));
        assert_eq!(tripped(), None);
    }

    #[test]
    fn zero_budget_expires_and_records_the_first_component() {
        let _g = start(Instant::now(), 0.0);
        assert!(expired("par"));
        assert!(expired("repair"));
        assert_eq!(tripped(), Some("par"));
    }

    #[test]
    fn guard_clears_the_deadline() {
        {
            let _g = start(Instant::now(), 0.0);
        }
        assert!(!expired("x"));
    }
}
