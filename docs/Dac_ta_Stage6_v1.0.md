# Đặc tả Stage 6 v1.0 — Phân tích cơ chế tái thiết: chèn tích hợp hay chèn cam kết trước

Ngày 16/12/2026. Áp dụng cho mã nguồn `v1.1-stage6.0`, xây trên bản Stage 5 đã đóng băng (commit `8c5cbde` trên repo sinh viên).

---

## 1. Mục đích và phạm vi

Stage 5 cho thấy ALNS-DAOB tốt hơn CP-HLNS khoảng +1,6 % lợi nhuận (Standard). Lợi thế đến chủ yếu từ việc nhận thêm đơn mới. Tuy nhiên, H-A so sánh hai thuật toán nguyên khối, nên không quy được lợi thế cho thành phần nào.

Stage 6 kiểm định giả thuyết sau:

> Trong bài toán định tuyến động hướng lợi nhuận có cam kết không thể huỷ, việc **tái thiết đồng thời** các cam kết và các đơn mới tùy chọn có thể tạo nhiều cơ hội nhận đơn có lãi hơn so với **khôi phục toàn bộ cam kết trước** rồi mới xét đơn mới.

Stage 6 là **phân tích cơ chế bổ sung, hậu kiểm**, với các ràng buộc sau:
- không chọn lại thuật toán;
- không thay đổi bất kỳ kết luận nào đã đóng băng của Stage 5;
- không thêm toán tử phá huỷ, không thêm heuristic, không hiệu chỉnh lại tham số;
- 6 instance pilot chỉ dùng để kiểm tra kỹ thuật;
- không có quyết định nào được đưa ra dựa trên kết quả 30 instance benchmark.

## 2. Sáu cấu hình

Mỗi bước trong chuỗi đổi **đúng một** thành phần so với bước trước. Riêng bước cuối (V4 → V5) gộp các khác biệt kiến trúc còn lại.

| ID | Phá huỷ | Sửa chữa | Chọn toán tử | JCAR | Mã chạy |
|---|---|---|---|---|---|
| V0 | 6 toán tử ALNS | DAOB gốc: Greedy / Regret-2, chính sách RRP/RIPP/ITSR rút ngẫu nhiên | Thích nghi | Không | `method=alns alns_repair=0` |
| V1 | 6 toán tử ALNS | Chèn **tích hợp**: Greedy / Regret-2, cố định RRP-1, RIPP-1, ITSR-2 | Thích nghi | Không | `alns_repair=1` |
| V2 | 6 toán tử ALNS | Chèn **cam kết trước**: Greedy / Regret-2, cố định RRP-1, RIPP-2, ITSR-2 | Thích nghi | Không | `alns_repair=2` |
| V3 | 6 toán tử ALNS | Greedy / Regret-2 chỉ khôi phục cam kết → **PAR** nhận đơn mới | Thích nghi | Không | `alns_repair=3` |
| V4 | 6 toán tử ALNS | **R1 / R2 / R3** khôi phục cam kết → PAR nhận đơn mới | Thích nghi (3 luật) | Không | `alns_repair=4` |
| V5 | D1 / D2 / D3 | CP-HLNS gốc: R1/R2/R3 → PAR | Leo thang | Có | `method=full` |

**Sáu toán tử phá huỷ của ALNS:** ngẫu nhiên, lợi nhuận thấp nhất, giá thấp nhất, tốn kém nhất, Shaw, tương đồng giá. Mỗi lần gỡ ⌈ρn⌉ yêu cầu.

**Ký hiệu chính sách** (Li et al. 2016):
- RRP-1: được gỡ cả cam kết lẫn đơn mới.
- RIPP-1: cam kết và đơn mới **chung một tập ứng viên** ở mỗi bước chèn.
- RIPP-2: hết cam kết chưa xếp mới xét đơn mới.
- ITSR-2: chỉ chèn đơn mới khi điểm `v_i − ΔC` vượt `ε_P` (có lãi).

### 2.1 Định nghĩa chính xác

**V0.** Đúng ALNS-DAOB của Stage 5 (cấu hình `DAOB_FF_std`). Mỗi vòng rút 3 số ngẫu nhiên để chọn RRP, RIPP, ITSR theo `P2`. Hai toán tử sửa chữa: tham lam và regret-2. Mã mặc định (`alns_repair=0`) cho kết quả **trùng từng bit** với bản đóng băng (Mục 7.1).

**V1 và V2.** Dùng chung **một hàm sửa chữa** (`repair` trong `src/cphlns/alns.rs`). Hai cấu hình chỉ khác nhau ở cách xác định tập ứng viên ở mỗi bước:
- V1 (RIPP-1): mọi cam kết chưa xếp cùng các đơn mới có lãi;
- V2 (RIPP-2): chỉ các cam kết chưa xếp; hết cam kết mới đến đơn mới có lãi.

Điểm xếp hạng (`v_i − ΔC`), luật tham lam / regret-2, luật phá hoà và vị trí chèn hoàn toàn như nhau.

**V3.** Cùng hàm sửa chữa với V2 nhưng **chỉ khôi phục cam kết**: đơn mới không vào tập ứng viên. Sau đó kiểm hạn chót rồi gọi **PAR**, cùng hàm và cùng tham số với CP-HLNS (`n_anc = 8`, `K = 4`). Thứ tự này giống CP-HLNS: hạn chót → PAR → `local_improve`.

**V4.** Khôi phục cam kết bằng R1 (Cheapest), R2 (Regret2) hoặc R3 (MinAlternative), đúng mã `src/cphlns/repair.rs` của CP-HLNS. Luật được chọn bằng bánh xe roulette thích nghi 3 phần tử, cùng cơ chế trọng số với ALNS. Sau đó PAR như V3.

**V5.** Đúng Full CP-HLNS của Stage 5 (cấu hình `FULL_std`):
- phá huỷ D1/D2/D3;
- con trỏ leo thang (d, r);
- JCAR khi bế tắc;
- tham số γ = 0,25, n_JCAR = 27, n_anc = 8, K = 4.

### 2.2 Phần dùng chung cho V0–V4 (không đổi)

Các thành phần sau giữ nguyên ở cả 5 cấu hình V0–V4:
- lời giải khởi đầu (`S^cont` rồi PAR);
- 6 toán tử phá huỷ và chọn toán tử thích nghi (trọng số theo phân đoạn 100 vòng, η = 0,8, điểm 10/5/3/1);
- meta-destroy (δ = 100);
- luật chấp nhận SA và lịch nhiệt theo tiến độ ngân sách;
- tìm kiếm cục bộ chọn lọc cuối phân đoạn (giữ nguyên như ALNS-DAOB, gồm một lượt tham lam ITSR-2 cho đơn mới);
- `local_improve`;
- các điểm kiểm hạn chót;
- checker.

**Luồng số ngẫu nhiên.** V1–V4 vẫn rút đủ 3 số ngẫu nhiên chính sách mỗi vòng như V0, rồi ghi đè chính sách. Nhờ vậy đường mặc định V0 không đổi. Điều này **không** bảo đảm luồng số ngẫu nhiên của các biến thể giống nhau sau khi quỹ đạo tìm kiếm đã phân kỳ. Vì vậy vẫn có hồi quy tự động cho V0, V5 và kiểm thử suy biến cho V1–V3 (Mục 7).

## 3. Thiết kế thực nghiệm

| Hạng mục | Giá trị |
|---|---|
| Instance | 30 instance benchmark Solomon V3 (đã đóng băng ở Stage 5, manifest 48 instance `06cf9edb…`) |
| Seed | 1–10 |
| Ngân sách | Standard, τ = 1,0 s mỗi epoch (fixed-time), 49 epoch |
| Chính sách cam kết | Fully-flexible |
| Tham số ALNS | ρ = 0,3, phân đoạn 100, η = 0,8, δ = 100, meta-destroy bật (đóng băng sau Stage 3) |
| Tham số CP-HLNS | γ = 0,25, n_JCAR = 27, n_anc = 8, K = 4 |
| Số lần chạy | 6 cấu hình × 30 × 10 = **1.800** |
| Khối | (instance, seed): 6 cấu hình chạy liền nhau trên cùng runner, thứ tự xoay vòng xác định trước (`scripts/make_schedule.py`) |
| Phần | 30 phần, mỗi phần một instance (60 lần chạy, khoảng 50 phút máy) |
| Overrun, chạy lại | Như Stage 5: ngưỡng overrun giữ nguyên; mỗi khối chạy lại tối đa một lần, lý do `overrun:` hoặc `ha_tang:`; giữ kết quả gốc |
| Commit | Một commit cho mọi lần chạy và chạy lại; không commit gì giữa lúc ký biên bản và lúc chạy xong |

**Pilot kỹ thuật:** 6 instance pilot × seed 1–2 × 6 cấu hình = 72 lần chạy. Chỉ dùng để kiểm tra workflow, bộ đếm, checker và overrun; không dùng để chọn hay chỉnh bất cứ điều gì. Bảng pilot luôn gắn nhãn "PILOT — KIỂM TRA KỸ THUẬT, KHÔNG PHẢI KẾT QUẢ".

**Đối chiếu Stage 5:** V0 và V5 là hai thuật toán gốc, chạy lại trong cùng khối và trên cùng phần cứng với V1–V4. Đây là điều kiện để so sánh fixed-time công bằng. So V0 của Stage 6 với DAOB_FF_std của Stage 5 chỉ là kiểm tra khả năng tái lập (mô tả); kết quả không cần trùng.

## 4. Số đo chất lượng (Bảng A)

Với mỗi cấu hình, bảng báo cáo các giá trị trung bình trên 30 instance (mỗi instance lấy trung bình 10 seed):
- lợi nhuận;
- doanh thu (tổng giá trị đơn được phục vụ);
- chi phí định tuyến;
- số đơn nhận;
- chênh lệch tương đối so với V0.

## 5. Thống kê (chốt trước khi chạy)

### 5.1 Đơn vị và chênh lệch

- Đơn vị phân tích là trung bình 10 seed của từng instance, nên n = 30.
- Với mỗi cặp (A, B), A là cấu hình gần ALNS-DAOB hơn:
  d_i = (P̄_A,i − P̄_B,i) / P̄_B,i.
- d > 0 nghĩa là A tốt hơn.
- P̄_B,i phải dương ở mọi instance; nếu không thì dừng, như Stage 5.

### 5.2 Kiểm định chính: V1 so với V2

Đây là **một** phép kiểm định, mức 0,05, không hiệu chỉnh đa so sánh:
- **Wilcoxon signed-rank hai phía** trên 30 giá trị d_i (`scipy.stats.wilcoxon`, `zero_method="wilcox"`, scipy 1.14.1).
- **TOST signed-rank** với biên ±0,3 %, gồm hai kiểm định Wilcoxon một phía, mỗi phía mức 0,05:
  - phía dưới: trên d_i + 0,003, H0: θ ≤ −0,3 %, H1: θ > −0,3 %;
  - phía trên: trên d_i − 0,003, H0: θ ≥ +0,3 %, H1: θ < +0,3 %;
  - p_TOST = max(p_dưới, p_trên).
- **Tham số được kiểm định:** kiểm định signed-rank không kiểm định trung bình. Nó kiểm định **trung vị giả** (pseudo-median) θ của phân phối d, tức tâm đối xứng.
- **Ước lượng đi kèm:** Hodges–Lehmann θ̂ (trung vị của n(n+1)/2 = 465 trung bình Walsh), cùng **khoảng tin cậy 90 % chính xác** theo phân phối signed-rank. Khi không có hoà, TOST đạt khi và chỉ khi khoảng tin cậy 90 % nằm trọn trong (−0,3 %; +0,3 %). Quy tắc quyết định là các giá trị p ở trên.

### 5.3 Biên tương đương ±0,3 %

Biên này được chốt **trước** Stage 6. Nó xấp xỉ 1/5 chênh lệch H-A quan sát ở Stage 5 (+1,62 %, Standard). Một khác biệt nhỏ hơn biên này không đủ để giải thích phần lớn ưu thế của ALNS-DAOB.

Biên **không** được diễn giải theo nghĩa mọi khác biệt dưới 0,3 % đều không thể góp phần vào ưu thế tổng thể. Ví dụ, năm bước, mỗi bước dưới 0,3 %, cộng lại vẫn có thể ra khoảng 1,5 %.

### 5.4 Bốn trường hợp kết luận cho cặp chính

| Wilcoxon hai phía (p < 0,05) | TOST (p_TOST < 0,05) | Kết luận |
|---|---|---|
| Có | Không | **Khác biệt có ý nghĩa thống kê; chưa chứng minh được khác biệt có ý nghĩa thực tiễn** (không loại trừ được \|θ\| < 0,3 %) |
| Có | Có | Khác biệt có ý nghĩa thống kê nhưng nằm trong biên tương đương: không đáng kể về thực tiễn |
| Không | Có | Tương đương trong biên ±0,3 % |
| Không | Không | Chưa kết luận được (không bác bỏ được bằng nhau, cũng không chứng minh được tương đương) |

Trường hợp "chưa kết luận được" là một kết quả hợp lệ và sẽ được báo cáo như vậy. Với 30 instance, TOST ở biên ±0,3 % có thể không đủ lực.

### 5.5 Các phép so sánh còn lại

- **Bốn cặp liền kề:** Wilcoxon hai phía, Holm trong họ 4.

| Cặp | Câu hỏi |
|---|---|
| V0 – V1 | DAOB có tốt hơn chính sách cố định RRP-1 / RIPP-1 / ITSR-2 không |
| V2 – V3 | Greedy/Regret hay PAR nhận đơn mới tốt hơn |
| V3 – V4 | Bộ toán tử khôi phục cam kết: Greedy/Regret hay R1/R2/R3. Đây là so sánh ở mức **bộ toán tử** (2 so với 3 luật, R1 chọn chi phí nhỏ nhất, Greedy chọn `v − ΔC` lớn nhất), không quy được cho riêng R3 |
| V4 – V5 | Khác biệt kiến trúc còn lại: bộ phá huỷ, cách chọn toán tử và JCAR **cùng lúc**; không quy được cho riêng thành phần nào |

- Mỗi cặp liền kề cũng báo Hodges–Lehmann và khoảng tin cậy 90 % (mô tả).
- **V0 so với V5:** đối chiếu H-A của Stage 5, chỉ mô tả, không thuộc họ kiểm định.
- **Độ nhạy (phụ lục):** cùng các phép trên, áp lên chênh lệch tuyệt đối.
- **Diễn giải:** chuỗi đánh giá tác động **có điều kiện** theo từng cấu hình. Không diễn giải các chênh lệch là đóng góp độc lập, phổ quát của từng thành phần, vì các thành phần có thể tương tác.

## 6. Bộ đếm cơ chế (Bảng B)

Bộ đếm chỉ đọc trạng thái: không rút số ngẫu nhiên, không đổi thứ tự duyệt ứng viên. Chúng chỉ đếm ở vòng phá huỷ–sửa chữa thường, không đếm JCAR, nhánh rc8 hay tìm kiếm cục bộ chọn lọc.

| Trường mới (`summary`) | Định nghĩa |
|---|---|
| `s6_reconstructions` | Số lần tái thiết thành công: mọi cam kết bị gỡ đã được khôi phục. Ở V3, V4, V5 tính sau bước PAR, nên ứng viên bị bỏ vì hết giờ trước PAR không được tính |
| `s6_new_admitted` | Tổng số đơn mới được xếp thêm trong các lần tái thiết thành công: \|U^new\| ngay sau phá huỷ trừ \|U^new\| ngay sau tái thiết (trước `local_improve`) |
| `s6_new_before_com` | Số lần sửa chữa chèn một đơn mới **khi vẫn còn cam kết chưa khôi phục**. Đây là dấu hiệu trực tiếp cho thấy chèn tích hợp thực sự diễn ra. Chỉ có thể khác 0 khi RIPP-1 (V0, V1); bằng 0 ở V2–V5 theo thiết kế, và được kiểm ở nghiệm thu |
| `s6_reconstruct_seconds` | Thời gian trong sửa chữa (cộng PAR ở V3, V4, V5), mọi lần gọi kể cả thất bại |
| `s6_rule_calls` | V4: số lần gọi R1, R2, R3 |

Bảng B tính cho từng cấu hình bằng cách lấy tỉ số trên mỗi lần chạy rồi lấy trung bình:

| Cột | Cách tính |
|---|---|
| Gỡ / lần tái thiết | `nb_removed / repair_attempts` |
| Tái thiết thành công | `s6_reconstructions / repair_attempts` |
| Đơn mới / lần thành công | `s6_new_admitted / s6_reconstructions` |
| Chèn đơn mới trước cam kết / lần | `s6_new_before_com / repair_attempts` |
| Best mới / vòng | `new_best_candidates / search_iterations` (V5 tính cả vòng JCAR) |
| Vòng / epoch | `iterations / epochs` |
| Thời gian tái thiết | ms mỗi lần gọi |

**Kế toán kiểm ở nghiệm thu** (`stage6.row_errors`):
- ALNS: `s6_reconstructions = repair_attempts − repair_infeasible − repair_timeout − candidate_timeout`;
- CP-HLNS: giá trị đó nằm giữa hai cận, vì `candidate_timeout` còn tính cả ứng viên JCAR;
- thiếu trường, hoặc trường sai định dạng, là lỗi, không coi là 0.

## 7. Kiểm thử và nghiệm thu kỹ thuật (trước biên bản đóng băng)

### 7.1 Hồi quy với bản đóng băng (`scripts/stage6_regress.py`)

- **Lưới:** 6 instance pilot × seed 1, 2, 3 × V0 (ALNS-DAOB, `DAOB_FF_std`) và V5 (CP-HLNS, `FULL_std`), fixed-iteration 300 vòng/epoch; tổng 36 cặp lần chạy. 300 vòng đủ để có phân đoạn, meta-destroy và JCAR.
- **Yêu cầu:** toàn bộ tệp lời giải (kế hoạch công bố từng epoch, kế hoạch cuối, mọi bộ đếm) **trùng từng bit**, chỉ trừ:
  - các trường thời gian đồng hồ;
  - các trường mới của Stage 6.

  Bản Stage 6 không được thiếu trường nào của bản đóng băng.
- **Không** yêu cầu trùng từng bit ở fixed-time, vì số vòng phụ thuộc tốc độ máy.
- **Trên GitHub:** workflow `stage6 / check` dịch lại bản Stage 5 từ commit đóng băng (phải ra đúng SHA-256 `6fdfa2ff…`), rồi so với bản Stage 6, cùng rustc 1.100.1.

### 7.2 Kiểm thử suy biến (`src/cphlns/alns.rs`, test `s6_t1_*`, `s6_t2_*`)

Hai kiểm thử chạy trực tiếp trên **cùng trạng thái sau phá huỷ** và **cùng bộ sinh số ngẫu nhiên** (nhân bản). Kết quả phải trùng từng bit: điểm dừng, mốc giờ của mọi chuyến, tập chưa xếp, nhãn nhận, chi phí, và 5 số tiếp theo của bộ sinh.

Phạm vi kiểm: trạng thái đầu vào **thật** của mọi epoch trên hai instance pilot (C101, RC201), cả 6 toán tử phá huỷ, cả 2 toán tử sửa chữa, 3 seed.

- **T1, V1 = V2:** tập ứng viên không có cam kết chưa xếp, vì phá huỷ chỉ gỡ đơn mới. Tiền điều kiện được khẳng định trong test.
- **T2, V2 = V3:** tập ứng viên **không có yêu cầu tùy chọn nào, kể cả đơn mới đang nhận tạm vừa bị gỡ**. Cách dựng:
  - mọi đơn mới chưa xếp được đánh dấu bị từ chối trước khi phá huỷ;
  - phá huỷ chỉ gỡ cam kết;
  - test khẳng định `U^new` rỗng sau phá huỷ.
- **Đối chứng**, để T1 và T2 không đúng một cách hiển nhiên:
  - khi còn cam kết chưa xếp, V1 phải khác V2 ở ít nhất một trường hợp, và có lần chèn đơn mới trước cam kết;
  - ở V3, bước sửa chữa không nhận đơn mới nào (chỉ PAR nhận).
- **Ngưỡng tối thiểu:** mỗi kiểm thử phải có ít nhất 200 trường hợp, không thì báo lỗi.

Kiểm thử Rust khác:
- mã chế độ;
- ghi đè chính sách cho từng chế độ;
- cả 5 chế độ cho lời giải hợp lệ, đủ cam kết và tất định;
- bộ đếm chính sách đúng cấu hình cố định;
- V2–V4 không bao giờ chèn đơn mới trước cam kết;
- V4 gọi cả R1, R2, R3;
- kế toán bộ đếm của CP-HLNS.

Kiểm thử script (`scripts/test_stage6.py`):
- V0, V5 trùng cấu hình Stage 5;
- tham số đóng băng;
- số lần chạy và khối;
- kịch bản trùng bộ chuẩn;
- phát hiện đột biến kịch bản;
- từ chối khi chưa ghim;
- lệnh ghim;
- kiểm dòng kết quả;
- bộ so sánh hồi quy;
- thống kê (phân phối signed-rank chính xác, Hodges–Lehmann, khoảng tin cậy, TOST khớp khoảng tin cậy 90 %, bốn trường hợp, Holm);
- bảng báo cáo.

### 7.3 Đo overhead (`scripts/stage6_overhead.py`)

**Phần A — tiêu chí nghiệm thu:**
- **Lưới:** fixed-iteration 300 vòng/epoch, 6 pilot × V0 và V5 × seed 1 × 5 lần lặp.
- **Cách chạy:** mỗi lần chạy **cả hai bản dịch trên cùng runner, cùng seed**, thứ tự xen kẽ ABBA (lần lặp lẻ chạy bản đóng băng trước, lần chẵn chạy bản Stage 6 trước).
- **Thời gian:** tổng `search_seconds`.
- **Overhead:** tổng thời gian Stage 6 / tổng thời gian đóng băng − 1, tính riêng cho từng thuật toán; báo kèm trung vị và tứ phân vị của từng cặp.
- **Đạt khi:** overhead ≤ **2 %** ở **cả** V0 và V5.

**Phần B — chỉ báo cáo:** fixed-time τ = 1,0 s, 6 pilot × V0, V5, số vòng mỗi epoch thực hiện được của từng bản.

**Nếu vượt 2 %:** chỉ được tối ưu hoặc tắt bớt mã bộ đếm, không động vào thuật toán. Sau đó đo lại và ghi vào biên bản đóng băng.

**Phép đo chính thức:** chạy trên runner GitHub (`stage6 / check`), không dùng máy cá nhân.

## 8. Quy trình

1. **Commit mã Stage 6** lên repo sinh viên. rc8-tests chạy tự động và phải xanh.
2. **`stage6 / check`** (một lần bấm), gồm: kiểm thử đầy đủ; T1, T2 có in số trường hợp; hồi quy 36/36 trùng từng bit; overhead ≤ 2 %; SHA-256 bản dịch Stage 6. Workflow tạo artifact `stage6-ghim`: `scripts/stage6.py` đã ghim SHA, cùng hai bộ kịch bản sinh lại.
3. **Commit bản ghim** (`[skip ci]`). Commit này chỉ đổi một dòng `STAGE6_VRP` và các tệp kịch bản, không đổi `src/`, nên bản dịch không đổi; preflight kiểm lại điều này.
4. **`stage6 / run`, mode = pilot** (72 lần chạy), rồi **`stage6 / report`, mode = pilot**. Đây chỉ là kiểm tra kỹ thuật.
5. **Biên bản đóng băng Stage 6:** ký trên commit ở bước 3, ghi SHA-256 bản dịch, kết quả bước 2 và bước 4.
6. **`stage6 / run`, mode = production** (1.800 lần chạy; có thể chia thành 1-15 và 16-30). Sau đó **`stage6 / report`, mode = production**.

Chưa ghim SHA-256 thì mọi kịch bản có `expect_vrp_sha256 = "CHUA_GHIM"`, và bộ chạy, preflight, nghiệm thu đều từ chối.

## 9. Thay đổi mã so với Stage 5

| Tệp | Thay đổi |
|---|---|
| `src/config.rs` | Thêm `AlnsRepairMode` (V0–V4) và trường `AlnsParams::repair_mode`, mặc định `Daob` |
| `src/main.rs` | Tham số dòng lệnh `alns_repair=0…4` (từ chối khi dùng với `method≠alns` hoặc `alns_branch≠0`); in thêm `alns_repair`, `alns_repair_label` và năm trường `s6_*` |
| `src/cphlns/alns.rs` | `Policies::for_mode` (ghi đè chính sách sau khi đã rút đủ 3 số); cờ `admit_new` trong hàm sửa chữa dùng chung; `repair_step` (V4 gọi `repair::repair` của CP-HLNS); `admit_after_repair` (PAR cho V3, V4); bánh xe sửa chữa 2 hoặc 3 phần tử; bộ đếm `s6_*`; hook kiểm thử (chỉ có trong bản build test); kiểm thử Stage 6 |
| `src/cphlns/mod.rs` | Năm trường `s6_*` trong `EpochStats`; bộ đếm tái thiết của CP-HLNS (chỉ đọc); kiểm thử kế toán |
| `scripts/stage6.py` | Sinh và kiểm kịch bản, ghim bản dịch, kiểm dòng kết quả |
| `scripts/stage6_regress.py`, `scripts/stage6_overhead.py`, `scripts/stage6_report.py`, `scripts/test_stage6.py` | Mới |
| `scripts/run_scenario.py`, `scripts/verify_results.py` | Thêm khoá `alns_repair` và hook `stage6_mode` (không đổi hành vi với kịch bản Stage 5) |
| `.github/workflows/stage6.yml`, `Makefile` | Mới / thêm `test_stage6.py` |
| `scenarios/stage6/`, `scenarios/stage6_pilot/` | Kịch bản sinh tự động (chưa ghim cho tới bước 3) |

**Không đổi:**
- checker `scripts/check_solution.py` (SHA `b332aca6…`);
- dữ liệu;
- tham số;
- 6 toán tử phá huỷ;
- R1/R2/R3;
- PAR;
- JCAR;
- luật SA;
- toàn bộ kịch bản và kết quả Stage 5.

## 10. Cam kết

- Không bổ sung biến thể, toán tử phá huỷ hay heuristic; không hiệu chỉnh tham số.
- Không dùng kết quả benchmark để thay đổi thuật toán, cấu hình, thống kê hay cách diễn giải đã chốt trong đặc tả này.
- Stage 6 chỉ phục vụ phân tích cơ chế tìm kiếm. Mọi kết luận Stage 5 giữ nguyên.
- Mọi lần chạy và chạy lại dùng cùng một commit; không commit gì từ lúc ký biên bản đóng băng đến lúc Stage 6 chạy xong.
