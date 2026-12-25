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
    unit = router.student_learning_overview(student)['units'][0]
    assert unit['plan']['pending_points'] == 0
    assert unit['plan']['completed_points'] == 1
    assert unit['progress_percent'] == 100
    assert router.db.one('SELECT progress_percent FROM student_subject_progress')['progress_percent'] == 100
