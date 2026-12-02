"""保存与导出。

支持格式：DOCX / TXT / JSON / XLSX（考试宝题库模板）。
支持独立导出（每个作业/考试一个文件）和合并导出（全部任务一个文件）。
"""

from __future__ import annotations

import json
import re
from copy import copy
from datetime import datetime
from pathlib import Path

from .models import Course, Question, TaskResult

META_FILENAME = '.course-meta.json'
EXPORT_FORMATS = ('docx', 'txt', 'json', 'xlsx')
FORMAT_LABELS = {
    'docx': 'DOCX 文档',
    'txt': 'TXT 文本',
    'json': 'JSON 数据',
    'xlsx': 'XLSX（考试宝题库）',
}

# 考试宝模板第二行表头所在的列
XLSX_COLUMNS = ('题干', '题型', 'A', 'B', 'C', 'D', 'E', 'F', 'G', 'H',
                '正确答案', '解析', '章节', '难度')

TYPE_MAP = {
    '单选题': '单选题',
    '单项选择': '单选题',
    '单选': '单选题',
    '多选题': '多选题',
    '多项选择': '多选题',
    '多项选择题': '多选题',
    '不定项选择题': '不定项选择题',
    '不定项': '不定项选择题',
    '判断题': '判断题',
    '填空题': '填空题',
    '简答题': '简答题',
    '论述题': '论述题',
    '计算题': '计算题',
    '名词解释': '简答题',
}

XLSX_MAX_OPTIONS = 8


class ExportError(RuntimeError):
    """导出参数或模板错误。"""


def safe_filename(value: str, fallback: str = '未命名', max_length: int = 80) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', value or '')
    value = re.sub(r'\s+', ' ', value).strip(' .')
    return value[:max_length] or fallback


def course_folder(root: Path, course: Course) -> Path:
    """找到（必要时创建）本课程专属子文件夹。"""
    root.mkdir(parents=True, exist_ok=True)
    base_name = safe_filename(course.name, f'课程_{course.course_id}')
    folder = root / base_name
    meta_path = folder / META_FILENAME
    if folder.exists() and meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding='utf-8'))
        except (ValueError, OSError):
            meta = {}
        if meta.get('key') and meta.get('key') != course.key:
            folder = root / f'{base_name}_{safe_filename(course.class_id, "class")}'
            meta_path = folder / META_FILENAME
    folder.mkdir(parents=True, exist_ok=True)
    if not meta_path.exists():
        meta_path.write_text(
            json.dumps({
                'key': course.key,
                'course_id': course.course_id,
                'class_id': course.class_id,
                'course_name': course.name,
                'school': course.school,
                'teacher': course.teacher,
            }, ensure_ascii=False, indent=2),
            encoding='utf-8',
        )
    return folder


def default_xlsx_template() -> Path | None:
    """按优先级查找考试宝模板。"""
    here = Path(__file__).resolve().parent.parent
    candidates = [
        here / 'kaoshibaoExcel20221101.xlsx',
        Path('/storage/emulated/0/Download/termux/chaoxing-task-crawler/kaoshibaoExcel20221101.xlsx'),
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None


# ---------------------------------------------------------------- DOCX / TXT
def _set_font(run, name: str = '微软雅黑', size: int = 12, bold: bool = False, color=None) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt

    run.font.name = name
    run._element.rPr.rFonts.set(qn('w:eastAsia'), name)
    run.font.size = Pt(size)
    run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color


def _add_paragraph(doc, text: str, *, size: int = 12, bold: bool = False,
                   color=None, align=None, space_after: int = 2):
    from docx.shared import Pt

    paragraph = doc.add_paragraph()
    if align is not None:
        paragraph.alignment = align
    paragraph.paragraph_format.space_after = Pt(space_after)
    run = paragraph.add_run(text)
    _set_font(run, size=size, bold=bold, color=color)
    return paragraph


def _question_header(question: Question) -> str:
    header = f'{question.number}. '
    if question.qtype:
        header += f'[{question.qtype}] '
    if question.score:
        header += f'（{question.score}） '
    header += question.stem
    return header


def _docx_question(doc, question: Question, include_own: bool) -> None:
    from docx.shared import RGBColor

    _add_paragraph(doc, _question_header(question), size=12, bold=True)
    for option in question.options:
        _add_paragraph(doc, f'    {option}', size=11)

    if question.parsed:
        if include_own and question.my_answer:
            _add_paragraph(doc, f'    我的答案：{question.my_answer}', size=11,
                           color=RGBColor(0x66, 0x66, 0x66))
        _add_paragraph(doc, f'    正确答案：{question.answer}', size=11, bold=True,
                       color=RGBColor(0x1E, 0x7B, 0x34))
        if include_own and question.earned_score:
            _add_paragraph(doc, f'    本题得分：{question.earned_score}', size=11,
                           color=RGBColor(0x8A, 0x4B, 0x00))
    else:
        # 平台未提供正确答案：保留自己的答案，并补充满分/得分。
        if question.my_answer:
            _add_paragraph(doc, f'    我的答案：{question.my_answer}', size=11,
                           color=RGBColor(0x66, 0x66, 0x66))
        _add_paragraph(doc, '    正确答案：（平台未提供/未识别）', size=11,
                       color=RGBColor(0xC0, 0x00, 0x00))
        if question.score:
            _add_paragraph(doc, f'    本题满分：{question.score}', size=11)
        if question.earned_score:
            _add_paragraph(doc, f'    本题得分：{question.earned_score}', size=11,
                           color=RGBColor(0x8A, 0x4B, 0x00))


def _docx_task_intro(doc, course: Course, result: TaskResult, include_own: bool) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import RGBColor

    item = result.item
    title = doc.add_heading(item.name, level=1)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in title.runs:
        _set_font(run, size=16, bold=True)
    meta = (f'类型：{item.kind_label}    状态：{item.status or "未知"}    '
            f'题目数量：{result.total}    导出时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}')
    _add_paragraph(doc, meta, size=10, color=RGBColor(0x55, 0x55, 0x55),
                   align=WD_ALIGN_PARAGRAPH.CENTER)


def _write_docx_task(path: Path, course: Course, result: TaskResult, include_own: bool) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import RGBColor

    doc = Document()
    title = doc.add_heading(result.item.name, level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in title.runs:
        _set_font(run, size=18, bold=True)
    _add_paragraph(doc, f'课程：{course.name}', size=10,
                   color=RGBColor(0x55, 0x55, 0x55), align=WD_ALIGN_PARAGRAPH.CENTER)
    _add_paragraph(doc, (f'类型：{result.item.kind_label}    状态：{result.item.status or "未知"}    '
                         f'题目数量：{result.total}    导出时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}'),
                   size=10, color=RGBColor(0x55, 0x55, 0x55), align=WD_ALIGN_PARAGRAPH.CENTER)
    if not include_own:
        _add_paragraph(doc, '（已按选择隐藏“我的答案”）', size=9,
                       color=RGBColor(0x99, 0x99, 0x99), align=WD_ALIGN_PARAGRAPH.CENTER)

    if not result.questions:
        doc.add_paragraph()
        for diagnostic in result.diagnostics or ['没有可导出的题目']:
            _add_paragraph(doc, f'说明：{diagnostic}', size=12, color=RGBColor(0xC0, 0x00, 0x00))
    else:
        doc.add_paragraph()
        for question in result.questions:
            _docx_question(doc, question, include_own)
        if result.diagnostics:
            doc.add_paragraph()
            _add_paragraph(doc, '导出说明：', size=10, bold=True)
            for diagnostic in result.diagnostics:
                _add_paragraph(doc, f'· {diagnostic}', size=10, color=RGBColor(0x66, 0x66, 0x66))
    doc.save(str(path))


def _write_docx_merged(path: Path, course: Course, results: list[TaskResult],
                       include_own: bool) -> None:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import RGBColor

    doc = Document()
    title = doc.add_heading(f'{course.name} - 作业/考试合集', level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in title.runs:
        _set_font(run, size=18, bold=True)
    total_questions = sum(result.total for result in results)
    _add_paragraph(doc, (f'课程：{course.name}    任务数：{len(results)}    '
                         f'题目总数：{total_questions}    导出时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}'),
                   size=10, color=RGBColor(0x55, 0x55, 0x55), align=WD_ALIGN_PARAGRAPH.CENTER)
    if not include_own:
        _add_paragraph(doc, '（已按选择隐藏“我的答案”）', size=9, color=RGBColor(0x99, 0x99, 0x99),
                       align=WD_ALIGN_PARAGRAPH.CENTER)

    for index, result in enumerate(results):
        if index:
            doc.add_page_break()
        _docx_task_intro(doc, course, result, include_own)
        if not result.questions:
            for diagnostic in result.diagnostics or ['没有可导出的题目']:
                _add_paragraph(doc, f'说明：{diagnostic}', size=11, color=RGBColor(0xC0, 0x00, 0x00))
            continue
        doc.add_paragraph()
        for question in result.questions:
            _docx_question(doc, question, include_own)
        if result.diagnostics:
            _add_paragraph(doc, '导出说明：', size=10, bold=True)
            for diagnostic in result.diagnostics:
                _add_paragraph(doc, f'· {diagnostic}', size=10, color=RGBColor(0x66, 0x66, 0x66))
    doc.save(str(path))


def _txt_question_lines(question: Question, include_own: bool) -> list[str]:
    lines = [_question_header(question)]
    lines.extend(f'    {option}' for option in question.options)
    if question.parsed:
        if include_own and question.my_answer:
            lines.append(f'    我的答案：{question.my_answer}')
        lines.append(f'    正确答案：{question.answer}')
        if include_own and question.earned_score:
            lines.append(f'    本题得分：{question.earned_score}')
    else:
        if question.my_answer:
            lines.append(f'    我的答案：{question.my_answer}')
        lines.append('    正确答案：（平台未提供/未识别）')
        if question.score:
            lines.append(f'    本题满分：{question.score}')
        if question.earned_score:
            lines.append(f'    本题得分：{question.earned_score}')
    lines.append('')
    return lines


def _write_txt_task(path: Path, course: Course, result: TaskResult, include_own: bool) -> None:
    item = result.item
    lines = [
        item.name,
        '=' * 40,
        f'课程：{course.name}',
        f'类型：{item.kind_label}    状态：{item.status or "未知"}',
        f'题目数量：{result.total}',
        f'导出时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}',
        '',
    ]
    if not result.questions:
        lines.append('无法抓取内容：')
        for diagnostic in result.diagnostics or ['没有可导出的题目']:
            lines.append(f'· {diagnostic}')
    for question in result.questions:
        lines.extend(_txt_question_lines(question, include_own))
    if result.diagnostics:
        lines.append('导出说明：')
        lines.extend(f'· {diagnostic}' for diagnostic in result.diagnostics)
    path.write_text('\n'.join(lines), encoding='utf-8')


def _write_txt_merged(path: Path, course: Course, results: list[TaskResult],
                      include_own: bool) -> None:
    total_questions = sum(result.total for result in results)
    lines = [
        f'{course.name} - 作业/考试合集',
        '=' * 50,
        f'课程：{course.name}',
        f'任务数：{len(results)}    题目总数：{total_questions}',
        f'导出时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}',
        '',
    ]
    for index, result in enumerate(results):
        if index:
            lines.append('')
        lines.append('#' * 46)
        lines.append(f'【{result.item.kind_label}】{result.item.name}')
        lines.append(f'状态：{result.item.status or "未知"}    题目数量：{result.total}')
        lines.append('#' * 46)
        lines.append('')
        if not result.questions:
            for diagnostic in result.diagnostics or ['没有可导出的题目']:
                lines.append(f'说明：{diagnostic}')
            continue
        for question in result.questions:
            lines.extend(_txt_question_lines(question, include_own))
        if result.diagnostics:
            lines.extend(f'· {diagnostic}' for diagnostic in result.diagnostics)
    path.write_text('\n'.join(lines), encoding='utf-8')


# ---------------------------------------------------------------- JSON
def _question_payload(question: Question, include_own: bool) -> dict:
    keep_my_answer = bool(question.my_answer) and (include_own or not question.parsed)
    return {
        'number': question.number,
        'type': question.qtype,
        'full_score': question.score,
        'earned_score': question.earned_score,
        'stem': question.stem,
        'options': list(question.options),
        'my_answer': question.my_answer if keep_my_answer else '',
        'correct_answer': question.answer,
        'answer_source': 'official' if question.parsed else ('self' if question.my_answer else 'none'),
        'status': question.status,
    }


def _task_payload(result: TaskResult, include_own: bool) -> dict:
    return {
        'name': result.item.name,
        'kind': result.item.kind,
        'kind_label': result.item.kind_label,
        'status': result.item.status,
        'item_id': result.item.item_id,
        'question_count': result.total,
        'questions': [_question_payload(question, include_own) for question in result.questions],
    }


def _course_payload(course: Course) -> dict:
    return {
        'course_id': course.course_id,
        'class_id': course.class_id,
        'name': course.name,
        'teacher': course.teacher,
        'school': course.school,
    }


def _write_json(path: Path, course: Course, results: list[TaskResult],
                merged: bool, include_own: bool) -> None:
    payload = {
        'course': _course_payload(course),
        'exported_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'merged': merged,
        'task_count': len(results),
        'tasks': [_task_payload(result, include_own) for result in results],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')


# ---------------------------------------------------------------- XLSX
def _strip_option_prefix(option: str) -> str:
    return re.sub(r'^\s*[A-Ha-h]\s*[.、:：]\s*', '', option or '').strip()


def _answer_to_cell(answer: str, qtype: str, options: list[str]) -> str:
    """把答案解析成考试宝可识别的答案（选择题用字母，判断题 A=对/B=错）。"""
    answer = (answer or '').strip()
    if not answer:
        return ''
    if '判断' in (qtype or ''):
        text = answer.replace(' ', '')
        if any(key in text for key in ('错', '错误', '×', '否', 'F', 'false')):
            return 'B'
        if any(key in text for key in ('对', '正确', '√', '是', 'T', 'true')):
            return 'A'
    # “B. 职业道德” / “A. xx；C. yy” 这类补全后的答案
    if re.search(r'[A-H]\s*[.、]', answer):
        letters = re.findall(r'(?:^|[；;、,，\s])([A-H])\s*[.、]', answer)
        if letters:
            return ''.join(dict.fromkeys(letters))
    compact = re.sub(r'[\s,，、;；/]+', '', answer).upper()
    if re.fullmatch(r'[A-H]+', compact):
        return compact
    # 单选题答案可能只写了选项文本，反查字母
    if '选择题' in (qtype or '') or qtype in ('单选题', '多选题'):
        for index, option in enumerate(options):
            if _strip_option_prefix(option) == answer:
                return chr(ord('A') + index)
    return answer


def _xlsx_option_value(option: str) -> str:
    text = _strip_option_prefix(option)
    # 判断题常见写法 “A. 对” → “对”
    return text


def _xlsx_analysis(question: Question, include_own: bool) -> str:
    parts: list[str] = []
    if question.parsed:
        if include_own and question.my_answer:
            parts.append(f'我的答案：{question.my_answer}')
        if include_own and question.earned_score:
            parts.append(f'本题得分：{question.earned_score}')
    else:
        if question.my_answer:
            parts.append(f'我的答案：{question.my_answer}')
        parts.append('平台未提供正确答案')
        if question.score:
            parts.append(f'本题满分：{question.score}')
        if question.earned_score:
            parts.append(f'本题得分：{question.earned_score}')
    return '；'.join(parts)


def _xlsx_row(result: TaskResult, question: Question, include_own: bool,
              merged: bool) -> list:
    qtype = TYPE_MAP.get(question.qtype, question.qtype or '')
    options = [_xlsx_option_value(option) for option in question.options]
    if qtype == '判断题' and len(options) < 2:
        options = ['对', '错']
    options = options[:XLSX_MAX_OPTIONS]
    options += [''] * (XLSX_MAX_OPTIONS - len(options))

    if question.parsed:
        answer_cell = _answer_to_cell(question.answer, qtype, question.options)
    elif question.my_answer:
        answer_cell = _answer_to_cell(question.my_answer, qtype, question.options)
    else:
        answer_cell = ''

    return [
        question.stem,
        qtype,
        *options,
        answer_cell,
        _xlsx_analysis(question, include_own),
        result.item.name if merged else '',
        '',
    ]


def _write_xlsx(path: Path, course: Course, results: list[TaskResult],
                merged: bool, include_own: bool, template: Path | None) -> None:
    try:
        import openpyxl
    except ImportError as error:
        raise ExportError('导出 XLSX 需要安装 openpyxl，请执行 pip install -r requirements.txt') from error

    template = Path(template) if template else default_xlsx_template()
    if not template or not template.exists():
        raise ExportError(
            '未找到考试宝 XLSX 模板 kaoshibaoExcel20221101.xlsx；'
            '请将模板放到项目目录，或用 --xlsx-template 指定路径'
        )

    workbook = openpyxl.load_workbook(str(template))
    if not workbook.worksheets:
        raise ExportError('XLSX 模板中没有工作表')
    sheet = workbook.worksheets[0]

    # 记录模板示例行的样式，再清空示例数据（保留第 1 行说明和第 2 行表头）。
    sample_styles = []
    if sheet.max_row >= 3:
        for column in range(1, len(XLSX_COLUMNS) + 1):
            sample_styles.append(copy(sheet.cell(row=3, column=column)._style))
        sheet.delete_rows(3, sheet.max_row - 2)

    row_index = 3
    for result in results:
        for question in result.questions:
            values = _xlsx_row(result, question, include_own, merged)
            for column, value in enumerate(values, start=1):
                cell = sheet.cell(row=row_index, column=column, value=value)
                if sample_styles and column <= len(sample_styles):
                    cell._style = copy(sample_styles[column - 1])
            row_index += 1

    sheet.freeze_panes = 'A3'
    workbook.save(str(path))


# ---------------------------------------------------------------- 统一入口
def _merged_filename(course: Course, suffix: str) -> str:
    return f'{safe_filename(course.name, "课程")}-合并.{suffix}'


def save_result(root: Path, course: Course, result: TaskResult, fmt: str = 'docx',
                include_own: bool = True, xlsx_template: Path | None = None) -> Path:
    """把单个作业/考试保存到课程子文件夹，返回文件路径。"""
    if fmt not in EXPORT_FORMATS:
        raise ExportError(f'不支持的导出格式：{fmt}')
    folder = course_folder(root, course)
    base = safe_filename(result.item.name, fallback='任务_' + result.item.item_id)
    path = folder / f'{base}.{fmt}'
    if fmt == 'docx':
        try:
            _write_docx_task(path, course, result, include_own)
        except ImportError:
            path = path.with_suffix('.txt')
            _write_txt_task(path, course, result, include_own)
    elif fmt == 'txt':
        _write_txt_task(path, course, result, include_own)
    elif fmt == 'json':
        _write_json(path, course, [result], merged=False, include_own=include_own)
    else:
        _write_xlsx(path, course, [result], merged=False, include_own=include_own,
                    template=xlsx_template or default_xlsx_template())
    result.output_file = str(path)
    return path


def save_merged(root: Path, course: Course, results: list[TaskResult], fmt: str = 'docx',
                include_own: bool = True, xlsx_template: Path | None = None) -> Path:
    """把全部选中任务合并保存为一个文件。"""
    if fmt not in EXPORT_FORMATS:
        raise ExportError(f'不支持的导出格式：{fmt}')
    folder = course_folder(root, course)
    path = folder / _merged_filename(course, fmt)
    if fmt == 'docx':
        try:
            _write_docx_merged(path, course, results, include_own)
        except ImportError:
            path = path.with_suffix('.txt')
            _write_txt_merged(path, course, results, include_own)
    elif fmt == 'txt':
        _write_txt_merged(path, course, results, include_own)
    elif fmt == 'json':
        _write_json(path, course, results, merged=True, include_own=include_own)
    else:
        _write_xlsx(path, course, results, merged=True, include_own=include_own,
                    template=xlsx_template or default_xlsx_template())
    return path
