# RC8 giai đoạn 2: chọn cấu hình ALNS theo fixed-time (MeanRPD nhỏ nhất trong từng ngân sách)

## Ngân sách short (τ = 0.2 s), 12 instance

| Cấu hình | alns_rho | alns_segment | alns_eta | alns_delta | alns_meta | MeanRPD (%) |
|---|---|---|---|---|---|---|
| T1_short | 0.2 | 100 | 0.2 | 100 | 1 | 0.6186 |
| T2_short **(chọn)** | 0.3 | 100 | 0.2 | 100 | 0 | 0.3957 |
| T3_short | 0.3 | 100 | 0.8 | 100 | 1 | 0.5212 |

## Ngân sách std (τ = 1.0 s), 12 instance

| Cấu hình | alns_rho | alns_segment | alns_eta | alns_delta | alns_meta | MeanRPD (%) |
|---|---|---|---|---|---|---|
| T1_std | 0.2 | 100 | 0.2 | 100 | 1 | 0.5226 |
| T2_std | 0.3 | 100 | 0.2 | 100 | 0 | 0.9521 |
| T3_std **(chọn)** | 0.3 | 100 | 0.8 | 100 | 1 | 0.4098 |

