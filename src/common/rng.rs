// Created by Nguyễn Tùng Dương on 24/05/2026.
//! Bộ sinh số ngẫu nhiên MT19937 tự viết, để kết quả tái lập được trên mọi máy và mọi phiên bản thư viện.
//! Mỗi lần chạy dùng seed `1000 + 7919·r` (xem `experiment.rs`). Thứ tự gọi `Rng` là một phần của kết quả:
//! đổi thứ tự rút số là đổi lời giải (mustread/guide.md, mục 8, ý 7).

/// MT19937 tự viết; cùng seed cho cùng một dãy số trên mọi nền tảng.
#[derive(Debug, Clone)]
pub struct Rng {
    state: [u32; 624],
    index: usize,
}

impl Rng {
    /// Khởi tạo trạng thái 624 từ theo thủ tục chuẩn của MT19937.
    pub fn new(seed: u32) -> Self {
        let mut state = [0u32; 624];
        state[0] = seed;
        for i in 1..624 {
            let prev = state[i - 1];
            state[i] = 1812433253u32.wrapping_mul(prev ^ (prev >> 30)).wrapping_add(i as u32);
        }
        Self { state, index: 624 }
    }

    /// Số nguyên 32 bit kế tiếp: trộn lại trạng thái khi đã dùng hết 624 từ, rồi "tempering".
    pub fn next_u32(&mut self) -> u32 {
        if self.index >= 624 {
            self.twist();
        }
        let mut y = self.state[self.index];
        y ^= y >> 11;
        y ^= (y << 7) & 0x9d2c5680;
        y ^= (y << 15) & 0xefc60000;
        y ^= y >> 18;
        self.index += 1;
        y
    }

    /// Sinh lại toàn bộ 624 từ trạng thái (bước "twist" của MT19937).
    fn twist(&mut self) {
        for i in 0..624 {
            let y = (self.state[i] & 0x80000000).wrapping_add(self.state[(i + 1) % 624] & 0x7fffffff);
            let mut next = y >> 1;
            if !y.is_multiple_of(2) {
                next ^= 0x9908b0df;
            }
            self.state[i] = self.state[(i + 397) % 624] ^ next;
        }
        self.index = 0;
    }

    /// Phân phối đều trên `[0, 1)`.
    pub fn uniform(&mut self) -> f64 {
        self.next_u32() as f64 / (u32::MAX as f64 + 1.0)
    }

    /// Phân phối đều trên `0..n` (lấy dư, chấp nhận lệch rất nhỏ); `n ≤ 1` trả `0` và không rút số.
    pub fn randint(&mut self, n: usize) -> usize {
        if n <= 1 {
            0
        } else {
            self.next_u32() as usize % n
        }
    }

    /// Xáo trộn Fisher–Yates tại chỗ.
    pub fn shuffle<T>(&mut self, slice: &mut [T]) {
        for i in (1..slice.len()).rev() {
            slice.swap(i, self.randint(i + 1));
        }
    }
}
