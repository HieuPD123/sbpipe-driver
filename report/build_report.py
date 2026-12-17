"""Build the Vietnamese sbpipe report and attach the original validation logs."""

import argparse
import csv
import os
from html import escape
from io import BytesIO
from pathlib import Path
from textwrap import wrap

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Flowable, PageBreak, Paragraph, SimpleDocTemplate,
                                Preformatted, Spacer, Table, TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents


INK = colors.HexColor('#152333')
SECONDARY = colors.HexColor('#405565')
ACCENT = colors.HexColor('#167268')
LINE = colors.HexColor('#cfdae0')
MARGIN = 45
CONTENT = A4[0] - 2 * MARGIN - 12


def register_fonts(directory):
    for name, file in [('Body', 'arial.ttf'), ('BodyBold', 'arialbd.ttf'),
                       ('Code', 'consola.ttf'), ('CodeBold', 'consolab.ttf'),
                       ('Cover', 'times.ttf'), ('CoverBold', 'timesbd.ttf')]:
        pdfmetrics.registerFont(TTFont(name, str(directory / file)))
    pdfmetrics.registerFontFamily('Body', normal='Body', bold='BodyBold',
                                  italic='Body', boldItalic='BodyBold')
    pdfmetrics.registerFontFamily('Code', normal='Code', bold='CodeBold',
                                  italic='Code', boldItalic='CodeBold')


def style(name, size=12, leading=16, font='Body', **kwargs):
    return ParagraphStyle(name, fontName=font, fontSize=size, leading=leading,
                          textColor=INK, **kwargs)


class RingDiagram(Flowable):
    def __init__(self):
        super().__init__()
        self.width = CONTENT
        self.height = 128

    def draw(self):
        c = self.canv
        left, cell, bottom = 18, 51, 51
        c.setFillColor(colors.HexColor('#f2f7f7'))
        c.roundRect(0, 0, self.width, self.height, 8, stroke=0, fill=1)
        slots = [(0, 'C'), (1, 'D'), (2, ''), ('…', '…'),
                 (60, ''), (61, ''), (62, 'A'), (63, 'B')]
        for i, (index, value) in enumerate(slots):
            x = left + i * cell
            occupied = value in ('A', 'B', 'C', 'D')
            c.setFillColor(ACCENT if occupied else colors.white)
            c.setStrokeColor(LINE)
            c.rect(x, bottom, cell, 29, stroke=1, fill=1)
            c.setFillColor(colors.white if occupied else SECONDARY)
            c.setFont('Code', 12)
            c.drawCentredString(x + cell / 2, bottom + 10, value or '·')
            c.setFillColor(SECONDARY)
            c.drawCentredString(x + cell / 2, bottom - 15, str(index))
        c.setStrokeColor(ACCENT)
        c.setFillColor(INK)
        c.setFont('Code', 12)
        for index, label in [(2, 'tail'), (6, 'head')]:
            x = left + (index + 0.5) * cell
            c.drawCentredString(x, 107, label)
            c.line(x, 102, x, 83)
            c.line(x, 83, x - 4, 88)
            c.line(x, 83, x + 4, 88)
        c.setFont('Body', 12)
        c.drawString(left, 13, 'Thứ tự đọc A → B → C → D. Chỉ số 63 nối lại chỉ số 0.')


class LockErrorDiagram(Flowable):
    def __init__(self):
        super().__init__()
        self.width = CONTENT
        self.height = 116

    def draw(self):
        c = self.canv
        c.setFillColor(colors.HexColor('#f2f7f7'))
        c.roundRect(0, 2, self.width, 112, 6, stroke=0, fill=1)
        columns = (146, 292, 429)
        c.setLineWidth(0.6)
        c.setStrokeColor(LINE)
        c.setDash(2, 3)
        for x in columns:
            c.line(x, 18, x, 99)
        c.setStrokeColor(ACCENT)
        for y in (88, 54, 20):
            c.line(72, y, self.width - 12, y)
        c.setDash()
        # Empty cells depict an empty FIFO at each time marker.
        for center in columns:
            for slot in range(4):
                x = center - 25 + slot * 13
                c.setFillColor(colors.white)
                c.setStrokeColor(ACCENT)
                c.rect(x, 90, 11, 11, stroke=1, fill=1)
        c.setFillColor(INK)
        c.setFont('BodyBold', 12)
        c.drawString(10, 84, 'FIFO')
        c.drawString(10, 50, 'Reader')
        c.drawString(10, 16, 'Writer')
        for number, x in enumerate(columns, 1):
            c.setFillColor(ACCENT)
            c.circle(x, 107, 6, stroke=0, fill=1)
            c.setFillColor(colors.white)
            c.setFont('BodyBold', 9)
            c.drawCentredString(x, 104, str(number))
        for x, y in ((146, 88), (292, 88), (429, 88),
                     (146, 54), (292, 20), (429, 54), (429, 20)):
            c.setFillColor(ACCENT)
            c.circle(x, y, 3, stroke=0, fill=1)
        # Each padlock shows reader still owns the mutex at that time.
        for x in columns:
            c.setStrokeColor(ACCENT)
            c.setLineWidth(1.5)
            c.roundRect(x - 5, 55, 10, 12, 4, stroke=1, fill=0)
            c.setFillColor(ACCENT)
            c.roundRect(x - 8, 50, 16, 10, 2, stroke=0, fill=1)
        c.setFillColor(INK)
        c.setFont('Body', 12)
        for x, y, label in [
            (146, 73, 'Rỗng'),
            (292, 73, 'Rỗng'),
            (429, 73, 'Rỗng'),
            (146, 39, 'Ngủ, giữ mutex'),
            (292, 39, 'Vẫn giữ mutex'),
            (292, 5, 'Chờ mutex'),
            (429, 39, 'Vẫn chờ dữ liệu'),
            (429, 5, 'Vẫn chờ mutex'),
        ]:
            c.drawCentredString(x, y, label)


class ReportDocument(SimpleDocTemplate):
    def afterFlowable(self, item):
        entry = getattr(item, 'toc_entry', None)
        if entry:
            level, label, key = entry
            self.canv.bookmarkPage(key)
            self.notify('TOCEntry', (level, escape(label), self.page - 2, key))


def cover(canvas, doc):
    canvas.setTitle('sbpipe | Báo cáo bài tập lớn')
    width, height = A4
    for inset, stroke in [(33, 1), (37, 0.65)]:
        canvas.setLineWidth(stroke)
        canvas.rect(inset, inset, width - 2 * inset, height - 2 * inset)
    canvas.setFont('CoverBold', 18)
    canvas.drawCentredString(width / 2, 746, 'ĐẠI HỌC QUỐC GIA HÀ NỘI')
    canvas.drawCentredString(width / 2, 720, 'TRƯỜNG ĐẠI HỌC CÔNG NGHỆ')
    logo = Path(__file__).with_name('uet-logo.jpg')
    canvas.drawImage(str(logo), (width - 100) / 2, 597, 100, 100)
    canvas.setFont('CoverBold', 22)
    canvas.drawCentredString(width / 2, 542, 'BÁO CÁO BÀI TẬP LỚN CUỐI HỌC PHẦN')
    canvas.setFont('CoverBold', 17)
    canvas.drawCentredString(width / 2, 504, 'SBPIPE – TRÌNH ĐIỀU KHIỂN THIẾT BỊ KÝ TỰ')
    canvas.setFont('Cover', 14)
    canvas.drawCentredString(width / 2, 472, 'Hai luồng FIFO độc lập trong một module Linux')
    for y, label, value in [
        (386, 'Học phần:', 'Lập trình điều khiển thiết bị'),
        (360, 'Sinh viên:', 'Phạm Đức Hiếu'),
        (334, 'Mã sinh viên:', '23020810'),
    ]:
        canvas.setFont('CoverBold', 13)
        canvas.drawString(124, y, label)
        canvas.setFont('Cover', 13)
        canvas.drawString(261, y, value)
    canvas.setFont('Cover', 14)
    canvas.drawCentredString(width / 2, 61, 'Hà Nội, tháng 12 năm 2026')


def page_chrome(canvas, doc):
    canvas.setFillColor(colors.black)
    canvas.setFont('Cover', 11)
    canvas.drawString(MARGIN, A4[1] - 27, 'Báo cáo bài tập lớn sbpipe')
    canvas.drawRightString(A4[0] - MARGIN, A4[1] - 27, 'Lập trình điều khiển thiết bị')
    canvas.setLineWidth(0.6)
    canvas.line(MARGIN, A4[1] - 33, A4[0] - MARGIN, A4[1] - 33)
    canvas.drawCentredString(A4[0] / 2, 28, 'i' if doc.page == 2 else str(doc.page - 2))


def build(args):
    register_fonts(args.fonts)
    log_paths = sorted(args.evidence.glob('*.log'))
    table_path = args.evidence / 'results.tsv'
    with table_path.open(encoding='utf8') as file:
        results = {row['case']: row['result'] for row in csv.DictReader(file, delimiter='\t')}
    platform = (args.evidence / 'platform.log').read_text(encoding='utf8').splitlines()
    run = (args.evidence / 'run.log').read_text(encoding='utf8')
    kernel_log = (args.evidence / 'dmesg-during.log').read_text(encoding='utf8').splitlines()
    stress_line = next((line for line in run.splitlines() if 'bytes exactly once' in line), None)
    kernel_line = next((line for line in kernel_log if 'registered major=' in line and 'capacity=4096' in line), None)
    busy_line = next((line for line in run.splitlines() if 'is in use' in line), None)
    kernel = platform[0].split()[2]
    os_name = next(line.split('=', 1)[1].strip('"') for line in platform if line.startswith('PRETTY_NAME='))
    story = []
    body = style('body', spaceAfter=8)
    heading = style('heading', 19, 24, 'BodyBold', spaceAfter=10)
    sub = style('sub', 13, 17, 'BodyBold', spaceBefore=8, spaceAfter=4, keepWithNext=1)
    code = style('code', 12, 15, 'Code', spaceAfter=6, splitLongWords=1)
    listing_style = style('listing', 12, 14, 'Code', backColor=colors.HexColor('#f3f5f6'),
                          borderColor=LINE, borderWidth=0.5, borderPadding=7,
                          leftIndent=7, rightIndent=7, spaceBefore=6, spaceAfter=10)
    log_style = style('appendix', 12, 14, 'Code', splitLongWords=1)

    def add(text, which=body):
        item = Paragraph(text, which)
        story.append(item)
        return item

    def mark(item, text, key, level=0):
        item.toc_entry = (level, text, key)

    def caption(text, key=None, level=0):
        item = add(text, sub)
        if key:
            mark(item, text, key, level)

    def page(label, key=None):
        story.append(PageBreak())
        item = add(label, heading)
        if key:
            mark(item, label, key)

    def listing(lines):
        story.append(Preformatted('\n'.join(lines), listing_style, maxLineLength=70))

    def grid(rows, widths, padding=6, cell_style=None):
        cells = [[Paragraph(value, cell_style or body) for value in row] for row in rows]
        table = Table(cells, colWidths=widths, repeatRows=1, hAlign='LEFT')
        table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e2efed')),
            ('LINEBELOW', (0, 0), (-1, -1), 0.4, LINE),
            ('TOPPADDING', (0, 0), (-1, -1), padding),
            ('BOTTOMPADDING', (0, 0), (-1, -1), padding),
        ]))
        story.append(table)

    story.extend([Spacer(1, 1), PageBreak()])
    add('Mục lục', ParagraphStyle('toc-title', fontName='CoverBold', fontSize=16,
                                   leading=20, spaceAfter=14, textColor=colors.HexColor('#1b5494')))
    toc = TableOfContents()
    toc.dotsMinLevel = 1
    toc.levelStyles = [
        ParagraphStyle('toc-section', fontName='CoverBold', fontSize=13, leading=18, spaceBefore=12),
        ParagraphStyle('toc-subsection', fontName='Cover', fontSize=12, leading=17, leftIndent=18),
    ]
    story.extend([toc, PageBreak()])

    mark(add('I. Nền tảng và triển khai', heading), 'I. Nền tảng và triển khai', 'setup')
    caption('1. Nền tảng', 'platform', level=1)
    add(f'Thử nghiệm trên máy ảo {escape(os_name)} x86-64 chạy bằng QEMU với {escape(platform[1])} vCPU. '
        'Số vCPU này cho phép các luồng đọc và ghi chạy đồng thời trên nhiều CPU. '
        f'Module được biên dịch trong máy ảo với bộ headers khớp kernel <b>{escape(kernel)}</b>.')
    caption('Listing 1. Lệnh kiểm tra môi trường')
    listing(['uname -a', 'nproc', 'cat /etc/os-release'])
    caption('Listing 2. Kết quả thực tế, trích từ platform.log')
    listing(platform[:3])

    caption('2. Triển khai', 'deployment', level=1)
    add('Các lệnh dưới đây biên dịch module, nạp với dung lượng 256 byte mỗi thiết bị, '
        'kiểm tra hai node, rồi gỡ module và chạy bộ kiểm thử. Script kiểm thử tự nạp và gỡ module trong từng đợt.')
    caption('Listing 3. Lệnh build, nạp, kiểm tra và gỡ module')
    listing(['make module', 'sudo insmod ./sbpipe.ko capacity=256',
             'ls -l /dev/sbpipe0 /dev/sbpipe1', 'sudo rmmod sbpipe',
             'sudo bash run-tests.sh'])
    caption('Listing 4. Trích log build và nạp/gỡ trong lần nghiệm thu')
    build_log = args.evidence / 'module-build.log'
    build_lines = [line for line in build_log.read_text(encoding='utf8').splitlines()
                   if line.strip() in ('CC [M]  sbpipe.o', 'LD [M]  sbpipe.ko')]
    last_load = max(i for i, line in enumerate(kernel_log) if 'registered major=' in line)
    listing(['# module-build.log', *build_lines, '# dmesg-during.log',
             *kernel_log[last_load:last_load + 2]])

    page('II. Thiết kế', 'design')
    caption('1. Cấu trúc sbpipe_device', 'device-structure', level=1)
    add('Mỗi thiết bị có hai mảng cấp phát động, mỗi mảng có kích thước '
        '<font name="Code">capacity</font> byte (mặc định 4096). Con trỏ <font name="Code">ring</font> '
        'trỏ đến mảng lưu dữ liệu FIFO. Con trỏ <font name="Code">scratch</font> trỏ đến mảng tạm dùng khi sao chép dữ liệu.')
    caption('Listing 5. Cấu trúc sbpipe_device và tham số capacity')
    listing(['struct sbpipe_device {',
             '    struct cdev cdev;  /* Đăng ký thiết bị ký tự. */',
             '    dev_t devt;       /* Major/minor xác định thiết bị. */',
             '    u8 *ring;',
             '    u8 *scratch;',
             '    size_t head;',
             '    size_t tail;',
             '    size_t used;',
             '    /* Trạng thái writer và đồng bộ: xem mục III. */',
             '    unsigned int writers;',
             '    struct mutex lock;',
             '    wait_queue_head_t readers_wait;',
             '    wait_queue_head_t writers_wait;',
             '    atomic64_t read_generation;',
             '    atomic64_t write_generation;',
             '};',
             'static unsigned int capacity = 4096;',
             'module_param(capacity, uint, 0444);'])
    add('<b>Ghi:</b> ứng dụng → <font name="Code">scratch</font> → <font name="Code">ring</font>. '
        '<b>Đọc:</b> <font name="Code">ring</font> → <font name="Code">scratch</font> → ứng dụng. '
        'Nếu sao chép với ứng dụng thất bại, driver trả <font name="Code">EFAULT</font> và giữ nguyên FIFO.')
    add('<font name="Code">head</font> là chỉ số đọc, <font name="Code">tail</font> là chỉ số ghi, '
        '<font name="Code">used</font> là số byte còn trong FIFO. Đọc tiến <font name="Code">head</font> '
        'và giảm <font name="Code">used</font>. Ghi tiến <font name="Code">tail</font> '
        'và tăng <font name="Code">used</font>. Chỉ số quay về 0 khi qua cuối mảng.')
    caption('2. Bất biến của vòng đệm', 'ring-invariants', level=1)
    listing(['0 ≤ used ≤ capacity',
             '0 ≤ head, tail < capacity',
             'tail = (head + used) mod capacity'])
    add('Khi <font name="Code">head == tail</font>, vòng rỗng nếu <font name="Code">used == 0</font> '
        'và đầy nếu <font name="Code">used == capacity</font>.')
    story.append(RingDiagram())
    add('Hình 1. Trạng thái của một thiết bị: <font name="Code">capacity = 64, head = 62, tail = 2, used = 4</font>.')

    page('III. Xử lý đồng thời', 'concurrency')
    caption('1. Biến dùng chung và cách bảo vệ', 'shared-state', level=1)
    add('Mỗi thiết bị có một mutex <font name="Code">dev->lock</font> và hai hàng đợi riêng. '
        'Các luồng trên cùng thiết bị dùng chung trạng thái bên dưới.')
    grid([
        ['<b>Biến dùng chung</b>', '<b>Vai trò</b>', '<b>Khóa hoặc quy tắc truy cập</b>'],
        ['ring, scratch', 'Mảng FIFO và mảng tạm',
         'Giữ dev->lock khi đọc dữ liệu từ hoặc ghi dữ liệu vào mảng ring hay scratch.'],
        ['head, tail, used', 'Vị trí đọc, ghi và số byte đang có',
         'Giữ dev->lock khi đọc hoặc ghi các giá trị này.'],
        ['writers', 'Số <font name="Code">struct file</font> có quyền ghi',
         'Giữ dev->lock khi thay đổi hoặc đọc writers để kiểm tra EOF.'],
        ['read_generation', 'Báo reader kiểm tra lại. Tăng sau khi ghi thành công hoặc khi writer cuối đóng.',
         'Giữ dev->lock khi tăng. Đọc bằng atomic64_read(), không cần giữ mutex.'],
        ['write_generation', 'Báo writer kiểm tra lại. Tăng sau khi đọc thành công.',
         'Giữ dev->lock khi tăng. Đọc bằng atomic64_read(), không cần giữ mutex.'],
        ['readers_wait,<br/>writers_wait', 'Hàng đợi reader chờ dữ liệu và writer chờ chỗ trống',
         'Kernel quản lý việc đưa luồng vào hàng đợi và đánh thức luồng.'],
        ['capacity', 'Số byte tối đa của mỗi FIFO',
         'Đặt khi nạp module, sau đó chỉ đọc.'],
        ['cdev, devt, first_devt, sbpipe_class', 'Thông tin đăng ký và số hiệu thiết bị',
         'Thiết lập khi đăng ký thiết bị.'],
        ['ready', 'Cờ cho biết có thể mở thiết bị',
         'Bật cờ khi khởi tạo xong. Nếu open() thấy cờ đã bật, nó cũng thấy các dữ liệu đã khởi tạo trước đó.'],
    ], [150, 123, CONTENT - 273])
    caption('2. Lý do chọn mutex', 'mutex-choice', level=1)
    add('Chọn mutex vì <font name="Code">copy_to_user()</font> và <font name="Code">copy_from_user()</font> '
        'có thể gặp lỗi trang nhớ và làm luồng tạm ngủ. Spinlock không cho phép luồng ngủ khi đang giữ khóa. '
        'Giữ cùng một mutex từ lúc sao chép đến lúc cập nhật FIFO giúp luồng khác không sửa dữ liệu '
        'giữa hai bước. Cách này tuần tự hóa đọc và ghi trên cùng một thiết bị. '
        'Hai thiết bị dùng mutex riêng nên vẫn có thể đọc và ghi song song.')

    caption('3. Trình tự chờ và đánh thức của reader', 'reader-wait', level=1)
    add('<b>1.</b> Khi gọi <font name="Code">sbpipe_read()</font>, reader lấy mutex và kiểm tra FIFO. '
        'Nếu còn dữ liệu (<font name="Code">used &gt; 0</font>), reader đọc ngay. '
        'Nếu FIFO rỗng và không còn writer, hàm trả <font name="Code">0</font> (EOF). '
        'Nếu FIFO rỗng nhưng còn writer, hàm trả <font name="Code">EAGAIN</font> khi có cờ '
        '<font name="Code">O_NONBLOCK</font>. Nếu không đặt cờ đó, reader chuyển sang bước chờ bên dưới.')
    add('<b>2.</b> Nếu phải đợi, reader lưu giá trị hiện tại của <font name="Code">read_generation</font> '
        'khi đang giữ mutex. Sau đó reader '
        '<b>nhả khóa</b> rồi gọi <font name="Code">wait_event_interruptible()</font> trên '
        '<font name="Code">readers_wait</font>. Reader ngừng chờ khi <font name="Code">read_generation</font> '
        'khác giá trị đã lưu.')
    add('<b>3.</b> Sau khi ghi thành công hoặc khi đóng writer cuối, driver tăng '
        '<font name="Code">read_generation</font> khi đang giữ mutex, nhả khóa rồi đánh thức reader. '
        'Reader quay lại đầu vòng lặp để <b>khóa và kiểm tra lại</b> dữ liệu hoặc EOF.')

    caption('4. Trình tự chờ và đánh thức của writer', 'writer-wait', level=1)
    add('<b>1.</b> Khi gọi <font name="Code">sbpipe_write()</font>, writer lấy mutex rồi tính số byte trống '
        'bằng dung lượng FIFO trừ số byte đang có (<font name="Code">capacity - used</font>). '
        'Nếu yêu cầu ghi từ 1 đến 64 byte, writer chỉ ghi khi đủ chỗ cho toàn bộ dữ liệu. '
        'Nếu yêu cầu ghi hơn 64 byte và FIFO còn chỗ, writer ghi ngay số byte vừa chỗ trống rồi trả về số byte đã ghi. '
        'Nếu FIFO đầy, writer phải chờ có chỗ trống. '
        'Nếu chưa thể ghi, hàm trả <font name="Code">EAGAIN</font> khi có cờ <font name="Code">O_NONBLOCK</font>. '
        'Nếu không đặt cờ đó, writer chuyển sang bước chờ bên dưới.')
    add('<b>2.</b> Nếu phải đợi, writer lưu giá trị hiện tại của <font name="Code">write_generation</font> '
        'khi đang giữ mutex. Sau đó writer '
        '<b>nhả khóa</b> rồi chờ trên <font name="Code">writers_wait</font> đến khi '
        '<font name="Code">write_generation</font> khác giá trị đã lưu.')
    add('<b>3.</b> Sau khi đọc thành công, reader tăng <font name="Code">write_generation</font> khi đang giữ mutex, '
        'nhả khóa rồi đánh thức writer. '
        'Writer <b>khóa lại và kiểm tra lại</b> số byte trống trước khi ghi.')
    add('Ví dụ, writer cần 64 byte nhưng chỉ còn 63 byte trống. Nếu reader lấy thêm 1 byte và tăng '
        '<font name="Code">write_generation</font> từ 8 lên 9, writer thức dậy. Writer chỉ ghi nếu lúc kiểm tra lại '
        'vẫn đủ 64 byte trống.')
    add('<b>Vai trò của hai bộ đếm</b> (<font name="Code">read_generation</font> cho reader, '
        '<font name="Code">write_generation</font> cho writer): Nếu phía kia đã ghi dữ liệu, đóng writer cuối '
        'hoặc tạo chỗ trống trước khi luồng kịp ngủ, bộ đếm tương ứng đã đổi. Luồng bỏ qua bước ngủ và lấy khóa '
        'để kiểm tra lại vì luồng khác có thể đã dùng dữ liệu hoặc chỗ trống. '
        'Nếu tín hiệu ngắt chờ, driver trả <font name="Code">-ERESTARTSYS</font>.')

    page('IV. Kiểm thử', 'testing')
    caption('1. Thiết kế kiểm thử', 'test-design', level=1)
    cases = [
        ('BUILD', 'Nền tảng', 'Máy ảo ở mục I.',
         '1) Biên dịch chương trình test. 2) Biên dịch module chính và bản đối chứng.',
         '1) GCC trả 0 với -Werror. 2) Kbuild trả 0, log không có warning.'),
        ('B00', 'C2, C3', 'Chưa nạp module.',
         '1) Nạp với capacity=63. 2) Nạp không truyền capacity. 3) So /dev với sysfs, rồi gỡ.',
         '1) Nạp thất bại. 2) Mỗi FIFO có 4096 byte. 3) Hai node cùng major, minor lần lượt là 0 và 1; biến mất khi gỡ.'),
        ('B01', 'C4, H1, H4', 'FIFO rỗng.',
         '1) Gọi lseek. 2) Đọc/ghi 0 byte. 3) Writer ghi 249 byte. 4) Reader yêu cầu 13 byte. 5) Writer yêu cầu ghi thêm 65 byte. 6) Reader yêu cầu 512 byte.',
         '1) Trả -1, errno=ESPIPE. 2) Cả hai trả 0. 3) Trả 249. 4) Trả 13, đúng 13 byte đầu. 5) Trả 20 vì chỉ còn trống 20 byte. 6) Trả 256, dữ liệu đúng thứ tự.'),
        ('B02', 'C3', 'Nạp với capacity=256. Hai FIFO rỗng. Reader node 1 dùng O_NONBLOCK.',
         '1) Writer ghi đầy node 0, reader đọc node 1. 2) Đóng writer node 1 rồi đọc. 3) Mở lại writer, ghi b trên node 1. 4) Reader đọc node 0.',
         '1) Node 1 trả -1, errno=EAGAIN. 2) Trả 0. 3) Reader nhận b. 4) Trả 256 byte đúng dữ liệu gốc.'),
        ('B03', 'H2, H3', 'FIFO rỗng. Hai writer, một writer có fd dup.',
         '1) Reader đọc, đóng các fd trừ fd dup. 2) Đóng fd dup. 3) Writer mới ghi z rồi đóng; reader đọc hai lần.',
         '1) Reader vẫn chờ. 2) Reader thức, trả 0. 3) Lần đầu trả 1 và nhận z; lần sau trả 0.'),
        ('B04', 'H2, D2', 'FIFO rỗng, còn writer.',
         '1) Reader yêu cầu 1 byte. 2) Writer ghi byte 42.',
         '1) /proc xác nhận reader đang ngủ. 2) Writer xong trong 2 giây, trả 1. Reader trả 1, nhận 42.'),
        ('B05', 'H4–H6, D2', 'FIFO đầy.',
         '1) Writer yêu cầu ghi 64 byte; reader đọc 63. 2) Reader đọc thêm 1. 3) Reader đọc hết. 4) Writer ghi đầy lại, yêu cầu ghi 65 rồi reader đọc 1.',
         '1) Reader trả 63, writer vẫn chờ. 2) Writer trả 64. 3) Trả 256, 64 byte mới ở cuối. 4) Writer trả 1, chỉ thêm 1 byte.'),
        ('B06', 'H3, H7', 'Mở thiết bị với O_NONBLOCK.',
         '1) Reader đọc FIFO rỗng, còn writer. 2) Writer ghi đầy, thử ghi 1 và 65. 3) Reader đọc 63; writer thử ghi 64 và 65. 4) Reader đọc hết, đóng writer rồi đọc tiếp.',
         '1) Trả -1, errno=EAGAIN. 2) Cả hai trả -1, errno=EAGAIN. 3) Reader trả 63; ghi 64 báo EAGAIN, ghi 65 trả 63. 4) Reader trả 0.'),
        ('B07', 'H8', 'Handler SIGUSR1 không có SA_RESTART.',
         '1) Gửi SIGUSR1 cho reader đang chờ FIFO rỗng. 2) Gửi SIGUSR1 cho writer đang chờ FIFO đầy.',
         '1) read trả -1, errno=EINTR. 2) write trả -1, errno=EINTR.'),
        ('B08', 'H9', 'Mở với O_NONBLOCK. FIFO có mẫu 16 byte. Có trang cấm truy cập.',
         '1) Reader và writer dùng con trỏ lỗi, rồi vùng vắt qua hai trang. 2) Reader yêu cầu 32 byte. 3) Reader đọc tiếp.',
         '1) Bốn lời gọi trả -1, errno=EFAULT. 2) Trả 16, đúng mẫu gốc. 3) Trả -1, errno=EAGAIN.'),
        ('B09', 'H10', 'Mở thiết bị để đọc/ghi.',
         '1) poll khi FIFO rỗng. 2) Chờ POLLIN, writer ghi đầy FIFO. 3) Chờ POLLOUT, reader đọc 1 byte. 4) poll lại.',
         '1) Trả 1, cờ POLLOUT. 2) Luồng thức, cờ POLLIN. 3) Luồng thức, cờ POLLOUT. 4) Trả 1, cả POLLIN và POLLOUT.'),
        ('B10', 'H11', 'Đang giữ fd thiết bị.',
         '1) Gọi rmmod khi còn fd. 2) Đóng fd, gọi rmmod lại.',
         '1) Mã thoát khác 0, báo is in use. 2) Mã thoát 0; module, node, class và đăng ký major đều bị gỡ.'),
        ('B11', 'D1', 'Cha là reader. Con là writer.',
         '1) Writer tự mở thiết bị, ghi xy rồi đóng. 2) Đóng hết writer, reader yêu cầu 2 byte hai lần.',
         '1) write trả 2. 2) read lần đầu trả 2, nhận xy; lần sau trả 0.'),
        ('S01', 'H6, D1, §3', '4 writer, 4 reader, FIFO rỗng.',
         '1) Chạy ≥60 giây, writer ghi bản ghi 64 byte. 2) Đóng writer; reader đọc hết FIFO rồi so bản ghi.',
         '1) Mỗi write trả 64, mỗi read có dữ liệu trả 64. 2) Payload đúng, không lặp, tập đọc khớp tập ghi; read cuối trả 0.'),
        ('N01', 'D2, §3', 'Bản driver lỗi giữ mutex khi reader ngủ.',
         '1) Nạp sbpipe_fault.ko. 2) Chạy B04 trên bản lỗi. 3) Gỡ bản lỗi.',
         '1) Nạp thành công. 2) B04 trả 1, báo B04_FAIL; tín hiệu giúp kết thúc chờ. 3) rmmod trả 0.'),
        ('K01', 'D2, D3, §3', 'Bắt log trước khi nạp.',
         '1) Bắt dmesg đến khi gỡ xong. 2) Tìm oops, BUG, WARNING trong log.',
         '1) Có mốc BEGIN và FINISH. 2) Không có lỗi, ghi OK K01.'),
    ]
    add('Chạy toàn bộ bằng <font name="Code">sudo bash run-tests.sh</font>. Script trả 0 khi các ca đều đạt. '
        'Các ca kiểm tra đọc/ghi dùng FIFO 256 byte. Mã yêu cầu được giải nghĩa trong bảng đối chiếu.')

    def case_table(items):
        configured = []
        for case, requirement, initial, steps, expected in items:
            if case in {'B01', 'B03', 'B04', 'B05', 'B06', 'B07', 'B08', 'B09', 'B10', 'B11', 'S01', 'N01'}:
                initial = 'capacity=256. ' + initial
            configured.append((case, requirement, initial, steps, expected))
        grid([['<b>Ca</b>', '<b>Yêu cầu</b>', '<b>Điều kiện đầu</b>', '<b>Các bước</b>', '<b>Mong đợi để đạt</b>']] +
             [[escape(value).replace('O_NONBLOCK', '<font name="Code">O_NONBLOCK</font>')
               .replace('capacity=256', '<font name="Code">capacity=256</font>')
               for value in row] for row in configured],
             [49, 59, 96, 139, CONTENT - 343], padding=2,
             cell_style=style('case-cell', 12, 14, spaceAfter=0))

    case_table(cases)

    story.append(PageBreak())
    caption('Bảng đối chiếu đặc tả và test case')
    add('Ở mục 2 của đề, C1–C4 là bốn dòng Cấu trúc, H1–H11 là từng dòng Hành vi bắt buộc '
        'và D1–D3 là ba ý về Tính đúng đắn. §3 là Yêu cầu kiểm thử.')
    grid([
        ['<b>Mã</b>', '<b>Yêu cầu</b>', '<b>Ca kiểm tra / bằng chứng</b>'],
        ['Nền tảng', 'Linux 7.0 x86-64, nhiều CPU, build không cảnh báo', 'BUILD, platform.log'],
        ['C1', 'Một module sbpipe.ko, kế thừa simplebuf.c', 'BUILD, đối chiếu commit Lab 5'],
        ['C2', 'Hai node tự tạo, major động, cdev/class/device', 'B00, B10'],
        ['C3', 'Dung lượng cấu hình được, FIFO và trạng thái riêng', 'B00, B02 và mục II–III'],
        ['C4', 'Luồng tuần tự, lseek() trả ESPIPE', 'B01'],
        ['H1', 'Reader lấy byte cũ nhất, tối đa số byte đã yêu cầu', 'B01'],
        ['H2', 'Reader chờ khi FIFO rỗng và vẫn còn writer', 'B03, B04'],
        ['H3', 'Reader nhận EOF khi FIFO rỗng và hết writer', 'B03, B06, B11'],
        ['H4', 'Yêu cầu hơn 64 byte, FIFO còn chỗ thì writer ghi ngay phần vừa chỗ trống và trả số byte đã ghi', 'B01, B05, B06'],
        ['H5', 'FIFO đầy thì writer chờ cho đến khi có chỗ trống', 'B05'],
        ['H6', 'Writer ghi tối đa 64 byte nguyên khối, không xen byte', 'B05, B06, S01'],
        ['H7', 'O_NONBLOCK trả EAGAIN khi lẽ ra phải chờ', 'B06'],
        ['H8', 'Tín hiệu ngắt chờ trả -ERESTARTSYS trong driver', 'B07 (EINTR ở ứng dụng)'],
        ['H9', 'Con trỏ lỗi trả EFAULT, FIFO giữ nguyên', 'B08'],
        ['H10', 'poll() báo có dữ liệu hoặc có chỗ trống', 'B09'],
        ['H11', 'Gỡ bị từ chối khi còn fd, gỡ sạch sau khi đóng', 'B10'],
        ['D1', 'Reader lấy mỗi byte đúng một lần, không mất hoặc trộn byte', 'S01, kết hợp B01 và B11'],
        ['D2', 'Nhả mutex trước khi chờ để phía đánh thức lấy được khóa', 'B04, B05, K01, N01 và mục III'],
        ['D3', 'dmesg không có oops, BUG hoặc WARNING', 'K01'],
        ['§3', 'Stress tối thiểu 4 writer, 4 reader và 60 giây. Chạy B04 trên bản driver cố ý giữ mutex khi ngủ; B04 phải báo lỗi.', 'S01, N01'],
    ], [62, 267, CONTENT - 329], padding=2)

    story.append(PageBreak())
    caption('2. Kết quả kiểm thử', 'results', level=1)
    run_lines = run.splitlines()
    evidence = {
        'BUILD': 'OK BUILD',
        'B00': 'Invalid parameters (capacity=63), sau đó OK B00',
        'B10': busy_line or 'OK B10',
        'S01': stress_line or 'PASS S01',
        'N01': next((line for line in run_lines if line.startswith('B04_FAIL:')), 'OK N01'),
        'K01': 'OK K01: kernel log is clean',
    }
    result_labels = {'PASS': 'Đạt', 'FAIL': 'Không đạt'}
    result_rows = [['<b>Ca</b>', '<b>Kết quả</b>', '<b>Bằng chứng trích run.log</b>']]
    for case, *_ in cases:
        status = results.get(case)
        marker = evidence.get(case, f'PASS {case}')
        if status != 'PASS':
            marker = next((line for line in run_lines if line.startswith((f'FAIL {case}', f'FAIL: {case}'))),
                          'Xem log gốc để xác định nguyên nhân.')
        result_rows.append([case, result_labels.get(status, 'Chưa chạy'), escape(marker)])
    grid(result_rows, [55, 80, CONTENT - 135], padding=0,
         cell_style=style('result-cell', 12, 13, spaceAfter=0))
    if kernel_line:
        index = kernel_log.index(kernel_line)
        add('Trích <font name="Code">dmesg-during.log</font> khi nạp và gỡ module ở ca B00:')
        listing(kernel_log[index:index + 2])
    caption('V. Lỗi đồng thời', 'negative-control')
    fault_body = style('fault-body', 12, 14, spaceAfter=2)
    add('<b>Lỗi cố ý tạo.</b> Bản <font name="Code">sbpipe_fault.ko</font> bật '
        '<font name="Code">SBPIPE_TEST_HOLD_MUTEX</font>, khiến reader giữ mutex khi ngủ.', fault_body)
    add('<b>Hiện tượng và test phát hiện.</b> N01 chạy B04 trên bản lỗi. Writer kẹt quá 2 giây, '
        'chỉ ghi được sau khi reader nhận SIGUSR1 và nhả khóa. B04 báo <font name="Code">B04_FAIL</font>.', fault_body)
    add('<b>Xác định dòng gây lỗi.</b> Ở <font name="Code">sbpipe.c</font>, dòng 126–128 bỏ qua '
        '<font name="Code">mutex_unlock()</font> tại dòng 127 khi bật macro. Reader đến '
        '<font name="Code">wait_event_interruptible()</font> ở dòng 129 mà vẫn giữ khóa writer cần.', fault_body)
    add('<b>Cách sửa và kiểm tra lại.</b> Nhả mutex trước khi chờ. Khi thức, lấy lại mutex và kiểm tra FIFO. '
        'B04 chạy trên driver chính đạt, xác nhận writer ghi và reader nhận dữ liệu.', fault_body)
    story.append(LockErrorDiagram())
    caption('VI. Tài liệu tham khảo', 'references')
    reference_style = style('reference', 12, 14, leftIndent=20, firstLineIndent=-20, spaceAfter=2)
    add('[1] Slide thực hành trường ĐH Công Nghệ. <i>Lab 5 – Modern Character Driver</i>, mục 2.5–2.7.', reference_style)
    add('[2] Trường ĐH Công nghệ. <i>Đề bài LDD cuối kỳ 2026S1</i>, mục 2–4.', reference_style)
    if args.repo_url:
        add(f'<b>Mã nguồn</b> · <link href="{escape(args.repo_url, quote=True)}" color="#167268">{escape(args.repo_url)}</link>',
            style('repository', 12, 14, spaceAfter=0))
    else:
        add('Mã nguồn và test nằm trong repository Git đi kèm, với commit Lab 5 bceffa9.')

    page('Phụ lục · Nhật ký gốc', 'appendix')
    add('Các log đầy đủ được in bên dưới và được đính kèm PDF dưới dạng tệp gốc. '
        'Các dòng dài được xuống dòng khi hiển thị. Bản đính kèm giữ nguyên byte.')
    appendix_order = ['run.log', 'dmesg-during.log', 'dmesg.log']
    files = sorted(log_paths, key=lambda p: (
        appendix_order.index(p.name) if p.name in appendix_order else len(appendix_order), p.name))
    for path in files:
        caption(escape(path.name))
        for line in path.read_text(encoding='utf8', errors='replace').splitlines():
            # Preserve whitespace visually and wrap at a fixed monospaced column.
            chunks = wrap(line.expandtabs(4), width=70, drop_whitespace=False,
                          replace_whitespace=False, break_on_hyphens=False) or [' ']
            for chunk in chunks:
                add(escape(chunk).replace(' ', '&nbsp;'), log_style)

    raw = BytesIO()
    doc = ReportDocument(raw, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN,
                         topMargin=54, bottomMargin=49)
    doc.multiBuild(story, onFirstPage=cover, onLaterPages=page_chrome)
    raw.seek(0)
    writer = PdfWriter(clone_from=PdfReader(raw))
    for path in [*files, table_path]:
        writer.add_attachment(path.name, path.read_bytes())
    with args.output.open('wb') as output:
        writer.write(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evidence', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--fonts', type=Path, default=Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts')
    parser.add_argument('--repo-url')
    build(parser.parse_args())
