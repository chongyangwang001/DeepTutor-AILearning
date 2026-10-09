"""Reusable paper blueprints and bounded bulk generation using native validation."""
from __future__ import annotations

import asyncio
import json
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from deeptutor.agents.question.pipeline import QuestionPipeline, QuizTemplate


class PaperTemplate(BaseModel):
    name: str = Field(default="标准测评", min_length=1, max_length=80)
    choice: int = Field(default=8, ge=0, le=36)
    concept: int = Field(default=2, ge=0, le=36)
    fill_in_blank: int = Field(default=6, ge=0, le=36)
    short_answer: int = Field(default=4, ge=0, le=36)
    difficulty: Literal['balanced', 'basic', 'advanced'] = 'balanced'
    knowledge_point_ids: list[str] = Field(default_factory=list, max_length=200)
    reuse_existing: bool = True

    @model_validator(mode='after')
    def check_total(self):
        if not 1 <= self.total <= 36:
            raise ValueError('试卷题量需要在 1 至 36 道之间')
        return self

    @property
    def total(self):
        return self.choice + self.concept + self.fill_in_blank + self.short_answer


PAPER_PRESETS = [
    PaperTemplate(name='快速摸底', choice=4, concept=2, fill_in_blank=4, short_answer=2),
    PaperTemplate(),
    PaperTemplate(name='综合测评', choice=10, concept=4, fill_in_blank=10, short_answer=6),
]


def paper_slots(points: list[dict[str, Any]], blueprint: PaperTemplate) -> list[QuizTemplate]:
    by_id = {str(p['id']): p for p in points}
    if set(blueprint.knowledge_point_ids) - by_id.keys():
        raise ValueError('所选知识点不属于本教材的已发布知识点')
    selected = [by_id[k] for k in dict.fromkeys(blueprint.knowledge_point_ids)] if blueprint.knowledge_point_ids else points
    if not selected:
        raise ValueError('请先发布教材知识点')
    # Partition the complete scope across the paper slots. A comprehensive
    # question can therefore assess several points, while every point appears
    # at least once even when the textbook has more points than questions.
    groups = [[] for _ in range(blueprint.total)]
    for index, point in enumerate(selected):
        groups[index % blueprint.total].append(point)
    slots = []
    for kind in ('choice', 'concept', 'fill_in_blank', 'short_answer'):
        for _ in range(getattr(blueprint, kind)):
            index = len(slots)
            group = groups[index % blueprint.total] or [selected[index % len(selected)]]
            level = ('easy', 'medium', 'hard')[index % 3] if blueprint.difficulty == 'balanced' else ('easy' if blueprint.difficulty == 'basic' else 'hard')
            point_ids = ",".join(str(point["id"]) for point in group)
            topics = "\n".join(
                f"- {point['name']}: {str(point.get('description') or point['name'])[:900]}"
                for point in group
            )
            slots.append(QuizTemplate(
                question_id=f'paper_{index}',
                topic=f"[knowledge_point_ids={point_ids}]\n综合考查知识点：\n{topics}",
                question_type=kind, difficulty=level, source='commercial_material',
            ))
    return slots


def validate_batch(payload: Any, slots: list[QuizTemplate]) -> dict[str, dict[str, Any]]:
    """Reuse DeepTutor's normalizer and schema checks without extra LLM loops."""
    allowed = {s.question_id: s for s in slots}
    valid = {}
    items: Any = []
    if isinstance(payload, dict):
        items = payload.get('questions') or payload.get('items') or []
        # Accept the native DeepTutor envelope as well as the compact bulk
        # envelope. NewAPI gateways and models do not all preserve the same
        # wrapper, although the question payload itself is equivalent.
        if not items and isinstance(payload.get('summary'), dict):
            items = [entry.get('qa_pair') for entry in payload['summary'].get('results', []) if isinstance(entry, dict)]
        if not items and isinstance(payload.get('results'), list):
            items = [entry.get('qa_pair', entry) if isinstance(entry, dict) else entry for entry in payload['results']]
        if not items and isinstance(payload.get('data'), dict):
            return validate_batch(payload['data'], slots)
        if not items and payload.get('question'):
            items = [payload]
    elif isinstance(payload, list):
        items = payload
    items = items if isinstance(items, list) else []
    unused = [slot for slot in slots]
    for item in items:
        if not isinstance(item, dict):
            continue
        item = dict(item)
        # Different OpenAI-compatible gateways use the native names or short
        # names for the same fields. Normalize them before native validation.
        item.setdefault('question', item.get('stem') or item.get('prompt') or '')
        item.setdefault('correct_answer', item.get('answer') or item.get('reference_answer') or '')
        item.setdefault('explanation', item.get('analysis') or item.get('solution') or '')
        if isinstance(item.get('options'), list):
            item['options'] = {chr(65 + index): str(value).split('.', 1)[-1].strip() for index, value in enumerate(item['options'][:4])}
        key = str(item.get('question_id', ''))
        if key not in allowed or key in valid:
            # Some compatible models drop the ID even when the prompt asks for
            # it. Assign by batch order and expected type so a usable answer is
            # not discarded and the question cannot escape the slot scope.
            expected_type = str(item.get('question_type') or item.get('type') or '').strip().lower()
            aliases = {'判断': 'concept', '判断题': 'concept', 'true_false': 'concept', '填空': 'fill_in_blank', '填空题': 'fill_in_blank', '简答': 'short_answer', '简答题': 'short_answer', '解答题': 'short_answer', 'written': 'short_answer'}
            expected_type = aliases.get(expected_type, expected_type)
            candidates = [slot for slot in unused if slot.question_id not in valid and (not expected_type or expected_type == slot.question_type)]
            if not candidates:
                continue
            key = candidates[0].question_id
        if key not in allowed or key in valid:
            continue
        normalized = QuestionPipeline._normalize_quiz_payload(allowed[key], item)
        if allowed[key].question_type == 'fill_in_blank' and normalized.get('question') and '____' not in normalized['question']:
            normalized['question'] = f"{normalized['question'].rstrip('。！？!?')}：____"
        if not QuestionPipeline._collect_quiz_issues(allowed[key], normalized):
            normalized['question_id'] = key
            valid[key] = normalized
    return valid


async def generate_batch(service, model: str, material: dict[str, Any], slots: list[QuizTemplate]):
    specification = [{'question_id': s.question_id, 'topic': s.topic, 'type': s.question_type, 'difficulty': s.difficulty} for s in slots]
    prompt = (
        '按给定模板生成题目，自行核对答案后只返回 JSON 对象 {"questions":[...]}。当前请求通常只有一道题，绝对不要补充模板之外的题目。'
        '每题包含 question_id, question, options, correct_answer, explanation。'
        '严格遵守知识点、年级、科目、题型、难度；题意明确、条件充分、答案唯一或评分步骤清晰。'
        '每道题可以综合考查该模板列出的多个知识点，必须在题目中真实用到这些知识点；不得为了凑数量硬塞无关知识点。'
        'choice 的 options 是 A/B/C/D 四项对象，correct_answer 是选项字母；'
        'concept 是判断题，答案为 true 或 false；fill_in_blank 题干含 ____；'
        'short_answer 提供完整参考步骤和结论。非选择题 options 为 null。'
        '题干用 Markdown 和 LaTeX，表格用 Markdown；需要图示时用简单 HTML 表格表达可读数据，'
        '不得引用不存在的图片或写“如图”却不提供图。不要包含脚本、外部链接或作答控件。'
        '解析简明，题干不能泄露答案。学生答案另行收集，无需生成界面代码。\n'
        + json.dumps({'material': {k: material.get(k, '') for k in ('name', 'grade', 'subject', 'term', 'version')}, 'templates': specification}, ensure_ascii=False)
    )
    # Enforce a wall-clock limit independent of gateway/SDK retry policies.
    async with asyncio.timeout(100):
        # Reasoning models may spend part of the completion budget on hidden
        # thinking before emitting JSON. Keep enough room for the actual paper.
        token_budget = 5200 if len(slots) <= 1 else min(9000, max(5200, len(slots) * 1800))
        return await service.call_newapi(model, [
            {'role': 'system', 'content': '你是严谨的中文教材命题老师。只输出有效 JSON，字符串中的反斜杠必须转义。'},
            {'role': 'user', 'content': prompt},
        ], token_budget, 0.2)
