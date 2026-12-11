# sbpipe

Module Linux cung cấp hai luồng FIFO độc lập qua `/dev/sbpipe0` và `/dev/sbpipe1`. Mỗi thiết bị có vòng đệm riêng. Một lần ghi từ 1 đến 64 byte được ghi nguyên khối, còn lần ghi lớn hơn có thể trả về một phần. Thiết bị hỗ trợ I/O chặn, `O_NONBLOCK` và `poll()`.

## Mã nền

Commit `bceffa9` lưu `simplebuf.c` theo mục 2.7.2, trang 23–26 của *Lab 5 – Modern Character Driver*, môn Lập trình điều khiển thiết bị, Trường Đại học Công nghệ, ĐHQGHN. Mẫu của LDD Teaching Laboratory mang giấy phép GPL-2.0. `sbpipe` kế thừa mô hình đăng ký `cdev`, `class` và ánh xạ inode sang trạng thái riêng của thiết bị. Các phần về hai thiết bị và dọn tài nguyên dựa trên mục 2.5–2.6 của cùng tài liệu.

```sh
git show bceffa9:simplebuf.c
git diff bceffa9 HEAD -- simplebuf.c sbpipe.c
```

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

Bạn có thể chạy lại một ca C riêng sau khi nạp driver với `capacity=256`: `make test-bin && sudo ./tests/sbpipe_test B05`. Mỗi ca C giả định thiết bị bắt đầu với FIFO rỗng.

## Báo cáo và bằng chứng

[Báo cáo PDF](report/sbpipe.pdf) có sơ đồ FIFO, bảng khóa, thiết kế test và log gốc đính kèm. [Kết quả nghiệm thu](evidence/ubuntu-7.0/results.tsv), [log bộ test](evidence/ubuntu-7.0/run.log) và [dmesg đầy đủ](evidence/ubuntu-7.0/dmesg.log) cũng có trong repository.

Để dựng lại PDF, dùng `python report/build_report.py evidence/ubuntu-7.0 report/sbpipe.pdf` với `reportlab`, `pypdf` và thư mục font có Arial, Consolas. Trên hệ khác có thể chỉ đường dẫn bằng `--fonts`. Khi có URL Git dùng để nộp, truyền `--repo-url` để chèn liên kết vào báo cáo.
