# ALNS-DAOB-inspired trong rc7.1: đặc tả theo mã đã cài đặt

Tài liệu mô tả đúng thuật toán đang có trong `src/cphlns/alns.rs` (rc7.1), các điểm khác với Li et al. (2016) và với bản đặc tả đề xuất
1.0 của đồng nghiệp. Mọi số liệu trong tài liệu này chỉ từ 12 instance calibration.

## 1. Vai trò và điều kiện so sánh công bằng

ALNS-DAOB-inspired là baseline thích nghi từ Li et al. (2016), *EJOR* 252:27–38 (và Santos et al. 2026, vốn dùng lại khung chính
sách của Li). Không phải bản tái hiện nguyên văn. Ánh xạ: yêu cầu *reserved* = cam kết Flexible; yêu cầu *selective* = đơn mới của
epoch. Dùng chung với CP-HLNS:

- lời giải khởi đầu mỗi epoch: `S^cont` rồi PAR (như dòng 1 của Algorithm 5);
- đánh giá vị trí chèn (`feasible_positions`), quy tắc khoá phần đã thực thi, chính sách cam kết (mọi vị trí đều qua
  `vehicle_allowed`; ứng viên còn bị kiểm `validate_commitment_policy` trước khi xét chấp nhận);
- `local_improve` (relocate, swap, merge; tối đa 3 lượt) trên mọi ứng viên;
- lợi nhuận gia tăng `P_h`, nhiệt độ đầu `θ_0`, luật chấp nhận SA và lịch nhiệt `θ = θ_0 · 0,01^p` theo tiến độ ngân sách `p`
  (số vòng hoặc thời gian);
- ngân sách mỗi lần họp (N vòng, hoặc thời gian thực ở fixed-time), checker độc lập.

ALNS không gọi JCAR, không có forward checking, quay lui hay veto (kiểm thử `epoch_is_valid_deterministic_and_never_calls_jcar`).

## 2. Một vòng lặp

1. Đầu mỗi phân đoạn (mỗi `n_iters` vòng, trừ phân đoạn đầu): cập nhật trọng số toán tử theo công thức (18), đặt lại điểm và số lần
   gọi, chạy tìm kiếm cục bộ chọn lọc trên lời giải hiện tại, tính `P2` = tiến độ ngân sách lúc đó.
2. Rút độc lập ba chính sách: mỗi nhóm lấy mã 2 với xác suất `P2`, mã 1 với `1 − P2`.
3. Tập gỡ được theo RRP. RRP2 rỗng (không đơn mới nào đang được xếp) thì dùng RRP1 và ghi `alns_rrp_fallback`; cả hai rỗng thì dừng
   epoch (như `q̂(S) = 0` của CP-HLNS).
4. Cỡ gỡ `⌈ρ · n⌉`, `n` = số yêu cầu trong tập gỡ được. Chọn một toán tử phá huỷ bằng roulette; nếu meta-destroy đang bật và đã `δ`
   vòng liên tiếp không cải thiện `S^best` thì meta-destroy: thêm toán tử thứ hai, mỗi toán tử gỡ `⌈ρ · n⌉` yêu cầu. rc7.1: toán tử thứ
   hai chỉ được gọi khi còn yêu cầu để gỡ (toán tử thứ nhất gỡ hết thì sang sửa chữa ngay, không đếm lần gọi); hai toán tử không gỡ
   trùng; phá huỷ thực sự thất bại (hoặc hết giờ) thì dừng, lời giải hiện tại không đổi. Kiểm hạn chót giữa các lần gỡ.
5. Chọn một toán tử sửa chữa bằng roulette (chỉ khi phá huỷ thành công); sửa chữa theo RIPP và ITSR, kiểm hạn chót giữa các lần đánh
   giá ứng viên. Còn cam kết không xếp được thì ứng viên không khả thi, bị loại (`repair_infeasible`); hết giờ thì bỏ ứng viên
   (`repair_timeout`, không tính là không khả thi). Hết ngân sách ngay sau sửa chữa thì không bắt đầu bước hoàn thiện
   (`candidate_timeout`); cũng không bắt đầu vòng mới sau tìm kiếm cục bộ chọn lọc nếu đã hết giờ.
6. Ứng viên khả thi: `local_improve`, kiểm chính sách cam kết, xét chấp nhận SA, cập nhật `S^best` khi cải thiện chặt quá `ε_P`.
7. Cộng điểm cho toán tử phá huỷ (cả hai nếu meta-destroy) và toán tử sửa chữa: 10 nếu tạo `S^best` mới; 5 nếu cải thiện lời giải
   hiện tại và chưa gặp; 3 nếu cải thiện nhưng đã gặp; 1 nếu kém hơn nhưng được SA nhận và chưa gặp; 0 trường hợp còn lại. "Đã gặp"
   nhận diện theo `P_h` làm tròn 10⁻³.
8. Hạ nhiệt theo tiến độ ngân sách.

Trọng số và điểm khởi tạo lại ở mỗi epoch. Hết ngân sách thì trả `S^best`; hết hạn giữa chừng sửa chữa thì huỷ ứng viên đó.

## 3. Toán tử

**Phá huỷ** (Li, mục 4.4.1). Bốn toán tử xếp hạng chọn ngẫu nhiên hoá chỉ số `⌊u^p · |L|⌋` theo Ropke & Pisinger (2006):

| Toán tử | Cách chọn | `p` |
|---|---|---|
| Ngẫu nhiên | rút đều không hoàn lại | — |
| Lợi nhuận thấp nhất | xếp tăng dần theo `v_i − tiết kiệm khi gỡ i`, xếp lại sau mỗi lần gỡ | 3 |
| Giá thấp nhất | xếp tăng dần theo `v_i` | 3 |
| Tốn kém nhất | xếp giảm dần theo chi phí tiết kiệm khi gỡ, xếp lại sau mỗi lần gỡ | 3 |
| Shaw | hạt giống ngẫu nhiên; mỗi bước lấy một yêu cầu đã gỡ làm mốc, xếp phần còn lại theo độ không tương đồng `ρ` của CP-HLNS | 6 |
| Tương đồng giá | hạt giống ngẫu nhiên; xếp theo `|v_r − v_i|` tới hạt giống (Algorithm 4 của Li) | 6 |

**Sửa chữa** (Li, mục 4.4.2). Điểm của yêu cầu `i` tại vị trí `p`: `g(i, p) = v_i − ΔC(i, p)`. Với cam kết, `v_i` chỉ là điểm xếp
hạng, không phải doanh thu mới. Mỗi bước tính lại ứng viên, chèn yêu cầu được chọn vào vị trí có `ΔC` nhỏ nhất:

- tham lam: `g` tốt nhất lớn nhất;
- regret-2: chênh lệch giữa `g` tốt nhất trên xe tốt nhất và trên xe tốt nhì lớn nhất (chỉ còn một xe: vô cùng); hoà thì `g` lớn
  hơn, rồi mã nhỏ.

Chèn mọi yêu cầu chưa xếp (không chỉ yêu cầu vừa gỡ) chừng nào còn chèn được.

**Chính sách DAOB** (Li, mục 4.3):

| | Mã 1 (đa dạng hoá) | Mã 2 (tăng cường) |
|---|---|---|
| RRP | gỡ cả cam kết và đơn mới | chỉ gỡ đơn mới |
| RIPP | cam kết và đơn mới chung tập ứng viên và tiêu chí | chèn hết cam kết rồi mới xét đơn mới |
| ITSR | đơn mới có vị trí khả thi là được chèn, kể cả lỗ | đơn mới chỉ được chèn khi `g` tốt nhất `> ε_P` |

Cam kết không chịu ngưỡng ITSR.

**Tìm kiếm cục bộ chọn lọc cuối phân đoạn** (Li, mục 4.6, hai nước "selective request removal / insertion"): lặp gỡ đơn mới có lợi
nhuận biên âm nhất cho tới khi hết; chèn tham lam các đơn mới có lãi (RIPP2, ITSR2); rồi `local_improve`.

## 4. Tham số

| Tham số | Mặc định (Li, Bảng 3, cỡ vừa) | Lưới hiệu chỉnh rc7 |
|---|---|---|
| `ρ` tỉ lệ gỡ | 0,2 | 0,1; 0,2; 0,3 |
| `η` hệ số phản ứng | 0,8 | 0,2; 0,8 |
| `n_iters` vòng mỗi phân đoạn | 100 | cố định 100 |
| meta-destroy | bật, `δ` = 100 | tắt; bật với `δ` = 100 (công tắc `alns_meta`, đúng cả ở fixed-time) |
| điểm `ϱ1..ϱ4` | 10, 5, 3, 1 | cố định |

Hiệu chỉnh: 12 cấu hình × 12 instance calibration × 5 seed (720 lần chạy), N = 1 000. Lý do thêm công tắc meta-destroy: Li đặt
`δ = 100` cho khoảng 10⁶ vòng mỗi lần chạy; với 1 000 vòng mỗi lần họp, thử nghiệm rc7 cho thấy meta-destroy được kích hoạt ở khoảng
84% số vòng, cỡ phá huỷ thực tế gần gấp đôi `ρ` (rc7.1 ghi trực tiếp số yêu cầu gỡ được / bị gỡ, tách cam kết và đơn mới).
`select_alns.py` ghi cả ba cấu hình tốt nhất để kiểm tra thêm theo fixed-time trước khi đóng băng. Chọn bằng `scripts/select_alns.py`: MeanRPD nhỏ
nhất (tham chiếu = cấu hình tốt nhất của lưới ở mỗi instance), hoà thì cấu hình đứng trước. Quy tắc định trước, không chỉnh theo kết
quả.

## 5. Khác với Li et al. (2016)

| # | Li et al. (2016) | rc7 | Lý do |
|---|---|---|---|
| 1 | Nhiều lần chạy, mỗi lần khởi tạo bằng SIH với một trong ba chính sách | Một lần chạy mỗi epoch, khởi tạo `S^cont` + PAR | Cùng khởi tạo với CP-HLNS |
| 2 | SA: `T_beg` theo `τ` (lời giải kém 30%), nhân hệ số `θ` mỗi vòng | `θ_0` và lịch nhiệt của CP-HLNS | Cùng SA với CP-HLNS |
| 3 | Tìm kiếm cục bộ cuối phân đoạn, 6 loại nước, chọn ngẫu nhiên 3 loại, best-improvement | `local_improve` trên mọi ứng viên (như CP-HLNS) cộng hai nước chọn lọc cuối phân đoạn | Cùng tìm kiếm cục bộ với CP-HLNS; giữ hai nước chọn lọc của Li |
| 4 | `n` = số yêu cầu của lời giải | `n` = số yêu cầu gỡ được theo RRP | Bài toán động: chỉ phần chưa thực thi gỡ được |
| 5 | Chỉ số ngẫu nhiên hoá `(rU)^{100ρ}·|L|` | `u^p·|L|`, `p = 3` / `6` (Ropke & Pisinger) | Li ghi dùng cách của Ropke & Pisinger cho Shaw; dùng thống nhất |
| 6 | Shaw theo khoảng cách hai nút, thời gian, tải | Độ không tương đồng `ρ` của CP-HLNS | Yêu cầu một nút; dùng chung độ đo với CP-HLNS |
| 7 | `P2 = seg / nsegs` (phân đoạn đầu `1/nsegs`) | `P2` = tiến độ ngân sách đầu phân đoạn (phân đoạn đầu 0) | Dùng được cả fixed-time |
| 8 | Không nói rõ rút chính sách theo vòng hay theo phân đoạn | Rút độc lập ba nhóm ở mỗi vòng | Theo bản đặc tả của đồng nghiệp |
| 9 | Lời giải không khả thi (thiếu reserved) có thể sinh ra | Ứng viên thiếu cam kết bị loại | Cam kết không bao giờ được bỏ |
| 10 | Chèn cặp nút lấy–giao | Chèn một nút | Bài toán lấy hàng về kho |
| 11 | Trọng số giữ qua cả lần chạy | Khởi tạo lại mỗi epoch | Mỗi epoch là một bài toán con mới |

## 6. Khác với bản đặc tả đề xuất 1.0 của đồng nghiệp

| Nội dung | Đặc tả 1.0 | rc7 |
|---|---|---|
| Toán tử phá huỷ | D1 Random, D2 Worst, D3 Related, D4 Operation | Sáu toán tử của Li (không có D4 Operation) |
| Toán tử sửa chữa | R1 Greedy, R2 Regret-2, R3 Min-alternative | Hai toán tử của Li (không có R3) |
| PAR sau sửa chữa | Có | Không: sửa chữa tự xử lý đơn mới theo ITSR, cộng tìm kiếm chọn lọc cuối phân đoạn (như Li) |
| Phân đoạn | `L = 5` mỗi epoch, `p2 = (ℓ − 1)/(L − 1)` | 100 vòng mỗi phân đoạn (10 phân đoạn khi N = 1 000), `P2` = tiến độ |
| Điểm thưởng | 8, 4, 1, 0 | 10, 5, 3, 1 (có phân biệt lời giải đã gặp, như Li) |
| Cận dưới trọng số | `10⁻⁶` | Không cần: trọng số chỉ đổi khi điểm dương |
| Lưới hiệu chỉnh | `γ ∈ {0,15; 0,25; 0,35}`, `η ∈ {0,1; 0,2}` | `ρ ∈ {0,1; 0,2; 0,3}`, `η ∈ {0,2; 0,8}` |
| Vị trí mã | `src/alns/` | `src/cphlns/alns.rs` (dùng chung SA, tìm kiếm cục bộ, hạn chót) |
| RRP2 rỗng, cả hai rỗng | chuyển RRP1, dừng epoch | như đặc tả |

Thêm D4, R3 hay PAR sau sửa chữa đều làm được nếu muốn; bản hiện tại bám theo Li.

## 7. Bộ đếm ghi trong kết quả

- Vòng lặp và ứng viên (chung với CP-HLNS): `iterations`, `search_iterations` (vòng thực sự phá huỷ–sửa chữa), `destroy_attempts`,
  `destroy_failures`, `destroy_timeout`, `repair_attempts`, `repair_infeasible`, `repair_timeout`, `candidate_timeout`,
  `feasible_candidates`, `accepted_candidates`, `new_best_candidates`, `policy_violations`. Ràng buộc kiểm thử: mọi vòng đều được giải
  thích (`repair_attempts = feasible + repair_infeasible + repair_timeout + candidate_timeout + policy_violations`).
- Kích thước lân cận (chung): `nb_removable`, `nb_removed`, `nb_removed_commit`, `nb_removed_new`.
- Riêng ALNS: `alns_meta_destroy` (kích hoạt), `alns_meta_two_ops` (thực sự dùng hai toán tử), `alns_destroy_calls` (6),
  `alns_repair_calls` (2), `alns_rrp1`, `alns_ripp1`, `alns_itsr1` (số vòng rút mã 1), `alns_rrp1_effective` (RRP1 thực dùng, kể cả
  chuyển từ RRP2 rỗng), `alns_rrp_fallback`, `alns_segments`.
- Thời gian: `init_seconds` (độ tương đồng + PAR khởi tạo), thời gian từng lần họp của solver, `sim_seconds` (cả lần họp của bộ mô
  phỏng), mức vượt ngân sách. Ở fixed-time, ngân sách solver gồm khởi tạo và tìm kiếm; checker không tính.

## 8. Kiểm thử

`src/cphlns/alns.rs`, mô-đun `tests`: đủ 8 tổ hợp RRP/RIPP/ITSR × 6 toán tử phá huỷ × 2 sửa chữa (không mất cam kết, RRP2 không gỡ cam
kết, ITSR2 không xếp đơn lỗ, ITSR1 xếp mọi đơn khả thi); sửa chữa thất bại khi cam kết hết chỗ; công thức (18); roulette; lời giải
hoàn chỉnh, khả thi, tất định theo seed, đúng N vòng, không gọi JCAR, dùng đủ sáu toán tử phá huỷ; Vehicle-fixed; hạn chót. rc7.1:
meta-destroy khi chỉ một yêu cầu gỡ được (toán tử thứ hai bỏ qua, không phá huỷ thất bại, vẫn sinh ứng viên); hai toán tử không gỡ
trùng; phá huỷ và sửa chữa dừng ở hạn chót; bộ đếm giải thích mọi vòng (có và không meta-destroy).
