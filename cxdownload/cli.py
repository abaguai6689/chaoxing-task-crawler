"""交互式命令行：登录 → 选择课程 → 识别作业/考试 → 抓取 → 选择导出方式与格式。"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import requests

from . import ui
from .courses import CourseService
from .exporter import (EXPORT_FORMATS, FORMAT_LABELS, ExportError, save_merged,
                       save_result)
from .models import Course, TaskItem, TaskResult
from .session import ChaoxingError, ChaoxingSession, LoginError, SessionExpiredError
from .tasks import TaskService

PROJECT_NAME = '学习通作业/考试抓取工具'
FORMAT_KEYS = list(EXPORT_FORMATS)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='chaoxing-task-crawler',
        description='登录学习通，识别账号下全部课程（排除已结课），抓取指定课程的作业与考试。',
    )
    parser.add_argument('--username', help='手机号；省略时启动后输入')
    parser.add_argument('--password', help='密码；省略时启动后输入（输入时可见）')
    parser.add_argument('--output-dir', default='downloads', help='下载根目录，默认 ./downloads')
    parser.add_argument('--format', default='docx',
                        help='导出格式，可逗号组合：docx,txt,json,xlsx；默认 docx')
    parser.add_argument('--xlsx-template', default='',
                        help='考试宝 XLSX 模板路径；默认使用项目内的 kaoshibaoExcel20221101.xlsx')
    parser.add_argument('--delay', type=float, default=0.4,
                        help='每次抓取之间的间隔秒数，默认 0.4')
    return parser


def parse_formats(raw: str) -> list[str]:
    formats: list[str] = []
    for chunk in (raw or '').replace('，', ',').split(','):
        fmt = chunk.strip().lower()
        if not fmt:
            continue
        if fmt not in EXPORT_FORMATS:
            raise ExportError(f'不支持的导出格式：{fmt}（可选：{", ".join(EXPORT_FORMATS)}）')
        if fmt not in formats:
            formats.append(fmt)
    return formats or ['docx']


# --------------------------------------------------------------------- 登录
def login_flow(session: ChaoxingSession, username: str = '', password: str = '',
               interactive: bool = True) -> None:
    attempts = 3 if interactive else 1
    error_message = ''
    for attempt in range(attempts):
        if interactive and attempt > 0:
            print(ui.warn('登录失败，请重新输入。'))
        if not username:
            username = ui.ask('请输入手机号: ').strip()
        if not password:
            password = ui.ask('请输入密码（输入时可见）: ')
        print(ui.dim('正在登录...'))
        try:
            account = session.login(username, password)
        except LoginError as error:
            error_message = str(error)
            username, password = '', ''
            continue
        print(ui.ok(f'登录成功：{account.name or account.uid}'))
        return
    raise LoginError(error_message or '登录失败')


def show_account_school(session: ChaoxingSession) -> None:
    try:
        schools = session.get_schools()
    except ChaoxingError:
        return
    if schools:
        session.account.school = schools[0][1]
        print(ui.dim(f'学校：{schools[0][1]}'))


# --------------------------------------------------------------------- 菜单
def print_banner() -> None:
    print(ui.title('=' * 58))
    print(ui.title(f'  {PROJECT_NAME}'))
    print(ui.title('=' * 58))


def print_courses(courses: list[Course]) -> None:
    print()
    print(ui.title(f'共获取到 {len(courses)} 门课程（已排除已结课课程）：'))
    duplicate_names = {
        course.name for course in courses
        if sum(1 for other in courses if other.name == course.name) > 1
    }
    for index, course in enumerate(courses, start=1):
        if course.name in duplicate_names:
            info = f'班级 {course.class_id}'
            if course.teacher:
                info = f'{course.teacher} · {info}'
        else:
            info = course.describe()
        suffix = ui.dim(f'  [{info}]') if info else ''
        print(f'  {index:>2}. {course.name}{suffix}')
    print('   0. 退出')


def print_items(course: Course, items: list[TaskItem]) -> None:
    works = sum(1 for item in items if item.kind == 'work')
    exams = len(items) - works
    print()
    print(ui.title(f'课程：{course.name}'))
    print(f'识别到 {ui.ok(str(works))} 份作业、{ui.ok(str(exams))} 场考试：')
    for index, item in enumerate(items, start=1):
        tag = ui.colorize('[作业]', ui.BLUE) if item.kind == 'work' else ui.colorize('[考试]', ui.YELLOW)
        status = ui.dim(f'  {item.status}') if item.status else ''
        note = ''
        if item.kind == 'exam' and not item.url:
            note = ui.warn('（暂无可查看的成绩页）')
        print(f'  {index:>2}. {tag} {item.name}{status}{note}')
    print(f'   {ui.colorize("a", ui.GREEN)}. 选择全部')
    print('   0. 返回课程列表')


def choose(prompt: str, total: int) -> list[int] | None:
    """循环读取选择，直到合法；输入 0 返回空列表。"""
    while True:
        raw = ui.ask(prompt)
        if not raw.strip():
            print(ui.warn('请输入序号。'))
            continue
        if raw.strip() == '0':
            return []
        selection = ui.parse_selection(raw, total)
        if selection is None:
            print(ui.warn(f'输入无效，请输入 1-{total} 的序号、范围（如 1-3）或 a 全选。'))
            continue
        return selection


def ask_export_mode() -> bool:
    """返回 True 表示合并导出。"""
    print()
    print(ui.title('请选择导出方式：'))
    print('  1. 独立导出（每个任务一个文件）')
    print('  2. 合并导出（全部任务合并为一个文件）')
    while True:
        raw = ui.ask('请输入序号 [1]: ').strip()
        if raw in ('', '1'):
            return False
        if raw == '2':
            return True
        print(ui.warn('请输入 1 或 2。'))


def ask_formats(defaults: list[str] | None = None) -> list[str]:
    defaults = defaults or ['docx']
    print()
    print(ui.title('请选择导出格式（可多选，逗号分隔，如 1,4）：'))
    for index, key in enumerate(FORMAT_KEYS, start=1):
        print(f'  {index}. {FORMAT_LABELS[key]}')
    default_text = ','.join(str(FORMAT_KEYS.index(item) + 1) for item in defaults
                            if item in FORMAT_KEYS) or '1'
    while True:
        raw = ui.ask(f'请输入序号 [{default_text}]: ').strip()
        if not raw:
            return list(defaults)
        selection = ui.parse_selection(raw, len(FORMAT_KEYS))
        if selection:
            return [FORMAT_KEYS[index] for index in selection]
        print(ui.warn(f'输入无效，请输入 1-{len(FORMAT_KEYS)} 的序号。'))


def ask_yes_no(prompt: str, default: bool = True) -> bool:
    while True:
        raw = ui.ask(prompt).strip().lower()
        if not raw:
            return default
        if raw in ('y', 'yes', '是', '1'):
            return True
        if raw in ('n', 'no', '否', '0'):
            return False
        print(ui.warn('请输入 y 或 n。'))


# --------------------------------------------------------------------- 抓取
def fetch_selected(course: Course, items: list[TaskItem], selection: list[int],
                   task_service: TaskService, referer: str, delay: float) -> list[TaskResult]:
    total = len(selection)
    results: list[TaskResult] = []
    print()
    for done, index in enumerate(selection, start=1):
        item = items[index]
        print(ui.dim(f'[{done}/{total}] 正在抓取 {item.kind_label}《{item.name}》...'))
        try:
            if item.kind == 'work':
                result = task_service.fetch_work(item, referer)
            else:
                result = task_service.fetch_exam(item)
        except SessionExpiredError:
            raise
        except requests.RequestException as error:
            print(ui.error(f'  网络请求失败：{error}'))
            continue
        except ChaoxingError as error:
            print(ui.error(f'  抓取失败：{error}'))
            continue

        results.append(result)
        if result.questions:
            detail = f'{result.total} 题'
            if result.incomplete:
                detail += f'，{result.incomplete} 题缺答案'
            print(ui.ok(f'  抓取完成（{detail}）'))
        else:
            reason = result.diagnostics[0] if result.diagnostics else '没有可抓取的内容'
            print(ui.warn(f'  未获取到题目：{reason}'))
        for diagnostic in result.diagnostics:
            print(ui.dim(f'    · {diagnostic}'))
        time.sleep(max(delay, 0))
    return results


def export_results(course: Course, results: list[TaskResult], output_dir: Path,
                   formats: list[str], merged: bool, include_own: bool,
                   xlsx_template: Path | None) -> list[Path]:
    paths: list[Path] = []
    if merged:
        for fmt in formats:
            paths.append(save_merged(output_dir, course, results, fmt=fmt,
                                     include_own=include_own, xlsx_template=xlsx_template))
    else:
        for result in results:
            for fmt in formats:
                paths.append(save_result(output_dir, course, result, fmt=fmt,
                                         include_own=include_own, xlsx_template=xlsx_template))
    return paths


def run(args) -> int:
    output_dir = Path(args.output_dir)
    xlsx_template = Path(args.xlsx_template) if args.xlsx_template else None
    interactive = not (args.username and args.password)
    try:
        cli_formats = parse_formats(args.format)
    except ExportError as error:
        print(ui.error(str(error)))
        return 1

    session = ChaoxingSession()
    print_banner()
    try:
        login_flow(session, args.username or '', args.password or '', interactive=interactive)
    except LoginError as error:
        print(ui.error(f'登录失败：{error}'))
        return 1
    except requests.RequestException as error:
        print(ui.error(f'网络请求失败：{error}'))
        return 1

    show_account_school(session)
    course_service = CourseService(session)
    task_service = TaskService(session)

    print(ui.dim('正在获取课程列表...'))
    try:
        courses = course_service.fetch_all()
    except ChaoxingError as error:
        print(ui.error(f'获取课程失败：{error}'))
        return 1
    except requests.RequestException as error:
        print(ui.error(f'网络请求失败：{error}'))
        return 1

    while True:
        print_courses(courses)
        raw = ui.ask('\n请输入课程序号: ').strip()
        if raw in {'0', 'q', 'quit', 'exit'}:
            print(ui.dim('已退出。'))
            return 0
        if not raw.isdigit() or not (1 <= int(raw) <= len(courses)):
            print(ui.warn(f'请输入 1-{len(courses)} 之间的序号，或 0 退出。'))
            continue
        course = courses[int(raw) - 1]
        try:
            referer, params = course_service.fetch_course_params(course)
            print(ui.dim('正在识别该课程的作业与考试...'))
            items, diagnostics = task_service.recognize(course, params, referer)
        except SessionExpiredError:
            print(ui.warn('登录状态已失效，请重新登录。'))
            try:
                login_flow(session)
                course_service = CourseService(session)
                task_service = TaskService(session)
                continue
            except LoginError as error:
                print(ui.error(f'登录失败：{error}'))
                return 1
        except ChaoxingError as error:
            print(ui.error(f'识别失败：{error}'))
            continue
        except requests.RequestException as error:
            print(ui.error(f'网络请求失败：{error}'))
            continue

        for diagnostic in diagnostics:
            print(ui.warn(f'提示：{diagnostic}'))
        if not items:
            print(ui.warn('该课程下没有识别到作业或考试。'))
            continue

        while True:
            print_items(course, items)
            selection = choose(
                '\n请输入要抓取的序号（如 1、1,3、1-3；a 全选；0 返回）: ',
                len(items),
            )
            if not selection:
                break
            try:
                results = fetch_selected(course, items, selection, task_service,
                                         referer, args.delay)
                if not results:
                    print(ui.warn('没有抓取到任何内容，未执行导出。'))
                    break

                merged = ask_export_mode() if len(results) > 1 else False
                formats = ask_formats(cli_formats)

                has_official = any(
                    question.parsed
                    for result in results for question in result.questions
                )
                include_own = True
                if has_official:
                    include_own = ask_yes_no(
                        '检测到官方正确答案，是否保留自己的答案？[Y/n]: ', default=True)

                paths = export_results(course, results, output_dir, formats,
                                       merged, include_own, xlsx_template)
            except SessionExpiredError:
                print(ui.warn('登录状态已失效，请重新登录。'))
                try:
                    login_flow(session)
                    course_service = CourseService(session)
                    task_service = TaskService(session)
                except LoginError as error:
                    print(ui.error(f'登录失败：{error}'))
                    return 1
                break
            except ExportError as error:
                print(ui.error(f'导出失败：{error}'))
                break

            print()
            print(ui.title(f'导出完成：{len(paths)} 个文件'
                           f'（{"合并" if merged else "独立"}导出）。'))
            for path in paths:
                print(ui.ok(f'  已保存：{path}'))
            print(ui.dim(f'保存目录：{output_dir.resolve()}'))
            break


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except KeyboardInterrupt:
        print('\n' + ui.dim('已中断。'))
        return 130


if __name__ == '__main__':
    sys.exit(main())
