# sbpipe

Module Linux cung cấp hai luồng FIFO độc lập qua `/dev/sbpipe0` và `/dev/sbpipe1`. Mỗi thiết bị có vòng đệm riêng. Một lần ghi từ 1 đến 64 byte được ghi nguyên khối, còn lần ghi lớn hơn có thể trả về một phần. Thiết bị hỗ trợ I/O chặn, `O_NONBLOCK` và `poll()`.

## Cấu trúc dự án

| Đường dẫn | Nội dung |
|---|---|
| [sbpipe.c](sbpipe.c) | Mã driver chính. Đăng ký hai thiết bị, quản lý ring buffer, xử lý đọc/ghi, mutex, wait queue và `poll()`. |
| [Makefile](Makefile) | Các lệnh build driver (`make module`), chương trình test (`make test-bin`), bản driver lỗi (`make fault`) và dọn file build (`make clean`). |
| [run-tests.sh](run-tests.sh) | Chạy toàn bộ bộ test, nạp/gỡ module, theo dõi log kernel và lưu kết quả. Trả mã thoát `0` khi tất cả đều đạt. |
| [tests/sbpipe_test.c](tests/sbpipe_test.c) | Các ca chức năng B01–B09, B11 và điểm vào chương trình test. Các ca về build, đăng ký thiết bị, gỡ module và log kernel được điều phối trong script. |
| [tests/stress.c](tests/stress.c) | Ca S01 với 4 writer và 4 reader chạy ít nhất 60 giây. Kiểm tra payload, số thứ tự và số bản ghi để phát hiện dữ liệu mất, lặp hoặc bị trộn. |
| [tests/test.h](tests/test.h) | Khai báo dùng chung cho chương trình test, gồm đường dẫn thiết bị, dung lượng thử nghiệm, kích thước bản ghi và macro kiểm tra kết quả. |
| [tests/CASES.md](tests/CASES.md) | Mô tả từng test case, điều kiện chạy, các bước và tiêu chí đạt. |
| [tests/fault/sbpipe_fault.c](tests/fault/sbpipe_fault.c) | Tạo bản driver lỗi `sbpipe_fault.ko`, cố ý để reader giữ mutex khi ngủ. Ca N01 dùng bản này để xác nhận B04 phát hiện được lỗi. |
| [tests/fault/Kbuild](tests/fault/Kbuild) | Cấu hình Kbuild để biên dịch bản driver lỗi. |
| [evidence/ubuntu-7.0/](evidence/ubuntu-7.0/) | Bằng chứng của lần nghiệm thu trên Ubuntu, kernel `7.0.0-44-generic`, 4 vCPU. |
| [evidence/ubuntu-7.0/platform.log](evidence/ubuntu-7.0/platform.log) | Thông tin kernel, số CPU và phiên bản Ubuntu của máy kiểm thử. |
| [evidence/ubuntu-7.0/results.tsv](evidence/ubuntu-7.0/results.tsv) | Bảng đạt/không đạt của từng test case. |
| [evidence/ubuntu-7.0/run.log](evidence/ubuntu-7.0/run.log) | Đầu ra của toàn bộ lần chạy test, gồm kết quả từng ca và số bản ghi stress đã kiểm chứng. |
| [evidence/ubuntu-7.0/dmesg-during.log](evidence/ubuntu-7.0/dmesg-during.log) | Log kernel từ mốc bắt đầu đến khi kết thúc kiểm thử. `dmesg.log` cùng thư mục là bản chụp toàn bộ log kernel ở cuối lần chạy. |
| [evidence/ubuntu-7.0/module-build.log](evidence/ubuntu-7.0/module-build.log) | Log biên dịch hai module. `test-build.log` ghi quá trình build chương trình test, `clean.log` ghi bước dọn bản build cũ. |
| [evidence/ubuntu-7.0/fault.log](evidence/ubuntu-7.0/fault.log) | Bằng chứng B04 phát hiện bản driver lỗi. `busy-module.log` ghi lần gỡ khi còn fd mở, `invalid-capacity.log` ghi lần nạp với dung lượng không hợp lệ, `kernel-findings.log` ghi lỗi kernel nếu có. |
| [report/sbpipe.pdf](report/sbpipe.pdf) | Báo cáo nộp bài, gồm thiết kế, đồng bộ, kiểm thử, lỗi đồng thời và phụ lục log gốc. |
| [report/build_report.py](report/build_report.py) | Sinh báo cáo PDF từ nội dung thiết kế và các log trong thư mục bằng chứng. |
| [report/uet-logo.jpg](report/uet-logo.jpg) | Logo trường dùng trên bìa báo cáo. |

## Biên dịch và chạy

Chạy trong Ubuntu VM x86-64, Linux `7.0.*`, với ít nhất 2 vCPU. Cần kernel headers trùng chính xác với `uname -r`, GCC, Make, Bash, kmod và util-linux. Dùng bản `pahole` khớp kernel để tránh cảnh báo Kbuild. Makefile mặc định dùng `x86_64-linux-gnu-gcc` cho module và cho phép đặt `KCC` nếu kernel được build bằng lệnh khác. Kernel cần bật hỗ trợ module và VM cần devtmpfs hoặc udev để tạo thiết bị tự động.

```sh
uname -r
nproc
sudo apt install build-essential linux-headers-$(uname -r) kmod pahole
make module
sudo insmod ./sbpipe.ko                     # 4096 byte mỗi thiết bị
ls -l /dev/sbpipe{0,1}
sudo sh -c 'printf "hello\n" > /dev/sbpipe0; cat /dev/sbpipe0'
sudo rmmod sbpipe
```

Muốn đổi dung lượng, dùng `sudo insmod ./sbpipe.ko capacity=256`. `capacity` chỉ nhận giá trị từ 64 trở lên và cố định sau khi nạp module. Khi FIFO hết dữ liệu, lần đọc trả EOF nếu mọi lượt mở có quyền ghi đã đóng. `poll()` báo `POLLOUT` khi còn ít nhất một byte trống. Ứng dụng vẫn có thể nhận `EAGAIN` nếu yêu cầu ghi nguyên tử cần nhiều chỗ hơn.

## Bộ kiểm thử

```sh
sudo bash run-tests.sh
# Hoặc chọn một thư mục kết quả mới, chưa tồn tại:
sudo bash run-tests.sh results/acceptance
```

Script build lại toàn bộ và nạp/gỡ module. Đảm bảo đã gỡ các bản `sbpipe` và `sbpipe_fault` đang chạy. Ca `N01` nạp module đối chứng riêng, dùng tín hiệu để kết thúc lần chờ khi phát hiện lỗi và gỡ bản đó trước các ca trên driver chính. Ca `S01` chạy 4 writer và 4 reader ít nhất 60 giây. Script trả `0` khi tất cả các ca đạt và log kernel trong thời gian chạy sạch.

Thư mục kết quả chứa `results.tsv`, log build, log ca đối chứng, `run.log`, log kernel suốt ca chạy trong `dmesg-during.log` và bản chụp `dmesg.log` nguyên vẹn ở cuối. Xem [mô tả từng ca và ma trận yêu cầu](tests/CASES.md). Tài liệu build tham khảo [Linux Kbuild 7.0](https://docs.kernel.org/7.0/kbuild/modules.html).

Bạn có thể chạy riêng một ca kiểm thử viết bằng C sau khi nạp driver với `capacity=256`: `make test-bin && sudo ./tests/sbpipe_test B05`. Mỗi ca bắt đầu với FIFO rỗng. Xem điều kiện và các bước của từng ca trong [tests/CASES.md](tests/CASES.md).

## Báo cáo và bằng chứng

[Báo cáo PDF](report/sbpipe.pdf) có sơ đồ FIFO, bảng khóa, thiết kế test và log gốc đính kèm. [Kết quả nghiệm thu](evidence/ubuntu-7.0/results.tsv), [log bộ test](evidence/ubuntu-7.0/run.log) và [dmesg đầy đủ](evidence/ubuntu-7.0/dmesg.log) cũng có trong repository.

Để dựng lại PDF, dùng `python report/build_report.py evidence/ubuntu-7.0 report/sbpipe.pdf --repo-url https://github.com/HieuPD123/sbpipe-driver` với `reportlab`, `pypdf` và thư mục font có Arial, Times New Roman, Consolas. Có thể chỉ đường dẫn khác bằng `--fonts`.
