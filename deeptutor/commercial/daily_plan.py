"""Derive a student's daily queue from their current textbooks and attempts."""

from datetime import datetime, timedelta, timezone
import json
import sqlite3

SCHOOL_TIME = timezone(timedelta(hours=8))
REVIEW_DAYS = (1, 3, 7)
DAILY_LIMIT = 3


def _day(timestamp: str):
    return datetime.fromisoformat(timestamp).astimezone(SCHOOL_TIME).date()


def daily_plan(conn: sqlite3.Connection, student_id: str, now: str, *, include_all: bool = False) -> dict:
    today = _day(now)
    # A later paper supersedes old unfinished tasks for the same point.
    rows = conn.execute("""
        WITH latest AS (
            SELECT *, row_number() OVER (
                PARTITION BY material_id,knowledge_point_id ORDER BY created_at DESC,rowid DESC
            ) AS rank FROM student_knowledge_followups WHERE student_id=? AND status<>'superseded'
        )
        SELECT sm.material_id,sm.knowledge_point_id,sm.status,sm.mastery,sm.last_tested_at,
               kp.name,m.name AS material_name,m.subject,f.id AS task_id,f.status AS task_status,
               f.created_at,f.completed_at,f.result_json
        FROM student_knowledge_mastery sm
        JOIN student_materials sel ON sel.student_id=sm.student_id AND sel.material_id=sm.material_id
        JOIN learning_materials m ON m.id=sm.material_id
        JOIN material_knowledge_points mk ON mk.material_id=m.id AND mk.knowledge_point_id=sm.knowledge_point_id
        JOIN knowledge_points kp ON kp.id=mk.knowledge_point_id
        LEFT JOIN latest f ON f.rank=1 AND f.material_id=m.id AND f.knowledge_point_id=kp.id
        WHERE sm.student_id=? AND sel.status='active' AND m.status='published' AND kp.status='published'
    """, (student_id, student_id)).fetchall()
    first_papers = {
        row[0]: _day(row[1]) for row in conn.execute("""
            SELECT m.value, min(a.completed_at) FROM student_assessments a, json_each(a.material_ids) m
            WHERE a.student_id=? AND a.status='completed' AND a.completed_at<>'' GROUP BY m.value
        """, (student_id,))
    }
    completed, queue, upcoming, gaps = [], [], [], []
    for row in rows:
        last = row['last_tested_at']
        result = {}
        task = {key: row[key] for key in ('material_id', 'knowledge_point_id', 'name', 'material_name', 'subject')}
        task.update(kind='practice', status='due', task_id=None, interval=1)
        if row['task_id'] and max(row['created_at'], row['completed_at']) >= last:
            try:
                result = json.loads(row['result_json'])
            except json.JSONDecodeError:
                result = {}
            task.update(task_id=row['task_id'], status=row['task_status'],
                        kind=result.get('kind', 'practice'), interval=result.get('interval', 1))
            if row['task_status'] != 'completed':
                queue.append((0 if row['task_status'] == 'ready' else 1, row['created_at'], task))
                continue
            if _day(row['completed_at']) == today:
                completed.append(task.copy())
        if not last or row['status'] == '未测评':
            first = first_papers.get(row['material_id'])
            if first:
                due = first + timedelta(days=1)
                if due > today:
                    upcoming.append(due)
                else:
                    task.update(kind='coverage', interval=1)
                    gaps.append((due, row['material_id'], row['knowledge_point_id'], task))
            continue
        if row['status'] == '待确认' or row['mastery'] < 60 or result.get('verdict') == 'incorrect':
            task['kind'] = 'practice'
            days = 1
        else:
            days = 1
            if task['kind'] == 'review' and result.get('verdict') == 'correct' and not result.get('guided'):
                days = next((n for n in REVIEW_DAYS if n > task['interval']), REVIEW_DAYS[-1])
            task['kind'] = 'review'
        due = _day(last) + timedelta(days=days)
        if due > today:
            upcoming.append(due)
            continue
        task.update(task_id=None, status='due', interval=days)
        queue.append((2 if task['kind'] == 'practice' else 3, due.isoformat(), task))
    # One new point per school day across all textbooks, including retries.
    if gaps and not any(t['kind'] == 'coverage' for _, _, t in queue):
        if any(t['kind'] == 'coverage' for t in completed):
            upcoming.append(today + timedelta(days=1))
        else:
            due, _, _, gap = min(gaps)
            queue.append((2, due.isoformat(), gap))
    queue.sort(key=lambda item: (item[0], item[1], item[2]['knowledge_point_id'], item[2]['material_id']))
    remaining = len(queue) if include_all else max(0, DAILY_LIMIT - len(completed))
    return {'date': today.isoformat(), 'tasks': [item[2] for item in queue[:remaining]] + completed,
            'next_date': min(upcoming).isoformat() if upcoming else None}
