"""课程识别：登录后获取账号下全部课程（排除已结课）。"""

from __future__ import annotations

import re
from typing import Iterable
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from .models import Course
from .session import ChaoxingError, ChaoxingSession

COURSE_LIST_URL = 'https://mooc1-1.chaoxing.com/visit/courselistdata'
COURSE_LIST_QUERY = {
    'courseType': '1',
    'courseFolderId': '0',
    'baseEducation': '0',
    'superstarClass': '0',
    'courseFolderSize': '0',
}
COURSE_PAGE_URL = 'https://mooc1-1.chaoxing.com/mooc-ans/visit/stucoursemiddle'

HIDDEN_INPUT_RE = re.compile(
    r'<input[^>]*?(?:id|name)="([^"]+)"[^>]*?value="([^"]*)"[^>]*?>',
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    return re.sub(r'\s+', ' ', (text or '').replace('\xa0', ' ')).strip()


def _is_finished(node) -> bool:
    text = node.get_text(' ', strip=True)
    if '已结课' in text or '已结束' in text:
        return True
    classes = ' '.join(node.get('class') or []).lower()
    return 'endcourse' in classes or 'end-course' in classes


def parse_course_list(html: str) -> list[Course]:
    """解析课程列表 HTML 片段。"""
    soup = BeautifulSoup(html, 'html.parser')
    courses: list[Course] = []
    seen: set[str] = set()
    for li in soup.select('li.course'):
        course_id = (li.get('courseid') or '').strip()
        class_id = (li.get('clazzid') or '').strip()
        cpi = (li.get('personid') or '').strip()
        if not course_id or not class_id:
            continue
        key = f'{course_id}_{class_id}'
        if key in seen:
            continue
        seen.add(key)

        name_node = li.select_one('span.course-name') or li.select_one('h3')
        name = ''
        if name_node is not None:
            name = _clean(name_node.get('title') or name_node.get_text(' ', strip=True))
        if not name:
            name = f'课程_{course_id}'

        teacher = ''
        paragraphs = li.select('div.course-info p.line2')
        for paragraph in paragraphs:
            classes = paragraph.get('class') or []
            if 'margint10' in classes:
                continue  # 课程简介
            teacher = _clean(paragraph.get('title') or paragraph.get_text(' ', strip=True))
            if teacher:
                break
        if not teacher and paragraphs:
            teacher = _clean(paragraphs[-1].get('title') or paragraphs[-1].get_text(' ', strip=True))

        courses.append(Course(
            course_id=course_id,
            class_id=class_id,
            cpi=cpi,
            name=name,
            teacher=teacher,
            finished=_is_finished(li),
        ))
    return courses


class CourseService:
    def __init__(self, session: ChaoxingSession):
        self.session = session

    def fetch_all(self, include_finished: bool = False) -> list[Course]:
        response = self.session.get(
            COURSE_LIST_URL + '?' + urlencode(COURSE_LIST_QUERY),
            headers={'Referer': 'https://i.chaoxing.com/base'},
        )
        response.raise_for_status()
        response.encoding = 'utf-8'
        courses = parse_course_list(response.text)
        if not courses:
            raise ChaoxingError('未获取到任何课程，请确认账号已加入课程或登录状态是否正常')
        if not include_finished:
            courses = [course for course in courses if not course.finished]
        return courses

    def fetch_course_params(self, course: Course) -> tuple[str, str]:
        """进入课程主页，返回 (最终地址, 隐藏参数表)。"""
        url = (
            f'{COURSE_PAGE_URL}?courseid={course.course_id}'
            f'&clazzid={course.class_id}&vc=1&cpi={course.cpi}&ismooc2=1&v=2'
        )
        response = self.session.get(url)
        response.raise_for_status()
        response.encoding = 'utf-8'
        params = {
            key: value
            for key, value in HIDDEN_INPUT_RE.findall(response.text)
            if key and value
        }
        if 'workEnc' not in params and 'enc' not in params:
            raise ChaoxingError(
                f'课程《{course.name}》主页未返回 enc 参数，可能无权访问或页面结构已变更'
            )
        return response.url, params

    @staticmethod
    def summary(courses: Iterable[Course]) -> str:
        names = [course.name for course in courses]
        return f'共 {len(names)} 门课程'
