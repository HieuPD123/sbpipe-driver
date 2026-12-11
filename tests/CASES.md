# Các ca kiểm thử `sbpipe`

Chạy trong Ubuntu VM x86-64, kernel Linux `7.0.*`, ít nhất hai CPU. Trừ khi ghi khác, các ca dùng module đúng với `capacity=256`, FIFO ban đầu rỗng và không có tiến trình ngoài bộ test mở thiết bị.

| Mã | Yêu cầu của đề | Điều kiện và các bước | Tiêu chí đạt |
|---|---|---|---|
| BUILD | Biên dịch không cảnh báo | Dọn kết quả build, build C với `-Werror` và hai module với `W=1`. | Cả hai build thành công, log module không có `warning:`. |
| B00 | Major động, hai node tự tạo, tham số dung lượng | Nạp với 63, sau đó nạp mặc định và đối chiếu số thiết bị trong `/dev` và sysfs. Gỡ module. | 63 bị từ chối bằng `EINVAL`. Mặc định là 4096, hai node ký tự cùng major, minor 0 và 1; cả hai biến mất khi gỡ. |
| B01 | Đọc FIFO, lấy tối đa số yêu cầu, ghi phần có thể, stream | Thử `lseek` và I/O 0 byte. Ghi 249 byte, lấy 13, ghi yêu cầu 65 byte và đọc vượt dung lượng. | `ESPIPE`, I/O rỗng trả 0, ghi ngắn 20 byte, đọc 256 byte đúng thứ tự xuyên điểm quấn. |
| B02 | Thiết bị có trạng thái riêng | Làm đầy thiết bị 0. Mở writer trên thiết bị 1 rồi đọc, đóng, mở lại và gửi một byte. | Thiết bị 1 ban đầu `EAGAIN`, sau đó EOF khi đóng writer riêng, rồi vẫn đọc/ghi được. Dữ liệu thiết bị 0 còn đúng. |
| B03 | FIFO rỗng còn writer thì chờ, hết writer thì EOF | Mở hai writer, một writer có thêm fd từ `dup()`. Chặn reader, đóng lần lượt rồi mở writer mới, ghi và đóng. | Reader chỉ trả 0 khi fd của writer cuối đóng. Dữ liệu còn lại được đọc trước EOF. |
| B04 | Reader chặn rồi được writer đánh thức; không giữ khóa cản trở writer | Xác nhận reader ngủ trong `read()` bằng `/proc`, sau đó cho thread khác ghi một byte. | Writer hoàn thành trong 2 giây và reader nhận đúng byte. Timeout sẽ ngắt reader để dọn ca thử. |
| B05 | Writer chặn khi đầy; ghi ≤64 byte nguyên khối; ghi lớn một phần | Làm đầy vòng. Với ghi 64 byte, giải phóng lần lượt 63 và 1 byte. Lặp với ghi 65 byte và giải phóng 1 byte. | Ghi 64 byte tiếp tục chờ sau lần giải phóng đầu. Sau lần thứ hai, 64 byte xuất hiện liền nhau ở cuối. Ghi 65 byte trả 1 khi còn đúng 1 ô. |
| B06 | `O_NONBLOCK` | Đọc FIFO rỗng với và không có writer. Ghi khi đầy rồi giải phóng 63 byte. | Đọc rỗng có writer và ghi đầy trả `EAGAIN`. Còn 63 byte thì ghi 64 trả `EAGAIN`, ghi 65 trả 63. Đọc rỗng hết writer trả 0. |
| B07 | Tín hiệu ngắt lời gọi đang chờ | Xác nhận `read` và `write` thực sự ngủ, lần lượt gửi `SIGUSR1` với handler không có `SA_RESTART`. | Hai lời gọi trả `EINTR` ở userspace, tương ứng `-ERESTARTSYS` trong kernel. |
| B08 | `EFAULT` không đổi FIFO | Ghi mẫu, thử đọc/ghi bằng vùng `PROT_NONE` và bằng vùng vắt qua trang hợp lệ và trang `PROT_NONE`. | Cả bốn lời gọi lỗi trả `EFAULT`; mẫu gốc còn nguyên và sau khi đọc mẫu, FIFO rỗng. |
| B09 | `poll()` và đánh thức poller | Thử FIFO rỗng, đầy và còn một byte trống; chặn poller đợi dữ liệu rồi chặn poller đợi chỗ trống. | Mask lần lượt là `POLLOUT`, `POLLIN`, cả hai. Mỗi poller thức khi điều kiện của mình xuất hiện. |
| B10 | Từ chối gỡ khi còn mở; dọn tài nguyên khi gỡ | Giữ fd mở, thử `rmmod`, rồi đóng fd và gỡ lại. | Lần đầu báo module đang được dùng. Lần sau thành công và không còn module, node, class hay mục đăng ký major. |
| B11 | Luồng dùng chung giữa nhiều tiến trình | Tiến trình con tự mở device và gửi `xy`; tiến trình cha đọc. | Cha nhận đúng `xy` và sau đó EOF khi cả hai tiến trình đã đóng writer. |
| S01 | Không mất, lặp, trộn dữ liệu; stress ít nhất 4 writer và 4 reader trong 60 giây | Bắt đầu đồng thời 8 thread. Writer ghi bản ghi 64 byte với mã, số thứ tự, payload. Reader đọc đến EOF và đánh dấu bitmap theo writer. | Mỗi thread xử lý dữ liệu. Mọi payload khớp, không trùng số thứ tự, tập số đọc đúng bằng tập đã ghi thành công. |
| N01 | Bộ test phát hiện lỗi đồng thời có thật | Nạp bản đối chứng giữ mutex khi đọc đang đợi, chạy đúng ca B04. | B04 trả 1 và có dòng `B04_FAIL` xác nhận writer chỉ chạy xong sau tín hiệu tới reader. Bản đối chứng gỡ được. |
| K01 | Không oops, BUG, WARNING trong lúc chạy | Theo dõi `dmesg` từ trước khi nạp đến sau khi gỡ. | Bắt được cả hai mốc, không có thông báo lỗi kernel phù hợp mẫu. |

Phần kiểm tra khóa dùng B04 và B05 để xác nhận phía đối diện có thể thay đổi điều kiện trong lúc một syscall chờ. S01 lặp lại hai hướng đánh thức khi có tranh chấp. K01 kiểm tra biểu hiện lỗi kernel trong toàn bộ lần chạy.
