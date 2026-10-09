"""Tests for the commercial adapter around DeepTutor's question engine."""

from deeptutor.commercial.router import (
    _commercial_question_templates,
    _commercial_questions_from_pipeline,
    _friendly_question_error,
    _parse_json_payload,
    _question_options,
    _response_text,
)


def test_commercial_templates_keep_knowledge_point_scope_and_depth():
    templates = _commercial_question_templates(
        [{"id": "kp-1", "name": "一元一次方程", "description": "解方程"}]
    )

    assert [template.question_type for template in templates] == ["choice", "concept"]
    assert [template.difficulty for template in templates] == ["easy", "hard"]
    assert all("[knowledge_point_id=kp-1]" in template.topic for template in templates)


def test_pipeline_envelope_maps_to_commercial_question_rows():
    templates = _commercial_question_templates(
        [{"id": "kp-1", "name": "一元一次方程", "description": "解方程"}]
    )
    result = {
        "summary": {
            "results": [
                {
                    "qa_pair": {
                        "question_id": templates[0].question_id,
                        "question": "2x=4 的解是？",
                        "options": {"A": "1", "B": "2", "C": "3", "D": "4"},
                        "correct_answer": "B",
                        "explanation": "两边同时除以 2。",
                    }
                },
                {
                    "qa_pair": {
                        "question_id": templates[1].question_id,
                        "question": "2x=4 的解是 2。",
                        "options": None,
                        "correct_answer": "true",
                        "explanation": "代入可验证。",
                    }
                },
            ]
        }
    }

    rows = _commercial_questions_from_pipeline(result, templates)

    assert rows[0][0] == "kp-1"
    assert rows[0][1] == "choice"
    assert rows[0][3] == ["A. 1", "B. 2", "C. 3", "D. 4"]
    assert rows[1][1] == "判断"
    assert rows[1][4] == "正确"


def test_question_adapter_accepts_list_options_and_hides_gateway_details():
    assert _question_options(["第一项", "B. 第二项"]) == ["A. 第一项", "B. 第二项"]
    message = _friendly_question_error(Exception("503 No available channel for model demo"))
    assert "没有可用通道" in message
    assert "503" not in message


def test_response_parser_removes_reasoning_and_accepts_json_fence():
    result = {
        "choices": [{
            "finish_reason": "stop",
            "message": {"content": "<think>internal reasoning</think>```json\n{\"questions\": []}\n```"},
        }]
    }

    assert _parse_json_payload(_response_text(result)) == {"questions": []}


def test_response_parser_handles_unclosed_reasoning_wrapper_before_json():
    result = {
        "choices": [{
            "finish_reason": "stop",
            "message": {"content": "<think>internal reasoning {not the answer}\n{\"questions\": []}"},
        }]
    }

    assert _parse_json_payload(_response_text(result)) == {"questions": []}
