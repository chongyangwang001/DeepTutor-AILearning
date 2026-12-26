"""Short, resumable diagnostics restricted to the assigned published paper."""

import json

from fastapi import HTTPException

from .db import new_id
from .mastery import difficulty_weight, stem_key

MAX_ITEMS = 8


def pool(conn, student_id, set_id, material_id):
    rows = conn.execute(
        """
        SELECT q.*, EXISTS(
            SELECT 1 FROM student_assessment_questions aq JOIN student_assessments a
            ON a.id=aq.assessment_id WHERE aq.question_id=q.id AND a.student_id=?
            AND a.status='completed'
        ) AS seen
        FROM material_questions q JOIN material_question_sets qs ON qs.id=q.set_id
        WHERE q.set_id=? AND q.material_id=? AND qs.material_id=q.material_id
          AND qs.status='published' AND qs.generated_by NOT IN ('system','system_followup')
        ORDER BY q.order_index,q.id
    """,
        (student_id, set_id, material_id),
    ).fetchall()
    points = {
        r["knowledge_point_id"]: r
        for r in conn.execute(
            """
        SELECT sm.* FROM student_knowledge_mastery sm JOIN knowledge_points kp
        ON kp.id=sm.knowledge_point_id JOIN material_knowledge_points mk
        ON mk.knowledge_point_id=kp.id AND mk.material_id=sm.material_id
        WHERE sm.student_id=? AND sm.material_id=? AND kp.status='published'
    """,
            (student_id, material_id),
        )
    }
    links = {}
    for link in conn.execute(
        """
        SELECT l.question_id,l.knowledge_point_id FROM material_question_knowledge_points l
        JOIN material_questions q ON q.id=l.question_id WHERE q.set_id=?
    """,
        (set_id,),
    ):
        links.setdefault(link["question_id"], set()).add(link["knowledge_point_id"])
    items = {}
    for row in rows:
        ids = links.get(row["id"], {row["knowledge_point_id"]})
        if not ids or not ids.issubset(points):
            continue
        items[row["id"]] = dict(
            row, points=ids, key=stem_key(row["stem"]), level=difficulty_weight(row["difficulty"])
        )
    return items, points


def select_item(conn, items, points, history, stage):
    """Alternate targeted probes with broader coverage to avoid following one chain."""
    used = [items[h["id"]] for h in history]
    keys = {q["key"] for q in used}
    available = [q for q in items.values() if q["key"] not in keys]
    if not available or len(used) >= MAX_ITEMS:
        return None
    covered = set().union(*(q["points"] for q in used))
    target, level = set(), 1 if stage == "new" else 2
    reason = "先从还没测过的知识点开始，了解你的学习起点。"
    if used:
        last = used[-1]
        outcome = history[-1]["outcome"]
        level = last["level"]
        if outcome == "incorrect":
            level = max(1, level - 1)
        elif outcome == "correct":
            level = min(3, level + 1)
        reason = "换一个知识点，看看其他内容掌握得怎么样。"
        if len(used) % 2:
            focus = set(history[-1]["focus"])
            target = focus
            reason = "换一道题，再确认一下这个知识点。"
            if outcome == "incorrect":
                prerequisites = {
                    r[0]
                    for p in focus
                    for r in conn.execute(
                        """
                    SELECT from_point_id FROM knowledge_relations WHERE to_point_id=?
                    AND status='published' AND relation_type IN ('prerequisite','progression')
                """,
                        (p,),
                    )
                    if r[0] in points and r[0] not in covered and points[r[0]]["status"] != "已掌握"
                }
                if any(q["points"] & prerequisites and not q["points"] & focus for q in available):
                    target = prerequisites
                    available = [q for q in available if not q["points"] & focus]
                    reason = "先单独检查相关的基础知识，看看是哪一步卡住了。"
            elif outcome == "correct":
                reason = "换个情境，看看能否独立用上刚才的方法。"
            if not any(q["points"] & target for q in available):
                target = set()
                reason = "换一个知识点，继续了解你的学习情况。"

    def rank(q):
        ids = q["points"]
        fresh = ids - covered
        distance = abs(q["level"] - level)
        if target:
            return (not bool(ids & target), len(ids) > 1, distance, q["seen"], -len(fresh))
        gaps = sum(points[p]["status"] in ("未测评", "待确认") for p in fresh)
        weak = sum(points[p]["status"] == "未掌握" for p in fresh)
        return (not bool(fresh), not bool(gaps), q["seen"], not bool(weak), distance, -len(fresh))

    return min(available, key=rank), reason


def current_view(conn, assessment_id, material, items, state):
    q = items.get(state["current"])
    if not q:
        raise HTTPException(409, "试卷内容已更新，请返回试卷中心")
    uploaded = conn.execute(
        """SELECT 1 FROM student_assessment_attachments
        WHERE assessment_id=? AND question_id=?""",
        (assessment_id, q["id"]),
    ).fetchone()
    question = {
        "question_id": q["id"],
        "knowledge_point_id": q["knowledge_point_id"],
        "knowledge_point_ids": sorted(q["points"]),
        "stem": q["stem"],
        "type": q["question_type"],
        "difficulty": q["difficulty"],
        "options": json.loads(q["options_json"] or "[]"),
        "material_name": material["name"],
        "subject": material["subject"],
        "order": len(state["history"]),
    }
    return {
        "id": assessment_id,
        "type": "adaptive",
        "paper_name": material["name"] + " · 自适应摸底",
        "questions": [question],
        "step": len(state["history"]) + 1,
        "limit": state["limit"],
        "reason": state["reason"],
        "uploaded": bool(uploaded),
    }


def issue(conn, assessment_id, material, items, state, selected):
    question, reason = selected
    state.update(current=question["id"], reason=reason)
    conn.execute(
        "INSERT INTO student_assessment_questions (id,assessment_id,question_id) VALUES (?,?,?)",
        (new_id("assessment_question"), assessment_id, question["id"]),
    )
    conn.execute(
        "UPDATE student_assessments SET answers_json=? WHERE id=?",
        (json.dumps(state, ensure_ascii=False), assessment_id),
    )
    return current_view(conn, assessment_id, material, items, state)


def start(conn, student_id, material, set_id, now):
    items, points = pool(conn, student_id, set_id, material["id"])
    if not items:
        raise HTTPException(409, "这份试卷暂时没有可用的摸底题，请选择其他试卷")
    existing = conn.execute(
        """
        SELECT id,answers_json FROM student_assessments
        WHERE student_id=? AND type='adaptive' AND status='in_progress'
          AND json_extract(answers_json,'$.set_id')=?
    """,
        (student_id, set_id),
    ).fetchone()
    if existing:
        state = json.loads(existing["answers_json"])
        return current_view(conn, existing["id"], material, items, state)
    assessment_id = new_id("assessment")
    stage = material.get("learning_stage", "unknown")
    limit = min(MAX_ITEMS, len({q["key"] for q in items.values()}))
    state = {"set_id": set_id, "limit": limit, "history": []}
    conn.execute(
        """INSERT INTO student_assessments
        (id,student_id,type,material_ids,total,learning_stage,created_at) VALUES (?,?,'adaptive',?,?,?,?)""",
        (assessment_id, student_id, json.dumps([material["id"]]), limit, stage, now),
    )
    return issue(
        conn, assessment_id, material, items, state, select_item(conn, items, points, [], stage)
    )
