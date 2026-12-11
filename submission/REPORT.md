# Báo cáo Day 25 — SRE cho dịch vụ LLM

**Họ tên** Ngô Duy Khánh · **MSSV** 2A202603870

**Máy đo** Intel Core i7-13620H, 10 lõi vật lý và 16 luồng, Windows 11 Home Single Language build 26300, Python 3.14.7.

## Phần A — SLI, SLO và baseline

**A1.** Availability là số request nhận HTTP 200 chia cho toàn bộ request. SLI độ trễ là p95 TTFT trên các request 200. TTFT đo thời gian chờ token đầu, gồm xếp hàng và các lần gọi trước khi có token đầu. TPOT đo thời gian trung bình giữa các token sau token đầu, phản ánh tốc độ stream. Gateway có thể bắt đầu trả lời nhanh nhưng stream chậm, nên hai chỉ số cần được theo dõi riêng. Good rate tính cả hai điều kiện trên toàn bộ request, gồm HTTP 200 và TTFT ≤ 800 ms. SLO là availability ≥ 99% trong 30 ngày và p95 TTFT ≤ 800 ms.

**A2.** Lọc các dòng có status 200 trong **results/baseline.requests.jsonl**, sắp xếp các giá trị TTFT và lấy phần tử ở chỉ số min(n−1, floor(0,95n)) tính từ 0. Với 137 request thành công, chỉ số là 130 và p95 là **181.8 ms**, khớp **results/baseline.json**. Availability quan sát là 100.00% và p95 TPOT là 8.94 ms. Lượt đo ngắn này kiểm tra baseline trong lab.

**A3.** Cửa sổ 30 ngày có 30 × 24 × 60 = 43.200 phút. Với budget lỗi 1%, ở tải đều budget tương đương **432 phút** gián đoạn hoàn toàn. Với 300 request/phút, tổng lượt là 12.960.000 và budget là **129.600 request lỗi**. Mục tiêu 99% dùng trong phép tính có trong **results/baseline.json**.

## Phần B — Resilience dưới chaos

**B1.** Mỗi ô là tỷ lệ thành công / p95 TTFT (ms) / số lần gọi provider trên mỗi request client. Dấu gạch biểu thị lượt đo không có HTTP 200. Đường dẫn trong bảng tính từ **results/**.

| Thay đổi tích lũy | errors | outage | ratelimit |
|---|---:|---:|---:|
| Starter (before/chaos.json) | 76.81% / 159.5 / 1× | 0.00% / — / 1× | 85.19% / 197.5 / 1× |
| Chọn status retry (chaos-steps/01-status/chaos.json) | 76.81% / 164.9 / 1× | 0.00% / — / 1× | 85.19% / 201.5 / 1× |
| Thêm exponential backoff với full jitter (chaos-steps/02-jitter/chaos.json) | 76.81% / 163.9 / 1× | 0.00% / — / 1× | 85.19% / 209.5 / 1× |
| Thêm circuit breaker (chaos-steps/03-breaker/chaos.json) | 76.81% / 167.5 / 1× | 0.00% / — / 0.13× | 85.19% / 212.7 / 1× |
| Cho phép lần thử thứ hai trên mỗi model (chaos-steps/04-retry/chaos.json) | 91.30% / 186.1 / 1.188× | 0.00% / — / 0.203× | 83.95% / 192.7 / 1× |
| Thêm fallback (chaos-steps/05-fallback/chaos.json) | 100.00% / 174.2 / 1.29× | 100.00% / 93.5 / 1.203× | 85.19% / 178.4 / 1.062× |
| Policy cuối với giới hạn tải (chaos.json) | 100.00% / 166.8 / 1.29× | 100.00% / 90.3 / 1.203× | 85.19% / 209.1 / 1.074× |

Thay đổi status và delay chỉ ảnh hưởng khi có nhiều hơn một lần thử. Các bước trung gian giữ nguyên phần cấu hình chưa được thay đổi, nên breaker ở bước 03–05 dùng ngưỡng starter là 5 lỗi. Hai lượt thử giới hạn số lần gọi trên từng model, còn full jitter phân tán thời điểm retry. Circuit breaker cắt số lần gọi model đang lỗi liên tục. Bản cuối mở sau 6 lỗi liên tiếp, cool-down 2 giây, và chỉ cho một request vào kiểm tra phục hồi. Fallback cung cấp đường phục vụ khi primary hết lượt hoặc breaker mở. Timeout socket 1,5 giây giới hạn thời gian chờ I/O của một call. Với outage, tỷ lệ request thành công qua fallback là 100.00% theo **results/chaos.json**.

**B2.** Retry 500, 502, 503 và 504 vì đây có thể là lỗi provider, lỗi proxy hoặc timeout nhất thời. Retry dùng exponential backoff với full jitter, trần lượt đầu 25 ms và trần chung 200 ms cho phần jitter. Lỗi 400 và 401 cần thay đổi request hoặc thông tin xác thực. Gửi lại làm tăng tải và chi phí mà không sửa được lỗi. Gateway có thể đã gửi prompt tới provider trước timeout. Khi tích hợp thao tác có side effect, cần idempotency key hoặc cơ chế deduplication.

**B3.** Mock provider gửi Retry-After tối thiểu 1 giây khi trả 429. Chờ hết header có thể giúp có token lại, nhưng đã vượt giới hạn TTFT 800 ms trước khi gửi lần thử tiếp theo. Policy bỏ retry cùng model cho 429. Gateway vẫn có thể thử fallback theo flow cố định và hai model dùng chung quota theo key. Lượt cuối thành công 85.19%, p95 TTFT 209.1 ms ở nhóm thành công và khuếch đại 1.074×. Đánh đổi là chấp nhận lỗi quota trong ngắn hạn để tránh tích thêm hàng đợi. Đo p95 trên nhóm 200 cần đi cùng success rate để thấy phần request bị từ chối. Nguồn **results/chaos.json**.

## Phần C — Công bằng giữa tenant và load shedding

**C1.** Mô hình có 6 slot và ước lượng công suất khoảng 14.8 request/s theo phần D. Chọn refill 9 request/s mỗi tenant để một tenant spam tại trạng thái ổn định vẫn chừa công suất cho luồng tương tác khác. Bucket 16 request hấp thụ burst ngắn ở tải hợp lệ và cap 11 inflight giới hạn lượng công việc thực sự đi vào gateway. Đây là giới hạn theo hai khoảng thời gian. Burst kiểm soát tín dụng theo tenant, cap đồng thời bảo vệ toàn bộ hệ thống.

**C2.** Một 503 sớm giải phóng ngân sách chờ của client và giữ tài nguyên cho request đã nhận. Gateway trả 429 cho tenant cạn token và trả 503 nếu có quá nhiều request đang xử lý. Đối chiếu **results/before/fairness.json** và **results/fairness.json**:

| Tenant | Good rate trước | Good rate sau | p95 TTFT trước (ms) | p95 TTFT sau (ms) |
|---|---:|---:|---:|---:|
| shop | 11.11% | 91.67% | 9963.7 | 224.4 |
| noisy | 4.59% | 31.48% | 9937.1 | 395 |

Sau thay đổi, noisy nhận 200 mã 429 và 9 mã 503 trên 305 request. Request được nhận đã ít phải chờ slot hơn. Một kết quả cần theo dõi khi triển khai thật là timeout toàn tuyến, gồm cả thời gian retry của client.

**C3.** Ba replica giữ bucket riêng sẽ cấp một tenant tối đa ba lần refill và burst khi lưu lượng chia đều. Dùng Redis với key theo tenant và Lua để refill, kiểm tra và trừ token nguyên tử trong cùng thao tác. Tính phí theo input token và phần output dự kiến, sau đó đối soát theo token đã dùng. Giám sát Redis, tỷ lệ 429 theo tenant và độ trễ của thao tác admission.

## Phần D — Capacity, đầu gối và định luật Little

**D1.** Theo tiêu chí của harness, bậc đầu tiên có good rate dưới 99% chuyển từ **16** đến **12 request/s**. Các bậc là mức offered danh định của luồng Poisson, nên số request thực tế trên 6 giây có thể lệch. Ở 28 req/s, goodput cuối là **16.17 request/s**, tức **100.0%** đỉnh 16.17 request/s. Xem **results/before/ramp.csv**, **results/ramp.csv** và hai tệp **ramp_meta.json** tương ứng.

| Offered (req/s) | Goodput trước | Goodput sau | p95 TTFT sau (ms) | Good rate sau |
|---:|---:|---:|---:|---:|
| 4 | 3.5 | 3.5 | 163.7 | 100.00% |
| 8 | 6.33 | 6.33 | 209.5 | 100.00% |
| 12 | 11.83 | 11.67 | 407.5 | 98.59% |
| 16 | 13.0 | 16.0 | 432.8 | 91.43% |
| 20 | 5.67 | 15.67 | 452.4 | 81.03% |
| 24 | 6.33 | 15.83 | 469.7 | 65.52% |
| 28 | 3.17 | 16.17 | 473.5 | 54.80% |

**D2.** Dùng trung bình total_ms của các request 200 trong **results/baseline.requests.jsonl** để ước lượng thời gian giữ slot W ≈ 0.406 giây/request. Số này gồm cả một phần độ trễ gateway và hàng đợi ở tải baseline, nên chỉ là xấp xỉ. Với L = λW và L tối đa 6 slot, λ xấp xỉ **14.8 request/s**. Goodput đỉnh đo trong đoạn ramp 6 giây là 16.17 request/s. Một số request hoàn tất sau khi cửa sổ phát tải kết thúc vẫn được tính vào tử số, nên giá trị đỉnh ngắn có thể khác công suất dài hạn.

**D3.** Lấy mức tải cao nhất đo được còn đạt good rate ≥ 99%, **8 req/s**, làm ngân sách tải trên mỗi cặp gateway–provider. Chia đều 60 req/s cần ít nhất **8 cặp** theo phép tính ceil(60/8). Khi dự phòng 20% công suất mỗi cặp, cần **10 cặp**. Đây là ước lượng từ bậc tải rời rạc, nên một lượt rớt gần ngưỡng có thể làm con số thay đổi. Giả định provider có slot và quota độc lập, workload giữ độ dài đầu ra như trong baseline, lưu lượng được cân bằng và quota tenant dùng chung giữa replica. Trước khi triển khai, cần chạy tải dài hơn với traffic thực tế để kiểm lại công suất mỗi cặp.

## Phần E — Cảnh báo, runbook và postmortem

**E1.** Burn rate là tỷ lệ lỗi chia cho budget lỗi 1%. Ở tải đều, phần budget tiêu trong cửa sổ dài là burn rate × độ dài cửa sổ / 43.200 phút. Cả cửa sổ dài lẫn ngắn phải vượt cùng ngưỡng. Cửa sổ dài đòi hỏi tác động đủ bền, cửa sổ ngắn xác nhận sự cố còn xảy ra.

| Rule | Cửa sổ dài / ngắn | Burn rate | Budget ở ngưỡng |
|---|---:|---:|---:|
| page-fast | 60 / 5 phút | 14,4× | 2% |
| page-slow | 360 / 30 phút | 6× | 5% |
| ticket-sustained | 4.320 / 360 phút | 1× | 10% |

Replay cho page ở fast_burn sau 34 phút và slow_burn sau 273 phút. Chronic tạo ticket sau 2200 phút, blip không tạo page và noise_pages = 0. Phần budget thực tế trong replay phụ thuộc lưu lượng từng phút. Nguồn **results/alerts.json**.

**E2. Runbook page-fast**

1. Xác nhận burn rate trên cả hai cửa sổ, số request thực tế và tỷ lệ lỗi theo tenant, model và status. Mở bảng availability, p95 TTFT, số 429/503/504, inflight, số lần thử và tỷ lệ fallback. Trong request log, lọc theo status, reason, tenant và model, rồi dùng correlation_id nối với span để kiểm tra attempts, fallback và ttft_ms.
2. Nếu chỉ primary trả 503/504 và fallback khỏe, xác nhận breaker đang cô lập primary và chuyển tải sang fallback. Theo dõi quota và TTFT của fallback. Nếu amplification tăng, hạ giới hạn retry. Nếu 429 tập trung ở một tenant, siết quota tenant đó. Nếu 503 shed tăng đồng thời với inflight, giảm tải ưu tiên thấp hoặc thêm công suất phục vụ đã được kiểm chứng.
3. Báo nhóm provider khi cả hai model xuống sức, capacity hoặc quota không thể khôi phục qua gateway, hoặc burn rate tiếp tục trên ngưỡng sau giảm thiểu. Gửi thời điểm, phạm vi, mã lỗi, correlation ID mẫu, các thay đổi đã thử và diễn biến burn rate.
4. Khôi phục lưu lượng theo từng bước khi probe ổn định. Đóng sự cố sau khi cửa sổ ngắn và dài đều xuống dưới ngưỡng, tỷ lệ thành công và TTFT hồi phục qua ít nhất một cửa sổ ngắn, và bản ghi tác động cùng action item đã được lưu.

**E3. Postmortem fast_burn**

Trong replay, fast_burn bắt đầu ở phút **7800**, kéo dài **60 phút** với tỷ lệ lỗi thiết kế **25%**. Sự cố tiêu **4.66%** budget khả dụng 30 ngày trong replay. Bộ cảnh báo phát page ở phút **7834** và giai đoạn tiêm lỗi kết thúc ở phút **7860**. Nguồn **results/alerts.json**.

Replay tiêm lỗi tổng hợp, nên chưa thể nhận diện nguyên nhân production từ dữ liệu này. Một giả thuyết điều tra là provider mất slot đột ngột, kéo theo timeout và retry. Cần đối chiếu time series của số slot hoạt động, độ trễ provider và amplification trước khi kết luận. Hai cửa sổ cảnh báo nhận diện suy giảm kéo dài và bỏ qua blip. Khoảng trễ 34 phút cho thấy on-call cần có dữ liệu tín hiệu sớm để chẩn đoán khi đã nhận page.

| Việc cần làm | Chủ sở hữu | Tiêu chí xác nhận |
|---|---|---|
| Thêm dashboard provider theo model và tenant, gồm 429/503/504, TTFT và amplification | Nhóm SRE | Diễn tập tìm đúng phạm vi lỗi từ page và log |
| Diễn tập mất slot, chuyển fallback và phục hồi theo probe | Nhóm Gateway | Giữ goodput trong tải thử, ghi tỷ lệ fallback và thời gian phục hồi |
| Rà lại dung lượng fallback và quota khi nhiều tenant cùng gặp lỗi | Nhóm Provider | Có kết quả thử tải và ngưỡng escalation cập nhật trong runbook |

## Ghi chú dùng AI

Codex hỗ trợ triển khai policy, chọn cấu hình thử nghiệm, chạy harness và soạn báo cáo từ các tệp kết quả trên máy đo. Các kiểm tra đã thực hiện gồm chạy lại toàn bộ bằng lab.py, đối chiếu p95 với request log, kiểm tra các hook bằng đồng hồ mô phỏng và thử đồng thời, rồi chạy labkit để kiểm tra checksum và dấu vân tay của kết quả. Họ tên và MSSV được sinh viên xác nhận.
