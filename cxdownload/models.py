"""数据模型：课程、作业/考试任务、题目。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Course:
    """一门课程（同一 course_id 在不同班级下会各有一条记录）。"""

    course_id: str
    class_id: str
    cpi: str
    name: str
    school: str = ''
    teacher: str = ''
    finished: bool = False

    @property
    def key(self) -> str:
        return f'{self.course_id}_{self.class_id}'

    def describe(self) -> str:
        parts = []
        if self.teacher:
            parts.append(self.teacher)
        if self.school:
            parts.append(self.school)
        return ' · '.join(parts)


@dataclass
class Question:
    number: int
    stem: str
    qtype: str = ''
    score: str = ''
    earned_score: str = ''
    options: list[str] = field(default_factory=list)
    my_answer: str = ''
    answer: str = ''
    status: str = 'parsed'  # parsed / missing_answer

    @property
    def parsed(self) -> bool:
        return self.status == 'parsed' and bool((self.answer or '').strip())


@dataclass
class TaskItem:
    """作业或考试列表中的一项。"""

    kind: str            # 'work' 或 'exam'
    name: str
    status: str = ''
    url: str = ''        # 作业详情页地址；考试为查看地址
    item_id: str = ''    # workId / examId
    answer_id: str = ''  # answerId / examAnswerId
    enc: str = ''
    extra: dict = field(default_factory=dict)

    @property
    def kind_label(self) -> str:
        return '作业' if self.kind == 'work' else '考试'


@dataclass
class TaskResult:
    """一次抓取的结果。"""

    item: TaskItem
    questions: list[Question] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)
    output_file: Optional[str] = None
    ok: bool = False

    @property
    def total(self) -> int:
        return len(self.questions)

    @property
    def incomplete(self) -> int:
        return sum(1 for q in self.questions if not q.parsed)
