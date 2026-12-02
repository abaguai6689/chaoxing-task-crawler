import json
import tempfile
import unittest
from pathlib import Path

from cxdownload.exporter import (_answer_to_cell, _question_payload, save_merged,
                                 save_result)
from cxdownload.models import Course, Question, TaskItem, TaskResult

COURSE = Course('100', '200', '300', '测试课程', '测试学校', '测试老师')


def make_results():
    questions_a = [
        Question(1, '单选题题干', '单选题', '2分', '2分', ['A. 甲', 'B. 乙'], 'A', 'B. 乙', 'parsed'),
        Question(2, '判断题题干', '判断题', '', '1.5分', ['A. 对', 'B. 错'], '错', '错', 'parsed'),
    ]
    questions_b = [
        Question(1, '无答案题干', '单选题', '4分', '4分', ['A. 甲', 'B. 乙'], 'B. 乙', '',
                 'missing_answer'),
    ]
    return [
        TaskResult(TaskItem('work', '第一章 作业', '已完成', '', '1'), questions_a),
        TaskResult(TaskItem('exam', '期中考试', '已完成', '', '2'), questions_b),
    ]


class AnswerCellTest(unittest.TestCase):
    def test_enriched_single_choice(self):
        self.assertEqual(_answer_to_cell('B. 职业道德', '单选题', []), 'B')

    def test_multiple_choice(self):
        self.assertEqual(_answer_to_cell('A. 甲；C. 丙', '多选题', []), 'AC')

    def test_plain_letters(self):
        self.assertEqual(_answer_to_cell('ABCD', '多选题', []), 'ABCD')

    def test_judgement(self):
        self.assertEqual(_answer_to_cell('对', '判断题', []), 'A')
        self.assertEqual(_answer_to_cell('错误', '判断题', []), 'B')


class JsonExportTest(unittest.TestCase):
    def test_hide_own_answer(self):
        result = make_results()[0]
        payload = _question_payload(result.questions[0], include_own=False)
        self.assertEqual(payload['my_answer'], '')
        self.assertEqual(payload['correct_answer'], 'B. 乙')

    def test_missing_answer_keeps_own(self):
        result = make_results()[1]
        payload = _question_payload(result.questions[0], include_own=False)
        self.assertEqual(payload['my_answer'], 'B. 乙')
        self.assertEqual(payload['answer_source'], 'self')

    def test_merged_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = save_merged(Path(tmp), COURSE, make_results(), fmt='json', include_own=False)
            data = json.loads(path.read_text(encoding='utf-8'))
        self.assertTrue(data['merged'])
        self.assertEqual(data['task_count'], 2)
        self.assertEqual(data['tasks'][0]['name'], '第一章 作业')


class XlsxExportTest(unittest.TestCase):
    def test_merged_xlsx_chapter_and_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = save_merged(Path(tmp), COURSE, make_results(), fmt='xlsx', include_own=False)
            import openpyxl
            sheet = openpyxl.load_workbook(path).worksheets[0]
            rows = list(sheet.iter_rows(min_row=3, values_only=True))
        self.assertEqual(rows[0][12], '第一章 作业')  # 章节列
        self.assertEqual(rows[2][12], '期中考试')
        self.assertEqual(rows[0][10], 'B')  # 正确答案列
        self.assertEqual(rows[1][10], 'B')  # 判断题“错”→B
        self.assertIn('平台未提供正确答案', rows[2][11])
        self.assertIn('本题得分：4分', rows[2][11])

    def test_independent_xlsx_has_empty_chapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = save_result(Path(tmp), COURSE, make_results()[0], fmt='xlsx')
            import openpyxl
            sheet = openpyxl.load_workbook(path).worksheets[0]
            rows = list(sheet.iter_rows(min_row=3, values_only=True))
        self.assertIn(rows[0][12], (None, ''))


if __name__ == '__main__':
    unittest.main()
