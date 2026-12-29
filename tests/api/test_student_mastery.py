import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from deeptutor.commercial import router
from deeptutor.commercial.db import CommercialDatabase


@pytest.fixture
def student(tmp_path, monkeypatch):
    db = CommercialDatabase(tmp_path / 'test.db')
    monkeypatch.setattr(router, 'db', db)
    monkeypatch.setattr(router, '_spawn', lambda coro: coro.close())
    with db.transaction() as conn:
        conn.executescript("""
            INSERT INTO organizations(id,code,name,created_at,updated_at) VALUES('o','o','org','','');
            INSERT INTO campuses(id,organization_id,code,name,created_at,updated_at) VALUES('c','o','c','campus','','');
            INSERT INTO student_accounts(id,campus_id,auth_user_id,username,display_name,created_at,updated_at)
                VALUES('s','c','user','user','student','','');
            INSERT INTO learning_materials(id,name,status,created_at,updated_at) VALUES('m','book','published','','');
            INSERT INTO student_materials(id,student_id,material_id,selected_at) VALUES('sm','s','m','');
            INSERT INTO knowledge_points(id,canonical_key,name,status,created_at,updated_at)
                VALUES('a','a','A','published','',''),('b','b','B','published','','');
            INSERT INTO material_knowledge_points(material_id,knowledge_point_id) VALUES('m','a'),('m','b');
            INSERT INTO material_question_sets(id,material_id,name,status,question_count,created_at,updated_at)
                VALUES('paper','m','test','published',1,'','');
            INSERT INTO material_questions(id,set_id,material_id,knowledge_point_id,stem,answer,created_at,updated_at)
                VALUES('q','paper','m','a','1+1','2','','');
        """)
    return SimpleNamespace(user_id='user')


def test_unknown_stage_can_start_and_resume(student):
    paper = router.start_initial_assessment(student)
    assert router.start_student_paper('paper', student)['id'] == paper['id']
    assert router.db.one('SELECT learning_stage FROM student_assessments')['learning_stage'] == 'unknown'


@pytest.mark.asyncio
async def test_mistakes_combine_attempts_and_hide_active_paper(student, monkeypatch):
    grader = AsyncMock(return_value=({}, 'test', ''))
    monkeypatch.setattr(router, '_ai_grade_assessment', grader)
    wrong = router.AssessmentSubmit(answers=[{'question_id': 'q', 'answer': '3'}])
    paper = router.start_initial_assessment(student)
    await router.submit_question_assessment(paper['id'], wrong, student)
    item, = router.student_mistakes(student)
    assert (item['answer'], item['reference_answer'], item['resolved']) == ('3', '2', False)
    with router.db.transaction() as conn:
        conn.execute("""UPDATE student_knowledge_followups SET status='ready',question_ids_json='["q"]'""")
        conn.execute("""INSERT INTO student_accounts(id,campus_id,auth_user_id,username,display_name,created_at,updated_at)
            VALUES('other','c','other','other','other','','')""")
    assert router.student_mistakes(SimpleNamespace(user_id='other')) == []
    assert router.student_mistakes(student) == []
    task, = router.student_followups(student)
    await router.submit_student_followup(task['id'], wrong, student)
    item, = router.student_mistakes(student)
    assert item['mistakes'] == 2 and item['source'] == 'followup'
    retake = router.start_student_paper('paper', student)
    assert router.student_mistakes(student) == []
    correct = router.AssessmentSubmit(answers=[{'question_id': 'q', 'answer': '2'}])
    await router.submit_question_assessment(retake['id'], correct, student)
    item, = router.student_mistakes(student)
    assert item['resolved'] and item['answer'] == '3'


@pytest.mark.asyncio
async def test_daily_review_schedule_and_submission(student, monkeypatch):
    now = '2026-12-25T15:59:00+00:00'
    monkeypatch.setattr(router, 'utcnow', lambda: now)
    grader = AsyncMock(return_value=({'q': {'verdict': 'correct', 'score': 100, 'confidence': 1}}, 'test', ''))
    monkeypatch.setattr(router, '_ai_grade_assessment', grader)
    with router.db.transaction() as conn:
        conn.execute("UPDATE knowledge_points SET description='加法原理' WHERE id='a'")
        conn.execute("UPDATE material_questions SET explanation='两个一相加得到二',question_type='填空'")
    answers = router.AssessmentSubmit(answers=[{'question_id': 'q', 'answer': '2'}])
    paper = router.start_initial_assessment(student)
    await router.submit_question_assessment(paper['id'], answers, student)

    def plan():
        return router.student_learning_overview(student)['daily_plan']

    assert plan() == {'date': '2026-12-25', 'tasks': [], 'next_date': '2026-12-26'}
    for timestamp, interval, next_date in [
        ('2026-12-25T16:00:00+00:00', 1, '2026-12-29'),
        ('2026-12-29T01:00:00+00:00', 3, '2027-01-05'),
        ('2027-01-05T01:00:00+00:00', 7, '2027-01-06'),
    ]:
        now = timestamp
        task, = plan()['tasks']
        assert (task['kind'], task['interval'], task['status']) == ('review', interval, 'due')
        opened = await router.start_daily_task('m', 'a', student)
        assert await router.start_daily_task('m', 'a', student) == opened
        active = next(t for t in router.student_followups(student) if t['id'] == opened['id'])
        assert active['lesson'] == '加法原理'
        assert 'explanation' not in active['question']
        assert 'reference_answer' not in active['result']
        if interval == 7:
            grader.return_value = ({'q': {'verdict': 'incorrect', 'score': 0, 'confidence': 1}}, 'test', '')
        await router.submit_student_followup(opened['id'], answers, student)
        assert plan()['tasks'][0]['status'] == 'completed'
        assert plan()['next_date'] == next_date
        result = next(t['result'] for t in router.student_followups(student) if t['id'] == opened['id'])
        assert result['explanation'] == '两个一相加得到二'
        assert result['reference_answer'] == '2'
        assert result['mastery_before'] == 100
        assert result['mastery_after'] == (33 if interval == 7 else 100)
        assert router.student_daily_plan(student) == plan()
    now = '2027-01-06T01:00:00+00:00'
    assert plan()['tasks'][0]['kind'] == 'practice'
    with router.db.transaction() as conn:
        conn.execute("UPDATE student_materials SET status='inactive'")
    assert plan()['tasks'] == []
    with pytest.raises(router.HTTPException, match='学习计划已更新'):
        await router.start_daily_task('m', 'a', student)


@pytest.mark.asyncio
async def test_daily_retry_reuses_failed_task(student, monkeypatch):
    monkeypatch.setattr(router, '_ai_grade_assessment', AsyncMock(return_value=({}, 'test', '')))
    paper = router.start_initial_assessment(student)
    answers = router.AssessmentSubmit(answers=[{'question_id': 'q', 'answer': '3'}])
    await router.submit_question_assessment(paper['id'], answers, student)
    task, = router.student_learning_overview(student)['daily_plan']['tasks']
    assert task['status'] == 'pending'
    with router.db.transaction() as conn:
        conn.execute("UPDATE student_knowledge_followups SET status='failed'")
    assert await router.start_daily_task('m', 'a', student) == {'id': task['task_id']}
    ready, = router.student_followups(student)
    assert ready['status'] == 'ready'
    retake = router.start_student_paper('paper', student)
    correct = router.AssessmentSubmit(answers=[{'question_id': 'q', 'answer': '2'}])
    await router.submit_question_assessment(retake['id'], correct, student)
    assert router.student_followups(student) == []
    assert router.student_learning_overview(student)['daily_plan']['tasks'] == []
    with pytest.raises(router.HTTPException, match='追踪题还没有准备好'):
        await router.submit_student_followup(ready['id'], answers, student)


@pytest.mark.asyncio
@pytest.mark.parametrize('verdict,confidence', [('incorrect', 0.4), ('uncertain', 1)])
async def test_unconfirmed_results_and_untested_points(student, monkeypatch, verdict, confidence):
    db = router.db
    with db.transaction() as conn:
        conn.execute("UPDATE student_materials SET learning_stage='partial'")
    grader = AsyncMock(return_value=({'q': {'verdict': 'correct', 'score': 100, 'confidence': 1}}, 'test', ''))
    monkeypatch.setattr(router, '_ai_grade_assessment', grader)
    answers = router.AssessmentSubmit(answers=[{'question_id': 'q', 'answer': '2'}])
    paper = router.start_student_paper('paper', student)
    await router.submit_question_assessment(paper['id'], answers, student)
    unit = router.student_learning_overview(student)['units'][0]
    assert unit['progress_percent'] == 100
    assert unit['plan']['focus_points'] == []
    assert unit['plan']['tested_points'] == 1

    grader.return_value = ({'q': {'verdict': verdict, 'score': 0, 'confidence': confidence}}, 'test', '')
    paper = router.start_student_paper('paper', student)
    result = await router.submit_question_assessment(paper['id'], answers, student)
    assert result['uncertain_points'] == ['a']
    point = db.one("SELECT status,mastery FROM student_knowledge_mastery WHERE knowledge_point_id='a'")
    assert point == {'status': '待确认', 'mastery': 100}
    task = db.one('SELECT id FROM student_knowledge_followups')
    with db.transaction() as conn:
        conn.execute("""UPDATE student_knowledge_followups SET status='ready',question_ids_json='["q"]'""")
    await router.submit_student_followup(task['id'], answers, student)
    result = router.student_followups(student)[0]['result']
    assert 'mastery_after' not in result and 'mastery_before' not in result
    assert router.student_mistakes(student) == []
    unit = router.student_learning_overview(student)['units'][0]
    assert unit['plan']['pending_points'] == 1
    assert unit['plan']['focus_points'] == []
    assert unit['knowledge_points'][0]['mastery'] == 100
    assert unit['knowledge_points'][1]['status'] == '未测评'
    assert 'mastery' not in unit['graph_nodes'][0]


@pytest.mark.asyncio
async def test_reliable_followup_resolves_pending_without_zero_baseline(student, monkeypatch):
    grader = AsyncMock(return_value=({'q': {'verdict': 'uncertain', 'score': 0}}, 'test', ''))
    monkeypatch.setattr(router, '_ai_grade_assessment', grader)
    answers = router.AssessmentSubmit(answers=[{'question_id': 'q', 'answer': '2'}])
    paper = router.start_initial_assessment(student)
    await router.submit_question_assessment(paper['id'], answers, student)
    overview = router.student_learning_overview(student)
    assert overview['units'][0]['plan']['confirmed_points'] == 0
    assert overview['records'][0]['pending']
    task = overview['followups'][0]
    with router.db.transaction() as conn:
        conn.execute("""UPDATE student_knowledge_followups SET status='ready',question_ids_json='["q"]'""")
    grader.return_value = ({'q': {'verdict': 'correct', 'score': 100, 'confidence': 0.65}}, 'test', '')
    await router.submit_student_followup(task['id'], answers, student)
    result = router.student_followups(student)[0]['result']
    assert result['mastery_after'] == 100 and 'mastery_before' not in result
    unit = router.student_learning_overview(student)['units'][0]
    assert unit['plan']['pending_points'] == 0
    assert unit['plan']['completed_points'] == 1
    assert unit['progress_percent'] == 100
    assert router.db.one('SELECT progress_percent FROM student_subject_progress')['progress_percent'] == 100


@pytest.fixture
def lesson_task(student, monkeypatch):
    paper = router.start_initial_assessment(student)
    with router.db.transaction() as conn:
        conn.executescript("""
            INSERT INTO wallets VALUES('w','o',5000,0,'');
            UPDATE material_questions SET answer='secret-answer';
            UPDATE student_assessments SET status='completed';
            INSERT INTO student_learning_records VALUES('r','s','m','数学','initial_assessment','a',0,
                '{"scores":[{"verdict":"incorrect","feedback":"检查进位"}]}','');
        """)
        conn.execute("""INSERT INTO student_knowledge_followups
            (id,student_id,material_id,knowledge_point_id,assessment_id,status,question_ids_json,created_at)
            VALUES('task','s','m','a',?,'ready','["q"]','')""", (paper['id'],))
        conn.execute("UPDATE student_learning_records SET detail=json_set(detail,'$.assessment_id',?)", (paper['id'],))
        conn.execute("UPDATE student_assessment_questions SET is_correct=0,student_answer='3'")
    lesson = {'focus': '进位加法', 'steps': ['先算个位', '满十进一'], 'example': '8+3=?',
              'options': ['10', '11', '12'], 'correct_index': 1, 'hint': '先凑十', 'explanation': '8+2+1=11'}
    model = AsyncMock(return_value={'output_text': json.dumps(lesson), 'usage': {'prompt_tokens': 100, 'completion_tokens': 120}})
    monkeypatch.setattr(router.CommercialService, 'call_newapi', model)
    return model


@pytest.mark.asyncio
async def test_lesson_cached_and_billed_once(student, lesson_task, monkeypatch):
    lesson = await router.student_micro_lesson('task', student)
    assert lesson['focus'] == '进位加法'
    messages = str(lesson_task.await_args.args[1])
    assert '检查进位' in messages and 'secret-answer' not in messages
    context = json.loads(lesson_task.await_args.args[1][1]['content'])
    assert context['prior_attempt']['student_answer'] == '3'
    assert await router.student_micro_lesson('task', student) == lesson
    assert router.db.one('SELECT SUM(attempts) n FROM student_knowledge_mastery')['n'] == 0
    monkeypatch.setattr(router, '_ai_grade_assessment', AsyncMock(return_value=({}, 'test', '')))
    answers = router.AssessmentSubmit(answers=[{'question_id': 'q', 'answer': 'secret-answer'}])
    await router.submit_student_followup('task', answers, student)
    assert router.student_followups(student)[0]['result']['micro_lesson'] == lesson
    assert await router.student_micro_lesson('task', student) == lesson
    lesson_task.assert_awaited_once()
    assert router.db.one('SELECT COUNT(*) n FROM wallet_ledger')['n'] == 1
    assert router.db.one('SELECT frozen FROM wallets')['frozen'] == 0


@pytest.mark.asyncio
async def test_lesson_failure_releases_reservation_and_allows_retry(student, lesson_task):
    valid = lesson_task.return_value
    lesson_task.return_value = {'output_text': '{"steps":[]}'}
    with pytest.raises(router.HTTPException) as error:
        await router.student_micro_lesson('task', student)
    assert error.value.status_code == 502
    assert router.db.one('SELECT frozen,balance FROM wallets') == {'frozen': 0, 'balance': 5000}
    assert 'micro_lesson' not in router.student_followups(student)[0]['result']
    lesson_task.return_value = valid
    assert (await router.student_micro_lesson('task', student))['correct_index'] == 1


@pytest.mark.asyncio
async def test_lesson_rejects_wrong_student_and_insufficient_budget(student, lesson_task):
    with pytest.raises(router.HTTPException) as error:
        await router.student_micro_lesson('task', SimpleNamespace(user_id='another'))
    assert error.value.status_code == 404
    with router.db.transaction() as conn:
        conn.execute('UPDATE wallets SET balance=0')
    with pytest.raises(router.HTTPException) as error:
        await router.student_micro_lesson('task', student)
    assert error.value.status_code == 403
    lesson_task.assert_not_awaited()


@pytest.mark.asyncio
async def test_lesson_discards_late_response_after_retake(student, lesson_task):
    async def delayed(*args):
        with router.db.transaction() as conn:
            conn.execute("UPDATE student_knowledge_followups SET status='superseded'")
        return lesson_task.return_value

    lesson_task.side_effect = delayed
    with pytest.raises(router.HTTPException) as error:
        await router.student_micro_lesson('task', student)
    assert error.value.status_code == 409
    assert router.db.one('SELECT frozen,balance FROM wallets') == {'frozen': 0, 'balance': 5000}
    assert router.db.one('SELECT status FROM ai_requests')['status'] == 'failed'
