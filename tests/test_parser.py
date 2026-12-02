import unittest

from cxdownload.parser import parse_exam_page, parse_questions

WORK_HTML = """
<html><body>
<div class="questionLi singleQuesId">
  <div class="aiArea"><div class="aiAreaContent">
    <h3 class="mark_name colorDeep">1. <span class="colorShallow">(单选题, 2.5分)</span>
      <span class="qtContent workTextWrap">医学道德属于</span></h3>
    <ul class="mark_letter colorDeep qtDetail">
      <li class="workTextWrap">A. 社会公德</li>
      <li class="workTextWrap">B. 职业道德</li>
      <li class="workTextWrap">C. 家庭道德</li>
      <li class="workTextWrap">D. 临床道德</li>
    </ul>
    <div class="mark_answer">
      <div class="mark_key">
        <span><i>我的答案:</i><span class="stuAnswerContent">B</span></span>
        <span class="colorGreen"><i>正确答案:</i><span class="rightAnswerContent workTextWrap">B</span></span>
      </div>
      <div class="mark_score"><div class="totalScore">1 分</div></div>
    </div>
  </div></div>
</div>
<div class="questionLi singleQuesId">
  <div class="aiArea"><div class="aiAreaContent">
    <h3 class="mark_name colorDeep">2. <span class="colorShallow">(判断题)</span>
      <span class="qtContent workTextWrap">医学伦理学研究的是医德。</span></h3>
    <div class="mark_answer">
      <div class="mark_key">
        <span><i>我的答案:</i><span class="stuAnswerContent">对</span></span>
        <span class="colorGreen"><i>正确答案:</i><span class="rightAnswerContent">对</span></span>
      </div>
    </div>
  </div></div>
</div>
<div class="questionLi singleQuesId">
  <div class="aiArea"><div class="aiAreaContent">
    <h3 class="mark_name colorDeep">3. <span class="colorShallow">(单选题, 2分)</span>
      <span class="qtContent workTextWrap">公式题 <img class="ans-formula-moudle" data='{"formula":"x^2+y^2"}'> 的结果</span></h3>
    <div class="mark_answer">
      <div class="mark_key"><span class="colorGreen"><i>正确答案:</i><span class="rightAnswerContent"></span></span></div>
      <div class="mark_score"><div class="totalScore">0 分</div></div>
    </div>
  </div></div>
</div>
</body></html>
"""


class ParseQuestionsTest(unittest.TestCase):
    def test_parses_questions(self):
        questions = parse_questions(WORK_HTML)
        self.assertEqual(len(questions), 3)

    def test_single_choice_fields(self):
        question = parse_questions(WORK_HTML)[0]
        self.assertEqual(question.number, 1)
        self.assertEqual(question.qtype, '单选题')
        self.assertEqual(question.score, '2.5分')
        self.assertEqual(question.earned_score, '1分')
        self.assertEqual(question.stem, '医学道德属于')
        self.assertEqual(len(question.options), 4)
        self.assertEqual(question.my_answer, 'B. 职业道德')
        self.assertEqual(question.answer, 'B. 职业道德')
        self.assertTrue(question.parsed)

    def test_judgement_question(self):
        question = parse_questions(WORK_HTML)[1]
        self.assertEqual(question.qtype, '判断题')
        self.assertEqual(question.answer, '对')
        self.assertEqual(question.options, [])
        self.assertTrue(question.parsed)

    def test_formula_and_missing_answer(self):
        question = parse_questions(WORK_HTML)[2]
        self.assertIn('x^2+y^2', question.stem)
        self.assertFalse(question.parsed)
        self.assertEqual(question.status, 'missing_answer')
        self.assertEqual(question.earned_score, '0分')

    def test_exam_forbidden(self):
        html = '<html><body><div>本试卷考后不允许查看</div></body></html>'
        questions, diagnostics = parse_exam_page(html)
        self.assertEqual(questions, [])
        self.assertTrue(any('不允许查看' in item for item in diagnostics))


if __name__ == '__main__':
    unittest.main()
