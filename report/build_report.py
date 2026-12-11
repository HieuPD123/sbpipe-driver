"""Build the Vietnamese sbpipe report and attach the original validation logs."""

import argparse
import csv
import os
import re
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
                                Spacer, Table, TableStyle)


INK = colors.HexColor('#152333')
SECONDARY = colors.HexColor('#405565')
ACCENT = colors.HexColor('#167268')
LINE = colors.HexColor('#cfdae0')
MARGIN = 45
CONTENT = A4[0] - 2 * MARGIN - 12


def register_fonts(directory):
    for name, file in [('Body', 'arial.ttf'), ('BodyBold', 'arialbd.ttf'),
                       ('Code', 'consola.ttf'), ('CodeBold', 'consolab.ttf')]:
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
        for i, value in enumerate(['C', 'D', '', '', '', '', 'A', 'B']):
            x = left + i * cell
            c.setFillColor(ACCENT if value else colors.white)
            c.setStrokeColor(LINE)
            c.rect(x, bottom, cell, 29, stroke=1, fill=1)
            c.setFillColor(colors.white if value else SECONDARY)
            c.setFont('Code', 12)
            c.drawCentredString(x + cell / 2, bottom + 10, value or '·')
            c.setFillColor(SECONDARY)
            c.drawCentredString(x + cell / 2, bottom - 15, str(i))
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
        c.drawString(left, 13, 'Thứ tự đọc A → B → C → D. Chỉ số 7 nối lại chỉ số 0.')


def footer(canvas, doc):
    canvas.setTitle('sbpipe | Báo cáo bài tập lớn')
    canvas.setStrokeColor(LINE)
    canvas.line(MARGIN, 35, A4[0] - MARGIN, 35)
    canvas.setFillColor(SECONDARY)
    canvas.setFont('Body', 10)
    canvas.drawString(MARGIN, 20, 'LẬP TRÌNH ĐIỀU KHIỂN THIẾT BỊ  /  SBPIPE')
    canvas.drawRightString(A4[0] - MARGIN, 20, str(doc.page))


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
    title = style('title', 31, 36, 'BodyBold', spaceAfter=12)
    heading = style('heading', 19, 24, 'BodyBold', spaceAfter=10)
    sub = style('sub', 13, 17, 'BodyBold', spaceBefore=8, spaceAfter=4, keepWithNext=1)
    code = style('code', 12, 15, 'Code', spaceAfter=6, splitLongWords=1)
    log_style = style('appendix', 12, 14, 'Code', splitLongWords=1)

    def add(text, which=body):
        story.append(Paragraph(text, which))

    def caption(text):
        add(text, sub)

    def page(label):
        story.append(PageBreak())
        add(label, heading)

    def grid(rows, widths):
        cells = [[Paragraph(value, body) for value in row] for row in rows]
        table = Table(cells, colWidths=widths, repeatRows=1, hAlign='LEFT')
        table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e2efed')),
            ('LINEBELOW', (0, 0), (-1, -1), 0.4, LINE),
            ('TOPPADDING', (0, 0), (-1, -1), 6),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ]))
        story.append(table)

    add('BÀI TẬP LỚN CUỐI HỌC PHẦN', sub)
    add('sbpipe', title)
    add('Hai luồng FIFO độc lập trong một module thiết bị ký tự.', heading)
    caption('1. Nền tảng và cách chạy')
    add(f'Máy ảo {escape(os_name)} x86-64 chạy trên QEMU, {escape(platform[1])} vCPU. '
        f'Kernel ghi nhận qua <font name="Code">uname -r</font> là <b>{escape(kernel)}</b>. '
        'Module được biên dịch trong guest với headers trùng phiên bản kernel.')
    for command in ['make module', 'sudo insmod ./sbpipe.ko capacity=256', 'sudo rmmod sbpipe',
                    'sudo bash run-tests.sh']:
        add(escape(command), code)
    caption('2. Chuyển đổi từ simplebuf')
    add('Mã nền Lab 5 cung cấp major động, cdev, class và ánh xạ inode sang trạng thái thiết bị. '
        'Bản sbpipe tạo hai minor, chuyển I/O theo offset thành FIFO tiêu thụ dữ liệu, và thêm đồng bộ. '
        'Mỗi node có một cấu trúc riêng, từ vùng nhớ đệm đến mutex và hàng đợi.')
    story.append(RingDiagram())
    story.append(Spacer(1, 6))
    add('Hình 1. Vòng đệm minh họa của một thiết bị. Với dung lượng C, '
        '0 ≤ used ≤ C, head và tail luôn nhỏ hơn C, tail = (head + used) mod C. '
        'Khi head bằng tail, used phân biệt trạng thái rỗng và đầy.')

    page('3. Xử lý đồng thời')
    grid([
        ['<b>Biến dùng chung</b>', '<b>Khóa hoặc quy tắc truy cập</b>'],
        ['ring, scratch, head, tail, used', 'Mutex mỗi thiết bị. Giữ trong lúc sao chép và cập nhật FIFO.'],
        ['writers', 'Cùng mutex. Đếm theo lần mở có FMODE_WRITE; release chạy khi tham chiếu cuối đóng.'],
        ['read_generation, write_generation', 'Tăng dưới mutex. Đọc bằng atomic64 để điều kiện wait queue có thể kiểm tra ngoài mutex.'],
        ['readers_wait, writers_wait', 'Wait queue của kernel quản lý đăng ký và đánh thức. Mỗi thiết bị có một cặp.'],
        ['capacity, devt, ready', 'Capacity chỉ đọc sau khi nạp. Thông tin thiết bị khởi tạo trước khi cờ ready được công bố.'],
    ], [185, CONTENT - 185])
    caption('Trình tự chờ và đánh thức')
    add('<b>Reader.</b> Khóa, kiểm tra dữ liệu và writer. FIFO rỗng còn writer thì chụp thế hệ đọc, nhả mutex và chờ '
        'thế hệ đổi. Writer ghi thành công hoặc writer cuối đóng sẽ tăng thế hệ dưới mutex, nhả khóa rồi đánh thức reader.')
    add('<b>Writer.</b> Khóa, kiểm tra đủ chỗ cho ghi nguyên tử hoặc ít nhất một ô cho ghi lớn. Nếu thiếu chỗ, chụp thế hệ '
        'ghi, nhả mutex rồi chờ. Reader đọc thành công sẽ tăng thế hệ ghi và đánh thức writer sau khi nhả khóa.')
    add('Hai phía đều khóa và kiểm tra lại điều kiện khi thức. Thế hệ giúp phát hiện thay đổi ngay cả khi nó xảy ra giữa '
        'lúc nhả khóa và lúc bắt đầu chờ. Mutex cho phép sao chép user có thể gây page fault. Trạng thái FIFO chỉ cập nhật '
        'khi sao chép thành công, và không giữ mutex trong lúc chờ FIFO.')
    add('Poll đăng ký vào cả hai hàng đợi trước khi lấy trạng thái dưới mutex. Khi không chặn, điều kiện chưa thỏa trả '
        'EAGAIN. Khi chờ bị ngắt, driver trả -ERESTARTSYS. Không dùng spinlock trong driver.')

    page('4. Thiết kế kiểm thử')
    cases = [
        ('BUILD', 'Biên dịch', 'Dọn và build lại. Phải thành công, không có cảnh báo.'),
        ('B00', 'Thiết bị và capacity', 'Từ chối 63, nạp mặc định 4096, kiểm tra node ký tự và cặp major/minor rồi gỡ sạch.'),
        ('B01', 'FIFO, quấn vòng, stream', 'Ghi 249, đọc 13, ghi yêu cầu 65, đọc 256. Phải ghi ngắn 20 và giữ đúng thứ tự; lseek trả ESPIPE.'),
        ('B02', 'Cách ly thiết bị', 'Làm đầy node 0. Node 1 vẫn có EAGAIN hoặc EOF theo writer riêng và trao đổi được dữ liệu.'),
        ('B03', 'EOF trên FIFO rỗng', 'Chặn reader, đóng các writer gồm fd dup. Chỉ writer cuối làm reader thức và trả 0. Nếu còn dữ liệu thì đọc trước EOF.'),
        ('B04', 'Đọc chặn', 'Xác nhận reader ngủ, cho writer gửi một byte. Writer hoàn thành trong thời hạn và reader nhận byte đúng.'),
        ('B05', 'Ghi chặn và nguyên tử', 'FIFO đầy. Giải phóng 63 rồi 1 byte để ghi đủ 64. Với ghi 65, giải phóng 1 byte thì ghi ngắn đúng 1.'),
        ('B06', 'I/O không chặn', 'Ép đọc rỗng và ghi đầy. Đúng trường hợp phải trả EAGAIN. Ghi 64 với 63 chỗ trả EAGAIN, ghi 65 trả 63.'),
        ('B07', 'Tín hiệu khi chờ', 'Gửi SIGUSR1 cho reader rỗng và writer đầy đã ngủ. Ứng dụng phải nhận EINTR ở cả hai hướng.'),
        ('B08', 'Con trỏ lỗi', 'Đặt mẫu vào FIFO, thử đọc/ghi qua vùng PROT_NONE, kể cả qua ranh giới trang. Phải EFAULT và giữ nguyên mẫu.'),
        ('B09', 'Poll', 'Kiểm tra rỗng, đầy và còn một chỗ. Hai poller phải thức đúng lúc đọc hoặc ghi được.'),
        ('B10', 'Gỡ module', 'Giữ fd để rmmod bị từ chối. Đóng fd rồi gỡ, xác nhận node, class và đăng ký đều biến mất.'),
        ('B11', 'Hai tiến trình', 'Con tự mở thiết bị và ghi xy. Cha phải đọc đúng xy rồi EOF khi mọi writer đóng.'),
        ('S01', 'Mất, lặp và trộn byte', 'Bốn writer và bốn reader, ≥60 giây, bản ghi 64 byte. So payload, bitmap và số đã ghi sau khi vét FIFO.'),
        ('N01', 'Đối chứng lỗi đồng thời', 'Nạp bản thử giữ khóa khi đợi. B04 phải thất bại đúng bằng chứng; tín hiệu giải phóng chờ và cho gỡ module.'),
        ('K01', 'Log kernel sạch', 'Bắt log trước khi nạp đến sau khi gỡ. Oops, BUG hoặc WARNING làm ca thất bại.'),
    ]
    add('Mỗi hàng nối một ca với yêu cầu cần chứng minh và điều kiện đạt. Các ca C bắt đầu với FIFO rỗng, '
        'dung lượng 256 byte. Ca ghi rõ cấu hình khác sẽ tự nạp module tương ứng.')

    def case_table(items):
        grid([['<b>Ca</b>', '<b>Yêu cầu</b>', '<b>Bước và tiêu chí đạt</b>']] +
             [[case, requirement, escape(steps)] for case, requirement, steps in items],
             [56, 132, CONTENT - 188])

    case_table(cases[:8])
    page('4. Thiết kế kiểm thử (tiếp)')
    case_table(cases[8:])

    page('5. Kết quả kiểm thử')
    for index in range(0, len(cases), 4):
        row = cases[index:index + 4]
        add(' &nbsp;&nbsp; '.join(f'<b>{case}</b> {escape(results.get(case, "CHƯA CHẠY"))}'
                                 for case, _, _ in row), code)
    if stress_line:
        match = re.search(r', (\d+\.\d+) s, (\d+) records, (\d+) bytes', stress_line)
        if match:
            seconds, count, byte_count = match.groups()
            duration = seconds.replace('.', ',')
            records = f'{int(count):,}'.replace(',', '.')
            byte_total = f'{int(byte_count):,}'.replace(',', '.')
            add(f'<b>S01.</b> Tám thread hoàn thành trong {duration} giây. '
                f'Tập đọc khớp {records} bản ghi ({byte_total} byte) đã ghi thành công.')
    if kernel_line:
        add('Dòng log kernel khi nạp với dung lượng mặc định:')
        add(escape(kernel_line), code)
    if busy_line:
        add('Thông báo của lần gỡ khi vẫn giữ fd:')
        add(escape(busy_line), code)
    if results.get('K01') == 'PASS':
        add('Log kernel theo dõi trong suốt lượt chạy không có oops, BUG hoặc WARNING.')
    caption('6. Lỗi đồng thời và cách định vị')
    add('Trong module đối chứng, nhánh SBPIPE_TEST_HOLD_MUTEX bỏ thao tác nhả mutex ngay trước '
        'wait_event_interruptible() của sbpipe_read(). B04 quan sát writer kẹt trong write() và chỉ '
        'xong sau khi gửi SIGUSR1 tới reader. Điều này định vị lỗi ở thứ tự giữ khóa: writer cần '
        'chính mutex mà reader giữ. Bản đúng nhả mutex trước khi chờ rồi kiểm tra lại sau khi thức.')
    if 'B04_FAIL:' in run:
        add('B04_FAIL: writer blocked until the reader received SIGUSR1', code)
    caption('7. Tài liệu tham khảo')
    add('Lab 5 – Modern Character Driver, mục 2.5–2.7. Đề bài LDD cuối kỳ 2026S1, mục 2–4. '
        '<link href="https://docs.kernel.org/7.0/kbuild/modules.html" color="#167268">Linux 7.0 Kbuild</link> '
        'và <link href="https://docs.kernel.org/7.0/driver-api/basics.html" color="#167268">Driver Basics</link>.')
    if args.repo_url:
        add(f'Repository: <link href="{escape(args.repo_url, quote=True)}">{escape(args.repo_url)}</link>')
    else:
        add('Mã nguồn và test nằm trong repository Git đi kèm, với commit Lab 5 bceffa9.')

    page('Phụ lục · Nhật ký gốc')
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
    SimpleDocTemplate(raw, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN,
                      topMargin=45, bottomMargin=49).build(story, onFirstPage=footer, onLaterPages=footer)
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
