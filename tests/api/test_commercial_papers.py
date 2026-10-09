"""Fast unit checks for reusable commercial paper blueprints."""

import pytest

from deeptutor.commercial.papers import PaperTemplate, paper_slots, validate_batch


POINTS = [
    {"id": "kp-1", "name": "等式性质", "description": "等式两边同加减"},
    {"id": "kp-2", "name": "一元一次方程", "description": "解方程"},
]


def test_paper_template_spreads_short_paper_across_selected_scope():
    blueprint = PaperTemplate(name="摸底", choice=1, concept=1, fill_in_blank=1, short_answer=1)
    slots = paper_slots(POINTS, blueprint)

    assert len(slots) == 4
    assert {slot.question_type for slot in slots} == {"choice", "concept", "fill_in_blank", "short_answer"}
    assert {"kp-1", "kp-2"} <= {slot.topic.split("]", 1)[0].split("=")[1] for slot in slots}


def test_paper_template_rejects_other_material_knowledge_points():
    with pytest.raises(ValueError, match="不属于"):
        paper_slots(POINTS, PaperTemplate(knowledge_point_ids=["not-in-material"]))


def test_bulk_validation_keeps_only_canonical_slot_payloads():
    slots = paper_slots(POINTS, PaperTemplate(choice=1, concept=1, fill_in_blank=0, short_answer=0))
    valid = validate_batch(
        {
            "questions": [
                {"question_id": "paper_0", "question": "2x=4 的解是？", "options": {"A": "1", "B": "2", "C": "3", "D": "4"}, "correct_answer": "B", "explanation": "两边同时除以 2。"},
                {"question_id": "unexpected", "question": "不会保存", "correct_answer": "A", "explanation": "无"},
            ]
        },
        slots,
    )
    assert list(valid) == ["paper_0"]
