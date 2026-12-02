"""作业 / 考试识别与抓取。"""

from __future__ import annotations

import re
from urllib.parse import urlencode, urljoin

from bs4 import BeautifulSoup

from .models import Course, Question, TaskItem, TaskResult
from .parser import parse_exam_page, parse_questions
from .session import ChaoxingError, ChaoxingSession

WORK_LIST_URL = 'https://mooc1.chaoxing.com/mooc2/work/list'
EXAM_LIST_URL = 'https://mooc1.chaoxing.com/exam-ans/mooc2/exam/exam-list'
EXAM_LOOK_URL = 'https://mooc1.chaoxing.com/exam-ans/exam/test/look'

ACCESS_DENIED_KEYWORDS = (
    '无权限的操作',
    '没有此页面访问权限',
    '长时间没有操作',
    '参数传递不正确',
)


def _is_access_denied(html: str) -> bool:
    return any(keyword in html for keyword in ACCESS_DENIED_KEYWORDS) and len(html) < 5000


class TaskService:
    def __init__(self, session: ChaoxingSession):
        self.session = session

    # ---------------------------------------------------------------- 列表
    def list_works(self, course: Course, params: dict, referer: str) -> list[TaskItem]:
        enc = params.get('workEnc') or params.get('enc', '')
        query = {
            'courseId': course.course_id,
            'classId': course.class_id,
            'cpi': course.cpi,
            'enc': enc,
        }
        response = self.session.get(
            WORK_LIST_URL + '?' + urlencode(query),
            headers={'Referer': referer, 'X-Requested-With': 'XMLHttpRequest'},
        )
        response.raise_for_status()
        response.encoding = 'utf-8'
        if _is_access_denied(response.text):
            raise ChaoxingError(
                f'课程《{course.name}》的作业列表拒绝访问（请确认账号已加入该课程）'
            )
        return self._parse_work_list(response.text)

    @staticmethod
    def _parse_work_list(html: str) -> list[TaskItem]:
        soup = BeautifulSoup(html, 'html.parser')
        items: list[TaskItem] = []
        for li in soup.select('li[data]'):
            data_url = (li.get('data') or '').strip().replace('&amp;', '&')
            if 'workId=' not in data_url:
                continue
            label = (li.get('aria-label') or '').replace('&nbsp;', ' ')
            parts = [part.strip() for part in label.split(';') if part.strip()]
            name = parts[0] if parts else '未命名作业'
            status = parts[1] if len(parts) > 1 else ''
            work_id = _search(r'workId=(\d+)', data_url)
            answer_id = _search(r'answerId=(\d+)', data_url)
            enc = _search(r'enc=([0-9a-zA-Z]+)', data_url)
            items.append(TaskItem(
                kind='work',
                name=name,
                status=status,
                url=data_url,
                item_id=work_id,
                answer_id=answer_id,
                enc=enc,
            ))
        return items

    def list_exams(self, course: Course, params: dict, referer: str) -> list[TaskItem]:
        enc = params.get('examEnc') or params.get('enc', '')
        query = {
            'courseid': course.course_id,
            'clazzid': course.class_id,
            'cpi': course.cpi,
            'enc': enc,
        }
        response = self.session.get(
            EXAM_LIST_URL + '?' + urlencode(query),
            headers={'Referer': referer, 'X-Requested-With': 'XMLHttpRequest'},
        )
        response.raise_for_status()
        response.encoding = 'utf-8'
        if _is_access_denied(response.text):
            raise ChaoxingError(
                f'课程《{course.name}》的考试列表拒绝访问（请确认账号已加入该课程）'
            )
        return self._parse_exam_list(response.text, course)

    @staticmethod
    def _parse_exam_list(html: str, course: Course) -> list[TaskItem]:
        soup = BeautifulSoup(html, 'html.parser')
        items: list[TaskItem] = []
        for li in soup.select('li'):
            handler = li.select_one('[onclick]')
            if handler is None:
                continue
            onclick = handler.get('onclick') or ''
            if 'viewExamAnswer' not in onclick and 'startTest' not in onclick:
                continue
            name_node = li.select_one('p.overHidden2') or li.select_one('p')
            name = _clean(name_node.get_text(' ', strip=True)) if name_node else '未命名考试'
            status_node = li.select_one('p.status')
            status = _clean(status_node.get_text(' ', strip=True)) if status_node else ''

            ids = re.findall(r"'(\d+)'", onclick)
            exam_id = ids[0] if ids else ''
            answer_id = ids[1] if len(ids) > 1 else ''
            url = ''
            if 'viewExamAnswer' in onclick and exam_id and answer_id:
                url = EXAM_LOOK_URL + '?' + urlencode({
                    'courseId': course.course_id,
                    'classId': course.class_id,
                    'examId': exam_id,
                    'examAnswerId': answer_id,
                    'cpi': course.cpi,
                })
            items.append(TaskItem(
                kind='exam',
                name=name,
                status=status,
                url=url,
                item_id=exam_id,
                answer_id=answer_id,
                extra={'onclick': onclick},
            ))
        return items

    # ---------------------------------------------------------------- 抓取
    def fetch_work(self, item: TaskItem, referer: str) -> TaskResult:
        result = TaskResult(item=item)
        if not item.url:
            result.diagnostics.append('该作业没有可访问的详情地址')
            return result
        response = self.session.get(item.url, headers={'Referer': referer})
        response.raise_for_status()
        response.encoding = 'utf-8'
        html = response.text
        if _is_access_denied(html):
            result.diagnostics.append('作业详情页拒绝访问（可能未提交或已过期）')
            return result
        questions = parse_questions(html)
        result.questions = questions
        if not questions:
            result.diagnostics.append('未在作业页面识别到题目，可能尚未作答或页面结构已变更')
        else:
            missing = sum(1 for question in questions if not question.parsed)
            if missing:
                result.diagnostics.append(f'有 {missing} 题未识别到正确答案')
        result.ok = bool(questions)
        return result

    def fetch_exam(self, item: TaskItem) -> TaskResult:
        result = TaskResult(item=item)
        if not item.url:
            result.diagnostics.append('该考试尚未作答或没有可查看的成绩页面，无法抓取内容')
            return result
        response = self.session.get(item.url)
        response.raise_for_status()
        response.encoding = 'utf-8'
        questions, diagnostics = parse_exam_page(response.text)

        # 成绩页只是入口，真正的试卷在“查看试卷详情”里。
        if not questions and not _exam_forbidden(response.text):
            detail_url = self._find_paper_detail_url(response.text)
            if detail_url:
                detail = self.session.get(detail_url, headers={'Referer': item.url})
                detail.raise_for_status()
                detail.encoding = 'utf-8'
                questions = parse_questions(detail.text)
                diagnostics = []
                if not questions:
                    diagnostics.append('已进入试卷详情页，但未识别到题目；页面结构可能已变更')
            else:
                if not diagnostics:
                    diagnostics.append('未找到“查看试卷详情”入口，可能考试尚未作答或不允许查看')

        result.questions = questions
        result.diagnostics.extend(diagnostics)
        result.ok = bool(questions)
        return result

    @staticmethod
    def _find_paper_detail_url(html: str) -> str:
        soup = BeautifulSoup(html, 'html.parser')
        for anchor in soup.find_all('a'):
            text = anchor.get_text(' ', strip=True)
            href = anchor.get('href') or ''
            if '查看试卷详情' in text or 'mycourse/transfer' in href:
                if href:
                    return urljoin('https://mooc1.chaoxing.com', href)
        return ''

    def recognize(self, course: Course, params: dict, referer: str) -> tuple[list[TaskItem], list[str]]:
        """识别课程下的全部作业与考试（作业在前，考试在后）。"""
        items: list[TaskItem] = []
        diagnostics: list[str] = []
        try:
            works = self.list_works(course, params, referer)
            works.sort(key=lambda item: int(item.item_id) if item.item_id.isdigit() else 0)
            items.extend(works)
        except ChaoxingError as error:
            diagnostics.append(str(error))
        try:
            items.extend(self.list_exams(course, params, referer))
        except ChaoxingError as error:
            diagnostics.append(str(error))
        return items, diagnostics


def _exam_forbidden(html: str) -> bool:
    return '考后不允许查看' in html or '不允许查看' in html


def _search(pattern: str, text: str) -> str:
    match = re.search(pattern, text)
    return match.group(1) if match else ''


def _clean(text: str) -> str:
    return re.sub(r'\s+', ' ', (text or '').replace('\xa0', ' ')).strip()
