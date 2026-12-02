import unittest

from cxdownload.courses import parse_course_list
from cxdownload.tasks import TaskService

COURSE_HTML = """
<ul class="course-list" id="courseList">
  <li class="course clearfix" courseId="246624509" clazzId="158278320" personId="487887223">
    <div class="course-info">
      <h3><a><span class="course-name overHidden2" title="医学伦理学1-副本">医学伦理学1-副本</span></a></h3>
      <p class="line2" title="刘征">刘征</p>
    </div>
  </li>
  <li class="course clearfix" courseId="999" clazzId="888" personId="487887223">
    <div class="course-info">
      <h3><a><span class="course-name overHidden2" title="已结课的课">已结课的课</span></a></h3>
      <p class="line2" title="王老师">王老师</p>
    </div>
  </li>
</ul>
"""

WORK_LIST_HTML = """
<ul>
  <li onclick="goTask(this);"
      data="https://mooc1.chaoxing.com/mooc-ans/mooc2/work/view?courseId=1&amp;classId=2&amp;cpi=3&amp;workId=58800959&amp;answerId=57501484&amp;enc=8a92df649ee22301117f543c1399a368"
      aria-label="第十章 医学科研伦理 ; 已完成">...</li>
  <li onclick="goTask(this);"
      data="https://mooc1.chaoxing.com/mooc-ans/mooc2/work/view?courseId=1&amp;classId=2&amp;cpi=3&amp;workId=57572025&amp;answerId=57397683&amp;enc=ce1b3fb4de16bf47823d54c10ba70dc1"
      aria-label="第一章 绪论 ; 已交">...</li>
</ul>
"""


class CourseListTest(unittest.TestCase):
    def test_parse_courses(self):
        courses = parse_course_list(COURSE_HTML)
        self.assertEqual(len(courses), 2)
        self.assertEqual(courses[0].name, '医学伦理学1-副本')
        self.assertEqual(courses[0].course_id, '246624509')
        self.assertEqual(courses[0].class_id, '158278320')
        self.assertFalse(courses[0].finished)
        self.assertTrue(courses[1].finished)

    def test_finished_marker(self):
        courses = parse_course_list(COURSE_HTML)
        finished = [course for course in courses if course.finished]
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0].name, '已结课的课')


class WorkListTest(unittest.TestCase):
    def test_parse_work_items(self):
        items = TaskService._parse_work_list(WORK_LIST_HTML)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].name, '第十章 医学科研伦理')
        self.assertEqual(items[0].status, '已完成')
        self.assertEqual(items[0].item_id, '58800959')
        self.assertEqual(items[0].answer_id, '57501484')
        self.assertIn('workId=58800959', items[0].url)


class ExamDetailTest(unittest.TestCase):
    def test_find_paper_detail_url(self):
        html = ('<html><body><a href="/exam-ans/mycourse/transfer?moocId=1&clazzid=2'
                '&refer=%2Fexam-ans%2Fexam%2Ftest%2FreVersionPaperMarkContentNew">查看试卷详情</a>'
                '</body></html>')
        url = TaskService._find_paper_detail_url(html)
        self.assertTrue(url.startswith('https://mooc1.chaoxing.com/exam-ans/mycourse/transfer'))

    def test_no_detail_url(self):
        html = '<html><body><div>本试卷考后不允许查看</div></body></html>'
        self.assertEqual(TaskService._find_paper_detail_url(html), '')


if __name__ == '__main__':
    unittest.main()
