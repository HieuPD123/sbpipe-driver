# Các ca kiểm thử sbpipe

Mô tả chi tiết các thao tác trong [sbpipe_test.c](sbpipe_test.c), [stress.c](stress.c) và [run-tests.sh](../run-tests.sh). Mỗi bước đi cùng kết quả mong đợi để đối chiếu khi chạy.

## Môi trường và cách chạy

Chạy trong Ubuntu VM x86-64, Linux `7.0.*`, ít nhất 2 vCPU. Kernel headers phải khớp `uname -r`. Script cần quyền root để nạp/gỡ module và theo dõi log kernel.

```sh
sudo bash run-tests.sh
```

Script build lại mã, kiểm tra dung lượng mặc định ở B00, chạy N01 trên bản driver lỗi rồi chạy các ca chức năng và stress trên driver chính. Chương trình test viết bằng C dùng pthreads. Các ca quản lý module và log được thực hiện bằng shell.

Mỗi ca ghi rõ capacity, cờ mở thiết bị và trạng thái ban đầu. Số byte trả về là kết quả của read hoặc write. Lời gọi thất bại trả -1 và đặt errno. Mã thoát của chương trình hoặc lệnh shell được ghi riêng.

Một ca chỉ đạt khi mọi bước trong ca đều đúng. Một bước sai hoặc hết thời hạn thì ca không đạt. Chương trình C in `PASS <mã ca>` và trả mã thoát 0 khi đạt. Script ghi `OK <mã ca>` sau khi kiểm tra xong. N01 có kết quả thất bại được chủ động mong đợi ở chương trình con, mô tả riêng bên dưới.

## Mã yêu cầu

Các mã cùng ý nghĩa với bảng đối chiếu trong báo cáo.

| Mã | Yêu cầu của đề |
|---|---|
| Nền tảng | Ubuntu x86-64, Linux 7.0, nhiều CPU, biên dịch không cảnh báo. |
| C1 | Một module sbpipe.ko phát triển từ simplebuf. |
| C2 | Hai node tự tạo, major động, dùng cdev, class và device. |
| C3 | Hai thiết bị có FIFO, mutex và hàng đợi riêng. Dung lượng mặc định 4096 byte, đổi bằng capacity. |
| C4 | Thiết bị stream, lseek trả ESPIPE. |
| H1 | Reader lấy byte cũ nhất, tối đa số byte yêu cầu và tiêu thụ chúng khỏi FIFO. |
| H2 | Reader chờ khi FIFO rỗng và vẫn còn writer. |
| H3 | Reader nhận EOF khi FIFO rỗng và không còn writer. |
| H4 | Với yêu cầu hơn 64 byte, writer ghi ngay phần vừa chỗ trống và trả số byte đã ghi. |
| H5 | Writer chờ khi FIFO đầy. |
| H6 | Lần ghi tối đa 64 byte phải ghi nguyên khối, không xen byte của writer khác. |
| H7 | Mở với O_NONBLOCK, thao tác lẽ ra phải chờ trả EAGAIN. |
| H8 | Tín hiệu ngắt chờ khiến driver trả -ERESTARTSYS. B07 kiểm tra EINTR ở ứng dụng. |
| H9 | Con trỏ user lỗi trả EFAULT, dữ liệu FIFO giữ nguyên. |
| H10 | poll báo có dữ liệu để đọc hoặc có chỗ để ghi. |
| H11 | Gỡ bị từ chối khi còn fd mở. Đóng hết fd thì gỡ sạch tài nguyên. |
| D1 | Nhiều reader và writer chạy đồng thời, mỗi byte được đọc đúng một lần. |
| D2 | Nhả mutex trước khi chờ để phía đánh thức lấy được khóa. |
| D3 | Log kernel trong thời gian kiểm thử không có oops, BUG hoặc WARNING. |
| §3 | Stress ít nhất 4 writer, 4 reader trong 60 giây. Chạy test trên bản driver cố ý có lỗi và phát hiện được lỗi. |

## BUILD — Biên dịch

**Yêu cầu kiểm tra** · Nền tảng, C1.

**Điều kiện ban đầu** · Môi trường ở trên đã sẵn sàng. Chưa nạp sbpipe hay sbpipe_fault.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Chạy make clean. | Dọn được file build cũ, mã thoát 0. |
| 2 | Chạy make test-bin. | GCC build chương trình C với -Wall -Wextra -Wpedantic -Werror, mã thoát 0. |
| 3 | Chạy make module fault. | Kbuild tạo sbpipe.ko và tests/fault/sbpipe_fault.ko với W=1, mã thoát 0. |
| 4 | Tìm warning: trong log build module. | Không có dòng khớp. |

**Tiêu chí đạt** · Bốn bước đều đúng. Log nằm ở clean.log, test-build.log và module-build.log.

## B00 — Dung lượng và đăng ký thiết bị

**Yêu cầu kiểm tra** · C2, C3.

**Điều kiện ban đầu** · Hai module đã build, chưa nạp module nào.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Nạp sbpipe.ko capacity=63. | insmod thất bại, báo tham số không hợp lệ. Không có class hay hai node. |
| 2 | Nạp sbpipe.ko không truyền capacity. | Nạp thành công. /sys/module/sbpipe/parameters/capacity bằng 4096. |
| 3 | So số hiệu trong sysfs với stat trên /dev/sbpipe0 và /dev/sbpipe1. | Hai node ký tự cùng major, minor lần lượt là 0 và 1. Số hiệu /dev khớp sysfs. |
| 4 | Gỡ module. | Gỡ thành công, không còn node, class, module hay đăng ký major sbpipe. |

**Tiêu chí đạt** · Mọi phép đối chiếu đúng. Bước 1 phải thất bại vì capacity tối thiểu là 64 byte. Thông báo được lưu ở invalid-capacity.log.

## B01 — FIFO, quấn vòng và stream

**Yêu cầu kiểm tra** · C4, H1, H4.

**Điều kiện ban đầu** · Driver chính nạp với capacity=256. FIFO node 0 rỗng, mở O_RDWR. Dữ liệu mẫu được tạo theo vị trí byte để so sánh nội dung.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Gọi lseek(fd, 0, SEEK_SET). | Trả -1, errno=ESPIPE. |
| 2 | Reader yêu cầu 0 byte, writer ghi 0 byte. | Hai lời gọi đều trả 0 ngay. Đây là kiểm tra độ dài bằng 0. |
| 3 | Writer ghi 249 byte đầu của mẫu. | Trả 249. FIFO có 249 byte, còn trống 7 byte. |
| 4 | Reader yêu cầu 13 byte. | Trả 13, nhận đúng 13 byte đầu. FIFO còn 236 byte, trống 20 byte. |
| 5 | Writer yêu cầu ghi tiếp 65 byte kế tiếp của mẫu. | Trả 20 vì chỉ còn trống 20 byte. Dữ liệu qua cuối mảng rồi quay về đầu mảng. |
| 6 | Reader yêu cầu 512 byte. | Trả 256, nội dung khớp 256 byte liên tiếp của mẫu bắt đầu từ vị trí 13. |

**Tiêu chí đạt** · Đúng số byte trả về và nội dung ở từng bước. Cuối ca FIFO rỗng.

## B02 — Hai thiết bị độc lập

**Yêu cầu kiểm tra** · C3.

**Điều kiện ban đầu** · Driver chính nạp capacity=256, hai FIFO rỗng. Node 0 mở O_RDWR. Reader node 1 mở O_RDONLY | O_NONBLOCK. Writer node 1 mở O_WRONLY.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Writer ghi 256 byte mẫu vào node 0. | Trả 256, node 0 đầy. |
| 2 | Reader node 1 yêu cầu 1 byte. | Trả -1, errno=EAGAIN vì node 1 rỗng và còn writer. |
| 3 | Đóng writer node 1 rồi reader node 1 đọc tiếp. | Trả 0 dù node 0 vẫn mở có quyền ghi. |
| 4 | Mở lại writer node 1 với O_WRONLY kết hợp O_NONBLOCK, ghi byte b. Reader node 1 đọc. | write trả 1. read trả 1, nhận b dù node 0 đang đầy. |
| 5 | Reader node 0 yêu cầu 256 byte. | Trả 256. Test kiểm tra byte đầu bằng 17, byte thứ hai bằng 0, đúng mẫu ban đầu. |

**Tiêu chí đạt** · Cả năm bước đúng. Hai FIFO đều rỗng sau khi đọc hết.

## B03 — EOF và writer cuối đóng

**Yêu cầu kiểm tra** · H2, H3.

**Điều kiện ban đầu** · Driver chính nạp capacity=256, FIFO rỗng. Có reader O_RDONLY, writer thứ nhất O_WRONLY, writer thứ hai O_RDWR. Tạo thêm fd bằng dup từ writer thứ hai.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Reader yêu cầu 1 byte. | Reader ngủ trong read, được xác nhận qua /proc/self/task/&lt;tid&gt;/syscall. |
| 2 | Đóng fd writer thứ nhất và fd gốc writer thứ hai, giữ fd dup. | Reader chưa hoàn thành trong 0,10 giây vì fd dup vẫn giữ struct file có quyền ghi. |
| 3 | Đóng fd dup. | Reader thức, read trả 0. |
| 4 | Mở writer mới, ghi z rồi đóng writer. | write trả 1, byte z còn trong FIFO. |
| 5 | Reader đọc 1 byte hai lần. | Lần đầu trả 1, nhận z. Lần sau trả 0. |

**Tiêu chí đạt** · Reader chỉ nhận EOF khi hết writer và đã đọc hết dữ liệu.

## B04 — Reader chờ và được writer đánh thức

**Yêu cầu kiểm tra** · H2, D2.

**Điều kiện ban đầu** · Driver chính nạp capacity=256, FIFO rỗng. Reader mở O_RDONLY, writer mở O_WRONLY. Hai luồng dùng fd tương ứng.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Reader yêu cầu 1 byte. | Reader chưa trả về và đang ngủ trong syscall read, kiểm tra qua /proc. |
| 2 | Writer ghi byte có giá trị 42. | Writer hoàn thành trong 2 giây, write trả 1. |
| 3 | Chờ reader hoàn thành. | read trả 1, nhận đúng byte 42. |

**Tiêu chí đạt** · Ba bước đúng. Nếu writer kẹt quá thời hạn, test gửi SIGUSR1 cho reader để kết thúc chờ và báo lỗi. N01 kiểm tra nhánh này trên bản driver cố ý có lỗi.

## B05 — Writer chờ và ghi nguyên khối

**Yêu cầu kiểm tra** · H4, H5, H6, D2.

**Điều kiện ban đầu** · Driver chính nạp capacity=256, mở O_RDWR. FIFO ban đầu rỗng, writer ghi đầy 256 byte trước khi thử chờ.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Writer yêu cầu ghi 64 byte A vào FIFO đầy. | Writer ngủ trong write. |
| 2 | Reader đọc 63 byte. | read trả 63. Writer chưa hoàn thành trong 0,10 giây vì cần đủ 64 byte trống. |
| 3 | Reader đọc thêm 1 byte. | read trả 1. Writer thức, write trả 64. |
| 4 | Reader yêu cầu 256 byte. | Trả 256, gồm 192 byte cũ theo sau bởi đúng 64 byte A. |
| 5 | Writer ghi đầy FIFO lại. Luồng writer yêu cầu ghi 65 byte. | Ghi đầy trả 256. Yêu cầu 65 byte ngủ khi FIFO đầy. |
| 6 | Reader đọc 1 byte rồi chờ writer hoàn thành. | read trả 1. write trả 1 vì chỉ có một byte trống. |
| 7 | Reader đọc hết 256 byte. | Trả 256, byte cuối là A vừa được ghi thêm. |

**Tiêu chí đạt** · Lần ghi 64 byte chờ đủ chỗ và ghi nguyên khối. Lần ghi 65 byte trả đúng phần đã ghi.

## B06 — Đọc/ghi với O_NONBLOCK

**Yêu cầu kiểm tra** · H3, H7.

**Điều kiện ban đầu** · Driver chính nạp capacity=256, FIFO rỗng. Mở node 0 với O_RDWR | O_NONBLOCK.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Reader yêu cầu 1 byte khi FIFO rỗng. | Trả -1, errno=EAGAIN vì vẫn có quyền ghi trên fd đang mở. |
| 2 | Writer ghi 256 byte. | Trả 256, FIFO đầy. |
| 3 | Writer lần lượt yêu cầu ghi 1 byte và 65 byte. | Cả hai trả -1, errno=EAGAIN. |
| 4 | Reader đọc 63 byte. Writer yêu cầu ghi 64 byte. | read trả 63. write trả -1, errno=EAGAIN vì thiếu một byte trống. |
| 5 | Writer yêu cầu ghi 65 byte. | Trả 63, FIFO đầy. |
| 6 | Reader đọc hết 256 byte, đóng fd. Mở lại với O_RDONLY kết hợp O_NONBLOCK và đọc. | Lần đọc hết trả 256. Lần đọc sau khi mở lại trả 0 vì FIFO rỗng và hết writer. |

**Tiêu chí đạt** · Đúng toàn bộ kết quả, đặc biệt phân biệt EAGAIN và EOF khi FIFO rỗng.

## B07 — Tín hiệu ngắt read/write đang chờ

**Yêu cầu kiểm tra** · H8.

**Điều kiện ban đầu** · Driver chính nạp capacity=256, mở O_RDWR, FIFO rỗng. Đã đăng ký handler SIGUSR1 với sa_flags=0, không đặt SA_RESTART.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Reader yêu cầu 1 byte, xác nhận đang ngủ rồi gửi SIGUSR1 vào đúng luồng. | read trả -1, errno=EINTR. |
| 2 | Writer ghi đầy 256 byte. | write trả 256. |
| 3 | Writer yêu cầu thêm 1 byte, xác nhận đang ngủ rồi gửi SIGUSR1 vào đúng luồng. | write trả -1, errno=EINTR. |
| 4 | Reader đọc hết FIFO. | read trả 256. |

**Tiêu chí đạt** · Hai syscall bị ngắt đúng bằng EINTR ở ứng dụng. Driver trả -ERESTARTSYS trong nhánh chờ bị ngắt, kernel chuyển thành EINTR do handler không có SA_RESTART.

## B08 — Con trỏ user lỗi không làm đổi FIFO

**Yêu cầu kiểm tra** · H9.

**Điều kiện ban đầu** · Driver chính nạp capacity=256, mở O_RDWR | O_NONBLOCK. Ghi mẫu 16 byte vào FIFO. Cấp hai trang nhớ liền nhau, đặt trang thứ hai thành PROT_NONE.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Writer ghi 1 byte từ đầu trang PROT_NONE. | Trả -1, errno=EFAULT. |
| 2 | Reader đọc 1 byte vào đầu trang PROT_NONE. | Trả -1, errno=EFAULT. |
| 3 | Writer ghi 16 byte từ vị trí cách cuối trang hợp lệ 8 byte. | Trả -1, errno=EFAULT vì 8 byte cuối nằm trong trang cấm truy cập. |
| 4 | Reader đọc 16 byte vào cùng vị trí vắt qua hai trang. | Trả -1, errno=EFAULT. |
| 5 | Reader yêu cầu 32 byte vào vùng hợp lệ. | Trả 16, toàn bộ nội dung đúng mẫu gốc. |
| 6 | Reader yêu cầu thêm 1 byte. | Trả -1, errno=EAGAIN vì FIFO rỗng, vẫn còn writer và fd có O_NONBLOCK. |

**Tiêu chí đạt** · Bốn lần lỗi không thêm byte vào FIFO và không tiêu thụ mẫu gốc. Cuối ca giải phóng vùng nhớ đã cấp.

## B09 — poll và đánh thức luồng chờ

**Yêu cầu kiểm tra** · H10.

**Điều kiện ban đầu** · Driver chính nạp capacity=256, mở O_RDWR, FIFO rỗng.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | poll yêu cầu POLLIN và POLLOUT, timeout=0. | Trả 1, revents=POLLOUT. |
| 2 | Một luồng poll chờ POLLIN. Xác nhận luồng đang chờ, rồi writer ghi đầy 256 byte. | write trả 256. Luồng poll thức, trả 1, revents=POLLIN. |
| 3 | poll lại với timeout=0. | Trả 1, revents=POLLIN vì FIFO đang đầy. |
| 4 | Một luồng poll chờ POLLOUT. Reader đọc 1 byte. | read trả 1. Luồng poll thức, trả 1, revents=POLLOUT. |
| 5 | poll yêu cầu cả hai cờ với timeout=0. | Trả 1, revents gồm POLLIN và POLLOUT vì có dữ liệu và một byte trống. |
| 6 | Reader yêu cầu 256 byte. | Trả 255, FIFO rỗng. |

**Tiêu chí đạt** · Mỗi mask khớp chính xác. Hai luồng poll được đánh thức đúng lúc.

## B10 — Gỡ module khi còn fd và sau khi đóng hết

**Yêu cầu kiểm tra** · H11.

**Điều kiện ban đầu** · Driver chính đang nạp capacity=256. Script giữ một fd mở đọc/ghi trên node 0.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Gọi rmmod sbpipe khi fd còn mở. | Mã thoát khác 0, log có is in use. Module và hai node vẫn tồn tại. |
| 2 | Đóng fd rồi gọi rmmod lại. | Mã thoát 0. |
| 3 | Kiểm tra /dev, /sys/class, /sys/module và /proc/devices. | Không còn sbpipe0, sbpipe1, class, module và đăng ký major sbpipe. |

**Tiêu chí đạt** · Ba bước đúng. Thông báo bước 1 được lưu trong busy-module.log.

## B11 — Reader và writer ở hai tiến trình

**Yêu cầu kiểm tra** · D1, H3.

**Điều kiện ban đầu** · Driver chính nạp capacity=256, FIFO rỗng. Cha mở reader và một fd có quyền ghi trước khi fork.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Con đóng fd kế thừa, tự mở node 0 bằng O_WRONLY, ghi xy rồi đóng. | write trả 2. Con thoát với mã 0. |
| 2 | Cha chờ con kết thúc, đóng fd có quyền ghi của cha. Reader yêu cầu 2 byte. | read trả 2, nội dung là xy. |
| 3 | Reader yêu cầu thêm 2 byte. | read trả 0 vì hết dữ liệu và hết writer. |

**Tiêu chí đạt** · Dữ liệu truyền đúng giữa hai tiến trình tự mở thiết bị, EOF xuất hiện đúng lúc.

## S01 — Stress 4 writer và 4 reader trong ít nhất 60 giây

**Yêu cầu kiểm tra** · H6, D1, §3.

**Điều kiện ban đầu** · Driver chính nạp capacity=256, FIFO rỗng. Có 4 writer mở O_WRONLY, 4 reader mở O_RDONLY. Mọi fd writer được mở trước khi các reader bắt đầu đọc.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Dùng barrier để tám luồng bắt đầu cùng đợt. Writer ghi liên tục đến hết ít nhất 60 giây. | Mỗi write trả 64. Mọi writer đều ghi được dữ liệu. |
| 2 | Bản ghi có mã writer 64 bit, số thứ tự 64 bit và payload 48 byte tái tạo được từ hai số đó. Reader yêu cầu 64 byte mỗi lần. | Mỗi read có dữ liệu trả 64. Mã writer hợp lệ, payload khớp toàn bộ bản ghi. |
| 3 | Reader đánh dấu số thứ tự trong bitmap riêng cho từng writer. Sửa bitmap dưới mutex của chương trình test. | Không có số thứ tự đã đánh dấu trước đó. Mọi reader đều nhận dữ liệu. |
| 4 | Sau 60 giây, writer hoàn thành lần ghi đang thực hiện rồi đóng fd. Reader đọc đến EOF. | Reader đọc hết FIFO, read cuối trả 0. Các luồng kết thúc được. |
| 5 | Với mỗi writer, so số bản ghi nhận và số thứ tự lớn nhất với số lần write thành công. So tổng số bản ghi hai phía. | Số nhận bằng số ghi. Số thứ tự lớn nhất bằng số ghi trừ 1. Không lặp và không có số ngoài tập mong đợi. |

**Tiêu chí đạt** · Mọi bước đúng. Chương trình in thời gian, số bản ghi của từng writer và reader, tổng số byte kiểm chứng. Bản ghi 64 byte giúp kiểm tra cả nội dung và tính nguyên khối của các lần ghi đồng thời.

## N01 — Phát hiện bản driver cố ý giữ mutex khi ngủ

**Yêu cầu kiểm tra** · D2, §3.

**Điều kiện ban đầu** · Chưa nạp module. Đã build tests/fault/sbpipe_fault.ko. Bản này bật SBPIPE_TEST_HOLD_MUTEX, khiến reader bỏ qua thao tác nhả mutex trước khi chờ.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Nạp sbpipe_fault.ko capacity=256. | Nạp thành công, hai node xuất hiện. |
| 2 | Chạy ./tests/sbpipe_test B04. Reader ngủ khi FIFO rỗng và giữ mutex. Writer thử ghi 1 byte. | Writer chưa hoàn thành sau 2 giây vì chờ mutex. |
| 3 | Nhánh phát hiện lỗi của B04 gửi SIGUSR1 cho reader. | Reader ngừng chờ, trả -1 với errno=EINTR và nhả mutex. Writer tiếp tục ghi, trả 1. |
| 4 | Kiểm tra kết thúc chương trình B04. | Mã thoát đúng bằng 1. Log có dòng B04_FAIL bên dưới. |
| 5 | Gỡ sbpipe_fault. | rmmod trả mã thoát 0, tài nguyên thiết bị được gỡ. |

```text
B04_FAIL: writer blocked until the reader received SIGUSR1
```

**Tiêu chí đạt của N01** · B04 phải thất bại đúng nguyên nhân ở bước 4 và gỡ được module ở bước 5. Nếu B04 đạt hoặc chỉ bị timeout thì N01 không đạt. Sau N01, script nạp driver chính và chạy lại B04 cùng các ca còn lại. Log bản lỗi nằm trong fault.log.

## K01 — Log kernel suốt quá trình chạy

**Yêu cầu kiểm tra** · D2, D3, §3.

**Điều kiện ban đầu** · Script có quyền đọc dmesg và ghi mốc qua /dev/kmsg. Chưa nạp module. K01 theo dõi cả bộ test, gồm B00, N01 và các ca dùng capacity=256.

| Bước | Thao tác | Kết quả mong đợi |
|---|---|---|
| 1 | Bắt log mới bằng dmesg --follow-new. Ghi mốc BEGIN trước BUILD và lần nạp đầu tiên. | BEGIN xuất hiện trong dmesg-during.log. |
| 2 | Chạy các ca, gỡ module rồi ghi FINISH. | FINISH xuất hiện trong log đã theo dõi. |
| 3 | Tìm oops, BUG, WARNING, báo cáo KASAN/KCSAN và thông báo lỗi khóa được script liệt kê. | Không có dòng khớp. kernel-findings.log rỗng. |
| 4 | Chụp toàn bộ dmesg vào dmesg.log. | Ghi file thành công. |

**Tiêu chí đạt** · Mọi bước đúng và các ca trước đã đạt. Script ghi OK K01: kernel log is clean. Phát hiện lỗi kernel thì K01 không đạt và toàn bộ script trả mã khác 0.

## Bảng đối chiếu yêu cầu với test case

| Yêu cầu | Test case hoặc bằng chứng |
|---|---|
| Nền tảng | BUILD, platform.log |
| C1 | BUILD, commit mã nền bceffa9 |
| C2 | B00, B10 |
| C3 | B00, B02, thiết kế ở mục II–III của báo cáo |
| C4 | B01 |
| H1 | B01 |
| H2 | B03, B04 |
| H3 | B03, B06, B11 |
| H4 | B01, B05, B06 |
| H5 | B05 |
| H6 | B05, B06, S01 |
| H7 | B06 |
| H8 | B07 |
| H9 | B08 |
| H10 | B09 |
| H11 | B10 |
| D1 | B01, B11, S01 |
| D2 | B04, B05, N01, K01 |
| D3 | K01 |
| §3 | S01, N01, run-tests.sh |

## Cách đọc kết quả

- results.tsv có từng mã ca và PASS/FAIL.
- run.log có kết quả chương trình, thứ tự chạy và số liệu stress.
- fault.log lưu lỗi được chủ động tạo ở N01. Dòng B04_FAIL ở file này là bằng chứng N01 cần kiểm tra.
- dmesg-during.log lưu log kernel trong khoảng chạy. dmesg.log lưu toàn bộ log kernel ở cuối lần chạy.
- Các log nghiệm thu đi kèm bài nộp nằm trong [evidence/ubuntu-7.0](../evidence/ubuntu-7.0/).

Script đặt thời hạn 12 giây cho mỗi ca chức năng và 120 giây cho S01. Một bước sai khiến chương trình in vị trí kiểm tra thất bại và script dừng với mã thoát khác 0. Thư mục kết quả vẫn được giữ để tìm nguyên nhân.
