"""作业/考试页面解析。

解析逻辑沿用第 2 个参考项目（Chaoxing-Learning-Task-Crawler）的
`div.questionLi` / `h3.mark_name` / `li.workTextWrap` / `span.rightAnswerContent`
结构，并补充：题型、分值、我的答案、公式图片、答案文本补全。
"""

from __future__ import annotations

import json
import re

from bs4 import BeautifulSoup, NavigableString

from .models import Question

TYPE_RE = re.compile(r'[（(]\s*([^,，)）]+)')
SCORE_RE = re.compile(r'([0-9]+(?:\.[0-9]+)?)\s*分')
NUMBER_RE = re.compile(r'^\s*(\d+)\s*[.、]')
LETTER_ANSWER_RE = re.compile(r'^[A-Fa-f](?:\s*[,，、]?\s*[A-Fa-f])*$')
CORRECT_ANSWER_RE = re.compile(r'正确答案\s*[:：]\s*([^\s;；]+)')
EXAM_FORBIDDEN_KEYWORDS = (
    '本试卷考后不允许查看',
    '试卷考后不允许查看',
    '不允许查看',
)


def _formula_text(img) -> str:
    """从公式图片的 data 属性中取出公式文本。"""
    raw = img.get('data')
    if not raw:
        return ''
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return ''
    if isinstance(payload, dict):
        return str(payload.get('formula') or payload.get('latex') or '')
    return ''


def node_text(node) -> str:
    """提取节点文本，替换公式图片与换行，保留可读性。"""
    if node is None:
        return ''
    for br in node.find_all('br'):
        br.replace_with(NavigableString('\n'))
    for img in node.find_all('img'):
        formula = _formula_text(img)
        if formula:
            img.replace_with(NavigableString(f' {formula} '))
    text = node.get_text('\n')
    return _clean_text(text)


def _clean_text(text: str) -> str:
    text = (text or '').replace('\xa0', ' ')
    lines = [re.sub(r'[ \t]+', ' ', line).strip() for line in text.splitlines()]
    return '\n'.join(line for line in lines if line).strip()


def _single_line(text: str) -> str:
    return re.sub(r'\s+', ' ', (text or '').replace('\xa0', ' ')).strip()


def _format_answer(letter: str, options: list[str]) -> str:
    """把 'B' 补全成 'B. 职业道德'。"""
    letter = letter.strip()
    if not letter or not options:
        return letter
    if not LETTER_ANSWER_RE.match(letter):
        return letter
    letters = re.findall(r'[A-Fa-f]', letter.upper())
    if len(letters) == 1:
        prefix = f'{letters[0]}.'
        for option in options:
            if option.upper().startswith(prefix):
                return option
        return letter.upper()
    parts = []
    for item in letters:
        prefix = f'{item}.'
        matched = next((opt for opt in options if opt.upper().startswith(prefix)), None)
        parts.append(matched or item)
    return '；'.join(parts)


def parse_questions(html: str) -> list[Question]:
    soup = BeautifulSoup(html, 'html.parser')
    questions: list[Question] = []
    for index, block in enumerate(soup.select('div.questionLi'), start=1):
        heading = block.select_one('h3.mark_name')
        if heading is None:
            continue

        type_node = heading.select_one('span.colorShallow')
        type_text = _single_line(type_node.get_text(' ', strip=True)) if type_node else ''
        type_match = TYPE_RE.search(type_text) or TYPE_RE.search(_single_line(heading.get_text(' ', strip=True)))
        qtype = type_match.group(1).strip() if type_match else ''

        heading_text = _single_line(heading.get_text(' ', strip=True))

        # 题号后的“(单选题, 2.5分)”是该题满分；题目末尾的 mark_score 是本题得分。
        score_match = SCORE_RE.search(type_text) or SCORE_RE.search(heading_text)
        score = f'{score_match.group(1)}分' if score_match else ''

        earned_score = ''
        score_node = block.select_one('.mark_score')
        if score_node is not None:
            earned_match = SCORE_RE.search(_single_line(score_node.get_text(' ', strip=True)))
            if earned_match:
                earned_score = f'{earned_match.group(1)}分'

        number = index
        number_match = NUMBER_RE.match(heading_text)
        if number_match:
            number = int(number_match.group(1))

        stem_node = heading.select_one('span.qtContent')
        stem = node_text(stem_node) if stem_node is not None else ''
        if not stem:
            stem = heading_text
            stem = NUMBER_RE.sub('', stem)
            stem = re.sub(r'[（(][^)）]*分[^)）]*[)）]', '', stem).strip()

        options: list[str] = []
        for option in block.select('ul.qtDetail li'):
            text = _single_line(node_text(option))
            if text:
                options.append(text)
        if not options:
            for option in block.select('li.workTextWrap'):
                text = _single_line(node_text(option))
                if text and text not in options:
                    options.append(text)

        my_answer_node = block.select_one('span.stuAnswerContent')
        my_answer = _single_line(my_answer_node.get_text(' ', strip=True)) if my_answer_node else ''

        answer_node = block.select_one('span.rightAnswerContent')
        answer = _single_line(answer_node.get_text(' ', strip=True)) if answer_node else ''
        if answer_node is None:
            # 少数页面没有 rightAnswerContent 节点，退回到文本匹配。
            answer_block = block.select_one('div.mark_answer')
            if answer_block is not None:
                match = CORRECT_ANSWER_RE.search(_single_line(answer_block.get_text(' ', strip=True)))
                if match:
                    answer = match.group(1)
        answer = _format_answer(answer, options)

        status = 'parsed' if answer else 'missing_answer'
        questions.append(Question(
            number=number,
            stem=stem,
            qtype=qtype,
            score=score,
            earned_score=earned_score,
            options=options,
            my_answer=_format_answer(my_answer, options),
            answer=answer,
            status=status,
        ))
    return questions


def exam_forbidden(soup: BeautifulSoup) -> bool:
    text = soup.get_text(' ', strip=True)
    return any(keyword in text for keyword in EXAM_FORBIDDEN_KEYWORDS)


def parse_exam_page(html: str) -> tuple[list[Question], list[str]]:
    """解析考试查看页；考后不允许查看时返回空题目和原因。"""
    soup = BeautifulSoup(html, 'html.parser')
    if exam_forbidden(soup):
        return [], ['该考试设置为“考后不允许查看”，平台未返回试卷内容']
    questions = parse_questions(html)
    diagnostics = []
    if not questions:
        diagnostics.append('未在考试页面识别到题目，可能考试尚未作答或页面结构已变更')
    return questions, diagnostics
