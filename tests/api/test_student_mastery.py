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
async def test_latest_report_survives_retake(student, monkeypatch):
    monkeypatch.setattr(router, '_ai_grade_assessment', AsyncMock(return_value=({}, 'test', '复习加法')))
    first = router.start_initial_assessment(student)['id']
    assert router.student_learning_overview(student)['latest_assessment'] is None
    result = await router.submit_question_assessment(first, submission('q', '3'), student)
    second = router.start_student_paper('paper', student)['id']
    with pytest.raises(router.HTTPException) as unfinished:
        router.student_assessment_report(second, student)
    assert unfinished.value.status_code == 409
    latest = router.student_learning_overview(student)['latest_assessment']
    assert latest['id'] == first and latest['paper_name'] == 'test'
    report = router.student_assessment_report(first, student)
    assert latest['completed_at'] == report['completed_at'] != ''
    assert report['answers'] == result['answers'] and report['summary'] == '复习加法'
    assert report['questions'][0]['stem'] == '1+1'
    assert 'answer' not in report['questions'][0]
    with pytest.raises(router.HTTPException) as error:
        router.student_assessment_report(first, SimpleNamespace(user_id='other'))
    assert error.value.status_code == 404
    await router.submit_question_assessment(second, submission('q'), student)
    assert router.student_learning_overview(student)['latest_assessment']['id'] == second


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
    assert router.student_assessment_report(paper['id'], student)['followup_count'] == 0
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
    jobs = []
    monkeypatch.setattr(router, '_spawn', jobs.append)
    monkeypatch.setattr(router, '_question_model_candidates', lambda preferred: [])
    for timestamp, interval, next_date in [
        ('2026-12-25T16:00:00+00:00', 1, '2026-12-29'),
        ('2026-12-29T01:00:00+00:00', 3, '2027-01-05'),
        ('2027-01-05T01:00:00+00:00', 7, '2027-01-06'),
    ]:
        now = timestamp
        task, = [t for t in plan()['tasks'] if t['kind'] == 'review']
        assert (task['kind'], task['interval'], task['status']) == ('review', interval, 'due')
        opened = await router.start_daily_task('m', 'a', student)
        assert await router.start_daily_task('m', 'a', student) == opened
        await jobs.pop()
        active = next(t for t in router.student_followups(student) if t['id'] == opened['id'])
        assert active['lesson'] == '加法原理'
        assert 'explanation' not in active['question']
        assert 'reference_answer' not in active['result']
        if interval == 7:
            grader.return_value = ({'q': {'verdict': 'incorrect', 'score': 0, 'confidence': 1}}, 'test', '')
        await router.submit_student_followup(opened['id'], answers, student)
        assert [t['status'] for t in plan()['tasks'] if t['knowledge_point_id'] == 'a'] == ['completed']
        assert plan()['next_date'] == next_date
        result = next(t['result'] for t in router.student_followups(student) if t['id'] == opened['id'])
        assert result['explanation'] == '两个一相加得到二'
        assert result['reference_answer'] == '2'
        assert result['mastery_before'] == {1: 75, 3: 77, 7: 78}[interval]
        assert result['mastery_after'] == {1: 77, 3: 78, 7: 60}[interval]
        assert result['independent_correct'] <= 1
        assert result['mastery_status'] != '已掌握'
        assert router.student_daily_plan(student) == plan()
    now = '2027-01-06T01:00:00+00:00'
    assert any(t['kind'] == 'practice' and t['knowledge_point_id'] == 'a' for t in plan()['tasks'])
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
    jobs = []
    monkeypatch.setattr(router, '_spawn', jobs.append)
    monkeypatch.setattr(router, '_question_model_candidates', lambda preferred: [])
    assert await router.start_daily_task('m', 'a', student) == {'id': task['task_id']}
    await jobs.pop()
    monkeypatch.setattr(router, '_spawn', lambda coro: coro.close())
    ready, = router.student_followups(student)
    assert ready['status'] == 'ready'
    retake = router.start_student_paper('paper', student)
    correct = router.AssessmentSubmit(answers=[{'question_id': 'q', 'answer': '2'}])
    await router.submit_question_assessment(retake['id'], correct, student)
    # Repeating the same question once doesn't erase the earlier failure.
    replacement, = router.student_followups(student)
    assert replacement['id'] != ready['id']
    assert replacement['status'] == 'pending'
    assert router.db.one("SELECT status FROM student_knowledge_mastery WHERE knowledge_point_id='a'")['status'] == '未掌握'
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
    assert unit['progress_percent'] == 75
    assert unit['plan']['focus_points'] == []
    assert unit['plan']['tested_points'] == 1

    grader.return_value = ({'q': {'verdict': verdict, 'score': 0, 'confidence': confidence}}, 'test', '')
    paper = router.start_student_paper('paper', student)
    result = await router.submit_question_assessment(paper['id'], answers, student)
    assert result['uncertain_points'] == ['a']
    point = db.one("SELECT status,mastery FROM student_knowledge_mastery WHERE knowledge_point_id='a'")
    assert point == {'status': '待确认', 'mastery': 75}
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
    assert unit['knowledge_points'][0]['mastery'] == 75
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
    assert result['mastery_after'] == 70 and 'mastery_before' not in result
    unit = router.student_learning_overview(student)['units'][0]
    assert unit['plan']['pending_points'] == 0
    assert unit['plan']['completed_points'] == 0
    assert unit['progress_percent'] == 70
    assert router.db.one('SELECT progress_percent FROM student_subject_progress')['progress_percent'] == 70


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
    result = router.student_followups(student)[0]['result']
    assert result['micro_lesson'] == lesson
    assert result['guided'] and result['independent_correct'] == 0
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


def submission(qid, answer='2'):
    return router.AssessmentSubmit(answers=[{'question_id': qid, 'answer': answer}])


@pytest.mark.asyncio
@pytest.mark.parametrize('answer,expected', [('2', 'hard'), ('3', 'base')])
async def test_adaptive_branch_resume_and_finish(student, monkeypatch, answer, expected):
    monkeypatch.setattr(router, '_ai_grade_assessment', AsyncMock(return_value=({}, 'rules', '')))
    with router.db.transaction() as conn:
        conn.executescript("""
            UPDATE material_questions SET difficulty='提高';
            INSERT INTO material_question_sets(id,material_id,name,status,question_count,created_at,updated_at)
                VALUES('other','m','other','published',1,'',''),('draft','m','draft','draft',1,'','');
            INSERT INTO material_questions(id,set_id,material_id,knowledge_point_id,stem,answer,difficulty,created_at,updated_at)
                VALUES('different','other','m','a','6-4','2','提高','',''),('hidden','draft','m','a','6/3','2','提高','','');
            INSERT INTO material_questions(id,set_id,material_id,knowledge_point_id,stem,answer,difficulty,created_at,updated_at)
                VALUES('hard','paper','m','a','3-1','2','综合','',''),('base','paper','m','b','2+0','2','基础','',''),
                      ('repeat','paper','m','a','1 + 1','2','基础','','');
            INSERT INTO knowledge_relations(id,from_point_id,to_point_id,status) VALUES ('r','b','a','published');
        """)
    with pytest.raises(router.HTTPException, match='试卷尚未发布'):
        router.start_adaptive_paper('draft', student)
    first = router.start_adaptive_paper('paper', student)
    with pytest.raises(router.HTTPException, match='题目已更新'):
        await router.submit_question_assessment(first['id'], submission('different'), student)
    assert first['limit'] == 3 and first['questions'][0]['question_id'] == 'q'
    assert 'answer' not in first['questions'][0]
    assert router.start_student_paper('paper', student)['id'] != first['id']
    second = await router.submit_question_assessment(first['id'], submission('q', answer), student)
    assert second['questions'][0]['question_id'] == expected
    assert router.start_adaptive_paper('paper', student) == second
    with pytest.raises(router.HTTPException, match='题目已更新'):
        await router.submit_question_assessment(first['id'], submission('q'), student)
    assert router.db.one('SELECT sum(attempts) n FROM student_knowledge_mastery')['n'] == 0
    third = await router.submit_question_assessment(first['id'], submission(expected), student)
    report = await router.submit_question_assessment(first['id'], submission(third['questions'][0]['question_id']), student)
    assert len(report['questions']) == len(report['answers']) == 3
    assert router.student_learning_overview(student)['latest_assessment']['id'] == first['id']
    assert len(router.student_assessment_report(first['id'], student)['questions']) == 3
    assert {q['question_id'] for q in report['questions']} == {'q', 'hard', 'base'}
    assert router.student_assessment_report(first['id'], student)['point_results'] == report['point_results']
    point = next(p for p in report['point_results'] if p['id'] == 'a')
    assert (point['status'] == '已掌握') == (answer == '2')
    assert not router.student_learning_overview(student)['first_assessment_required']


@pytest.mark.asyncio
async def test_one_coverage_task_from_next_school_day(student, monkeypatch):
    now = '2026-12-25T15:59:00+00:00'
    monkeypatch.setattr(router, 'utcnow', lambda: now)
    monkeypatch.setattr(router, '_ai_grade_assessment', AsyncMock(return_value=({}, 'rules', '')))
    with router.db.transaction() as conn:
        conn.executescript("""
            INSERT INTO knowledge_points(id,canonical_key,name,status,created_at,updated_at) VALUES('c','c','C','published','','');
            INSERT INTO material_knowledge_points(material_id,knowledge_point_id) VALUES('m','c');
        """)
    paper = router.start_adaptive_paper('paper', student)
    await router.submit_question_assessment(paper['id'], submission('q'), student)
    assert not router.student_daily_plan(student)['tasks']
    now = '2026-12-25T16:00:00+00:00'
    task, = [t for t in router.student_daily_plan(student)['tasks'] if t['kind'] == 'coverage']
    assert task['knowledge_point_id'] == 'b'
    opened = await router.start_daily_task('m', 'b', student)
    assert await router.start_daily_task('m', 'b', student) == opened
    assert [t['status'] for t in router.student_daily_plan(student)['tasks'] if t['kind'] == 'coverage'] == ['pending']
    with router.db.transaction() as conn:
        conn.execute("INSERT INTO material_questions(id,set_id,material_id,knowledge_point_id,stem,answer,created_at,updated_at) VALUES('q2','paper','m','b','1*2','2','','')")
        conn.execute("""UPDATE student_knowledge_followups SET status='ready',question_ids_json='["q2"]'""")
    await router.submit_student_followup(opened['id'], submission('q2'), student)
    assert [t['status'] for t in router.student_daily_plan(student)['tasks'] if t['kind'] == 'coverage'] == ['completed']
    now = '2026-12-26T16:00:00+00:00'
    assert [t['knowledge_point_id'] for t in router.student_daily_plan(student)['tasks'] if t['kind'] == 'coverage'] == ['c']


@pytest.mark.asyncio
async def test_unattributed_composite_error_requires_confirmation(student, monkeypatch):
    monkeypatch.setattr(router, '_ai_grade_assessment', AsyncMock(return_value=({}, 'rules', '')))
    with router.db.transaction() as conn:
        conn.execute("INSERT INTO material_question_knowledge_points(question_id,knowledge_point_id) VALUES('q','a'),('q','b')")
    paper = router.start_initial_assessment(student)
    report = await router.submit_question_assessment(paper['id'], submission('q', 'wrong'), student)
    assert set(report['uncertain_points']) == {'a', 'b'}
    assert report['followup_count'] == 2


@pytest.mark.asyncio
async def test_prerequisite_cannot_loop(student, lesson_task, monkeypatch):
    monkeypatch.setattr(router, '_ai_grade_assessment', AsyncMock(return_value=({}, 'rules', '')))
    with router.db.transaction() as conn:
        conn.execute("INSERT INTO knowledge_relations(id,from_point_id,to_point_id,status) VALUES('ab','a','b','published'),('ba','b','a','published')")
        conn.execute("INSERT INTO material_questions(id,set_id,material_id,knowledge_point_id,stem,answer,created_at,updated_at) VALUES('q2','paper','m','b','1*2','2','','')")
    await router.submit_student_followup('task', submission('q', 'wrong'), student)
    child = router.db.one("SELECT id FROM student_knowledge_followups WHERE knowledge_point_id='b'")
    with router.db.transaction() as conn:
        conn.execute("""UPDATE student_knowledge_followups SET status='ready',question_ids_json='["q2"]' WHERE id=?""", (child['id'],))
    await router.submit_student_followup(child['id'], submission('q2', 'wrong'), student)
    assert not router.db.query("SELECT id FROM student_knowledge_followups WHERE status='pending'")


def test_fill_in_blank_cannot_match_only_part_of_answer():
    assert not router._answer_correct('填空', '1234', '12345')


@pytest.mark.asyncio
async def test_review_uses_new_stem_and_ignores_late_generation(student, monkeypatch):
    now = '2026-12-25T15:59:00+00:00'
    monkeypatch.setattr(router, 'utcnow', lambda: now)
    monkeypatch.setattr(router, '_ai_grade_assessment', AsyncMock(return_value=({}, 'rules', '')))
    paper = router.start_initial_assessment(student)
    await router.submit_question_assessment(paper['id'], submission('q'), student)
    now = '2026-12-26T15:59:00+00:00'
    jobs = []
    monkeypatch.setattr(router, '_spawn', jobs.append)
    monkeypatch.setattr(router, '_question_model_candidates', lambda preferred: ['model1', 'model2'])
    monkeypatch.setattr(router, '_commercial_llm_config', lambda candidate: None)
    monkeypatch.setattr(router, 'set_scoped_llm_config', lambda config: None)
    opened = await router.start_daily_task('m', 'a', student)
    assert router.student_followups(student)[0]['status'] == 'pending'
    stems = iter(['1 + 1', '4-2'])

    async def generate(**kwargs):
        slot = kwargs['templates_override'][0]
        return {'summary': {'results': [{'qa_pair': {'question_id': slot.question_id,
                'question': next(stems), 'correct_answer': '2'}}]}}

    monkeypatch.setattr(router.QuestionPipeline, 'run', staticmethod(generate))
    await jobs.pop()
    task, = router.student_followups(student)
    assert task['question']['stem'] == '4-2'
    assert task['question']['difficulty'] == '提高'
    await router._run_followup_generation(opened['id'], 's', 'm', paper['id'], 'a')
    assert router.db.one('SELECT count(*) n FROM material_questions')['n'] == 2


@pytest.mark.asyncio
async def test_photo_without_grader_is_pending(student, lesson_task, monkeypatch):
    monkeypatch.setattr(router, '_ai_grade_assessment', AsyncMock(return_value=({}, 'rules', '')))
    with router.db.transaction() as conn:
        conn.execute("""INSERT INTO student_followup_attachments
            (id,followup_id,student_id,question_id,filename,mime_type,stored_path,created_at)
            VALUES('img','task','s','q','work.jpg','image/jpeg','file','')""")
    result = await router.submit_student_followup('task', submission('q', ''), student)
    assert result['verdict'] == 'uncertain'
    assert router.student_followups(student)[0]['result']['likely_reason'] == ''


@pytest.mark.asyncio
async def test_separate_probe_resolves_uncertain_item_in_same_paper(student, monkeypatch):
    grades = {'q': {'verdict': 'incorrect', 'score': 0, 'confidence': 0.4, 'likely_reason': '不应显示'},
              'probe': {'verdict': 'correct', 'score': 100, 'confidence': 1}}
    monkeypatch.setattr(router, '_ai_grade_assessment', AsyncMock(return_value=(grades, 'model', '')))
    with router.db.transaction() as conn:
        conn.execute("INSERT INTO material_questions(id,set_id,material_id,knowledge_point_id,stem,answer,created_at,updated_at) VALUES('probe','paper','m','a','1*2','2','','')")
    paper = router.start_initial_assessment(student)
    answers = router.AssessmentSubmit(answers=[{'question_id': 'q', 'answer': '3'}, {'question_id': 'probe', 'answer': '2'}])
    report = await router.submit_question_assessment(paper['id'], answers, student)
    assert report['answers'][0]['verdict'] == 'uncertain'
    assert not report['answers'][0]['likely_reason']
    assert not report['uncertain_points']
    assert report['point_results'][0]['mastery'] == 75
    assert report['followup_count'] == 0


@pytest.mark.asyncio
async def test_guided_review_does_not_extend_interval(student, lesson_task, monkeypatch):
    monkeypatch.setattr(router, '_ai_grade_assessment', AsyncMock(return_value=({}, 'rules', '')))
    monkeypatch.setattr(router, 'utcnow', lambda: '2026-12-25T12:00:00+00:00')
    with router.db.transaction() as conn:
        conn.execute("""UPDATE student_knowledge_followups SET result_json='{"kind":"review","interval":1}'""")
    answer = router.AssessmentSubmit(answers=[{'question_id': 'q', 'answer': 'secret-answer'}], viewed_lesson=True)
    await router.submit_student_followup('task', answer, student)
    assert router.student_followups(student)[0]['result']['independent_correct'] == 0
    assert router.student_daily_plan(student)['next_date'] == '2026-12-26'


def test_multiple_choice_checks_all_selected_options():
    assert router._answer_correct('multiple_choice', 'A|C', 'C. 第三项|A. 第一项')
    assert not router._answer_correct('multiple_choice', 'A|C', 'A. 第一项')
