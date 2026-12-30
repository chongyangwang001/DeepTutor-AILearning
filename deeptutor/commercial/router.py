from __future__ import annotations

import asyncio
import base64
import json
import re
import logging
from contextlib import closing
from pathlib import Path

import httpx
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Header, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field, field_validator

from deeptutor.api.routers.auth import require_admin, require_auth
from deeptutor.services.auth import TokenPayload, authenticate_stored_user, create_token

from .db import get_commercial_db, new_id, utcnow
from .daily_plan import daily_plan
from . import adaptive
from .mastery import difficulty_weight as _question_weight, needs_confirmation as _needs_confirmation
from .mastery import estimate, observation, stem_key
from .micro_lesson import MicroLesson, lesson_messages
from .learning import drop_orphan_draft_points, extract_document_outline, extract_document_text, process_material
from .organization_campuses import build_organization_campus_router


# asyncio only keeps weak references to tasks. Hold a strong reference until
# each background job finishes, otherwise a long textbook pipeline can be
# garbage-collected mid-run and stay "processing" forever.
_BACKGROUND_TASKS: set[asyncio.Task] = set()


def _spawn(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    return task


def _material_extract_model(policy: dict[str, Any]) -> str:
    model = policy.get("feature_models", {}).get("material_extract") or policy.get("feature_models", {}).get("knowledge_graph") or policy.get("default_model")
    if not model or model not in policy.get("enabled_models", []) or model not in policy.get("priced_models", []):
        raise HTTPException(400, "请先在模型管理中配置已启用且已定价的教材提取模型")
    return str(model)


def _is_unavailable_model_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(marker in message for marker in ("no available channel", "no available model", "channel unavailable", "model not found", "model_not_found"))


async def _call_material_model(model: str, messages: list[dict[str, Any]], max_tokens: int, temperature: float | None = None) -> dict[str, Any]:
    policy = get_model_policy(db)
    candidates = list(dict.fromkeys([
        model,
        str(policy.get("default_model") or ""),
        *(str(item) for item in policy.get("enabled_models", []) if item),
    ]))
    last_error: Exception | None = None
    for candidate in candidates:
        try:
            return await service.call_newapi(candidate, messages, max_tokens, temperature)
        except Exception as exc:
            last_error = exc
            text = str(exc).lower()
            if any(marker in text for marker in ("524", "timeout", "timed out", "time out", "connection reset")):
                logger.warning("教材模型请求超时，尝试下一个已配置模型: model=%s", candidate)
                continue
            if not _is_unavailable_model_error(exc):
                raise
            logger.warning("教材模型通道不可用，尝试下一个已启用模型: %s", candidate)
    raise last_error or RuntimeError("没有可用的教材处理模型")


async def _process_uploaded_material_file(
    material_id: str,
    filename: str,
    subject: str,
    grade: str,
    term: str,
    version: str,
    stored_path: str,
    model: str,
) -> None:
    """Parse and analyze a saved upload outside the HTTP request lifecycle."""
    try:
        data = await asyncio.to_thread(Path(stored_path).read_bytes)
        text = await asyncio.to_thread(extract_document_text, filename, data)
        if not text.strip():
            raise ValueError("暂时无法从文件提取文字，请上传可复制文字的 PDF、Word 或文本文件")
        outline = await asyncio.to_thread(extract_document_outline, filename, data, text)
        await process_material(db, material_id, filename, subject, grade, term, version, text, _call_material_model, model, outline)
    except Exception as exc:
        logger.exception("教材后台处理失败: %s", material_id)
        with db.transaction() as conn:
            conn.execute("UPDATE learning_materials SET status='failed',graph_status='failed',graph_report=?,updated_at=? WHERE id=?", (json.dumps({'error': str(exc)}, ensure_ascii=False), utcnow(), material_id))
            conn.execute("UPDATE ai_content_jobs SET status='failed',error=?,updated_at=? WHERE material_id=? AND job_type='material_pipeline' AND status='running'", (str(exc)[:1000], utcnow(), material_id))
from deeptutor.multi_user.identity import delete_avatar_file, delete_user, get_user, save_user
from .security import create_session, decode_session, hash_password, verify_password
from .service import BillingError, CommercialService
from .native_runtime import ensure_student_workspace_chinese
from .papers import PaperTemplate, PAPER_PRESETS, paper_slots, validate_batch, generate_batch
from .settings import (
    get_model_policy,
    merge_available_models_into_active_pricing,
    get_new_api_credentials,
    get_usd_to_cny,
    public_new_api_settings,
    save_available_models,
    save_model_policy,
    save_new_api_settings,
    sync_upstream_prices_to_active_pricing,
    sync_native_model_catalog,
)

# Commercial pages deliberately do not use DeepTutor's web UI.  They do,
# however, use the same question-generation engine as the native product.
# The scoped config below lets that engine use the model/API selected in the
# commercial administration console without changing the process-wide
# DeepTutor settings (or leaking the commercial key into environment vars).
from deeptutor.agents.question.pipeline import QuestionPipeline, QuizTemplate
from deeptutor.core.context import UnifiedContext
from deeptutor.core.stream_bus import StreamBus
from deeptutor.services.llm.config import LLMConfig, reset_scoped_llm_config, set_scoped_llm_config

router = APIRouter()
db = get_commercial_db()
service = CommercialService(db)
logger = logging.getLogger(__name__)


def _recover_interrupted_material_jobs() -> None:
    """A fresh process has no running pipelines; unblock rows left mid-run."""
    message = "后端重启导致处理中断，请点击“重新处理”"
    try:
        with db.transaction() as conn:
            conn.execute("UPDATE learning_materials SET status='failed',graph_status='failed',graph_report=?,updated_at=? WHERE status IN ('queued','extracting')", (json.dumps({"error": message}, ensure_ascii=False), utcnow()))
            conn.execute("UPDATE ai_content_jobs SET status='failed',error=?,updated_at=? WHERE job_type='material_pipeline' AND status='running'", (message, utcnow()))
    except Exception:
        logger.exception("恢复中断的教材任务失败")


_recover_interrupted_material_jobs()


def _commercial_llm_config(model: str) -> LLMConfig:
    """Build a DeepTutor LLM config from the operator-managed New API.

    ``QuestionPipeline`` normally reads DeepTutor's global runtime settings.
    A commercial question set must instead use the model and credentials
    selected in the platform admin console, so generation is wrapped in a
    context-local config token.
    """
    credentials = get_new_api_credentials(db)
    base_url = str(credentials.get("base_url") or "").rstrip("/")
    api_key = str(credentials.get("api_key") or "").strip()
    if not base_url or not api_key:
        raise ValueError("请先在运营后台配置 New API 地址和服务密钥")
    endpoint = base_url if base_url.endswith("/v1") else f"{base_url}/v1"
    return LLMConfig(
        model=model,
        api_key=api_key,
        base_url=endpoint,
        effective_url=endpoint,
        binding="openai",
        provider_name="commercial_newapi",
        provider_mode="standard",
    )


def _commercial_question_templates(points: list[dict[str, Any]]) -> list[QuizTemplate]:
    """Create stable, textbook-scoped templates for DeepTutor's quiz stage.

    The native pipeline intentionally generates one question per template and
    validates/repairs each answer.  We skip its conversational explore/plan
    stages here because the platform already has an approved knowledge-point
    list and a reusable assessment needs deterministic coverage.
    """
    # The first assessment is a diagnostic paper, not an exhaustive exercise
    # bank.  One well-designed question per point gives us full coverage and
    # keeps the number of LLM calls predictable.  Add a second, deeper item
    # only for the first twelve points so a large textbook does not turn the
    # initial login into an 80-question marathon.
    type_cycle = ("choice", "concept", "fill_in_blank", "short_answer", "written")
    max_questions = 36
    target_variants = 2 if len(points) <= 24 else 1
    templates: list[QuizTemplate] = []
    for point_index, point in enumerate(points):
        point_id = str(point["id"])
        name = str(point.get("name") or "").strip()
        description = str(point.get("description") or "").strip()
        variants = min(target_variants, 2 if point_index < 12 else 1)
        for variant in range(variants):
            if len(templates) >= max_questions:
                break
            question_type = type_cycle[(point_index + variant) % len(type_cycle)]
            difficulty = (
                "easy"
                if variant == 0 and point_index % 3 == 0
                else "hard"
                if variant == 1
                else "medium"
            )
            topic = (
                f"[knowledge_point_id={point_id}] {name}\n"
                f"知识点说明：{description or name}\n"
                f"这是教材首次诊断题库第{variant + 1}层诊断题。"
            )
            templates.append(
                QuizTemplate(
                    question_id=f"commercial_q_{len(templates) + 1}",
                    topic=topic,
                    question_type=question_type,
                    difficulty=difficulty,
                    source="commercial_material",
                )
            )
        if len(templates) >= max_questions:
            break
    return templates


def _slot_point_ids(slot: QuizTemplate) -> list[str]:
    topic = str(slot.topic or "")
    match = re.search(r"\[knowledge_point_ids=([^\]]+)\]", topic)
    if match:
        return list(dict.fromkeys(item.strip() for item in match.group(1).split(",") if item.strip()))
    legacy = re.search(r"\[knowledge_point_id=([^\]]+)\]", topic)
    return [legacy.group(1).strip()] if legacy else []


def _question_options(value: Any) -> list[str]:
    """Normalize common model option shapes into the DB's display format."""
    if isinstance(value, dict):
        output: list[str] = []
        for key in ("A", "B", "C", "D"):
            item = value.get(key) or value.get(key.lower())
            if item is not None and str(item).strip():
                output.append(f"{key}. {str(item).strip()}")
        return output
    if isinstance(value, list):
        output = []
        for index, item in enumerate(value[:4]):
            text = str(item or "").strip()
            if text:
                key = chr(ord("A") + index)
                output.append(text if re.match(r"^[A-D][.、:：]\s*", text) else f"{key}. {text}")
        return output
    return []


def _question_model_candidates(preferred: str) -> list[str]:
    """Return the selected model first, followed by usable configured fallbacks."""
    policy = get_model_policy(db)
    configured = [
        preferred,
        str(policy.get("default_model") or ""),
        *(str(item) for item in policy.get("enabled_models", []) if item),
    ]
    return list(dict.fromkeys(item.strip() for item in configured if item and item.strip()))


def _is_unavailable_channel_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return any(
        marker in message
        for marker in (
            "no available channel",
            "no available model",
            "channel unavailable",
            "model not found",
            "model_not_found",
        )
    )


def _friendly_question_error(exc: Exception) -> str:
    """Keep provider internals out of the operator-facing error message."""
    message = str(exc).strip()
    if isinstance(exc, re.error):
        return "题库生成程序内部错误，已记录详细日志。请重新点击继续补齐或重新生成。"
    if _is_unavailable_channel_error(exc):
        return "当前题库模型暂时没有可用通道。系统会尝试其他已启用模型，请在模型管理中确认至少有一个可用模型。"
    if any(marker in message.lower() for marker in ("timeout", "timed out", "time out")):
        return "题目生成等待上游模型超时。可以稍后重试，系统会保留已生成的题目。"
    if "401" in message or "403" in message or "authentication" in message.lower():
        return "New API 服务密钥无效或没有调用权限，请在运营后台检查 API 配置。"
    if "429" in message or "rate limit" in message.lower():
        return "上游模型当前请求较多，请稍后重试。"
    if any(marker in message.lower() for marker in ("json", "截断", "finish_reason", "没有有效题目", "返回为空", "输出为空")):
        return "模型已响应，但题目 JSON 输出不完整或格式不正确。系统会自动缩小批次重试。"
    return "题库生成暂时没有完成，请检查模型/API 配置后重试。"


def _clean_model_text(value: Any) -> str:
    """Remove common reasoning wrappers without discarding a valid JSON body."""
    text = str(value or "").replace("\ufeff", "").strip()
    if not text:
        return ""
    text = re.sub(r"<think\b[^>]*>.*?</think\s*>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"</think\s*>", "", text, flags=re.IGNORECASE)
    open_tag = re.search(r"<think\b[^>]*>", text, flags=re.IGNORECASE)
    if open_tag:
        # An unfinished reasoning block can contain braces before the actual payload.
        for candidate in re.finditer(r'(?m)^[ \t]*(?=[\[{])', text[open_tag.end():]):
            body = text[open_tag.end() + candidate.end():]
            try:
                json.loads(body)
            except json.JSONDecodeError:
                continue
            return body
        json_start = min((index for index in (text.find("{", open_tag.end()), text.find("[", open_tag.end())) if index >= 0), default=-1)
        text = text[json_start:] if json_start >= 0 else text[:open_tag.start()]
    return text.strip()


def _response_text(result: dict[str, Any]) -> str:
    if isinstance(result, dict):
        for key in ("output_text", "text", "content"):
            value = result.get(key)
            if isinstance(value, str) and value.strip():
                return _clean_model_text(value)
    choices = result.get("choices") if isinstance(result, dict) else None
    if not isinstance(choices, list) or not choices:
        return ""
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else ""
    if not content and isinstance(message, dict):
        content = message.get("reasoning_content") or message.get("text") or ""
    if isinstance(content, list):
        return _clean_model_text("".join(str(item.get("text") or item.get("content") or "") for item in content if isinstance(item, dict)))
    return _clean_model_text(content)


def _parse_json_payload(value: Any) -> dict[str, Any]:
    text = _clean_model_text(value)
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        starts = [index for index in (text.find("{"), text.find("[")) if index >= 0]
        start = min(starts, default=-1)
        if start < 0:
            return {}
        try:
            parsed, _ = json.JSONDecoder().raw_decode(text[start:])
        except json.JSONDecodeError:
            return {}
    if isinstance(parsed, list):
        return {"questions": parsed}
    return parsed if isinstance(parsed, dict) else {}


def _response_finish_reason(result: Any) -> str:
    """Read the provider finish reason for actionable generation diagnostics."""
    if not isinstance(result, dict):
        return ""
    choices = result.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        return str(choices[0].get("finish_reason") or "").strip()
    return str(result.get("finish_reason") or "").strip()


def _question_response_error(result: Any, text: str, valid_count: int = 0) -> str:
    """Explain a non-usable 200 response without exposing credentials or prompts."""
    reason = _response_finish_reason(result)
    if reason == "length":
        return "模型响应被截断（finish_reason=length），尚未输出完整题目 JSON"
    if reason in {"content_filter", "blocked"}:
        return f"模型拒绝输出题目（finish_reason={reason}）"
    if not text.strip():
        return "模型返回为空，没有输出题目内容"
    if valid_count:
        return f"模型返回了 {valid_count} 道可用题，但其余内容格式不完整"
    return "模型已响应，但没有解析出有效题目 JSON"


async def _ai_grade_assessment(
    material: dict[str, Any],
    questions: list[dict[str, Any]],
    answers: dict[str, str],
    learning_stage: str = "unknown",
    assessment_id: str = "",
    attachment_rows: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, dict[str, Any]], str, str]:
    """Ask the configured DeepTutor-compatible model to grade a paper.

    The answer key is supplied to the grader, while the student receives only
    the final learning advice. The result is deliberately small and strict so
    it can be stored with the assessment and audited later.
    """
    policy = get_model_policy(db)
    preferred = policy.get("feature_models", {}).get("exam_analysis") or policy.get("feature_models", {}).get("diagnostic_exam") or policy.get("default_model")
    candidates = _question_model_candidates(str(preferred or ""))
    if not candidates:
        return {}, "规则判卷（未配置判卷模型）", "未配置判卷模型，客观题使用规则判分，主观题会安排追踪测评。"
    paper = []
    attachments: dict[str, list[dict[str, str]]] = {}
    if assessment_id:
        for item in db.query("SELECT question_id,filename,mime_type,stored_path FROM student_assessment_attachments WHERE assessment_id=? ORDER BY created_at", (assessment_id,)):
            if item['question_id'] and item['question_id'] not in answers:
                continue
            try:
                raw = Path(item['stored_path']).read_bytes()
                if len(raw) <= 12 * 1024 * 1024:
                    attachments.setdefault(str(item['question_id'] or ''), []).append({
                        'filename': str(item['filename'] or '上传图片'),
                        'mime_type': str(item['mime_type'] or 'image/jpeg'),
                        'data_url': f"data:{item['mime_type'] or 'image/jpeg'};base64,{base64.b64encode(raw).decode('ascii')}",
                    })
            except (OSError, ValueError):
                continue
    for item in attachment_rows or []:
        try:
            raw = Path(item['stored_path']).read_bytes()
            if len(raw) <= 12 * 1024 * 1024:
                attachments.setdefault(str(item.get('question_id') or ''), []).append({
                    'filename': str(item.get('filename') or '上传图片'),
                    'mime_type': str(item.get('mime_type') or 'image/jpeg'),
                    'data_url': f"data:{item.get('mime_type') or 'image/jpeg'};base64,{base64.b64encode(raw).decode('ascii')}",
                })
        except (OSError, ValueError):
            continue
    for question in questions:
        options = json.loads(question.get("options_json") or "[]") if isinstance(question.get("options_json"), str) else question.get("options") or []
        paper.append({
            "question_id": str(question["question_id"]),
            "knowledge_point_id": str(question["knowledge_point_id"]),
            "knowledge_point_ids": [str(item) for item in (question.get("knowledge_point_ids") or [question["knowledge_point_id"]])],
            "knowledge_points": question.get("knowledge_points") or [],
            "knowledge_point": str(question.get("knowledge_point_name") or ""),
            "type": str(question.get("question_type") or ""),
            "difficulty": str(question.get("difficulty") or ""),
            "question": str(question.get("stem") or ""),
            "options": options,
            "reference_answer": str(question.get("answer") or ""),
            "student_answer": str(answers.get(str(question["question_id"])) or ""),
            "has_uploaded_work": bool(attachments.get(str(question["question_id"])) or attachments.get('')),
        })
    prompt = (
        "你是教材诊断测评阅卷老师。请依据年级、教材、题目难度和参考答案判定学生答案，"
        "不能只按关键词机械匹配。选择、判断、填空题通常可以明确判定；简答题要看思路、关键步骤、"
        "结论和等价表达。遇到答案信息不足、题目本身有歧义或无法可靠判断时，必须标记 uncertain，"
        "并建议系统对该知识点追加一道题。不要因为学生表达方式不同而误判。\n"
        f"教材：{material.get('name')}；年级：{material.get('grade')}；学科：{material.get('subject')}；册次：{material.get('term')}\n"
        f"学生学习阶段：{'从未系统学习' if learning_stage == 'new' else '学过一部分' if learning_stage == 'partial' else '学习情况不确定'}。"
        "如果学生从未系统学习，优先区分基础缺失和本卷知识点困难；如果学过一部分，重点判断当前知识点是否真正理解。\n"
        "只返回 JSON，不要 Markdown："
        '{"items":[{"question_id":"题目ID","score":0,"verdict":"correct|incorrect|uncertain",'
        '"confidence":0.0,"feedback":"面向学生的一句话点评","knowledge_point_score":0,'
        '"knowledge_point_scores":[{"knowledge_point_id":"知识点ID","score":0,"confidence":0.0}],'
        '"likely_reason":"若答案错误，谨慎推测学生可能的解题思路；证据不足时留空",'
        '"misconception":"可能存在的知识误区；证据不足时留空",'
        '"correction_guidance":"温和、具体的分步纠正提示，不要羞辱学生",'
        '"guiding_question":"帮助学生自己发现问题的一句追问"}],'
        '"summary":"整体分析","uncertain_knowledge_points":["知识点ID"]}\n'
        "综合题请按知识点分别给分。无法从作答判断的知识点将 confidence 设为 0，不要用整题错误推断全部知识点错误。\n"
        "score 和 knowledge_point_score 为 0-100 整数，confidence 为 0-1。\n"
        "错误思路分析只能作为假设：先引用学生答案中能支持该推测的表现，使用‘你可能是……’而不是断言学生这样想；如果手写内容看不清或证据不足，likely_reason 和 misconception 留空。纠正提示应指出可检查的步骤或概念，优先给提示和追问，不要直接给出整题答案。正确答案的这些字段全部留空。\n"
        "题目如果包含 Markdown、LaTeX（如 \\(x^2\\)）、HTML 表格或图片地址，请按原样理解；不要因为排版形式改变题意。\n"
        + json.dumps(paper, ensure_ascii=False)
    )
    for candidate in candidates:
        try:
            message_content: list[dict[str, Any]] = [{'type': 'text', 'text': prompt}]
            for question_id, items in attachments.items():
                for item in items:
                    message_content.append({'type': 'text', 'text': f"\n学生上传的解题图片，题目ID={question_id or '整卷'}，文件名={item['filename']}："})
                    if item['mime_type'].startswith('image/'):
                        message_content.append({'type': 'image_url', 'image_url': {'url': item['data_url']}})
                    elif item['mime_type'] == 'application/pdf':
                        # OpenAI-compatible vision endpoints generally do not accept
                        # a PDF as an image block. Render a small page set so a
                        # printed-and-scanned paper can still be graded visually.
                        try:
                            import fitz

                            pdf_bytes = base64.b64decode(item['data_url'].split(',', 1)[1])
                            with fitz.open(stream=pdf_bytes, filetype='pdf') as document:
                                for page_number in range(min(len(document), 8)):
                                    pixmap = document[page_number].get_pixmap(matrix=fitz.Matrix(1.35, 1.35), alpha=False)
                                    png = pixmap.tobytes('png')
                                    message_content.append({'type': 'text', 'text': f'第 {page_number + 1} 页：'})
                                    message_content.append({'type': 'image_url', 'image_url': {'url': f"data:image/png;base64,{base64.b64encode(png).decode('ascii')}"}})
                        except Exception as exc:
                            logger.warning('Could not render uploaded PDF %s for AI grading: %s', item['filename'], exc)
            result = await service.call_newapi(
                candidate,
                [{"role": "system", "content": "你负责严谨、温和、可解释的学生测评判卷。"}, {"role": "user", "content": message_content}],
                12000,
                0.1,
            )
            parsed = _parse_json_payload(_response_text(result))
            items = parsed.get("items") or parsed.get("results") or parsed.get("questions")
            if not isinstance(items, list):
                continue
            graded: dict[str, dict[str, Any]] = {}
            for item in items:
                if not isinstance(item, dict) or not item.get("question_id"):
                    continue
                if isinstance(item.get('qa_pair'), dict):
                    item = {**item['qa_pair'], **{key: value for key, value in item.items() if key != 'qa_pair'}}
                try:
                    item["score"] = max(0, min(100, int(item.get("score", 0))))
                    item["knowledge_point_score"] = max(0, min(100, int(item.get("knowledge_point_score", item["score"]))))
                    item["confidence"] = max(0.0, min(1.0, float(item.get("confidence", 0.5))))
                except (TypeError, ValueError):
                    continue
                item["verdict"] = str(item.get("verdict") or "uncertain").lower()
                if item["verdict"] not in {"correct", "incorrect", "uncertain"}:
                    item["verdict"] = "uncertain"
                graded[str(item["question_id"])] = item
            if graded:
                return graded, f"AI 判卷（{candidate}）", str(parsed.get("summary") or "AI 已完成逐题判卷和知识点分析。")
        except Exception as exc:
            logger.warning("AI grading failed with model %s: %s", candidate, exc)
    return {}, "规则判卷（AI 判卷暂时不可用）", "AI 判卷暂时不可用，客观题使用规则判分，主观题会安排追踪测评。"


def _reuse_attempted_question(conn, followup_id, student_id, material_id, point_id):
    # Only reuse a single-skill question from this student's completed papers.
    question = conn.execute("""SELECT q.id FROM material_questions q
        JOIN material_question_sets qs ON qs.id=q.set_id
        JOIN student_assessment_questions aq ON aq.question_id=q.id
        JOIN student_assessments a ON a.id=aq.assessment_id
        WHERE q.material_id=? AND q.knowledge_point_id=? AND qs.status='published'
          AND a.student_id=? AND a.status='completed' AND aq.answered_at<>'' AND q.answer<>''
          AND NOT EXISTS (SELECT 1 FROM material_question_knowledge_points l
              WHERE l.question_id=q.id AND l.knowledge_point_id<>q.knowledge_point_id)
        ORDER BY (SELECT MAX(f.completed_at) FROM student_knowledge_followups f WHERE f.student_id=?
            AND f.status='completed' AND json_extract(f.question_ids_json,'$[0]')=q.id),
            qs.version DESC,q.order_index LIMIT 1""", (material_id, point_id, student_id, student_id)).fetchone()
    if not question:
        return False
    conn.execute("""UPDATE student_knowledge_followups SET status='ready',question_ids_json=?,
        result_json=json_patch(result_json,?) WHERE id=? AND status='pending'""",
        (json.dumps([question['id']]), json.dumps({'error': None, 'reused': True,
         'reason': '暂时没有新题，先复习做过的题。重复答对同一道题不能单独证明已掌握。'}, ensure_ascii=False), followup_id))
    return True


async def _run_followup_generation(
    followup_id: str,
    student_id: str,
    material_id: str,
    assessment_id: str,
    knowledge_point_id: str,
) -> None:
    """Generate a fresh single-skill question, with a previously attempted fallback."""
    task = db.one("""SELECT result_json FROM student_knowledge_followups
        WHERE id=? AND student_id=? AND material_id=? AND assessment_id=? AND knowledge_point_id=? AND status='pending'""",
        (followup_id, student_id, material_id, assessment_id, knowledge_point_id))
    if not task:
        return
    try:
        material = db.one("SELECT * FROM learning_materials WHERE id=?", (material_id,))
        point = db.one("SELECT * FROM knowledge_points WHERE id=?", (knowledge_point_id,))
        if not material or not point:
            raise ValueError("追踪知识点不存在")
        policy = get_model_policy(db)
        preferred = policy.get("feature_models", {}).get("diagnostic_exam") or policy.get("feature_models", {}).get("exam_analysis") or policy.get("default_model")
        candidates = _question_model_candidates(str(preferred or ""))
        if not candidates:
            raise ValueError("没有可用的追踪测评模型")
        detail = json.loads(task['result_json'])
        basic = detail.get('kind') == 'coverage' or bool(detail.get('source_followup_id'))
        previous = db.query("""SELECT q.stem FROM material_questions q WHERE q.material_id=?
            AND (q.knowledge_point_id=? OR EXISTS (SELECT 1 FROM material_question_knowledge_points l
                 WHERE l.question_id=q.id AND l.knowledge_point_id=?))
            AND (EXISTS (SELECT 1 FROM student_assessment_questions aq JOIN student_assessments a
                 ON a.id=aq.assessment_id WHERE aq.question_id=q.id AND a.student_id=? AND a.status='completed')
              OR EXISTS (SELECT 1 FROM student_knowledge_followups f WHERE f.student_id=?
                 AND f.status='completed' AND json_extract(f.question_ids_json,'$[0]')=q.id))
            ORDER BY q.rowid DESC""", (material_id, knowledge_point_id, knowledge_point_id, student_id, student_id))
        seen = {stem_key(q['stem']) for q in previous}
        examples = [q['stem'][:250] for q in previous[:6]]
        goal = '用单选题检查基础理解' if basic else '换一个情境，用简答题检查能否独立迁移'
        template = QuizTemplate(
            question_id=f"followup_{followup_id}",
            topic=f"[knowledge_point_id={knowledge_point_id}] {point['name']}\n知识点说明：{point['description'] or point['name']}\n{goal}。",
            question_type="choice" if basic else "short_answer",
            difficulty="easy" if basic else "medium",
            source="commercial_followup",
        )
        context_text = (
            f"请为《{material['name']}》（{material['grade']}，{material['subject']}，{material['term']}）"
            f"针对知识点“{point['name']}”生成一道新的追踪诊断题。不要重复原题，"
            f"只考查这一个知识点，{goal}。题目、参考答案、解析要适合学生直接作答。"
            f"避免重复以下旧题：{json.dumps(examples, ensure_ascii=False)}"
        )
        rows: list[tuple[str, str, str, list[str], str, str, str]] = []
        for candidate in candidates:
            token = None
            try:
                token = set_scoped_llm_config(_commercial_llm_config(candidate))
                result = await QuestionPipeline(
                    language="zh",
                    enabled_tools=[],
                    max_explore_iterations=1,
                    max_quiz_iterations_per_question=2,
                    runtime_config={"exploring": {"tool_summarizer": {"enabled": False}}},
                ).run(
                    context=UnifiedContext(
                        session_id=f"commercial-followup-{followup_id}",
                        user_message=context_text,
                        active_capability="deep_question",
                        language="zh",
                        enabled_tools=[],
                        metadata={"followup_id": followup_id, "student_id": student_id},
                    ),
                    user_message=context_text,
                    num_questions=1,
                    templates_override=[template],
                    stream=StreamBus(),
                )
                rows = [row for row in _commercial_questions_from_pipeline(result, [template])
                        if row[0] == knowledge_point_id and stem_key(row[2]) not in seen]
                if rows:
                    break
            except Exception as exc:
                logger.warning("Follow-up generation failed with model %s: %s", candidate, exc)
            finally:
                if token is not None:
                    reset_scoped_llm_config(token)
        if not rows:
            raise ValueError("模型没有返回有效追踪题")
        point_id, qtype, stem, options, answer, explanation, difficulty = rows[0]
        now = utcnow()
        set_id = new_id("question_set")
        question_id = new_id("question")
        with db.transaction() as conn:
            if not conn.execute("SELECT 1 FROM student_knowledge_followups WHERE id=? AND status='pending'",
                                (followup_id,)).fetchone():
                return
            version = conn.execute("SELECT COALESCE(MAX(version),0)+1 FROM material_question_sets WHERE material_id=?",
                                   (material_id,)).fetchone()[0]
            conn.execute("INSERT INTO material_question_sets VALUES (?,?,?,?,?,?,?,?,?,?,?)", (set_id, material_id, f"{material['name']}知识点追踪题", version, "published", 1, "system_followup", "", "", now, now))
            conn.execute("INSERT INTO material_questions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (question_id, set_id, material_id, point_id, qtype, stem, json.dumps(options, ensure_ascii=False), answer, explanation, difficulty, 0, "published", now, now))
            conn.execute("INSERT OR IGNORE INTO material_question_knowledge_points (question_id,knowledge_point_id,role,weight) VALUES (?,?,?,?)", (question_id, point_id, "primary", 1.0))
            conn.execute("""UPDATE student_knowledge_followups SET status='ready',question_ids_json=?,
                result_json=json_patch(result_json,?) WHERE id=? AND status='pending'""",
                (json.dumps([question_id]), json.dumps({'question_id': question_id, 'knowledge_point': point['name'],
                 'error': None, 'message': '系统已生成新的追踪题，请完成后再次确认掌握程度'}, ensure_ascii=False), followup_id))
    except Exception as exc:
        logger.warning("Follow-up generation failed for %s: %s", followup_id, exc)
        with db.transaction() as conn:
            if _reuse_attempted_question(conn, followup_id, student_id, material_id, knowledge_point_id):
                return
            conn.execute(
                "UPDATE student_knowledge_followups SET status='failed',result_json=json_patch(result_json,?) WHERE id=? AND status='pending'",
                (json.dumps({"error": "系统暂时无法生成追踪题，请稍后重试"}, ensure_ascii=False), followup_id),
            )


def _commercial_questions_from_pipeline(
    result: dict[str, Any],
    templates: list[QuizTemplate],
) -> list[tuple[str, str, str, list[str], str, str, str]]:
    """Convert DeepTutor's canonical QA envelope into commercial DB rows."""
    template_by_id = {template.question_id: template for template in templates}
    rows: list[tuple[str, str, str, list[str], str, str, str]] = []
    summary = result.get("summary") if isinstance(result, dict) else None
    results = summary.get("results", []) if isinstance(summary, dict) else []
    for item in results if isinstance(results, list) else []:
        qa = item.get("qa_pair") if isinstance(item, dict) else None
        if not isinstance(qa, dict):
            continue
        template = template_by_id.get(str(qa.get("question_id") or ""))
        if not template:
            continue
        question = str(qa.get("question") or "").strip()
        answer = str(qa.get("correct_answer") or "").strip()
        if not question or question.startswith("[Generation failed]") or not answer or answer == "N/A":
            continue
        canonical_type = template.question_type
        type_map = {
            "choice": "choice",
            "concept": "判断",
            "fill_in_blank": "填空",
            "short_answer": "简答",
            "written": "简答",
            "coding": "简答",
        }
        qtype = type_map.get(canonical_type, "简答")
        options = _question_options(qa.get("options"))
        if qtype == "choice" and len(options) < 2:
            continue
        if canonical_type == "concept":
            answer = "正确" if answer.lower() == "true" else "错误" if answer.lower() == "false" else answer
        if canonical_type == "fill_in_blank" and "____" not in question:
            # The native validator normally repairs this.  Keep a usable
            # draft if a gateway returned a semantically valid answer but
            # omitted the visual blank marker.
            question = f"{question.rstrip('。！？!?')}：____"
        rows.append(
            (
                (_slot_point_ids(template) or [""])[0],
                qtype,
                question,
                options,
                answer,
                str(qa.get("explanation") or "").strip(),
                {"easy": "基础", "medium": "提高", "hard": "综合"}.get(template.difficulty, "提高"),
            )
        )
    return rows


def _update_question_job(job_id: str, **changes: Any) -> None:
    """Update progress without exposing model prompts or API credentials."""
    row = db.one("SELECT detail FROM ai_content_jobs WHERE id=?", (job_id,))
    detail: dict[str, Any] = {}
    if row:
        try:
            loaded = json.loads(row.get("detail") or "{}")
            if isinstance(loaded, dict):
                detail = loaded
        except (TypeError, json.JSONDecodeError):
            detail = {}
    detail.update(changes)
    with db.transaction() as conn:
        conn.execute(
            "UPDATE ai_content_jobs SET detail=?,updated_at=? WHERE id=?",
            (json.dumps(detail, ensure_ascii=False), utcnow(), job_id),
        )


def _bad(exc: Exception, status: int = 400) -> HTTPException:
    return HTTPException(status_code=status, detail=str(exc))


def _actor(payload: TokenPayload) -> str:
    return payload.username or payload.user_id or "admin"

def _normalized_grade(value: Any) -> str:
    """Normalize student/material labels so term and school-stage prefixes do not block matching."""
    text = re.sub(r"\s+", "", str(value or "")).replace("上册", "").replace("下册", "").replace("上学期", "").replace("下学期", "")
    aliases = {
        "小学一年级": "一年级", "小学二年级": "二年级", "小学三年级": "三年级", "小学四年级": "四年级", "小学五年级": "五年级", "小学六年级": "六年级",
        "初中一年级": "初一", "初中二年级": "初二", "初中三年级": "初三",
        "高中一年级": "高一", "高中二年级": "高二", "高中三年级": "高三",
    }
    return aliases.get(text, text)


def _question_type(value: Any) -> str:
    aliases = {
        "single_choice": "choice", "单选题": "choice", "单选": "choice", "选择题": "choice",
        "multi_choice": "multiple_choice", "多选题": "multiple_choice", "多选": "multiple_choice",
        "true_false": "判断", "判断题": "判断", "填空题": "填空", "fill": "填空",
        "short_answer": "简答", "简答题": "简答", "主观题": "简答",
    }
    raw = str(value or "choice").strip()
    return aliases.get(raw, aliases.get(raw.lower(), raw.lower()))


def _normalized_answer(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip().lower()


def _answer_correct(question_type: str, expected: Any, actual: Any) -> bool:
    expected_text = _normalized_answer(expected)
    actual_text = _normalized_answer(actual)
    if not actual_text:
        return False
    alternatives = [item for item in re.split(r"\|\|?|；|;", expected_text) if item] or [expected_text]
    qtype = _question_type(question_type)
    if qtype == "判断":
        truth = {"对": "true", "正确": "true", "是": "true", "true": "true", "错": "false", "错误": "false", "否": "false", "false": "false"}
        return truth.get(actual_text, actual_text) == truth.get(expected_text, expected_text)
    if qtype == "multiple_choice":
        def labels(value: str) -> set[str]:
            found = re.findall(r"(?<![a-z])([a-h])(?:[.、)、)|]|$)", value)
            return set(found) or {item for item in re.split(r"[,，、/+ ]+", value) if item}
        return labels(actual_text) == labels(expected_text)
    if qtype in {"填空", "简答"}:
        return actual_text in alternatives
    return any(actual_text == item or actual_text.startswith(item + ("." if not item.endswith((".", "、", ")")) else "")) for item in alternatives)


def _next_student_no(conn: Any, campus_id: str) -> str:
    """Create a human-readable campus student number when none is supplied."""
    campus = conn.execute("SELECT code FROM campuses WHERE id=?", (campus_id,)).fetchone()
    prefix = re.sub(r"[^A-Z0-9]", "", str(campus["code"] if campus else "STU").upper())[:12] or "STU"
    day = datetime.now(UTC).strftime("%Y%m%d")
    base = f"{prefix}{day}"
    row = conn.execute("SELECT student_no FROM student_accounts WHERE student_no LIKE ? ORDER BY student_no DESC LIMIT 1", (base + "%",)).fetchone()
    sequence = 1
    if row:
        suffix = str(row["student_no"])[len(base):]
        if suffix.isdigit():
            sequence = int(suffix) + 1
    candidate = f"{base}{sequence:04d}"
    while conn.execute("SELECT 1 FROM student_accounts WHERE student_no=?", (candidate,)).fetchone():
        sequence += 1
        candidate = f"{base}{sequence:04d}"
    return candidate


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=2, max_length=40)
    contact_name: str = ""
    phone: str = ""
    price_multiplier: float = Field(default=1, ge=0, le=100)
    expires_at: str = ""
    device_limit: int = Field(default=0, ge=0, le=100000)

    @field_validator("code")
    @classmethod
    def valid_code(cls, value: str) -> str:
        value=value.strip().upper()
        if not re.fullmatch(r"[A-Z0-9_-]+",value): raise ValueError("机构编码只能包含字母、数字、下划线和横线")
        return value


class OrganizationAccountCreate(BaseModel):
    organization_id: str
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)


class OrganizationLoginRequest(BaseModel):
    username: str
    password: str


class CampusAllocationUpdate(BaseModel):
    allocated_points: int = Field(ge=0)
    allocated_devices: int = Field(ge=0)
    warning_points: int = Field(default=0, ge=0)


class CampusCreate(BaseModel):
    organization_id: str
    name: str = Field(min_length=1,max_length=120)
    code: str = Field(min_length=2,max_length=40)
    monthly_budget: int = Field(default=0,ge=0)
    device_limit: int = Field(default=10,ge=1,le=10000)

    @field_validator("code")
    @classmethod
    def valid_code(cls,value:str)->str: return value.strip().upper()


class StaffCreate(BaseModel):
    campus_id: str
    username: str = Field(min_length=3,max_length=64)
    password: str = Field(min_length=8,max_length=128)
    display_name: str = Field(min_length=1,max_length=80)
    role: Literal["campus_admin","teacher","finance","academic"] = "teacher"
    daily_limit: int = Field(default=0,ge=0)


class RechargeCreate(BaseModel):
    organization_id: str
    amount_yuan: float = Field(ge=0)
    points: int = Field(ge=0)
    bonus_points: int = Field(default=0,ge=0)
    payment_method: str = "manual"
    note: str = ""


class Adjustment(BaseModel):
    organization_id: str
    points: int
    reason: str = Field(min_length=2,max_length=300)


class StatusUpdate(BaseModel):
    status: Literal["active","disabled","suspended","closed"]


class OrganizationUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    contact_name: str = ""
    phone: str = ""
    price_multiplier: float = Field(default=1, ge=0, le=100)
    expires_at: str = ""
    device_limit: int = Field(default=0, ge=0, le=100000)


class CampusUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    monthly_budget: int = Field(default=0, ge=0)
    device_limit: int = Field(default=10, ge=1, le=10000)


class StaffUpdate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    display_name: str = Field(min_length=1, max_length=80)
    role: Literal["campus_admin","teacher","finance","academic"]
    daily_limit: int = Field(default=0, ge=0)
    password: str | None = Field(default=None, min_length=8, max_length=128)


class PricingUpdate(BaseModel):
    name: str = "新价格"
    points_per_yuan: float = Field(gt=0)
    global_multiplier: float = Field(ge=0)
    minimum_points: int = Field(default=1,ge=0)
    effective_at: str | None = None
    models: list[dict[str,Any]] = []
    features: list[dict[str,Any]] = []


class NewApiSettingsUpdate(BaseModel):
    base_url: str = Field(min_length=4, max_length=500)
    api_key: str | None = Field(default=None, max_length=1000)
    timeout_seconds: float = Field(default=180, ge=5, le=1800)
    usd_to_cny: float = Field(default=7.2, ge=0.1, le=100)

    @field_validator("base_url")
    @classmethod
    def valid_base_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not value.startswith(("http://", "https://")):
            raise ValueError("New API 地址必须以 http:// 或 https:// 开头")
        return value


class ModelPolicyUpdate(BaseModel):
    enabled_models: list[str] = []
    default_model: str = ""
    feature_models: dict[str, str] = {}


class StudentAccountCreate(BaseModel):
    campus_id: str
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)
    student_no: str = ""
    grade: str = ""
    daily_limit: int = Field(default=0, ge=0)


class StudentAccountUpdate(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)
    student_no: str = ""
    grade: str = ""
    daily_limit: int = Field(default=0, ge=0)
    password: str | None = Field(default=None, min_length=8, max_length=128)

    @field_validator("password", mode="before")
    @classmethod
    def empty_password_means_unchanged(cls, value):
        return None if value is None or (isinstance(value, str) and not value.strip()) else value


class StudentLoginRequest(BaseModel):
    username: str
    password: str
    campus_code: str = ""

class MaterialRequestCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    subject: str = Field(default="", max_length=80)
    note: str = Field(default="", max_length=1000)

class MaterialRequestReview(BaseModel):
    status: Literal["approved", "rejected"]
    admin_note: str = Field(default="", max_length=1000)

class AssessmentAnswer(BaseModel):
    question_id: str
    answer: str = Field(default="", max_length=2000)

class AssessmentSubmit(BaseModel):
    viewed_lesson: bool = False
    answers: list[AssessmentAnswer] = Field(default_factory=list)


class StudentMaterialSelect(BaseModel):
    learning_stage: Literal["new", "partial", "unknown"] = "unknown"

class QuestionSetReview(BaseModel):
    status: Literal["review", "published", "archived"]
    review_note: str = Field(default="", max_length=1000)

class QuestionUpdate(BaseModel):
    knowledge_point_id: str
    question_type: Literal["choice", "multiple_choice", "判断", "填空", "简答"] = "choice"
    stem: str = Field(min_length=1, max_length=2000)
    options: list[str] = Field(default_factory=list)
    answer: str = Field(min_length=1, max_length=2000)
    explanation: str = Field(default="", max_length=4000)
    difficulty: str = Field(default="基础", max_length=30)


class LoginRequest(BaseModel):
    username: str
    password: str
    device_code: str = Field(min_length=3,max_length=128)
    device_name: str = ""


class AIChatRequest(BaseModel):
    request_id: str = Field(min_length=8,max_length=100)
    model: str = ""
    feature_code: str = "chat"
    messages: list[dict[str,Any]]
    max_tokens: int = Field(default=2048,ge=1,le=65536)
    temperature: float | None = Field(default=None,ge=0,le=2)

class AIFeatureLimitUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    min_points: int = Field(ge=0, le=1000000)
    max_points: int = Field(ge=0, le=1000000)
    enabled: bool = True
    note: str = ""

    @field_validator("max_points")
    @classmethod
    def max_not_less_than_min(cls, value: int, info):
        minimum = info.data.get("min_points", 0)
        if value < minimum:
            raise ValueError("最大消耗点数不能小于最小消耗点数")
        return value

class MaterialReviewUpdate(BaseModel):
    status: Literal["draft", "published", "archived"]


class MaterialUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    subject: str = ""
    grade: str = ""
    term: str = ""
    version: str = ""


class KnowledgePointUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    status: Literal["draft", "published", "archived"] | None = None


@router.get("/admin/ai-feature-limits")
def admin_ai_feature_limits(_: TokenPayload = Depends(require_admin)):
    return db.query("SELECT * FROM ai_feature_limits ORDER BY name")


@router.put("/admin/ai-feature-limits/{code}")
def update_ai_feature_limit(code: str, body: AIFeatureLimitUpdate, admin: TokenPayload = Depends(require_admin)):
    with db.transaction() as conn:
        existing = conn.execute("SELECT code FROM ai_feature_limits WHERE code=?", (code,)).fetchone()
        if existing:
            conn.execute("UPDATE ai_feature_limits SET name=?,min_points=?,max_points=?,enabled=?,note=?,updated_at=? WHERE code=?", (body.name, body.min_points, body.max_points, int(body.enabled), body.note, utcnow(), code))
        else:
            conn.execute("INSERT INTO ai_feature_limits VALUES (?,?,?,?,?,?,?)", (code, body.name, body.min_points, body.max_points, int(body.enabled), body.note, utcnow()))
    db.audit(_actor(admin), "ai_feature_limit.update", "ai_feature_limit", code, body.model_dump())
    return db.one("SELECT * FROM ai_feature_limits WHERE code=?", (code,))


@router.get("/admin/materials")
def admin_materials(_: TokenPayload = Depends(require_admin)):
    rows = db.query("""SELECT m.*,j.status job_status,j.detail job_detail,j.error job_error,j.updated_at job_updated_at
        FROM learning_materials m LEFT JOIN ai_content_jobs j ON j.material_id=m.id AND j.job_type='material_pipeline'
        ORDER BY m.created_at DESC""")
    for row in rows:
        try:
            row["graph_report"] = json.loads(row.get("graph_report") or "{}")
        except (TypeError, json.JSONDecodeError):
            row["graph_report"] = {"error": "历史检查报告格式异常"}
        try:
            row["job_detail"] = json.loads(row.get("job_detail") or "{}")
        except (TypeError, json.JSONDecodeError):
            row["job_detail"] = {}
        if row.get('job_error'):
            row['graph_report'] = {**(row.get('graph_report') or {}), 'error': row['job_error']}
    return rows

@router.get("/admin/material-requests")
def admin_material_requests(_: TokenPayload = Depends(require_admin)):
    return db.query("""SELECT r.*,s.username,s.display_name student_name,s.grade student_grade,
        c.name campus_name,o.name organization_name FROM material_requests r
        JOIN student_accounts s ON s.id=r.student_id JOIN campuses c ON c.id=s.campus_id
        JOIN organizations o ON o.id=c.organization_id ORDER BY r.created_at DESC""")

@router.put("/admin/material-requests/{request_id}")
def admin_review_material_request(request_id: str, body: MaterialRequestReview, admin: TokenPayload = Depends(require_admin)):
    request = db.one("SELECT * FROM material_requests WHERE id=?", (request_id,))
    if not request:
        raise HTTPException(404, "教材申请不存在")
    with db.transaction() as conn:
        conn.execute("UPDATE material_requests SET status=?,admin_note=?,updated_at=? WHERE id=?", (body.status, body.admin_note.strip(), utcnow(), request_id))
    db.audit(_actor(admin), "material.request.review", "material_request", request_id, body.model_dump())
    return db.one("SELECT * FROM material_requests WHERE id=?", (request_id,))


@router.get("/admin/materials/{material_id}")
def admin_material_detail(material_id: str, _: TokenPayload = Depends(require_admin)):
    material = db.one("SELECT * FROM learning_materials WHERE id=?", (material_id,))
    if not material:
        raise HTTPException(404, "教材不存在")
    try:
        material["graph_report"] = json.loads(material.get("graph_report") or "{}")
    except (TypeError, json.JSONDecodeError):
        material["graph_report"] = {"error": "检查报告格式异常"}
    material["knowledge_points"] = db.query("SELECT kp.*,mk.match_type,mk.confidence,mk.source_name FROM material_knowledge_points mk JOIN knowledge_points kp ON kp.id=mk.knowledge_point_id WHERE mk.material_id=? ORDER BY kp.name", (material_id,))
    outline_nodes = db.query("SELECT * FROM material_outline_nodes WHERE material_id=? ORDER BY order_index", (material_id,))
    material["outline_nodes"] = outline_nodes
    for point in material["knowledge_points"]:
        try:
            point["metadata"] = json.loads(point.get("metadata") or "{}")
        except (TypeError, json.JSONDecodeError):
            point["metadata"] = {}
    raw_relations = db.query("SELECT r.*,a.name from_name,b.name to_name FROM knowledge_relations r JOIN knowledge_points a ON a.id=r.from_point_id JOIN knowledge_points b ON b.id=r.to_point_id WHERE r.from_point_id IN (SELECT knowledge_point_id FROM material_knowledge_points WHERE material_id=?) AND r.to_point_id IN (SELECT knowledge_point_id FROM material_knowledge_points WHERE material_id=?) ORDER BY r.relation_type, r.confidence DESC, a.name, b.name", (material_id, material_id))
    # Repair legacy duplicate/reversed edges before returning the graph. A
    # prerequisite/progression relationship is directional; keep the highest
    # confidence edge when an older AI run stored the same relation backwards.
    relation_types = {"prerequisite", "progression"}
    unique_relations: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    seen_directional: set[tuple[str, str, str]] = set()
    for row in raw_relations:
        relation_type = str(row.get("relation_type") or "progression")
        exact_key = (str(row["from_point_id"]), str(row["to_point_id"]), relation_type)
        reverse_key = (exact_key[1], exact_key[0], relation_type)
        if exact_key in seen or (relation_type in relation_types and reverse_key in seen_directional):
            continue
        seen.add(exact_key)
        if relation_type in relation_types:
            seen_directional.add(exact_key)
        unique_relations.append(row)
    material["relations"] = unique_relations
    graph_nodes = [{"id": row["id"], "name": row["name"], "description": row["description"], "status": row["status"], "match_type": row["match_type"], "confidence": row["confidence"], "kind": "concept", **{key: row["metadata"].get(key, "") for key in ("chapter", "section")}} for row in material["knowledge_points"]]
    graph_nodes.extend({"id": row["id"], "name": row["title"], "kind": "outline", "outline_level": row["outline_level"], "parent_id": row["parent_id"], "source_page": row["source_page"]} for row in outline_nodes)
    graph_edges = [{"id": row["id"], "source": row["from_point_id"], "target": row["to_point_id"], "type": row["relation_type"], "confidence": row["confidence"], "status": row["status"], "explanation": row.get("explanation", "")} for row in material["relations"]]
    outline_by_title = {str(row["title"]).strip(): row for row in outline_nodes}
    for row in outline_nodes:
        if row.get("parent_id"):
            graph_edges.append({"id": f"contains-{row['parent_id']}-{row['id']}", "source": row["parent_id"], "target": row["id"], "type": "contains", "explanation": "教材目录层级"})
    for point in material["knowledge_points"]:
        metadata = point["metadata"]
        parent = outline_by_title.get(str(metadata.get("section") or "").strip()) or outline_by_title.get(str(metadata.get("chapter") or "").strip())
        if parent:
            graph_edges.append({"id": f"contains-{parent['id']}-{point['id']}", "source": parent["id"], "target": point["id"], "type": "contains", "explanation": "知识点归属目录位置"})
    material["graph"] = {"nodes": graph_nodes, "edges": graph_edges}
    return material


@router.put("/admin/materials/{material_id}")
def update_material(material_id: str, body: MaterialUpdate, admin: TokenPayload = Depends(require_admin)):
    with db.transaction() as conn:
        if not conn.execute("SELECT id FROM learning_materials WHERE id=?", (material_id,)).fetchone():
            raise HTTPException(404, "教材不存在")
        conn.execute("UPDATE learning_materials SET name=?,subject=?,grade=?,term=?,version=?,updated_at=? WHERE id=?", (body.name.strip(), body.subject.strip(), body.grade.strip(), body.term.strip(), body.version.strip(), utcnow(), material_id))
    db.audit(_actor(admin), "material.update", "material", material_id, body.model_dump())
    return db.one("SELECT * FROM learning_materials WHERE id=?", (material_id,))


@router.put("/admin/materials/{material_id}/knowledge-points/{point_id}")
def update_material_knowledge_point(material_id: str, point_id: str, body: KnowledgePointUpdate, admin: TokenPayload = Depends(require_admin)):
    with db.transaction() as conn:
        link = conn.execute("SELECT 1 FROM material_knowledge_points WHERE material_id=? AND knowledge_point_id=?", (material_id, point_id)).fetchone()
        if not link:
            raise HTTPException(404, "教材知识点不存在")
        point = conn.execute("SELECT * FROM knowledge_points WHERE id=?", (point_id,)).fetchone()
        if not point:
            raise HTTPException(404, "知识点不存在")
        canonical = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", "", body.name.lower())[:160] or point["canonical_key"]
        duplicate = conn.execute("SELECT id FROM knowledge_points WHERE canonical_key=? AND id<>?", (canonical, point_id)).fetchone()
        if duplicate:
            raise HTTPException(409, "已有同名知识点，请直接在教材映射中复用它")
        metadata = json.loads(point["metadata"] or "{}") if point["metadata"] else {}
        metadata["edited_by_admin"] = True
        metadata["last_material_id"] = material_id
        status = body.status or point["status"]
        conn.execute("UPDATE knowledge_points SET canonical_key=?,name=?,description=?,status=?,metadata=?,updated_at=? WHERE id=?", (canonical, body.name.strip(), body.description.strip(), status, json.dumps(metadata, ensure_ascii=False), utcnow(), point_id))
        conn.execute("UPDATE material_knowledge_points SET source_name=? WHERE material_id=? AND knowledge_point_id=?", (body.name.strip(), material_id, point_id))
    db.audit(_actor(admin), "material.knowledge_point.update", "knowledge_point", point_id, {"material_id": material_id, **body.model_dump()})
    return db.one("SELECT kp.*,mk.match_type,mk.confidence,mk.source_name FROM material_knowledge_points mk JOIN knowledge_points kp ON kp.id=mk.knowledge_point_id WHERE mk.material_id=? AND kp.id=?", (material_id, point_id))


@router.delete("/admin/materials/{material_id}/knowledge-points/{point_id}")
def delete_material_knowledge_point(material_id: str, point_id: str, admin: TokenPayload = Depends(require_admin)):
    with db.transaction() as conn:
        if not conn.execute("SELECT 1 FROM material_knowledge_points WHERE material_id=? AND knowledge_point_id=?", (material_id, point_id)).fetchone():
            raise HTTPException(404, "教材知识点不存在")
        conn.execute("DELETE FROM material_knowledge_points WHERE material_id=? AND knowledge_point_id=?", (material_id, point_id))
        # Student mastery/followups for this material no longer apply once
        # the point is removed from the textbook.
        conn.execute("DELETE FROM student_followup_attachments WHERE followup_id IN (SELECT id FROM student_knowledge_followups WHERE material_id=? AND knowledge_point_id=?)", (material_id, point_id))
        conn.execute("DELETE FROM student_knowledge_followups WHERE material_id=? AND knowledge_point_id=?", (material_id, point_id))
        conn.execute("DELETE FROM student_knowledge_mastery WHERE material_id=? AND knowledge_point_id=?", (material_id, point_id))
        drop_orphan_draft_points(conn, [point_id])
        counts = conn.execute("SELECT COUNT(*) extracted, SUM(CASE WHEN match_type<>'new' THEN 1 ELSE 0 END) matched FROM material_knowledge_points WHERE material_id=?", (material_id,)).fetchone()
        conn.execute("UPDATE learning_materials SET extracted_count=?,matched_count=?,created_count=MAX(0,extracted_count-matched_count),updated_at=? WHERE id=?", (counts["extracted"] or 0, counts["matched"] or 0, utcnow(), material_id))
    db.audit(_actor(admin), "material.knowledge_point.delete", "knowledge_point", point_id, {"material_id": material_id})
    return {"ok": True}


@router.delete("/admin/materials/{material_id}")
def delete_material(material_id: str, admin: TokenPayload = Depends(require_admin)):
    material_path = ""
    with db.transaction() as conn:
        material = conn.execute("SELECT stored_path FROM learning_materials WHERE id=?", (material_id,)).fetchone()
        if not material:
            raise HTTPException(404, "教材不存在")
        material_path = str(material["stored_path"] or "")
        point_ids = [row["knowledge_point_id"] for row in conn.execute("SELECT knowledge_point_id FROM material_knowledge_points WHERE material_id=?", (material_id,)).fetchall()]
        conn.execute("DELETE FROM ai_content_jobs WHERE material_id=?", (material_id,))
        # Remove child rows in dependency order. These tables predate the
        # delete endpoint and do not all declare ON DELETE CASCADE.
        conn.execute("DELETE FROM material_outline_nodes WHERE material_id=?", (material_id,))
        conn.execute("DELETE FROM student_followup_attachments WHERE followup_id IN (SELECT id FROM student_knowledge_followups WHERE material_id=?)", (material_id,))
        conn.execute("DELETE FROM student_knowledge_followups WHERE material_id=?", (material_id,))
        conn.execute("DELETE FROM student_knowledge_mastery WHERE material_id=?", (material_id,))
        conn.execute("DELETE FROM student_subject_progress WHERE material_id=?", (material_id,))
        conn.execute("DELETE FROM student_materials WHERE material_id=?", (material_id,))
        conn.execute("DELETE FROM student_learning_records WHERE material_id=?", (material_id,))
        conn.execute("DELETE FROM student_assessment_questions WHERE question_id IN (SELECT id FROM material_questions WHERE material_id=?)", (material_id,))
        conn.execute("DELETE FROM student_assessment_attachments WHERE question_id IN (SELECT id FROM material_questions WHERE material_id=?)", (material_id,))
        conn.execute("DELETE FROM material_questions WHERE material_id=?", (material_id,))
        conn.execute("DELETE FROM material_question_sets WHERE material_id=?", (material_id,))
        conn.execute("DELETE FROM material_knowledge_points WHERE material_id=?", (material_id,))
        conn.execute("DELETE FROM learning_materials WHERE id=?", (material_id,))
        drop_orphan_draft_points(conn, point_ids)
    if material_path:
        try:
            candidate = Path(material_path).resolve()
            allowed = (db.path.parent / "materials").resolve()
            if candidate.is_file() and str(candidate).lower().startswith(str(allowed).lower()):
                candidate.unlink()
        except OSError:
            pass
    db.audit(_actor(admin), "material.delete", "material", material_id)
    return {"ok": True}


@router.post("/admin/materials/upload")
async def upload_material(background_tasks: BackgroundTasks, file: UploadFile = File(...), name: str = Form(""), subject: str = Form(""), grade: str = Form(""), term: str = Form(""), version: str = Form(""), admin: TokenPayload = Depends(require_admin)):
    logger.info("教材上传请求开始: filename=%s, size=%s", file.filename, file.size)
    data = await file.read()
    if not data:
        raise HTTPException(400, "教材文件为空")
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(413, "教材文件不能超过 50MB")
    filename = file.filename or "教材文件"
    model = _material_extract_model(get_model_policy(db))
    material_id = new_id("material")
    stored = db.path.parent / "materials" / f"{material_id}_{re.sub(r'[^0-9A-Za-z_.-]', '_', filename)}"
    stored.parent.mkdir(parents=True, exist_ok=True)
    try:
        stored.write_bytes(data)
        now = utcnow()
        with db.transaction() as conn:
            conn.execute("INSERT INTO learning_materials (id,name,subject,grade,term,version,filename,stored_path,status,extracted_count,matched_count,created_count,graph_status,graph_report,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (material_id, name.strip() or Path(filename).stem, subject.strip(), grade.strip(), term.strip(), version.strip(), filename, str(stored), "queued", 0, 0, 0, "pending", "{}", now, now))
            conn.execute("INSERT INTO ai_content_jobs (id,material_id,job_type,status,request_id,detail,error,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (new_id("job"), material_id, "material_pipeline", "running", new_id("material_request"), json.dumps({"filename": filename}, ensure_ascii=False), "", now, now))
    except Exception as exc:
        logger.exception("教材保存失败: %s", material_id)
        try:
            stored.unlink(missing_ok=True)
        except OSError:
            pass
        raise HTTPException(500, f"教材保存失败：{str(exc)[:240]}") from exc
    # The upload response must return before the AI pipeline starts. Running
    # the extractor as a Starlette background task can still hold the request
    # lifecycle open through the proxy and cause ECONNRESET on large PDFs.
    _spawn(_process_uploaded_material_file(material_id, filename, subject, grade, term, version, str(stored), model))
    logger.info("教材上传已入队: material_id=%s", material_id)
    db.audit(_actor(admin), "material.upload", "material", material_id, {"filename": filename, "name": name, "subject": subject, "grade": grade, "term": term, "version": version})
    return {"id": material_id, "status": "queued", "message": "教材已上传，AI 正在提取知识点并检查知识图谱"}


@router.post("/admin/materials/{material_id}/retry")
async def retry_material(material_id: str, background_tasks: BackgroundTasks, admin: TokenPayload = Depends(require_admin)):
    material = db.one("SELECT * FROM learning_materials WHERE id=?", (material_id,))
    if not material:
        raise HTTPException(404, "教材不存在")
    path = Path(str(material.get('stored_path') or ''))
    if not path.is_file():
        raise HTTPException(409, "教材源文件不存在，请重新上传")
    model = _material_extract_model(get_model_policy(db))
    now = utcnow()
    with db.transaction() as conn:
        running = conn.execute("SELECT 1 FROM ai_content_jobs WHERE material_id=? AND job_type='material_pipeline' AND status='running'", (material_id,)).fetchone()
        if running and material.get("status") in ("queued", "extracting"):
            raise HTTPException(409, "教材正在处理中，请等待当前任务完成")
        conn.execute("UPDATE learning_materials SET status='queued',graph_status='pending',graph_report='{}',updated_at=? WHERE id=?", (now, material_id))
        conn.execute("DELETE FROM ai_content_jobs WHERE material_id=? AND job_type='material_pipeline'", (material_id,))
        conn.execute("INSERT INTO ai_content_jobs (id,material_id,job_type,status,request_id,detail,error,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (new_id('job'), material_id, 'material_pipeline', 'running', new_id('material_request'), json.dumps({'filename': material['filename'], 'retry': True}, ensure_ascii=False), '', now, now))
    _spawn(_process_uploaded_material_file(material_id, material['filename'], material['subject'], material['grade'], material['term'], material['version'], str(path), model))
    db.audit(_actor(admin), 'material.retry', 'material', material_id)
    return {'ok': True, 'message': '教材已重新加入处理队列'}


@router.put("/admin/materials/{material_id}/review")
def review_material(material_id: str, body: MaterialReviewUpdate, admin: TokenPayload = Depends(require_admin)):
    with db.transaction() as conn:
        if not conn.execute("SELECT id FROM learning_materials WHERE id=?", (material_id,)).fetchone():
            raise HTTPException(404, "教材不存在")
        conn.execute("UPDATE learning_materials SET status=?,graph_status=?,updated_at=? WHERE id=?", (body.status, "published" if body.status == "published" else "review", utcnow(), material_id))
        if body.status == "published":
            conn.execute("UPDATE knowledge_points SET status='published',updated_at=? WHERE id IN (SELECT knowledge_point_id FROM material_knowledge_points WHERE material_id=?)", (utcnow(), material_id))
            conn.execute("UPDATE knowledge_relations SET status='published' WHERE from_point_id IN (SELECT knowledge_point_id FROM material_knowledge_points WHERE material_id=?) OR to_point_id IN (SELECT knowledge_point_id FROM material_knowledge_points WHERE material_id=?)", (material_id, material_id))
    db.audit(_actor(admin), "material.review", "material", material_id, {"status": body.status})
    return {"ok": True, "status": body.status}


@router.get("/admin/materials/{material_id}/question-sets")
def admin_question_sets(material_id: str, _: TokenPayload = Depends(require_admin)):
    if not db.one("SELECT id FROM learning_materials WHERE id=?", (material_id,)):
        raise HTTPException(404, "教材不存在")
    rows = db.query("SELECT * FROM material_question_sets WHERE material_id=? AND generated_by NOT IN ('system','system_followup') AND status NOT IN ('archived','deleted') ORDER BY version DESC", (material_id,))
    for row in rows:
        row["coverage_count"] = db.one("""SELECT COUNT(DISTINCT qkp.knowledge_point_id) count
            FROM material_question_knowledge_points qkp JOIN material_questions q ON q.id=qkp.question_id
            WHERE q.set_id=?""", (row["id"],))["count"]
        job = db.one("SELECT id,status,detail,updated_at FROM ai_content_jobs WHERE request_id=? AND job_type='question_set_generation' ORDER BY created_at DESC LIMIT 1", (row['id'],))
        if job:
            detail = json.loads(job['detail'] or '{}')
            row.update(job_id=job['id'], generation_status=job['status'], target_count=detail.get('total_templates'), resumable='template' in detail, job_updated_at=job['updated_at'])
    return rows


@router.get("/admin/materials/{material_id}/question-set-jobs/latest")
def admin_latest_question_set_job(material_id: str, _: TokenPayload = Depends(require_admin)):
    row = db.one(
        "SELECT id,material_id,status,request_id,detail,error,created_at,updated_at "
        "FROM ai_content_jobs WHERE material_id=? AND job_type='question_set_generation' "
        "ORDER BY created_at DESC LIMIT 1",
        (material_id,),
    )
    if not row:
        return None
    try:
        detail = json.loads(row.pop("detail") or "{}")
    except (TypeError, json.JSONDecodeError):
        detail = {}
    row.update(detail if isinstance(detail, dict) else {})
    row["question_set_id"] = row.get("request_id")
    row.pop("request_id", None)
    return row


@router.get("/admin/question-sets/{set_id}")
def admin_question_set_detail(set_id: str, _: TokenPayload = Depends(require_admin)):
    item = db.one("SELECT qs.*,m.name material_name,m.grade,m.subject,m.term FROM material_question_sets qs JOIN learning_materials m ON m.id=qs.material_id WHERE qs.id=?", (set_id,))
    if not item:
        raise HTTPException(404, "题库不存在")
    questions = db.query("SELECT q.*,kp.name knowledge_point_name FROM material_questions q JOIN knowledge_points kp ON kp.id=q.knowledge_point_id WHERE q.set_id=? ORDER BY q.order_index", (set_id,))
    for question in questions:
        question["options"] = json.loads(question.pop("options_json") or "[]")
        links = db.query("""SELECT qkp.knowledge_point_id,kp.name,qkp.role,qkp.weight
            FROM material_question_knowledge_points qkp JOIN knowledge_points kp ON kp.id=qkp.knowledge_point_id
            WHERE qkp.question_id=? ORDER BY qkp.weight DESC,kp.name""", (question["id"],))
        question["knowledge_point_ids"] = [str(item["knowledge_point_id"]) for item in links] or [str(question["knowledge_point_id"])]
        question["knowledge_points"] = [dict(item) for item in links] or [{"knowledge_point_id": question["knowledge_point_id"], "name": question["knowledge_point_name"], "role": "assessed", "weight": 1}]
    item["questions"] = questions
    return item


async def _run_question_set_generation(
    material_id: str, set_id: str, job_id: str, version: int, model: str, actor: str,
) -> None:
    """Fill a persisted paper blueprint: reuse first, bulk-generate missing slots."""
    from time import monotonic
    started = monotonic()
    failures: list[str] = []
    calls = 0
    reused = 0
    semaphore = asyncio.Semaphore(2)
    try:
        material = db.one("SELECT * FROM learning_materials WHERE id=?", (material_id,))
        job = db.one("SELECT detail FROM ai_content_jobs WHERE id=?", (job_id,))
        detail = json.loads(job['detail'])
        blueprint = PaperTemplate.model_validate(detail.get('template', {}))
        points = db.query("""SELECT kp.id,kp.name,kp.description FROM material_knowledge_points mk
            JOIN knowledge_points kp ON kp.id=mk.knowledge_point_id
            WHERE mk.material_id=? AND kp.status='published' ORDER BY kp.name""", (material_id,))
        if not material:
            raise ValueError('教材不存在')
        slots = [QuizTemplate(**item) for item in detail['slots']] if detail.get('slots') else paper_slots(points, blueprint)
        slot_index = {slot.question_id: index for index, slot in enumerate(slots)}
        snapshot = [{key: getattr(slot, key) for key in ('question_id','topic','question_type','difficulty','source')} for slot in slots]
        now = utcnow()
        with db.transaction() as conn:
            conn.execute("INSERT OR IGNORE INTO material_question_sets VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (set_id, material_id, f"{material['name']} · {blueprint.name} V{version}", version, 'generating', 0, actor, '', '', now, now))
            conn.execute("UPDATE material_question_sets SET status='generating',updated_at=? WHERE id=?", (now,set_id))
        saved = {row['order_index'] for row in db.query('SELECT order_index FROM material_questions WHERE set_id=?', (set_id,))}
        reused = int(detail.get('reused_questions', 0))
        calls = int(detail.get('model_calls', 0))

        def progress():
            _update_question_job(job_id, template=blueprint.model_dump(), slots=snapshot,
                total_templates=len(slots), generated_questions=len(saved), reused_questions=reused,
                model_calls=calls, progress=round(len(saved)/len(slots)*100),
                message=f'已保存 {len(saved)}/{len(slots)} 道题，复用 {reused} 道',
                elapsed_seconds=round(monotonic()-started))

        def save_row(index, row):
            if index in saved:
                return
            point_id,qtype,stem,options,answer,explanation,difficulty = row
            point_ids = _slot_point_ids(slots[index]) or [point_id]
            with db.transaction() as conn:
                question_id = new_id('question')
                conn.execute('INSERT INTO material_questions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (question_id,set_id,material_id,point_id,qtype,stem,json.dumps(options,ensure_ascii=False),answer,explanation,difficulty,index,'review',utcnow(),utcnow()))
                conn.executemany(
                    'INSERT OR IGNORE INTO material_question_knowledge_points (question_id,knowledge_point_id,role,weight) VALUES (?,?,?,?)',
                    [(question_id, linked_id, 'primary' if linked_id == point_id else 'assessed', 1.0 if linked_id == point_id else 0.85) for linked_id in point_ids],
                )
                conn.execute('UPDATE material_question_sets SET question_count=question_count+1,updated_at=? WHERE id=?',(utcnow(),set_id))
            saved.add(index)

        if blueprint.reuse_existing:
            pool = db.query("""SELECT q.* FROM material_questions q JOIN material_question_sets qs ON qs.id=q.set_id
                WHERE q.material_id=? AND qs.status='published' AND qs.generated_by NOT IN ('system','system_followup')
                ORDER BY qs.version DESC,q.order_index""", (material_id,))
            used_stems = {row['stem'] for row in db.query('SELECT stem FROM material_questions WHERE set_id=?',(set_id,))}
            kind_map = {'choice':'choice','concept':'判断','fill_in_blank':'填空','short_answer':'简答'}
            level_map = {'easy':'基础','medium':'提高','hard':'综合'}
            for index, slot in enumerate(slots):
                if index in saved:
                    continue
                point_ids = _slot_point_ids(slot)
                point_id = point_ids[0] if point_ids else ""
                for q in pool:
                    old_links = {str(item['knowledge_point_id']) for item in db.query('SELECT knowledge_point_id FROM material_question_knowledge_points WHERE question_id=?', (q['id'],))} or {str(q['knowledge_point_id'])}
                    if q['stem'] in used_stems or not set(point_ids).issubset(old_links) or q['question_type'] != kind_map[slot.question_type] or q['difficulty'] != level_map[slot.difficulty]:
                        continue
                    options = json.loads(q['options_json'])
                    native_options = {chr(65+i):re.sub(r'^[A-D][.、:：]\s*','',text) for i,text in enumerate(options)} if slot.question_type == 'choice' else None
                    valid = validate_batch({'questions':[{'question_id':slot.question_id,'question':q['stem'],'options':native_options,'correct_answer':q['answer'],'explanation':q['explanation']}]},[slot])
                    if not valid:
                        continue
                    save_row(index, (point_id,q['question_type'],q['stem'],options,q['answer'],q['explanation'],q['difficulty']))
                    reused += 1
                    used_stems.add(q['stem'])
                    break
        progress()
        candidates = _question_model_candidates(model)[:2]

        async def fill(batch):
            nonlocal calls
            async with semaphore:
                remaining = list(batch)
                # At most two calls; the second contains only missing/invalid slots.
                for attempt in range(2):
                    if not remaining:
                        break
                    candidate = candidates[min(attempt, len(candidates)-1)] if candidates else ''
                    if not candidate:
                        failures.append('没有可用的出题模型')
                        break
                    calls += 1
                    progress()
                    try:
                        response = await generate_batch(service,candidate,material,remaining)
                        response_text = _response_text(response)
                        valid = validate_batch(_parse_json_payload(response_text),remaining)
                        if not valid:
                            diagnostic = _question_response_error(response, response_text)
                            failures.append(diagnostic)
                            logger.warning(
                                "Paper batch returned no valid questions (%s): %s",
                                job_id,
                                diagnostic,
                            )
                        for slot in remaining:
                            if slot.question_id not in valid:
                                continue
                            rows = _commercial_questions_from_pipeline({'summary':{'results':[{'qa_pair':valid[slot.question_id]}]}},[slot])
                            if rows:
                                save_row(slot_index[slot.question_id],rows[0])
                        remaining = [slot for slot in remaining if slot_index[slot.question_id] not in saved]
                        progress()
                    except Exception as exc:
                        failures.append('本组等待模型超时' if isinstance(exc, TimeoutError) else _friendly_question_error(exc))
                        logger.warning('Paper batch failed (%s): %s: %s', job_id, type(exc).__name__, str(exc)[:500])
                        # Do not wait repeatedly on the same broken gateway.
                        if len(candidates) < 2:
                            break
                if remaining:
                    failures.append(f'{len(remaining)} 道题待补齐')

        missing = [slot for index,slot in enumerate(slots) if index not in saved]
        try:
            async with asyncio.timeout(480):
                # Reasoning models can spend most of a request budget thinking
                # before emitting JSON. One question per request keeps the
                # response bounded and avoids losing a whole batch when the
                # gateway reaches its output limit. Calls remain concurrent
                # through the semaphore above, so this is still reasonably fast.
                await asyncio.gather(*(fill(missing[i:i+1]) for i in range(0,len(missing),1)))
        except TimeoutError:
            failures.append('本次生成已达到 8 分钟上限，已保留完成题目，可继续补齐')
        progress()
        covered = {row['knowledge_point_id'] for row in db.query("""SELECT DISTINCT qkp.knowledge_point_id
            FROM material_question_knowledge_points qkp JOIN material_questions q ON q.id=qkp.question_id
            WHERE q.set_id=?""",(set_id,))}
        scope = [p for p in points if not blueprint.knowledge_point_ids or p['id'] in blueprint.knowledge_point_ids]
        _update_question_job(job_id, question_count=len(saved), point_count=len(scope), covered_point_count=len(covered),
            complete_coverage=all(p['id'] in covered for p in scope), complete_paper=len(saved)==len(slots),
            missing_slots=len(slots)-len(saved), errors=list(dict.fromkeys(failures))[-5:],
            message='试卷已生成，请审核发布' if len(saved)==len(slots) else f'已保存 {len(saved)}/{len(slots)} 道，请继续补齐')
        with db.transaction() as conn:
            conn.execute("UPDATE material_question_sets SET status='review',updated_at=? WHERE id=?",(utcnow(),set_id))
            conn.execute('UPDATE ai_content_jobs SET status=?,error=?,updated_at=? WHERE id=?',
                ('completed' if saved else 'failed','' if saved else (failures[-1] if failures else '未生成有效题目'),utcnow(),job_id))
    except Exception as exc:
        logger.exception('Paper generation failed: %s',job_id)
        friendly = _friendly_question_error(exc)
        _update_question_job(
            job_id,
            errors=[f"{type(exc).__name__}: {str(exc)[:300]}"],
            message=friendly,
        )
        with db.transaction() as conn:
            conn.execute("UPDATE material_question_sets SET status='review',updated_at=? WHERE id=?",(utcnow(),set_id))
            conn.execute("UPDATE ai_content_jobs SET status='failed',error=?,updated_at=? WHERE id=?",(friendly,utcnow(),job_id))


@router.get('/admin/materials/{material_id}/paper-template')
def get_paper_template(material_id: str, _: TokenPayload = Depends(require_admin)):
    if not db.one('SELECT id FROM learning_materials WHERE id=?',(material_id,)):
        raise HTTPException(404,'教材不存在')
    row = db.one('SELECT value FROM commercial_settings WHERE key=?',(f'paper_template:{material_id}',))
    return {'template':json.loads(row['value']) if row else PaperTemplate().model_dump(),
            'presets':[item.model_dump() for item in PAPER_PRESETS]}


@router.put('/admin/materials/{material_id}/paper-template')
def save_paper_template(material_id: str, body: PaperTemplate, _: TokenPayload = Depends(require_admin)):
    points = db.query('SELECT kp.* FROM material_knowledge_points mk JOIN knowledge_points kp ON kp.id=mk.knowledge_point_id WHERE mk.material_id=? AND kp.status=\'published\'',(material_id,))
    try:
        paper_slots(points,body)
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from exc
    with db.transaction() as conn:
        conn.execute('INSERT INTO commercial_settings (key,value,encrypted,updated_at) VALUES (?,?,0,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at',
            (f'paper_template:{material_id}',body.model_dump_json(),utcnow()))
    return {'ok':True}


@router.post('/admin/question-set-jobs/{job_id}/resume')
async def resume_paper_job(job_id: str, background_tasks: BackgroundTasks, admin: TokenPayload = Depends(require_admin)):
    with db.transaction() as conn:
        job = conn.execute('SELECT * FROM ai_content_jobs WHERE id=? AND job_type=\'question_set_generation\'',(job_id,)).fetchone()
        if not job:
            raise HTTPException(404,'任务不存在')
        detail = json.loads(job['detail'])
        if 'template' not in detail:
            raise HTTPException(400,'旧版任务请使用模板重新生成')
        if job['status']=='running' and datetime.now(UTC)-datetime.fromisoformat(job['updated_at']) < timedelta(minutes=9):
            raise HTTPException(409,'任务仍在生成中')
        paper = conn.execute('SELECT status FROM material_question_sets WHERE id=?',(job['request_id'],)).fetchone()
        if not paper or paper['status'] in ('published','deleted','archived'):
            raise HTTPException(409,'当前试卷不可继续生成')
        conn.execute("UPDATE ai_content_jobs SET status='running',error='',updated_at=? WHERE id=?",(utcnow(),job_id))
    background_tasks.add_task(_run_question_set_generation,job['material_id'],job['request_id'],job_id,detail['version'],detail['model'],_actor(admin))
    return {'job_id':job_id,'question_set_id':job['request_id'],'status':'running'}


@router.get("/admin/question-set-jobs/{job_id}")
def admin_question_set_job(job_id: str, _: TokenPayload = Depends(require_admin)):
    row = db.one(
        "SELECT id,material_id,status,request_id,detail,error,created_at,updated_at "
        "FROM ai_content_jobs WHERE id=? AND job_type='question_set_generation'",
        (job_id,),
    )
    if not row:
        raise HTTPException(404, "题库生成任务不存在")
    try:
        detail = json.loads(row.pop("detail") or "{}")
    except (TypeError, json.JSONDecodeError):
        detail = {}
    row.update(detail if isinstance(detail, dict) else {})
    row["question_set_id"] = row.get("request_id")
    row.pop("request_id", None)
    return row


@router.post("/admin/materials/{material_id}/question-sets/generate")
async def generate_question_set(
    material_id: str,
    background_tasks: BackgroundTasks,
    body: PaperTemplate | None = None,
    admin: TokenPayload = Depends(require_admin),
):
    material = db.one("SELECT id FROM learning_materials WHERE id=?", (material_id,))
    if not material:
        raise HTTPException(404, "教材不存在")
    points = db.query("""SELECT kp.id FROM material_knowledge_points mk
        JOIN knowledge_points kp ON kp.id=mk.knowledge_point_id
        WHERE mk.material_id=? AND kp.status='published'""", (material_id,))
    if not points:
        raise HTTPException(400, "请先审核发布教材知识点")
    running = db.query(
        "SELECT id,updated_at FROM ai_content_jobs WHERE material_id=? "
        "AND job_type='question_set_generation' AND status='running' ORDER BY created_at DESC",
        (material_id,),
    )
    for job in running:
        try:
            updated = datetime.fromisoformat(str(job["updated_at"]).replace("Z", "+00:00"))
        except ValueError:
            updated = datetime.now(UTC) - timedelta(hours=1)
        if datetime.now(UTC) - updated > timedelta(minutes=20):
            with db.transaction() as conn:
                conn.execute(
                    "UPDATE ai_content_jobs SET status='failed',error=?,updated_at=? WHERE id=?",
                    ("生成任务超时，已自动释放，可重新生成", utcnow(), job["id"]),
                )
        else:
            raise HTTPException(409, "该教材已有题库正在生成，请稍候查看进度")
    policy = get_model_policy(db)
    model = policy.get("feature_models", {}).get("diagnostic_exam") or policy.get("feature_models", {}).get("material_extract") or policy.get("default_model")
    if not model or model not in policy.get("enabled_models", []) or model not in policy.get("priced_models", []):
        raise HTTPException(400, "请先在模型管理中配置已启用且已定价的默认模型")
    stored = db.one('SELECT value FROM commercial_settings WHERE key=?',(f'paper_template:{material_id}',))
    blueprint = body or PaperTemplate.model_validate(json.loads(stored['value']) if stored else {})
    if set(blueprint.knowledge_point_ids) - {p['id'] for p in points}:
        raise HTTPException(400,'所选知识点不属于本教材')
    now = utcnow()
    set_id = new_id("question_set")
    job_id = new_id("job")
    version_row = db.one(
        "SELECT COALESCE(MAX(version),0) value FROM material_question_sets WHERE material_id=?",
        (material_id,),
    )
    version = int(version_row["value"] or 0) + 1
    with db.transaction() as conn:
        if conn.execute("SELECT 1 FROM ai_content_jobs WHERE material_id=? AND job_type='question_set_generation' AND status='running'", (material_id,)).fetchone():
            raise HTTPException(409, '该教材已有试卷正在生成')
        version = int(conn.execute("SELECT COALESCE(MAX(version),0) FROM material_question_sets WHERE material_id=?", (material_id,)).fetchone()[0]) + 1
        conn.execute(
            "INSERT INTO ai_content_jobs (id,material_id,job_type,status,request_id,detail,error,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                job_id,
                material_id,
                "question_set_generation",
                "running",
                set_id,
                json.dumps({"model": model, "version": version, "progress": 0, "template": blueprint.model_dump()}, ensure_ascii=False),
                "",
                now,
                now,
            ),
        )
    background_tasks.add_task(
        _run_question_set_generation,
        material_id,
        set_id,
        job_id,
        version,
        model,
        _actor(admin),
    )
    return {
        "id": set_id,
        "question_set_id": set_id,
        "job_id": job_id,
        "status": "running",
        "version": version,
        "message": "题库已开始生成，可在当前页面查看进度。",
    }


@router.put("/admin/question-sets/{set_id}/review")
def review_question_set(set_id: str, body: QuestionSetReview, admin: TokenPayload = Depends(require_admin)):
    with db.transaction() as conn:
        row = conn.execute("SELECT material_id FROM material_question_sets WHERE id=?", (set_id,)).fetchone()
        if not row:
            raise HTTPException(404, "题库不存在")
        if body.status == 'published' and not conn.execute('SELECT 1 FROM material_questions WHERE set_id=?', (set_id,)).fetchone():
            raise HTTPException(409, '空试卷不能发布')
        running = conn.execute("SELECT detail FROM ai_content_jobs WHERE request_id=? AND job_type='question_set_generation' ORDER BY created_at DESC LIMIT 1",(set_id,)).fetchone()
        if running:
            job_detail = json.loads(running['detail'])
            total = job_detail.get('total_templates')
            count = conn.execute('SELECT COUNT(*) FROM material_questions WHERE set_id=?',(set_id,)).fetchone()[0]
            if body.status == 'published' and total and count < total:
                raise HTTPException(409,'试卷尚未补齐，请先继续生成缺题')
            if body.status == 'published':
                template = job_detail.get('template') or {}
                selected_ids = set(str(item) for item in template.get('knowledge_point_ids') or [])
                if not selected_ids:
                    selected_ids = {str(row['knowledge_point_id']) for row in conn.execute(
                        'SELECT knowledge_point_id FROM material_knowledge_points WHERE material_id=?',
                        (row['material_id'],),
                    ).fetchall()}
                covered_ids = {str(item['knowledge_point_id']) for item in conn.execute(
                    """SELECT DISTINCT qkp.knowledge_point_id
                    FROM material_question_knowledge_points qkp
                    JOIN material_questions q ON q.id=qkp.question_id
                    WHERE q.set_id=?""",
                    (set_id,),
                ).fetchall()}
                missing_ids = selected_ids - covered_ids
                if missing_ids:
                    raise HTTPException(409, f'试卷还缺少 {len(missing_ids)} 个知识点覆盖，请继续补齐')
        if conn.execute("SELECT 1 FROM ai_content_jobs WHERE request_id=? AND status='running'",(set_id,)).fetchone():
            raise HTTPException(409,'请等待试卷生成结束')
        conn.execute("UPDATE material_question_sets SET status=?,reviewed_by=?,review_note=?,updated_at=? WHERE id=?", (body.status, _actor(admin), body.review_note.strip(), utcnow(), set_id))
    return {"ok": True, "status": body.status}


@router.put("/admin/questions/{question_id}")
def update_question(question_id: str, body: QuestionUpdate, admin: TokenPayload = Depends(require_admin)):
    with db.transaction() as conn:
        q = conn.execute("SELECT * FROM material_questions WHERE id=?", (question_id,)).fetchone()
        if not q or not conn.execute("SELECT 1 FROM material_knowledge_points WHERE material_id=? AND knowledge_point_id=?", (q["material_id"], body.knowledge_point_id)).fetchone():
            raise HTTPException(404, "题目或教材知识点不存在")
        if conn.execute("SELECT 1 FROM ai_content_jobs WHERE request_id=? AND status='running'", (q['set_id'],)).fetchone():
            raise HTTPException(409, '请等待生成完成再修改题目')
        conn.execute("UPDATE material_questions SET knowledge_point_id=?,question_type=?,stem=?,options_json=?,answer=?,explanation=?,difficulty=?,updated_at=? WHERE id=?", (body.knowledge_point_id, body.question_type, body.stem.strip(), json.dumps(body.options, ensure_ascii=False), body.answer.strip(), body.explanation.strip(), body.difficulty.strip(), utcnow(), question_id))
        linked = [str(row["knowledge_point_id"]) for row in conn.execute("SELECT knowledge_point_id FROM material_question_knowledge_points WHERE question_id=? ORDER BY weight DESC", (question_id,)).fetchall()]
        linked = [body.knowledge_point_id] + [point_id for point_id in linked if point_id != body.knowledge_point_id]
        conn.execute("DELETE FROM material_question_knowledge_points WHERE question_id=?", (question_id,))
        conn.executemany("INSERT INTO material_question_knowledge_points (question_id,knowledge_point_id,role,weight) VALUES (?,?,?,?)", [(question_id, point_id, "primary" if index == 0 else "assessed", 1.0 if index == 0 else 0.85) for index, point_id in enumerate(linked)])
    db.audit(_actor(admin), "question.update", "question", question_id, body.model_dump())
    return {"ok": True}


@router.delete("/admin/questions/{question_id}")
def delete_question(question_id: str, admin: TokenPayload = Depends(require_admin)):
    with db.transaction() as conn:
        q = conn.execute("SELECT set_id FROM material_questions WHERE id=?", (question_id,)).fetchone()
        if not q:
            raise HTTPException(404, "题目不存在")
        if conn.execute("SELECT 1 FROM ai_content_jobs WHERE request_id=? AND status='running'", (q['set_id'],)).fetchone():
            raise HTTPException(409, '请等待生成完成再删除题目')
        conn.execute("DELETE FROM material_questions WHERE id=?", (question_id,))
        conn.execute("UPDATE material_question_sets SET question_count=(SELECT COUNT(*) FROM material_questions WHERE set_id=?),updated_at=? WHERE id=?", (q["set_id"], utcnow(), q["set_id"]))
    return {"ok": True}


@router.delete("/admin/question-sets/{set_id}")
def delete_question_set(set_id: str, admin: TokenPayload = Depends(require_admin)):
    with db.transaction() as conn:
        if conn.execute("SELECT 1 FROM ai_content_jobs WHERE request_id=? AND status='running'",(set_id,)).fetchone():
            raise HTTPException(409,'试卷仍在生成，请等待任务结束后删除')
        question_ids = [row["id"] for row in conn.execute("SELECT id FROM material_questions WHERE set_id=?", (set_id,)).fetchall()]
        if not conn.execute("SELECT id FROM material_question_sets WHERE id=?", (set_id,)).fetchone():
            raise HTTPException(404, "题库不存在")
        # Keep historical student answers intact. A set that has been used is
        # hidden from operations, rather than left as a visible archived item.
        used = bool(question_ids) and bool(conn.execute("SELECT 1 FROM student_assessment_questions WHERE question_id IN (" + ",".join("?" for _ in question_ids) + ") LIMIT 1", tuple(question_ids)).fetchone())
        if used:
            conn.execute("UPDATE material_question_sets SET status='deleted',updated_at=? WHERE id=?", (utcnow(), set_id))
            result = {"ok": True, "hidden": True, "message": "题库已从教材列表移除，历史测评结果已保留"}
        else:
            conn.execute("DELETE FROM material_questions WHERE set_id=?", (set_id,))
            conn.execute("DELETE FROM material_question_sets WHERE id=?", (set_id,))
            result = {"ok": True, "archived": False, "message": "题库已删除"}
    db.audit(_actor(admin), "question_set.delete", "question_set", set_id, result)
    return result


@router.get("/admin/dashboard")
def admin_dashboard(_: TokenPayload = Depends(require_admin)):
    orgs=db.one("SELECT COUNT(*) count FROM organizations")['count']
    campuses=db.one("SELECT COUNT(*) count FROM campuses")['count']
    active=db.one("SELECT COUNT(*) count FROM campuses WHERE status='active'")['count']
    wallet=db.one("SELECT COALESCE(SUM(balance),0) balance,COALESCE(SUM(frozen),0) frozen FROM wallets")
    today=datetime.now(UTC).strftime('%Y-%m-%d')+'%'
    usage=db.one("SELECT COUNT(*) requests,COALESCE(SUM(actual_points),0) points,COALESCE(SUM(upstream_cost),0) cost FROM ai_requests WHERE status='success' AND created_at LIKE ?",(today,))
    return {"organizations":orgs,"campuses":campuses,"active_campuses":active,"wallet_balance":wallet['balance'],"wallet_frozen":wallet['frozen'],"today":usage}


@router.get("/admin/organizations")
def list_organizations(_: TokenPayload = Depends(require_admin)):
    return db.query("""SELECT o.*,w.balance,w.frozen,(SELECT COUNT(*) FROM campuses c WHERE c.organization_id=o.id) campus_count FROM organizations o JOIN wallets w ON w.organization_id=o.id ORDER BY o.created_at DESC""")


@router.post("/admin/organizations")
def create_organization(body:OrganizationCreate, admin:TokenPayload=Depends(require_admin)):
    now=utcnow(); oid=new_id('org'); wid=new_id('wallet')
    try:
        with db.transaction() as conn:
            conn.execute("INSERT INTO organizations VALUES (?,?,?,?,?,?,?,?,?,?,?)",(oid,body.code,body.name,'active',body.contact_name,body.phone,body.price_multiplier,body.expires_at,body.device_limit,now,now))
            conn.execute("INSERT INTO wallets VALUES (?,?,?,?,?)",(wid,oid,0,0,now))
        db.audit(_actor(admin),'organization.create','organization',oid,body.model_dump())
        return db.one("SELECT o.*,w.balance,w.frozen FROM organizations o JOIN wallets w ON w.organization_id=o.id WHERE o.id=?",(oid,))
    except Exception as exc: raise _bad(exc)


@router.put("/admin/organizations/{organization_id}/status")
def organization_status(organization_id:str,body:StatusUpdate,admin:TokenPayload=Depends(require_admin)):
    with db.transaction() as conn: conn.execute("UPDATE organizations SET status=?,updated_at=? WHERE id=?",(body.status,utcnow(),organization_id))
    db.audit(_actor(admin),'organization.status','organization',organization_id,body.model_dump())
    return {"ok":True}


@router.put("/admin/organizations/{organization_id}")
def update_organization(organization_id:str, body:OrganizationUpdate, admin:TokenPayload=Depends(require_admin)):
    with db.transaction() as conn:
        result=conn.execute("UPDATE organizations SET name=?,contact_name=?,phone=?,price_multiplier=?,expires_at=?,device_limit=?,updated_at=? WHERE id=?",(body.name,body.contact_name,body.phone,body.price_multiplier,body.expires_at,body.device_limit,utcnow(),organization_id))
        if not result.rowcount: raise HTTPException(404,"机构不存在")
    db.audit(_actor(admin),'organization.update','organization',organization_id,body.model_dump())
    return {"ok":True}


@router.get("/admin/campuses")
def list_campuses(organization_id:str|None=None,_:TokenPayload=Depends(require_admin)):
    sql="SELECT c.*,o.name organization_name,w.balance,w.frozen FROM campuses c JOIN organizations o ON o.id=c.organization_id JOIN wallets w ON w.organization_id=o.id"
    return db.query(sql+(" WHERE c.organization_id=?" if organization_id else "")+" ORDER BY c.created_at DESC",(organization_id,) if organization_id else ())


@router.post("/admin/campuses")
def create_campus(body:CampusCreate,admin:TokenPayload=Depends(require_admin)):
    now=utcnow(); cid=new_id('campus')
    try:
        with db.transaction() as conn: conn.execute("INSERT INTO campuses VALUES (?,?,?,?,?,?,?,?,?,?,?)",(cid,body.organization_id,body.code,body.name,'active',body.monthly_budget,0,'',body.device_limit,now,now))
        db.audit(_actor(admin),'campus.create','campus',cid,body.model_dump())
        return db.one("SELECT * FROM campuses WHERE id=?",(cid,))
    except Exception as exc: raise _bad(exc)


@router.put("/admin/campuses/{campus_id}/status")
def campus_status(campus_id:str,body:StatusUpdate,admin:TokenPayload=Depends(require_admin)):
    with db.transaction() as conn: conn.execute("UPDATE campuses SET status=?,updated_at=? WHERE id=?",(body.status,utcnow(),campus_id))
    db.audit(_actor(admin),'campus.status','campus',campus_id,body.model_dump())
    return {"ok":True}


@router.put("/admin/campuses/{campus_id}")
def update_campus(campus_id:str, body:CampusUpdate, admin:TokenPayload=Depends(require_admin)):
    with db.transaction() as conn:
        result=conn.execute("UPDATE campuses SET name=?,monthly_budget=?,device_limit=?,updated_at=? WHERE id=?",(body.name,body.monthly_budget,body.device_limit,utcnow(),campus_id))
        if not result.rowcount: raise HTTPException(404,"校区不存在")
    db.audit(_actor(admin),'campus.update','campus',campus_id,body.model_dump())
    return {"ok":True}


@router.get("/admin/staff")
def list_staff(campus_id:str|None=None,_:TokenPayload=Depends(require_admin)):
    sql="SELECT s.id,s.campus_id,s.username,s.display_name,s.role,s.status,s.daily_limit,s.created_at,c.name campus_name,o.name organization_name FROM staff_accounts s JOIN campuses c ON c.id=s.campus_id JOIN organizations o ON o.id=c.organization_id"
    return db.query(sql+(" WHERE s.campus_id=?" if campus_id else "")+" ORDER BY s.created_at DESC",(campus_id,) if campus_id else ())


@router.post("/admin/staff")
def create_staff(body:StaffCreate,admin:TokenPayload=Depends(require_admin)):
    now=utcnow(); sid=new_id('staff')
    try:
        with db.transaction() as conn: conn.execute("INSERT INTO staff_accounts VALUES (?,?,?,?,?,?,?,?,?,?)",(sid,body.campus_id,body.username.strip(),hash_password(body.password),body.display_name,body.role,'active',body.daily_limit,now,now))
        db.audit(_actor(admin),'staff.create','staff',sid,{k:v for k,v in body.model_dump().items() if k!='password'})
        return {"id":sid,"username":body.username,"display_name":body.display_name,"role":body.role}
    except Exception as exc: raise _bad(exc)


@router.put("/admin/staff/{staff_id}/status")
def staff_status(staff_id:str,body:StatusUpdate,admin:TokenPayload=Depends(require_admin)):
    with db.transaction() as conn: conn.execute("UPDATE staff_accounts SET status=?,updated_at=? WHERE id=?",(body.status,utcnow(),staff_id))
    db.audit(_actor(admin),'staff.status','staff',staff_id,body.model_dump()); return {"ok":True}


@router.put("/admin/staff/{staff_id}")
def update_staff(staff_id:str, body:StaffUpdate, admin:TokenPayload=Depends(require_admin)):
    with db.transaction() as conn:
        if body.password:
            result=conn.execute("UPDATE staff_accounts SET username=?,display_name=?,role=?,daily_limit=?,password_hash=?,updated_at=? WHERE id=?",(body.username.strip(),body.display_name,body.role,body.daily_limit,hash_password(body.password),utcnow(),staff_id))
        else:
            result=conn.execute("UPDATE staff_accounts SET username=?,display_name=?,role=?,daily_limit=?,updated_at=? WHERE id=?",(body.username.strip(),body.display_name,body.role,body.daily_limit,utcnow(),staff_id))
        if not result.rowcount: raise HTTPException(404,"员工不存在")
    detail={k:v for k,v in body.model_dump().items() if k!='password'}
    db.audit(_actor(admin),'staff.update','staff',staff_id,detail); return {"ok":True}


@router.delete("/admin/staff/{staff_id}")
def delete_staff(staff_id:str, admin:TokenPayload=Depends(require_admin)):
    with db.transaction() as conn:
        result=conn.execute("UPDATE staff_accounts SET status='closed',updated_at=? WHERE id=?",(utcnow(),staff_id))
        if not result.rowcount: raise HTTPException(404,"员工不存在")
    db.audit(_actor(admin),'staff.close','staff',staff_id); return {"ok":True}


@router.get("/admin/devices")
def list_devices(campus_id:str|None=None, _:TokenPayload=Depends(require_admin)):
    sql="SELECT d.*,c.name campus_name,o.name organization_name FROM devices d JOIN campuses c ON c.id=d.campus_id JOIN organizations o ON o.id=c.organization_id"
    return db.query(sql+(" WHERE d.campus_id=?" if campus_id else "")+" ORDER BY d.last_seen_at DESC",(campus_id,) if campus_id else ())


@router.put("/admin/devices/{device_id}/status")
def device_status(device_id:str, body:StatusUpdate, admin:TokenPayload=Depends(require_admin)):
    with db.transaction() as conn:
        result=conn.execute("UPDATE devices SET status=? WHERE id=?",(body.status,device_id))
        if not result.rowcount: raise HTTPException(404,"设备不存在")
    db.audit(_actor(admin),'device.status','device',device_id,body.model_dump()); return {"ok":True}


@router.post("/admin/recharges")
def recharge(body:RechargeCreate,admin:TokenPayload=Depends(require_admin)):
    total=body.points+body.bonus_points
    if total<=0: raise HTTPException(400,"到账点数必须大于 0")
    with db.transaction() as conn:
        wallet=conn.execute("SELECT * FROM wallets WHERE organization_id=?",(body.organization_id,)).fetchone()
        if not wallet: raise HTTPException(404,"机构钱包不存在")
        before=wallet['balance']; after=before+total; rid=new_id('recharge')
        conn.execute("UPDATE wallets SET balance=?,updated_at=? WHERE id=?",(after,utcnow(),wallet['id']))
        conn.execute("INSERT INTO recharge_orders VALUES (?,?,?,?,?,?,?,?,?,?)",(rid,body.organization_id,body.amount_yuan,body.points,body.bonus_points,'paid',body.payment_method,body.note,_actor(admin),utcnow()))
        conn.execute("INSERT INTO wallet_ledger VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",(new_id('ledger'),wallet['id'],new_id('txn'),'recharge',total,before,after,'recharge',rid,body.note,_actor(admin),utcnow()))
    db.audit(_actor(admin),'wallet.recharge','organization',body.organization_id,body.model_dump()); return {"ok":True,"balance":after,"points_added":total}


@router.post("/admin/adjustments")
def adjust(body:Adjustment,admin:TokenPayload=Depends(require_admin)):
    if body.points==0: raise HTTPException(400,"调整点数不能为 0")
    with db.transaction() as conn:
        wallet=conn.execute("SELECT * FROM wallets WHERE organization_id=?",(body.organization_id,)).fetchone()
        if not wallet: raise HTTPException(404,"机构钱包不存在")
        before=wallet['balance']; after=before+body.points
        if after<0 or after<wallet['frozen']: raise HTTPException(400,"调整后余额不足或低于冻结点数")
        conn.execute("UPDATE wallets SET balance=?,updated_at=? WHERE id=?",(after,utcnow(),wallet['id']))
        conn.execute("INSERT INTO wallet_ledger VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",(new_id('ledger'),wallet['id'],new_id('txn'),'adjustment',body.points,before,after,'organization',body.organization_id,body.reason,_actor(admin),utcnow()))
    db.audit(_actor(admin),'wallet.adjust','organization',body.organization_id,body.model_dump()); return {"ok":True,"balance":after}


@router.get("/admin/ledger")
def ledger(organization_id:str|None=None,limit:int=200,_:TokenPayload=Depends(require_admin)):
    sql="SELECT l.*,o.name organization_name FROM wallet_ledger l JOIN wallets w ON w.id=l.wallet_id JOIN organizations o ON o.id=w.organization_id"
    params:tuple[Any,...]=()
    if organization_id: sql+=" WHERE o.id=?"; params=(organization_id,)
    return db.query(sql+" ORDER BY l.created_at DESC LIMIT ?",params+(min(limit,1000),))


@router.get("/admin/pricing")
def pricing(_:TokenPayload=Depends(require_admin)):
    # Also backfill models that were synchronized before pricing integration
    # was introduced, so existing deployments see them immediately.
    merge_available_models_into_active_pricing(db)
    version=db.one("SELECT * FROM pricing_versions WHERE status='active' ORDER BY effective_at DESC LIMIT 1")
    if not version: return None
    version['models']=db.query("SELECT * FROM model_prices WHERE pricing_version_id=? ORDER BY model",(version['id'],))
    version['features']=db.query("SELECT * FROM feature_prices WHERE pricing_version_id=? ORDER BY code",(version['id'],))
    version['ai_feature_limits']=db.query("SELECT * FROM ai_feature_limits ORDER BY name")
    return version


@router.post("/admin/pricing")
def update_pricing(body:PricingUpdate,admin:TokenPayload=Depends(require_admin)):
    now=utcnow(); vid=new_id('price'); effective=body.effective_at or now
    with db.transaction() as conn:
        conn.execute("UPDATE pricing_versions SET status='inactive' WHERE status='active'")
        conn.execute("INSERT INTO pricing_versions VALUES (?,?,?,?,?,?,?,?)",(vid,body.name,body.points_per_yuan,body.global_multiplier,body.minimum_points,'active',effective,now))
        for item in body.models:
            conn.execute("INSERT INTO model_prices VALUES (?,?,?,?,?,?,?)",(new_id('model'),vid,str(item['model']),float(item.get('input_yuan_per_million',0)),float(item.get('output_yuan_per_million',0)),float(item.get('fixed_yuan',0)),float(item.get('model_multiplier',1))))
        for item in body.features:
            conn.execute("INSERT INTO feature_prices VALUES (?,?,?,?,?,?,?)",(new_id('feature'),vid,str(item['code']),str(item.get('name') or item['code']),float(item.get('multiplier',1)),int(item.get('fixed_points',0)),int(item.get('minimum_points',1))))
    db.audit(_actor(admin),'pricing.publish','pricing',vid,{"name":body.name}); return {"ok":True,"id":vid}


@router.get("/admin/new-api-settings")
def get_new_api_settings(_:TokenPayload=Depends(require_admin)):
    return public_new_api_settings(db)


@router.put("/admin/new-api-settings")
def update_new_api_settings(body:NewApiSettingsUpdate,admin:TokenPayload=Depends(require_admin)):
    save_new_api_settings(body.base_url,body.api_key,body.timeout_seconds,body.usd_to_cny,db)
    sync_native_model_catalog(db)
    db.audit(_actor(admin),'new_api.settings','system','new-api',{"base_url":body.base_url,"timeout_seconds":body.timeout_seconds,"usd_to_cny":body.usd_to_cny,"api_key_changed":bool(body.api_key)})
    return public_new_api_settings(db)


@router.post("/admin/new-api-settings/test")
async def test_new_api_settings(_:TokenPayload=Depends(require_admin)):
    config=get_new_api_credentials(db)
    if not config['base_url'] or not config['api_key']:
        raise HTTPException(400,"请先保存 New API 地址和 Key")
    try:
        async with httpx.AsyncClient(timeout=min(float(config['timeout']),30.0)) as client:
            response=await client.get(f"{config['base_url']}/v1/models",headers={"Authorization":f"Bearer {config['api_key']}"})
        if response.status_code>=400:
            raise HTTPException(502,f"连接失败（HTTP {response.status_code}）：{response.text[:300]}")
        payload=response.json()
        models=payload.get('data',[]) if isinstance(payload,dict) else []
        return {"ok":True,"message":"New API 连接成功","model_count":len(models)}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502,f"连接失败：{exc}")


@router.get("/admin/model-policy")
def admin_model_policy(_:TokenPayload=Depends(require_admin)):
    return get_model_policy(db)



def _extract_new_api_pricing(payload: Any) -> tuple[list[dict[str, Any]], float]:
    """Normalize /api/pricing or /api/ratio_config responses."""
    if not isinstance(payload, dict):
        return (payload if isinstance(payload, list) else []), 1.0
    group_ratios=payload.get("group_ratio") or payload.get("group_ratios") or {}
    default_group=float(group_ratios.get("default",1.0) or 1.0) if isinstance(group_ratios,dict) else 1.0
    raw=payload.get("data",payload.get("models"))
    if isinstance(raw,list): return raw,default_group
    model_ratios=payload.get("model_ratio") or payload.get("model_ratios") or {}
    completion_ratios=payload.get("completion_ratio") or payload.get("completion_ratios") or {}
    model_prices=payload.get("model_price") or payload.get("model_prices") or {}
    quota_types=payload.get("quota_type") or payload.get("quota_types") or {}
    if isinstance(model_ratios,dict):
        items=[]
        for model,ratio in model_ratios.items():
            items.append({"model_name":str(model),"model_ratio":ratio,"completion_ratio":completion_ratios.get(model,1),"model_price":model_prices.get(model,0),"quota_type":quota_types.get(model,0)})
        return items,default_group
    return [],default_group


@router.post("/admin/model-policy/sync")
async def sync_new_api_models(admin:TokenPayload=Depends(require_admin)):
    config=get_new_api_credentials(db)
    if not config['base_url'] or not config['api_key']:
        raise HTTPException(400,"请先配置并保存 New API")
    try:
        async with httpx.AsyncClient(timeout=min(float(config['timeout']),30.0)) as client:
            response=await client.get(f"{config['base_url']}/v1/models",headers={"Authorization":f"Bearer {config['api_key']}"})
        if response.status_code>=400:
            raise HTTPException(502,f"同步模型失败（HTTP {response.status_code}）：{response.text[:300]}")
        payload=response.json()
        models=payload.get('data',[]) if isinstance(payload,dict) else []
        save_available_models(models,db)
        pricing_added = merge_available_models_into_active_pricing(db)
        pricing_sync={"updated":0,"skipped":0,"source":"unavailable"}
        try:
            pricing_response=await client.get(f"{config['base_url']}/api/pricing",headers={"Authorization":f"Bearer {config['api_key']}"})
            if pricing_response.status_code >= 400:
                pricing_response=await client.get(f"{config['base_url']}/api/ratio_config",headers={"Authorization":f"Bearer {config['api_key']}"})
            if pricing_response.status_code < 400:
                pricing_payload=pricing_response.json()
                raw_prices,default_group=_extract_new_api_pricing(pricing_payload)
                if raw_prices:
                    pricing_sync=sync_upstream_prices_to_active_pricing(raw_prices,get_usd_to_cny(db),default_group,db)
                    pricing_sync["source"]="newapi"
                    pricing_sync["group_ratio"]=default_group
                else:
                    pricing_sync={"updated":0,"skipped":0,"source":"empty","error":"New API 未返回可识别的价格数据"}
            else:
                pricing_sync={"updated":0,"skipped":0,"source":"error","error":f"价格接口 HTTP {pricing_response.status_code}"}
        except Exception as pricing_error:
            pricing_sync={"updated":0,"skipped":0,"source":"error","error":str(pricing_error)}
        sync_native_model_catalog(db)
        db.audit(
            _actor(admin),
            'models.sync',
            'system',
            'new-api',
            {"model_count":len(models),"pricing_added":pricing_added,"pricing_sync":pricing_sync},
        )
        result = get_model_policy(db)
        result["pricing_added"] = pricing_added
        result["pricing_sync"] = pricing_sync
        return result
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502,f"同步模型失败：{exc}")


@router.put("/admin/model-policy")
def update_model_policy(body:ModelPolicyUpdate,admin:TokenPayload=Depends(require_admin)):
    current=get_model_policy(db)
    available={str(item.get('id')) for item in current['available_models']}
    enabled=[item for item in body.enabled_models if item in available]
    if body.default_model and body.default_model not in enabled:
        raise HTTPException(400,"默认模型必须先启用")
    invalid={value for value in body.feature_models.values() if value and value not in enabled}
    if invalid:
        raise HTTPException(400,f"业务功能分配了未启用模型：{', '.join(sorted(invalid))}")
    save_model_policy(enabled,body.default_model,body.feature_models,db)
    sync_native_model_catalog(db)
    db.audit(_actor(admin),'models.policy','system','new-api',{"enabled_models":enabled,"default_model":body.default_model,"feature_models":body.feature_models})
    return get_model_policy(db)


@router.get("/admin/requests")
def ai_requests(limit:int=200,_:TokenPayload=Depends(require_admin)):
    return db.query("SELECT r.*,c.name campus_name,o.name organization_name,COALESCE(s.display_name,st.display_name,r.staff_id) staff_name FROM ai_requests r JOIN campuses c ON c.id=r.campus_id JOIN organizations o ON o.id=r.organization_id LEFT JOIN staff_accounts s ON s.id=r.staff_id LEFT JOIN student_accounts st ON st.id=r.staff_id ORDER BY r.created_at DESC LIMIT ?",(min(limit,1000),))


@router.get("/admin/audit")
def audit(limit:int=200,_:TokenPayload=Depends(require_admin)):
    return db.query("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT ?",(min(limit,1000),))


@router.post("/admin/organization-accounts")
def create_organization_account(body: OrganizationAccountCreate, admin: TokenPayload = Depends(require_admin)):
    if not db.one("SELECT id FROM organizations WHERE id=?", (body.organization_id,)):
        raise HTTPException(404, "机构不存在")
    now = utcnow()
    try:
        with db.transaction() as conn:
            account_id = new_id("orgacct")
            conn.execute(
                "INSERT INTO organization_accounts VALUES (?,?,?,?,?,?,?,?,?)",
                (account_id, body.organization_id, body.username.strip(), hash_password(body.password), body.display_name, "organization_admin", "active", now, now),
            )
        db.audit(_actor(admin), "organization_account.create", "organization_account", account_id, {"organization_id": body.organization_id, "username": body.username})
        return {"id": account_id, "username": body.username, "display_name": body.display_name}
    except Exception as exc:
        raise _bad(exc, 409)


@router.get("/admin/organization-accounts")
def list_organization_accounts(_: TokenPayload = Depends(require_admin)):
    return db.query("SELECT a.id,a.organization_id,a.username,a.display_name,a.role,a.status,a.created_at,o.name organization_name FROM organization_accounts a JOIN organizations o ON o.id=a.organization_id ORDER BY a.created_at DESC")


@router.post("/admin/organizations/{organization_id}/enter")
def admin_enter_organization(organization_id: str, admin: TokenPayload = Depends(require_admin)):
    account = db.one("SELECT id,username,display_name FROM organization_accounts WHERE organization_id=? AND status='active' ORDER BY created_at LIMIT 1", (organization_id,))
    org = db.one("SELECT id,name,status FROM organizations WHERE id=?", (organization_id,))
    if not org or org["status"] != "active": raise HTTPException(404, "机构不存在或已停用")
    if not account: raise HTTPException(400, "该机构还没有可用的机构管理员账号")
    db.audit(_actor(admin), "organization.enter", "organization", organization_id, {"support": True})
    token = create_session({"sub": account["id"], "organization_id": organization_id, "role": "organization_admin", "username": account["username"], "display_name": f"平台代管 / {account['display_name']}"})
    return {"token": token, "organization": {"id": org["id"], "name": org["name"]}}


@router.post("/organization/login")
def organization_login(body: OrganizationLoginRequest):
    account = db.one("""SELECT a.*,o.name organization_name,o.status organization_status
        FROM organization_accounts a JOIN organizations o ON o.id=a.organization_id
        WHERE a.username=?""", (body.username.strip(),))
    if not account or not verify_password(body.password, account["password_hash"]):
        raise HTTPException(401, "机构账号或密码错误")
    if account["status"] != "active" or account["organization_status"] != "active":
        raise HTTPException(403, "机构账号或机构已停用")
    if account.get("expires_at") and account["expires_at"] < utcnow():
        raise HTTPException(403, "机构服务已到期，请联系平台管理员")
    token = create_session({"sub": account["id"], "organization_id": account["organization_id"], "role": account["role"], "username": account["username"], "display_name": account["display_name"]})
    return {"token": token, "organization": {"id": account["organization_id"], "name": account["organization_name"]}, "user": {"username": account["username"], "display_name": account["display_name"], "role": account["role"]}}


def require_client(authorization:str|None=Header(default=None,alias='Authorization')) -> dict[str,Any]:
    if not authorization or not authorization.lower().startswith('bearer '): raise HTTPException(401,"请先登录校区客户端")
    payload=decode_session(authorization.split(None,1)[1])
    if not payload: raise HTTPException(401,"登录已过期")
    return payload


def require_organization(session: dict[str, Any] = Depends(require_client)) -> dict[str, Any]:
    if session.get("role") != "organization_admin" or not session.get("organization_id"):
        raise HTTPException(403, "仅机构管理员可以访问")
    return session


router.include_router(build_organization_campus_router(require_organization))


@router.get("/organization/dashboard")
def organization_dashboard(session: dict[str, Any] = Depends(require_organization)):
    oid = session["organization_id"]
    org = db.one("SELECT o.*,w.balance,w.frozen FROM organizations o JOIN wallets w ON w.organization_id=o.id WHERE o.id=?", (oid,))
    if not org: raise HTTPException(404, "机构不存在")
    campuses = db.query("""SELECT c.id,c.code,c.name,c.status,c.device_limit,
        EXISTS(SELECT 1 FROM staff_accounts s WHERE s.campus_id=c.id AND s.role='campus_admin' AND s.status='active') has_admin,
        (SELECT COUNT(*) FROM devices d WHERE d.campus_id=c.id AND d.status='active') device_used,
        COALESCE(a.allocated_points,0) allocated_points,COALESCE(a.allocated_devices,0) allocated_devices,
        COALESCE(a.warning_points,0) warning_points
        FROM campuses c LEFT JOIN organization_campus_allocations a ON a.campus_id=c.id
        WHERE c.organization_id=? ORDER BY c.created_at DESC""", (oid,))
    usage = db.one("SELECT COUNT(*) requests,COALESCE(SUM(actual_points),0) points FROM ai_requests WHERE organization_id=? AND status='success'", (oid,))
    for campus in campuses:
        campus["has_admin"] = bool(campus["has_admin"])
    return {"organization": org, "campuses": campuses, "usage": usage, "user": {"display_name": session["display_name"], "role": session["role"]}}


@router.get("/organization/ledger")
def organization_ledger(limit: int = 200, session: dict[str, Any] = Depends(require_organization)):
    return db.query("SELECT l.* FROM wallet_ledger l JOIN wallets w ON w.id=l.wallet_id WHERE w.organization_id=? ORDER BY l.created_at DESC LIMIT ?", (session["organization_id"], min(limit, 500)))


@router.put("/organization/campuses/{campus_id}/allocation")
def update_campus_allocation(campus_id: str, body: CampusAllocationUpdate, session: dict[str, Any] = Depends(require_organization)):
    oid = session["organization_id"]
    campus = db.one("SELECT id,device_limit FROM campuses WHERE id=? AND organization_id=?", (campus_id, oid))
    if not campus: raise HTTPException(404, "校区不存在")
    total = db.one("SELECT balance,frozen FROM wallets WHERE organization_id=?", (oid,))
    other = db.one("SELECT COALESCE(SUM(allocated_points),0) points,COALESCE(SUM(allocated_devices),0) devices FROM organization_campus_allocations WHERE organization_id=? AND campus_id<>?", (oid, campus_id))
    if body.allocated_points + other["points"] > total["balance"] - total["frozen"]: raise HTTPException(400, "校区点数分配不能超过机构可用余额")
    if body.allocated_devices + other["devices"] > db.one("SELECT COALESCE(SUM(device_limit),0) limit_total FROM campuses WHERE organization_id=?", (oid,))["limit_total"]: raise HTTPException(400, "校区设备分配超过机构总设备上限")
    with db.transaction() as conn:
        conn.execute("INSERT INTO organization_campus_allocations VALUES (?,?,?,?,?,?,?) ON CONFLICT(campus_id) DO UPDATE SET allocated_points=excluded.allocated_points,allocated_devices=excluded.allocated_devices,warning_points=excluded.warning_points,updated_at=excluded.updated_at", (new_id("alloc"), oid, campus_id, body.allocated_points, body.allocated_devices, body.warning_points, utcnow()))
    db.audit(session["username"], "campus.allocation.update", "campus", campus_id, body.model_dump())
    return {"ok": True}


@router.post("/organization/campuses/{campus_id}/enter")
def organization_enter_campus(campus_id: str, session: dict[str, Any] = Depends(require_organization)):
    campus = db.one("SELECT c.id,c.name,c.organization_id,s.id staff_id,s.username,s.display_name,s.role FROM campuses c LEFT JOIN staff_accounts s ON s.campus_id=c.id AND s.role='campus_admin' AND s.status='active' WHERE c.id=? AND c.organization_id=? ORDER BY s.created_at LIMIT 1", (campus_id, session["organization_id"]))
    if not campus: raise HTTPException(404, "校区不存在")
    if not campus["staff_id"]: raise HTTPException(400, "该校区还没有可用的校区管理员账号")
    token = create_session({"sub": campus["staff_id"], "campus_id": campus_id, "organization_id": session["organization_id"], "device_id": "support", "role": campus["role"], "username": campus["username"], "display_name": f"机构代管 / {campus['display_name']}"})
    db.audit(session["username"], "campus.enter", "campus", campus_id, {"support": True})
    return {"token": token, "campus": {"id": campus["id"], "name": campus["name"]}}


def require_campus_admin(session:dict[str,Any]=Depends(require_client)) -> dict[str,Any]:
    if session.get('role')!='campus_admin': raise HTTPException(403,"仅校区管理员可以管理员工")
    return session


CAMPUS_STUDENT_ACCOUNT_MANAGERS={"campus_admin","academic"}


def require_student_account_manager(session:dict[str,Any]=Depends(require_client)) -> dict[str,Any]:
    if session.get('role') not in CAMPUS_STUDENT_ACCOUNT_MANAGERS:
        raise HTTPException(403,"仅校区管理员或教务可以管理学生账号")
    return session


@router.get("/client/staff")
def client_staff(session:dict[str,Any]=Depends(require_client)):
    return db.query("SELECT id,username,display_name,role,status,daily_limit,created_at FROM staff_accounts WHERE campus_id=? ORDER BY created_at DESC",(session['campus_id'],))


@router.post("/client/staff")
def client_create_staff(body:StaffCreate, session:dict[str,Any]=Depends(require_campus_admin)):
    if body.campus_id != session['campus_id']: raise HTTPException(403,"不能向其他校区添加员工")
    now=utcnow(); sid=new_id('staff')
    try:
        with db.transaction() as conn:
            conn.execute("INSERT INTO staff_accounts VALUES (?,?,?,?,?,?,?,?,?,?)",(sid,session['campus_id'],body.username.strip(),hash_password(body.password),body.display_name,body.role,'active',body.daily_limit,now,now))
        db.audit(session['username'],'staff.create','staff',sid,{k:v for k,v in body.model_dump().items() if k!='password'})
        return {"id":sid,"ok":True}
    except Exception as exc: raise _bad(exc)


@router.put("/client/staff/{staff_id}")
def client_update_staff(staff_id:str,body:StaffUpdate,session:dict[str,Any]=Depends(require_campus_admin)):
    target=db.one("SELECT campus_id FROM staff_accounts WHERE id=?",(staff_id,))
    if not target or target['campus_id']!=session['campus_id']: raise HTTPException(404,"员工不存在")
    with db.transaction() as conn:
        if body.password:
            conn.execute("UPDATE staff_accounts SET username=?,display_name=?,role=?,daily_limit=?,password_hash=?,updated_at=? WHERE id=?",(body.username.strip(),body.display_name,body.role,body.daily_limit,hash_password(body.password),utcnow(),staff_id))
        else:
            conn.execute("UPDATE staff_accounts SET username=?,display_name=?,role=?,daily_limit=?,updated_at=? WHERE id=?",(body.username.strip(),body.display_name,body.role,body.daily_limit,utcnow(),staff_id))
    db.audit(session['username'],'staff.update','staff',staff_id,{k:v for k,v in body.model_dump().items() if k!='password'}); return {"ok":True}


@router.delete("/client/staff/{staff_id}")
def client_delete_staff(staff_id:str,session:dict[str,Any]=Depends(require_campus_admin)):
    if staff_id==session['sub']: raise HTTPException(400,"不能停用当前登录账号")
    target=db.one("SELECT campus_id FROM staff_accounts WHERE id=?",(staff_id,))
    if not target or target['campus_id']!=session['campus_id']: raise HTTPException(404,"员工不存在")
    with db.transaction() as conn: conn.execute("UPDATE staff_accounts SET status='closed',updated_at=? WHERE id=?",(utcnow(),staff_id))
    db.audit(session['username'],'staff.close','staff',staff_id); return {"ok":True}
@router.get("/client/students")
def client_students(session:dict[str,Any]=Depends(require_student_account_manager)):
    return db.query("SELECT id,campus_id,auth_user_id,username,student_no,display_name,grade,status,daily_limit,created_at,updated_at FROM student_accounts WHERE campus_id=? ORDER BY created_at DESC",(session['campus_id'],))


@router.post("/client/students/{student_id}/enter")
def client_enter_student(student_id: str, response: Response, session: dict[str, Any] = Depends(require_student_account_manager)):
    student = db.one("SELECT id,username,auth_user_id,display_name,campus_id FROM student_accounts WHERE id=? AND campus_id=? AND status='active'", (student_id, session["campus_id"]))
    if not student: raise HTTPException(404, "学生账号不存在或已停用")
    ensure_student_workspace_chinese(student["auth_user_id"])
    token = create_token(student["username"], "user", student["auth_user_id"], commercial_student=True)
    response.set_cookie(key="dt_token", value=token, max_age=60*60*24*7, httponly=True, samesite="lax", secure=False, path="/")
    db.audit(session["username"], "student.enter", "student", student_id, {"support": True})
    return {"ok": True, "student": {"id": student["id"], "display_name": student["display_name"]}, "redirect": "/student"}


@router.post("/client/students")
def client_create_student(body:StudentAccountCreate,session:dict[str,Any]=Depends(require_student_account_manager)):
    if body.campus_id!=session['campus_id']: raise HTTPException(403,"不能向其他校区添加学生")
    if get_user(body.username.strip()) is not None or db.one("SELECT id FROM student_accounts WHERE username=?",(body.username.strip(),)):
        raise HTTPException(409,"学生登录账号已存在")
    now=utcnow(); record=save_user(body.username.strip(),hash_password(body.password),role='user',promote_first=False); ensure_student_workspace_chinese(str(record['id'])); sid=new_id('student')
    try:
        with db.transaction() as conn:
            student_no = body.student_no.strip() or _next_student_no(conn, body.campus_id)
            duplicate = conn.execute("SELECT 1 FROM student_accounts WHERE student_no=?", (student_no,)).fetchone()
            if duplicate:
                raise HTTPException(409, "学号已存在，请修改后重试")
            conn.execute("INSERT INTO student_accounts VALUES (?,?,?,?,?,?,?,?,?,?,?)",(sid,body.campus_id,record['id'],body.username.strip(),student_no,body.display_name,body.grade,'active',body.daily_limit,now,now))
        db.audit(session['username'],'student.create','student',sid,{'username':body.username,'display_name':body.display_name,'campus_id':body.campus_id})
        return {"id":sid,"username":body.username,"student_no":student_no,"display_name":body.display_name,"status":"active"}
    except Exception:
        delete_user(body.username.strip())
        raise


@router.put("/client/students/{student_id}")
def client_update_student(student_id:str,body:StudentAccountUpdate,session:dict[str,Any]=Depends(require_student_account_manager)):
    student=db.one("SELECT * FROM student_accounts WHERE id=? AND campus_id=?",(student_id,session['campus_id']))
    if not student: raise HTTPException(404,"学生账号不存在")
    if body.password:
        save_user(student['username'],hash_password(body.password),role='user',promote_first=False)
    with db.transaction() as conn:
        student_no = body.student_no.strip() or str(student['student_no'] or '') or _next_student_no(conn, session['campus_id'])
        duplicate = conn.execute("SELECT 1 FROM student_accounts WHERE student_no=? AND id<>?", (student_no, student_id)).fetchone()
        if duplicate:
            raise HTTPException(409, "学号已存在，请修改后重试")
        conn.execute("UPDATE student_accounts SET display_name=?,student_no=?,grade=?,daily_limit=?,updated_at=? WHERE id=?",(body.display_name,student_no,body.grade,body.daily_limit,utcnow(),student_id))
    db.audit(session['username'],'student.update','student',student_id,{'display_name':body.display_name,'password_changed':bool(body.password)});return {"ok":True}


@router.delete("/client/students/{student_id}")
def client_delete_student(student_id:str,session:dict[str,Any]=Depends(require_student_account_manager)):
    student=db.one("SELECT * FROM student_accounts WHERE id=? AND campus_id=?",(student_id,session['campus_id']))
    if not student: raise HTTPException(404,"学生账号不存在")
    with db.transaction() as conn:
        assessment_ids = [row['id'] for row in conn.execute("SELECT id FROM student_assessments WHERE student_id=?", (student_id,)).fetchall()]
        if assessment_ids:
            marks = ','.join('?' for _ in assessment_ids)
            conn.execute("DELETE FROM student_assessment_attachments WHERE assessment_id IN (" + marks + ")", tuple(assessment_ids))
            conn.execute("DELETE FROM student_assessment_questions WHERE assessment_id IN (" + marks + ")", tuple(assessment_ids))
        conn.execute("DELETE FROM student_knowledge_followups WHERE student_id=?", (student_id,))
        conn.execute("DELETE FROM student_learning_records WHERE student_id=?", (student_id,))
        conn.execute("DELETE FROM student_knowledge_mastery WHERE student_id=?", (student_id,))
        conn.execute("DELETE FROM student_subject_progress WHERE student_id=?", (student_id,))
        conn.execute("DELETE FROM student_materials WHERE student_id=?", (student_id,))
        conn.execute("DELETE FROM material_requests WHERE student_id=?", (student_id,))
        conn.execute("DELETE FROM student_assessments WHERE student_id=?", (student_id,))
        conn.execute("DELETE FROM student_accounts WHERE id=?", (student_id,))
    delete_avatar_file(str(student['auth_user_id']))
    delete_user(str(student['username']))
    db.audit(session['username'],'student.delete','student',student_id,{'username': student['username'], 'student_no': student['student_no']});return {"ok":True,"message":"学生账号和学习档案已删除，账号与学号可以重新使用"}


@router.post("/student/login")
def student_login(body:StudentLoginRequest,response:Response):
    student=db.one("""SELECT s.*,c.code campus_code,c.status campus_status,o.status organization_status FROM student_accounts s JOIN campuses c ON c.id=s.campus_id JOIN organizations o ON o.id=c.organization_id WHERE s.username=?""",(body.username.strip(),))
    if not student or student['status']!='active' or student['campus_status']!='active' or student['organization_status']!='active': raise HTTPException(401,"学生账号或校区不可用")
    if body.campus_code.strip() and body.campus_code.strip().upper()!=str(student['campus_code']).upper(): raise HTTPException(401,"校区编码不正确")
    payload=authenticate_stored_user(student['username'],body.password)
    if not payload: raise HTTPException(401,"学生账号或密码错误")
    ensure_student_workspace_chinese(payload.user_id)
    token=create_token(payload.username,'user',payload.user_id,commercial_student=True)
    response.set_cookie(key='dt_token',value=token,max_age=60*60*24*7,httponly=True,samesite='lax',secure=False,path='/')
    return {"ok":True,"student":{"id":student['id'],"username":student['username'],"display_name":student['display_name'],"student_no":student['student_no'],"grade":student['grade']},"campus":{"id":student['campus_id'],"code":student['campus_code']},"redirect":"/student"}


def require_student_auth(payload:TokenPayload|None=Depends(require_auth)) -> TokenPayload:
    if payload is None or payload.role != "user":
        raise HTTPException(401,"请先使用学生账号登录")
    return payload


@router.get("/student/me")
def student_me(session:TokenPayload=Depends(require_student_auth)):
    student=db.one("""SELECT s.*,c.name campus_name,o.name organization_name,w.balance,w.frozen FROM student_accounts s JOIN campuses c ON c.id=s.campus_id JOIN organizations o ON o.id=c.organization_id JOIN wallets w ON w.organization_id=o.id WHERE s.auth_user_id=? AND s.status='active'""",(session.user_id,))
    if not student: raise HTTPException(403,"当前不是有效的学生账号")
    materials = db.query("""SELECT m.id,m.name,m.subject,m.grade,m.term,m.version,sm.selected_at,COALESCE(sm.learning_stage,'unknown') learning_stage
        FROM student_materials sm JOIN learning_materials m ON m.id=sm.material_id
        WHERE sm.student_id=? AND sm.status='active' AND m.status='published' ORDER BY m.name""", (student['id'],))
    completed_material_ids = _completed_initial_material_ids(student['id'])
    pending_material_ids = [material['id'] for material in materials if material['id'] not in completed_material_ids]
    return {"id":student['id'],"display_name":student['display_name'],"student_no":student['student_no'],"grade":student['grade'],"campus":student['campus_name'],"organization":student['organization_name'],"materials":materials,"initial_assessment_required":bool(pending_material_ids),"pending_material_ids":pending_material_ids}

@router.get("/student/materials")
def student_materials(session: TokenPayload = Depends(require_student_auth)):
    student = db.one("SELECT id,grade FROM student_accounts WHERE auth_user_id=? AND status='active'", (session.user_id,))
    if not student: raise HTTPException(403, "当前不是有效的学生账号")
    rows = db.query("""SELECT m.id,m.name,m.subject,m.grade,m.term,m.version,
        CASE WHEN sm.id IS NULL THEN 0 ELSE 1 END selected,
        COALESCE(sm.learning_stage,'unknown') learning_stage
        FROM learning_materials m LEFT JOIN student_materials sm ON sm.material_id=m.id AND sm.student_id=? AND sm.status='active'
        WHERE m.status='published' ORDER BY m.name""", (student['id'],))
    expected = _normalized_grade(student['grade'])
    return [row for row in rows if not row['grade'] or _normalized_grade(row['grade']) == expected]

@router.post("/student/materials/{material_id}/select")
def student_select_material(material_id: str, body: StudentMaterialSelect | None = None, session: TokenPayload = Depends(require_student_auth)):
    student = db.one("SELECT id,grade FROM student_accounts WHERE auth_user_id=? AND status='active'", (session.user_id,))
    material = db.one("SELECT id,subject,grade,version FROM learning_materials WHERE id=? AND status='published'", (material_id,))
    if not student: raise HTTPException(403, "当前不是有效的学生账号")
    if not material or (material['grade'] and _normalized_grade(material['grade']) != _normalized_grade(student['grade'])): raise HTTPException(400, "教材不适用于当前年级或尚未发布")
    learning_stage = body.learning_stage if body else 'unknown'
    with db.transaction() as conn:
        # One stable textbook choice per subject/version. Selecting the upper
        # volume also includes the matching lower volume, so students do not
        # have to repeat the publisher choice for every term.
        subject = str(material['subject'] or '').strip()
        grade = str(material['grade'] or '').strip()
        version = str(material['version'] or '').strip()
        siblings = conn.execute("""SELECT id FROM learning_materials
            WHERE status='published' AND subject=? AND grade=? AND version=?""", (subject, grade, version)).fetchall()
        sibling_ids = [str(row['id']) for row in siblings] or [material_id]
        placeholders = ','.join('?' for _ in sibling_ids)
        conn.execute("UPDATE student_materials SET status='inactive',selected_at=? WHERE student_id=? AND material_id NOT IN (" + placeholders + ") AND material_id IN (SELECT id FROM learning_materials WHERE subject=? AND grade=?)", (utcnow(), student['id'], *sibling_ids, subject, grade))
        for sibling_id in sibling_ids:
            existing = conn.execute("SELECT id FROM student_materials WHERE student_id=? AND material_id=?", (student['id'], sibling_id)).fetchone()
            if existing:
                conn.execute("UPDATE student_materials SET status='active',learning_stage=?,selected_at=? WHERE id=?", (learning_stage, utcnow(), existing['id']))
            else:
                conn.execute("INSERT INTO student_materials (id,student_id,material_id,status,learning_stage,selected_at) VALUES (?,?,?,?,?,?)", (new_id('student_material'), student['id'], sibling_id, 'active', learning_stage, utcnow()))
    paper = db.one("""SELECT id,name,question_count FROM material_question_sets
        WHERE material_id=? AND generated_by NOT IN ('system','system_followup')
          AND status='published' AND question_count>0
        ORDER BY version DESC LIMIT 1""", (material_id,))
    return {
        "ok": True,
        "learning_stage": learning_stage,
        "paper_id": paper['id'] if paper else None,
        "assessment_ready": bool(paper),
        "selected_material_count": len(sibling_ids),
        "message": f"已保存{subject or '该学科'}教材设置" + ("，可前往试卷中心开始测评" if paper else "，测评试卷正在准备中"),
    }

@router.get("/student/material-requests")
def student_material_requests(session: TokenPayload = Depends(require_student_auth)):
    student = db.one("SELECT id FROM student_accounts WHERE auth_user_id=? AND status='active'", (session.user_id,))
    if not student: raise HTTPException(403, "当前不是有效的学生账号")
    return db.query("SELECT id,name,subject,grade,note,status,admin_note,created_at FROM material_requests WHERE student_id=? ORDER BY created_at DESC", (student['id'],))

@router.post("/student/material-requests")
def student_create_material_request(body: MaterialRequestCreate, session: TokenPayload = Depends(require_student_auth)):
    student = db.one("SELECT id,grade FROM student_accounts WHERE auth_user_id=? AND status='active'", (session.user_id,))
    if not student: raise HTTPException(403, "当前不是有效的学生账号")
    name = body.name.strip()
    if db.one("SELECT id FROM learning_materials WHERE name=? AND status='published'", (name,)):
        raise HTTPException(409, "平台已有同名教材，请直接选择教材")
    now = utcnow(); request_id = new_id('material_request')
    with db.transaction() as conn:
        conn.execute("INSERT INTO material_requests VALUES (?,?,?,?,?,?,?,?,?,?)", (request_id, student['id'], name, body.subject.strip(), student['grade'], body.note.strip(), 'pending', '', now, now))
    return {"ok": True, "id": request_id, "message": "教材申请已提交，等待管理员审核"}

def _student_learning_context(session: TokenPayload) -> dict[str, Any]:
    student = db.one("SELECT id,grade FROM student_accounts WHERE auth_user_id=? AND status='active'", (session.user_id,))
    if not student:
        raise HTTPException(403, "当前不是有效的学生账号")
    materials = db.query("""SELECT m.id,m.name,m.subject,m.grade,m.term,m.version,COALESCE(sm.learning_stage,'unknown') learning_stage
        FROM student_materials sm JOIN learning_materials m ON m.id=sm.material_id
        WHERE sm.student_id=? AND sm.status='active' AND m.status='published' ORDER BY m.subject,m.name""", (student['id'],))
    return {"student": student, "materials": materials}


def _completed_initial_material_ids(student_id: str) -> set[str]:
    rows = db.query("SELECT material_ids FROM student_assessments WHERE student_id=? AND type IN ('initial','adaptive') AND status='completed'", (student_id,))
    material_ids: set[str] = set()
    for row in rows:
        try:
            values = json.loads(row['material_ids'] or '[]')
        except (TypeError, json.JSONDecodeError):
            values = []
        if isinstance(values, list):
            material_ids.update(str(value) for value in values if value)
    return material_ids


def _pending_materials(student_id: str, materials: list[Any]) -> list[Any]:
    completed = _completed_initial_material_ids(student_id)
    return [material for material in materials if material['id'] not in completed]


def _next_prerequisite(conn, student_id, material_id, point_id, visited):
    """Check at most four distinct skills, starting with known weaknesses."""
    if len(visited) >= 4:
        return None
    return conn.execute("""
        SELECT kp.id,kp.name FROM knowledge_relations r
        JOIN knowledge_points kp ON kp.id=r.from_point_id
        JOIN material_knowledge_points mk ON mk.knowledge_point_id=kp.id AND mk.material_id=?
        JOIN student_knowledge_mastery sm ON sm.knowledge_point_id=kp.id
            AND sm.material_id=mk.material_id AND sm.student_id=?
        WHERE r.to_point_id=? AND r.status='published' AND kp.status='published'
          AND r.relation_type IN ('prerequisite','progression') AND sm.status<>'已掌握'
          AND kp.id NOT IN (SELECT value FROM json_each(?))
          AND NOT EXISTS (SELECT 1 FROM student_knowledge_followups f WHERE f.student_id=sm.student_id
            AND f.material_id=mk.material_id AND f.knowledge_point_id=kp.id
            AND f.status IN ('pending','ready','failed'))
        ORDER BY CASE sm.status WHEN '未掌握' THEN 0 WHEN '基本掌握' THEN 2 ELSE 1 END,
            r.confidence DESC,sm.mastery,kp.id LIMIT 1
    """, (material_id, student_id, point_id, json.dumps(visited))).fetchone()


def _ensure_progress_rows(student_id: str, materials: list[Any]) -> None:
    now = utcnow()
    with db.transaction() as conn:
        for material in materials:
            subject = material['subject'] or '综合学习'
            conn.execute("""INSERT OR IGNORE INTO student_subject_progress
                (id,student_id,material_id,subject,updated_at) VALUES (?,?,?,?,?)""", (new_id('subject_progress'), student_id, material['id'], subject, now))
            points = conn.execute("""SELECT mk.knowledge_point_id FROM material_knowledge_points mk
                JOIN knowledge_points kp ON kp.id=mk.knowledge_point_id
                WHERE mk.material_id=? AND kp.status='published'""", (material['id'],)).fetchall()
            for point in points:
                conn.execute("""INSERT OR IGNORE INTO student_knowledge_mastery
                    (id,student_id,material_id,knowledge_point_id,updated_at) VALUES (?,?,?,?,?)""", (new_id('mastery'), student_id, material['id'], point['knowledge_point_id'], now))

def _record_point(conn, student_id, material_id, point_id, scores, activity, now, detail):
    row = conn.execute("""SELECT sm.*,m.subject,kp.name FROM student_knowledge_mastery sm
        JOIN learning_materials m ON m.id=sm.material_id JOIN knowledge_points kp ON kp.id=sm.knowledge_point_id
        JOIN material_knowledge_points mk ON mk.material_id=m.id AND mk.knowledge_point_id=kp.id
        WHERE sm.student_id=? AND sm.material_id=? AND sm.knowledge_point_id=? AND kp.status='published' """,
        (student_id, material_id, point_id)).fetchone()
    if not row:
        raise HTTPException(409, '教材知识点已更新，请刷新学习计划')
    mastery, status, evidence = estimate(conn, row, scores)
    correct = sum(s['verdict'] == 'correct' for s in scores)
    conn.execute("""UPDATE student_knowledge_mastery SET mastery=?,attempts=attempts+?,
        correct_attempts=correct_attempts+?,status=?,last_tested_at=?,updated_at=? WHERE id=?""",
        (mastery, len(scores), correct, status, now, now, row['id']))
    detail.update(scores=scores, total=len(scores), evidence=evidence, status=status)
    conn.execute('INSERT INTO student_learning_records VALUES (?,?,?,?,?,?,?,?,?)',
                 (new_id('learning_record'), student_id, material_id, row['subject'] or '综合学习',
                  activity, point_id, mastery, json.dumps(detail, ensure_ascii=False), now))
    return {'id': point_id, 'name': row['name'], 'status': status, 'mastery': mastery,
            'before': row['mastery'] if row['status'] not in ('待确认', '未测评') else None,
            'independent_correct': evidence.get('independent_correct', 0),
            'verified': evidence.get('verified', False)}


def _learning_summary(points):
    tested = [p for p in points if p['attempts']]
    confirmed = [p for p in tested if p['status'] not in ('待确认', '未测评')]
    pending = len(tested) - len(confirmed)
    weak = sorted((p for p in confirmed if p['mastery'] < 60), key=lambda p: (p['mastery'], p['name']))
    average = round(sum(p['mastery'] for p in confirmed) / len(confirmed)) if confirmed else 0
    plan = {
        'next_action': '确认测评结果' if pending else ('先巩固薄弱知识点' if weak else '进入教材学习'),
        'focus_points': [p['name'] for p in weak[:8]],
        'focus_point_ids': [p['id'] for p in weak[:8]],
        'total_points': len(points), 'tested_points': len(tested), 'pending_points': pending,
        'confirmed_points': len(confirmed), 'completed_points': sum(p['status'] == '已掌握' for p in confirmed),
        'untested_points': len(points) - len(tested),
    }
    return average, plan


def _refresh_progress(conn, student_id: str, material_id: str, now: str) -> None:
    points = conn.execute("""SELECT kp.id,kp.name,sm.mastery,sm.status,sm.attempts
        FROM material_knowledge_points mk JOIN knowledge_points kp ON kp.id=mk.knowledge_point_id
        LEFT JOIN student_knowledge_mastery sm ON sm.knowledge_point_id=kp.id
            AND sm.material_id=mk.material_id AND sm.student_id=?
        WHERE mk.material_id=? AND kp.status='published'""", (student_id, material_id)).fetchall()
    average, plan = _learning_summary(points)
    conn.execute("""UPDATE student_subject_progress SET progress_percent=?,plan_json=?,last_studied_at=?,updated_at=?
        WHERE student_id=? AND material_id=?""", (average, json.dumps(plan, ensure_ascii=False), now, now, student_id, material_id))


@router.get("/student/learning-overview")
def student_learning_overview(session: TokenPayload = Depends(require_student_auth)):
    context = _student_learning_context(session)
    student, materials = context['student'], context['materials']
    _ensure_progress_rows(student['id'], materials)
    pending_material_ids = [material['id'] for material in _pending_materials(student['id'], materials)]
    units = []
    for material in materials:
        points = db.query("""SELECT kp.id,kp.name,kp.description,sm.mastery,sm.status,sm.attempts
            FROM material_knowledge_points mk JOIN knowledge_points kp ON kp.id=mk.knowledge_point_id
            LEFT JOIN student_knowledge_mastery sm ON sm.knowledge_point_id=kp.id AND sm.material_id=? AND sm.student_id=?
            WHERE mk.material_id=? AND kp.status='published' ORDER BY kp.name""", (material['id'], student['id'], material['id']))
        # Recompute for existing students whose cached plan included untested points.
        average, plan = _learning_summary(points)
        relations = db.query("""SELECT r.id,r.from_point_id source,r.to_point_id target,r.relation_type type,r.confidence,r.explanation
            FROM knowledge_relations r WHERE r.status='published' AND r.from_point_id IN
            (SELECT knowledge_point_id FROM material_knowledge_points WHERE material_id=?)
            AND r.to_point_id IN (SELECT knowledge_point_id FROM material_knowledge_points WHERE material_id=?)""", (material['id'], material['id']))
        outline_nodes = db.query("SELECT * FROM material_outline_nodes WHERE material_id=? ORDER BY order_index", (material['id'],))
        normalized_points = []
        for point in points:
            item = dict(point)
            try:
                item['metadata'] = json.loads(item.get('metadata') or '{}')
            except (TypeError, json.JSONDecodeError):
                item['metadata'] = {}
            item.update({key: item['metadata'].get(key, '') for key in ('chapter', 'section')})
            normalized_points.append(item)
        graph_nodes = []
        for point in normalized_points:
            node = {key: point[key] for key in ('id', 'name', 'description', 'chapter', 'section')}
            node.update(kind='concept', state=point['status'] or '未测评')
            if node['state'] not in ('未测评', '待确认'):
                node['mastery'] = point['mastery']
            graph_nodes.append(node)
        graph_nodes.extend({'id': node['id'], 'name': node['title'], 'kind': 'outline', 'outline_level': node['outline_level'], 'parent_id': node['parent_id'], 'source_page': node['source_page']} for node in outline_nodes)
        graph_edges = [dict(relation) for relation in relations]
        for node in outline_nodes:
            if node.get('parent_id'):
                graph_edges.append({'id': f"contains-{node['parent_id']}-{node['id']}", 'source': node['parent_id'], 'target': node['id'], 'type': 'contains', 'explanation': '教材目录层级'})
        outline_by_title = {str(node['title']).strip(): node for node in outline_nodes}
        for point in normalized_points:
            parent = outline_by_title.get(str(point['section'] or '').strip()) or outline_by_title.get(str(point['chapter'] or '').strip())
            if parent:
                graph_edges.append({'id': f"contains-{parent['id']}-{point['id']}", 'source': parent['id'], 'target': point['id'], 'type': 'contains', 'explanation': '知识点归属目录位置'})
        units.append({**dict(material), 'subject': material['subject'] or '综合学习', 'progress_percent': average,
                      'plan': plan, 'knowledge_points': normalized_points, 'relations': relations,
                      'outline_nodes': outline_nodes, 'graph_nodes': graph_nodes, 'graph_edges': graph_edges})
    followups = db.query("""SELECT f.id,f.material_id,f.knowledge_point_id,f.status,f.result_json,f.created_at,
        m.name material_name,m.subject,kp.name knowledge_point_name
        FROM student_knowledge_followups f
        JOIN learning_materials m ON m.id=f.material_id
        JOIN knowledge_points kp ON kp.id=f.knowledge_point_id
        WHERE f.student_id=? AND f.status IN ('pending','ready','failed') ORDER BY f.created_at DESC LIMIT 12""", (student['id'],))
    for followup in followups:
        try:
            followup['result'] = json.loads(followup.pop('result_json') or '{}')
        except (TypeError, json.JSONDecodeError):
            followup['result'] = {}
    records = db.query("""SELECT r.id,r.material_id,r.subject,r.activity_type,r.knowledge_point_id,r.score,r.detail,r.created_at,
        m.name material_name,kp.name knowledge_point_name
        FROM student_learning_records r JOIN learning_materials m ON m.id=r.material_id
        LEFT JOIN knowledge_points kp ON kp.id=r.knowledge_point_id
        WHERE r.student_id=? ORDER BY r.created_at DESC LIMIT 12""", (student['id'],))
    for record in records:
        try:
            detail = json.loads(record['detail'] or '{}')
        except json.JSONDecodeError:
            detail = {}
        record['pending'] = isinstance(detail, dict) and detail.get('status') == '待确认'
    latest_assessment = db.one("""SELECT a.id, a.completed_at, qs.name paper_name
        FROM student_assessments a
        JOIN student_assessment_questions aq ON aq.assessment_id=a.id
        JOIN material_questions q ON q.id=aq.question_id
        JOIN material_question_sets qs ON qs.id=q.set_id
        WHERE a.student_id=? AND a.status='completed' AND a.type IN ('initial','practice','adaptive')
        ORDER BY a.completed_at DESC, a.rowid DESC LIMIT 1""", (student['id'],))
    with closing(db.connect()) as conn:
        plan = daily_plan(conn, student['id'], utcnow())
    return {'student_id': student['id'], 'grade': student['grade'], 'first_assessment_required': bool(pending_material_ids),
            'pending_material_ids': pending_material_ids, 'units': units, 'records': records,
            'followups': followups, 'daily_plan': plan, 'latest_assessment': latest_assessment}


@router.get('/student/daily-plan')
def student_daily_plan(session: TokenPayload = Depends(require_student_auth)):
    student_id = _student_learning_context(session)['student']['id']
    with closing(db.connect()) as conn:
        return daily_plan(conn, student_id, utcnow())


@router.post('/student/daily-plan/{material_id}/{point_id}/start')
async def start_daily_task(material_id: str, point_id: str, session: TokenPayload = Depends(require_student_auth)):
    student_id = _student_learning_context(session)['student']['id']
    now = utcnow()
    with db.transaction() as conn:
        # The full follow-up list also offers retry for failed tasks beyond today's shortlist.
        tasks = daily_plan(conn, student_id, now, include_all=True)['tasks']
        task = next((t for t in tasks if t['material_id'] == material_id and t['knowledge_point_id'] == point_id), None)
        if not task:
            raise HTTPException(409, '学习计划已更新，请返回首页查看今日任务')
        if task['status'] in ('ready', 'pending', 'completed'):
            return {'id': task['task_id']}
        if task['status'] == 'failed':
            task_id = task['task_id']
            assessment_id = conn.execute("SELECT assessment_id FROM student_knowledge_followups WHERE id=?", (task_id,)).fetchone()[0]
            conn.execute("UPDATE student_knowledge_followups SET status='pending' WHERE id=?", (task_id,))
        else:
            assessment = conn.execute("""SELECT a.id FROM student_assessments a, json_each(a.material_ids) material
                WHERE a.student_id=? AND a.status='completed' AND material.value=?
                ORDER BY a.completed_at DESC LIMIT 1""", (student_id, material_id)).fetchone()
            if not assessment:
                raise HTTPException(409, '请先完成教材测评')
            assessment_id = assessment['id']
            task_id = new_id('followup')
            detail = {'kind': task['kind'], 'interval': task['interval']}
            conn.execute("""INSERT INTO student_knowledge_followups
                (id,student_id,material_id,knowledge_point_id,assessment_id,result_json,created_at)
                VALUES (?,?,?,?,?,?,?)""", (task_id, student_id, material_id, point_id, assessment_id, json.dumps(detail), now))
    _spawn(_run_followup_generation(task_id, student_id, material_id, assessment_id, point_id))
    return {'id': task_id}

def _eligible_paper_context(session: TokenPayload):
    context = _student_learning_context(session)
    grade = _normalized_grade(context['student']['grade'])
    context['materials'] = [m for m in context['materials'] if not m['grade'] or _normalized_grade(m['grade']) == grade]
    return context


@router.get('/student/papers')
def student_papers(session: TokenPayload = Depends(require_student_auth)):
    context = _eligible_paper_context(session)
    student_id = context['student']['id']
    completed = _completed_initial_material_ids(student_id)
    papers = []
    for material in context['materials']:
        rows = db.query("""SELECT id,name,question_count,version FROM material_question_sets
            WHERE id=(SELECT id FROM material_question_sets WHERE material_id=? AND status='published'
                AND generated_by NOT IN ('system','system_followup') AND question_count>0 ORDER BY version DESC LIMIT 1)""", (material['id'],))
        for row in rows:
            assessment = db.one("""SELECT a.id,a.status,a.score,a.completed_at FROM student_assessments a
                JOIN student_assessment_questions aq ON aq.assessment_id=a.id
                JOIN material_questions q ON q.id=aq.question_id
                WHERE a.student_id=? AND a.type<>'adaptive' AND q.set_id=?
                ORDER BY CASE WHEN a.status='in_progress' THEN 0 ELSE 1 END,a.created_at DESC LIMIT 1""", (student_id,row['id']))
            row.update(material_id=material['id'],material_name=material['name'],subject=material['subject'],grade=material['grade'],term=material['term'],learning_stage=material.get('learning_stage','unknown'),initial_required=material['id'] not in completed,assessment=assessment)
            row['adaptive_active'] = bool(db.one("""SELECT id FROM student_assessments
                WHERE student_id=? AND type='adaptive' AND status='in_progress'
                AND json_extract(answers_json,'$.set_id')=?""", (student_id, row['id'])))
            row['adaptive_limit'] = min(adaptive.MAX_ITEMS, row['question_count'])
            papers.append(row)
    return papers


def _start_student_paper(context: dict, set_id: str):
    student_id = context['student']['id']
    materials = {m['id']:m for m in context['materials']}
    paper = db.one("SELECT * FROM material_question_sets WHERE id=? AND status='published' AND generated_by NOT IN ('system','system_followup')", (set_id,))
    if not paper or paper['material_id'] not in materials:
        raise HTTPException(404, '试卷尚未发布或不属于你的当前教材')
    material = materials[paper['material_id']]
    learning_stage = str(material.get('learning_stage') or 'unknown')
    _ensure_progress_rows(student_id, [material])
    kind = 'practice' if material['id'] in _completed_initial_material_ids(student_id) else 'initial'
    with db.transaction() as conn:
        existing = conn.execute("""SELECT a.id,a.type FROM student_assessments a
            JOIN student_assessment_questions aq ON aq.assessment_id=a.id
            JOIN material_questions q ON q.id=aq.question_id
            WHERE a.student_id=? AND a.type<>'adaptive' AND a.status='in_progress' AND q.set_id=? LIMIT 1""", (student_id,set_id)).fetchone()
        if existing:
            assessment_id, kind = existing['id'], existing['type']
            questions = conn.execute("SELECT q.* FROM material_questions q JOIN student_assessment_questions aq ON aq.question_id=q.id WHERE aq.assessment_id=? ORDER BY q.order_index", (assessment_id,)).fetchall()
        else:
            questions = conn.execute('SELECT * FROM material_questions WHERE set_id=? ORDER BY order_index',(set_id,)).fetchall()
            if not questions:
                raise HTTPException(409,'该试卷暂无题目，请联系校区管理员')
            assessment_id = new_id('assessment')
            conn.execute('INSERT INTO student_assessments (id,student_id,type,status,material_ids,total,learning_stage,created_at) VALUES (?,?,?,?,?,?,?,?)', (assessment_id,student_id,kind,'in_progress',json.dumps([material['id']],ensure_ascii=False),len(questions),learning_stage,utcnow()))
            conn.executemany('INSERT INTO student_assessment_questions (id,assessment_id,question_id) VALUES (?,?,?)',[(new_id('assessment_question'),assessment_id,q['id']) for q in questions])
    output_questions = []
    for q in questions:
        links = db.query("""SELECT qkp.knowledge_point_id,kp.name
            FROM material_question_knowledge_points qkp JOIN knowledge_points kp ON kp.id=qkp.knowledge_point_id
            WHERE qkp.question_id=? ORDER BY qkp.weight DESC,kp.name""", (q['id'],))
        if not links:
            links = [{'knowledge_point_id': q['knowledge_point_id'], 'name': db.one("SELECT name FROM knowledge_points WHERE id=?", (q['knowledge_point_id'],))['name']}]
        output_questions.append({'question_id':q['id'],'knowledge_point_id':q['knowledge_point_id'],'knowledge_point_ids':[str(item['knowledge_point_id']) for item in links],'knowledge_points':[dict(item) for item in links],'subject':material['subject'] or '综合学习','material_name':material['name'],'type':q['question_type'],'difficulty':q['difficulty'],'stem':q['stem'],'options':json.loads(q['options_json'] or '[]'),'order':q['order_index']})
    return {'id':assessment_id,'type':kind,'paper_name':paper['name'],'material_ids':[material['id']],'material_name':material['name'],'questions':output_questions}


@router.post('/student/papers/{set_id}/adaptive')
def start_adaptive_paper(set_id: str, session: TokenPayload = Depends(require_student_auth)):
    context = _eligible_paper_context(session)
    paper = db.one("""SELECT material_id FROM material_question_sets WHERE id=? AND status='published'
        AND generated_by NOT IN ('system','system_followup')""", (set_id,))
    material = next((m for m in context['materials'] if paper and m['id'] == paper['material_id']), None)
    if not material:
        raise HTTPException(404, '试卷尚未发布或不属于你的当前教材')
    student_id = context['student']['id']
    _ensure_progress_rows(student_id, [material])
    with db.transaction() as conn:
        return adaptive.start(conn, student_id, material, set_id, utcnow())


@router.post('/student/papers/{set_id}/start')
def start_student_paper(set_id: str, session: TokenPayload = Depends(require_student_auth)):
    return _start_student_paper(_eligible_paper_context(session),set_id)


@router.post("/student/assessments/initial/start")
def start_initial_assessment(session: TokenPayload = Depends(require_student_auth)):
    context = _eligible_paper_context(session)
    materials = _pending_materials(context['student']['id'],context['materials'])
    if not materials:
        raise HTTPException(409,'请在试卷中心选择当前教材的试卷')
    selected = materials[0]
    existing = db.one("""SELECT q.set_id FROM student_assessments a
        JOIN student_assessment_questions aq ON aq.assessment_id=a.id JOIN material_questions q ON q.id=aq.question_id
        JOIN material_question_sets qs ON qs.id=q.set_id
        WHERE a.student_id=? AND a.type='initial' AND a.status='in_progress' AND q.material_id=? AND qs.status='published' LIMIT 1""", (context['student']['id'],selected['id']))
    paper = db.one("SELECT id FROM material_question_sets WHERE material_id=? AND generated_by NOT IN ('system','system_followup') AND status='published' AND question_count>0 ORDER BY version DESC LIMIT 1",(selected['id'],))
    if not paper:
        raise HTTPException(409,f"教材“{selected['name']}”正在准备测评试卷，请联系校区管理员")
    return _start_student_paper(context,existing['set_id'] if existing else paper['id'])


@router.post('/student/assessments/{assessment_id}/attachments')
async def upload_student_assessment_attachment(
    assessment_id: str,
    file: UploadFile = File(...),
    question_id: str = Form(''),
    session: TokenPayload = Depends(require_student_auth),
):
    """Store handwritten work for one question or for the whole paper.

    The file is private and only read again during grading for this student's
    assessment. It is never exposed as a public static URL.
    """
    student = db.one("SELECT id FROM student_accounts WHERE auth_user_id=? AND status='active'", (session.user_id,))
    assessment = db.one("SELECT id,type,answers_json FROM student_assessments WHERE id=? AND student_id=? AND status='in_progress'", (assessment_id, student['id'] if student else ''))
    if not assessment:
        raise HTTPException(404, '测评不存在或已经提交')
    if assessment['type'] == 'adaptive' and question_id != json.loads(assessment['answers_json'])['current']:
        raise HTTPException(409, '请只上传当前题目的解题过程')
    if question_id and not db.one("""SELECT 1 FROM student_assessment_questions WHERE assessment_id=? AND question_id=?""", (assessment_id, question_id)):
        raise HTTPException(400, '上传题目不属于当前试卷')
    content_type = str(file.content_type or '').lower()
    allowed = {'image/jpeg', 'image/png', 'image/webp', 'application/pdf'}
    if content_type not in allowed:
        raise HTTPException(400, '只支持 JPG、PNG、WEBP 图片或 PDF 文件')
    try:
        data = await file.read()
    except Exception as exc:
        logger.exception("教材文件读取失败: %s", file.filename)
        raise HTTPException(400, f"教材文件读取失败：{str(exc)[:240]}") from exc
    if not data:
        raise HTTPException(400, '上传文件为空')
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(413, '单个上传文件不能超过 15MB')
    safe_name = re.sub(r'[^0-9A-Za-z_.-]', '_', file.filename or 'handwritten-work')[:120]
    stored = db.path.parent / 'assessment_uploads' / f"{assessment_id}_{new_id('work')}_{safe_name}"
    stored.parent.mkdir(parents=True, exist_ok=True)
    try:
        stored.write_bytes(data)
    except OSError as exc:
        logger.exception("测评附件保存失败: %s", file.filename)
        raise HTTPException(500, f"教材文件保存失败：{str(exc)[:240]}") from exc
    attachment_id = new_id('assessment_attachment')
    with db.transaction() as conn:
        conn.execute("INSERT INTO student_assessment_attachments (id,assessment_id,student_id,question_id,filename,mime_type,stored_path,created_at) VALUES (?,?,?,?,?,?,?,?)", (attachment_id, assessment_id, student['id'], question_id.strip(), file.filename or safe_name, content_type, str(stored), utcnow()))
    return {'ok': True, 'id': attachment_id, 'question_id': question_id, 'filename': file.filename or safe_name, 'message': '手写答案已上传'}


@router.post('/student/followups/{followup_id}/attachments')
async def upload_student_followup_attachment(
    followup_id: str,
    file: UploadFile = File(...),
    question_id: str = Form(''),
    session: TokenPayload = Depends(require_student_auth),
):
    student = db.one("SELECT id FROM student_accounts WHERE auth_user_id=? AND status='active'", (session.user_id,))
    followup = db.one("SELECT id,student_id,status,question_ids_json FROM student_knowledge_followups WHERE id=? AND student_id=?", (followup_id, student['id'] if student else ''))
    if not followup:
        raise HTTPException(404, '追踪任务不存在')
    if followup['status'] != 'ready':
        raise HTTPException(409, '追踪题还没有准备好，或已经完成')
    try:
        question_ids = json.loads(followup['question_ids_json'] or '[]')
    except (TypeError, json.JSONDecodeError):
        question_ids = []
    if question_id and question_id not in {str(item) for item in question_ids}:
        raise HTTPException(400, '上传题目不属于当前追踪任务')
    content_type = str(file.content_type or '').lower()
    allowed = {'image/jpeg', 'image/png', 'image/webp', 'application/pdf'}
    if content_type not in allowed:
        raise HTTPException(400, '只支持 JPG、PNG、WEBP 图片或 PDF 文件')
    data = await file.read()
    if not data:
        raise HTTPException(400, '上传文件为空')
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(413, '单个上传文件不能超过 15MB')
    safe_name = re.sub(r'[^0-9A-Za-z_.-]', '_', file.filename or 'followup-work')[:120]
    stored = db.path.parent / 'followup_uploads' / f"{followup_id}_{new_id('work')}_{safe_name}"
    stored.parent.mkdir(parents=True, exist_ok=True)
    stored.write_bytes(data)
    attachment_id = new_id('followup_attachment')
    with db.transaction() as conn:
        conn.execute("INSERT INTO student_followup_attachments (id,followup_id,student_id,question_id,filename,mime_type,stored_path,created_at) VALUES (?,?,?,?,?,?,?,?)", (attachment_id, followup_id, student['id'], question_id.strip(), file.filename or safe_name, content_type, str(stored), utcnow()))
    return {'ok': True, 'id': attachment_id, 'question_id': question_id, 'filename': file.filename or safe_name, 'message': '手写答案已上传'}


@router.post("/student/assessments/{assessment_id}/submit-legacy")
def submit_assessment(assessment_id: str, body: AssessmentSubmit, session: TokenPayload = Depends(require_student_auth)):
    context = _student_learning_context(session); student = context['student']
    assessment = db.one("SELECT * FROM student_assessments WHERE id=? AND student_id=? AND status='in_progress'", (assessment_id, student['id']))
    if not assessment: raise HTTPException(404, "测评不存在或已提交")
    if assessment['type'] == 'adaptive':
        raise HTTPException(409, '请逐题提交自适应测评')
    levels = {'unknown': 0, 'familiar': 60, 'mastered': 100}; now = utcnow(); answers = [answer.model_dump() for answer in body.answers]
    try:
        assessment_material_ids = [str(value) for value in json.loads(assessment['material_ids'] or '[]')]
    except (TypeError, json.JSONDecodeError):
        assessment_material_ids = []
    if len(body.answers) != int(assessment['total']):
        raise HTTPException(400, "请完成全部知识点测评")
    valid_rows = db.query("SELECT material_id,knowledge_point_id FROM material_knowledge_points WHERE material_id IN (" + ','.join('?' for _ in assessment_material_ids) + ")", tuple(assessment_material_ids)) if assessment_material_ids else []
    valid_pairs = {(str(row['material_id']), str(row['knowledge_point_id'])) for row in valid_rows}
    normalized_answers: list[tuple[AssessmentAnswer, str]] = []
    seen: set[tuple[str, str]] = set()
    for answer in body.answers:
        material_id = answer.material_id.strip()
        if not material_id:
            matches = [candidate for candidate, point_id in valid_pairs if point_id == answer.knowledge_point_id]
            material_id = matches[0] if len(matches) == 1 else ""
        pair = (material_id, answer.knowledge_point_id)
        if pair not in valid_pairs or pair in seen:
            raise HTTPException(400, "测评知识点与教材不匹配，请刷新后重试")
        seen.add(pair)
        normalized_answers.append((answer, material_id))
    with db.transaction() as conn:
        for answer, material_id in normalized_answers:
            row = conn.execute("""SELECT sm.id,sm.material_id,sm.attempts,sm.correct_attempts,m.subject
                FROM student_knowledge_mastery sm JOIN learning_materials m ON m.id=sm.material_id
                WHERE sm.student_id=? AND sm.material_id=? AND sm.knowledge_point_id=?""", (student['id'], material_id, answer.knowledge_point_id)).fetchone()
            if not row: continue
            level = levels[answer.level]; attempts = int(row['attempts']) + 1; correct = int(row['correct_attempts']) + (1 if level >= 60 else 0)
            conn.execute("UPDATE student_knowledge_mastery SET mastery=?,attempts=?,correct_attempts=?,status=?,last_tested_at=?,updated_at=? WHERE id=?", (level, attempts, correct, '未掌握' if level < 60 else ('基本掌握' if level < 100 else '已掌握'), now, now, row['id']))
            conn.execute("INSERT INTO student_learning_records VALUES (?,?,?,?,?,?,?, ?,?)", (new_id('learning_record'), student['id'], row['material_id'], row['subject'] or '综合学习', 'initial_assessment', answer.knowledge_point_id, level, json.dumps({'level': answer.level, 'assessment_id': assessment_id}, ensure_ascii=False), now))
        total = max(1, len(body.answers)); score = round(sum(levels[a.level] for a in body.answers) / total)
        conn.execute("UPDATE student_assessments SET status='completed',score=?,answers_json=?,completed_at=? WHERE id=?", (score, json.dumps(answers, ensure_ascii=False), now, assessment_id))
        for material in context['materials']:
            if material['id'] not in assessment_material_ids:
                continue
            _refresh_progress(conn, student['id'], material['id'], now)
    return {'ok': True, 'score': score, 'message': '首次知识测评已完成，学习计划已生成'}


@router.post("/student/assessments/{assessment_id}/submit")
async def submit_question_assessment(assessment_id: str, body: AssessmentSubmit, session: TokenPayload = Depends(require_student_auth)):
    context = _eligible_paper_context(session)
    student = context['student']
    assessment = db.one("SELECT * FROM student_assessments WHERE id=? AND student_id=? AND status='in_progress'", (assessment_id, student['id']))
    if not assessment:
        raise HTTPException(404, "测评不存在或已提交")
    material_id = json.loads(assessment['material_ids'])[0]
    material = next((m for m in context['materials'] if m['id'] == material_id), None)
    if not material:
        raise HTTPException(409, '请重新选择当前年级的教材')
    adaptive_mode = assessment['type'] == 'adaptive'
    state = json.loads(assessment['answers_json']) if adaptive_mode else {}
    questions = db.query("""SELECT saq.question_id,q.id,q.material_id,q.knowledge_point_id,q.answer,q.question_type,q.difficulty,q.stem,q.options_json
        FROM student_assessment_questions saq JOIN material_questions q ON q.id=saq.question_id
        JOIN material_question_sets qs ON qs.id=q.set_id
        WHERE saq.assessment_id=? AND q.material_id=? AND qs.status='published' ORDER BY saq.rowid""",
        (assessment_id, material_id))
    by_id = {str(row['question_id']): row for row in questions}
    question_point_links: dict[str, list[dict[str, Any]]] = {}
    for question in questions:
        links = db.query("""SELECT qkp.knowledge_point_id,kp.name,qkp.weight
            FROM material_question_knowledge_points qkp JOIN knowledge_points kp ON kp.id=qkp.knowledge_point_id
            WHERE qkp.question_id=? ORDER BY qkp.weight DESC,kp.name""", (question['question_id'],))
        question_point_links[str(question['question_id'])] = links or [{"knowledge_point_id": question["knowledge_point_id"], "name": "", "weight": 1.0}]
    if adaptive_mode:
        if [a.question_id for a in body.answers] != [state['current']] or state['current'] not in by_id:
            raise HTTPException(409, '题目已更新，请刷新后继续作答')
        if not body.answers[0].answer.strip() and not db.one(
            'SELECT 1 FROM student_assessment_attachments WHERE assessment_id=? AND question_id=?',
            (assessment_id, state['current']),
        ):
            raise HTTPException(400, '请作答或上传本题解题过程')
    elif not by_id or len(body.answers) != int(assessment['total']) or set(by_id) != {str(answer.question_id) for answer in body.answers}:
        raise HTTPException(400, "请完成全部题目后再提交")
    answer_map = {str(answer.question_id): str(answer.answer or "") for answer in body.answers}
    ai_grades, grading_source, grading_summary = await _ai_grade_assessment(
        material,
        [
            {
                **dict(question),
                "question_id": str(question["question_id"]),
                "knowledge_point_name": db.one("SELECT name FROM knowledge_points WHERE id=?", (question["knowledge_point_id"],))["name"] if db.one("SELECT name FROM knowledge_points WHERE id=?", (question["knowledge_point_id"],)) else "",
                "knowledge_point_ids": [str(item["knowledge_point_id"]) for item in question_point_links[str(question["question_id"])]],
                "knowledge_points": question_point_links[str(question["question_id"])],
            }
            for question in questions if question["question_id"] in answer_map
        ],
        answer_map,
        str(assessment.get('learning_stage') or 'unknown'),
        assessment_id,
    )
    now = utcnow()
    results: dict[str, list[dict]] = {}
    history = state.get('history', [])
    answer_results: list[dict[str, Any]] = []
    with db.transaction() as conn:
        if not conn.execute("""SELECT 1 FROM student_assessments WHERE id=? AND status='in_progress'
                AND answers_json=?""", (assessment_id, assessment['answers_json'])).fetchone():
            raise HTTPException(409, '试卷已提交，请刷新学习计划')
        for answer in body.answers:
            question = by_id[answer.question_id]
            fallback_correct = _answer_correct(str(question['question_type']), question['answer'], answer.answer)
            grade = ai_grades.get(str(answer.question_id), {})
            verdict = str(grade.get("verdict") or ("correct" if fallback_correct else "incorrect"))
            confidence = float(grade.get("confidence", 1.0 if _question_type(question['question_type']) in {"choice", "multiple_choice", "判断", "填空"} else 0.35))
            grade_score = int(grade.get("score", 100 if fallback_correct else 0))
            point_score = int(grade.get("knowledge_point_score", grade_score))
            if not grade and (not answer.answer.strip() or _question_type(question["question_type"]) in {"简答", "written"}):
                verdict, confidence, grade_score, point_score = "uncertain", 0.35, 50, 50
            if _needs_confirmation(verdict, confidence):
                verdict = 'uncertain'
            is_correct = None if verdict == 'uncertain' else int(verdict == 'correct')
            point_scores = {}
            for item in grade.get("knowledge_point_scores") or []:
                if isinstance(item, dict) and item.get("knowledge_point_id"):
                    try:
                        point_scores[str(item["knowledge_point_id"])] = (
                            max(0, min(100, int(item["score"]))),
                            max(0.0, min(confidence, float(item.get("confidence", confidence)))),
                        )
                    except (KeyError, TypeError, ValueError, OverflowError):
                        continue
            linked_points = question_point_links.get(str(answer.question_id)) or [{"knowledge_point_id": question["knowledge_point_id"], "weight": 1.0}]
            observations = {}
            for linked in linked_points:
                point_id = str(linked["knowledge_point_id"])
                linked_score, linked_confidence = point_scores.get(point_id, (point_score, confidence))
                shared = len(linked_points) > 1 and point_id not in point_scores
                if _needs_confirmation(verdict, linked_confidence) or (shared and verdict != 'correct'):
                    point_verdict = 'uncertain'
                elif len(linked_points) > 1 and not shared:
                    point_verdict = 'correct' if linked_score >= 80 else 'incorrect'
                else:
                    point_verdict = verdict
                observations[point_id] = observation(question, point_verdict, linked_score, linked_confidence,
                                                     str(grade.get('feedback') or ''), shared=shared)
            conn.execute("UPDATE student_assessment_questions SET student_answer=?,is_correct=?,answered_at=? WHERE assessment_id=? AND question_id=?", (answer.answer, is_correct, now, assessment_id, answer.question_id))
            answer_results.append({
                "question_id": answer.question_id,
                "answer": answer.answer,
                "score": grade_score,
                "knowledge_point_ids": [str(item["knowledge_point_id"]) for item in question_point_links.get(str(answer.question_id), [])],
                "verdict": verdict,
                "confidence": confidence,
                "feedback": str(grade.get("feedback") or "")[:800],
                "likely_reason": str(grade.get("likely_reason") or grade.get("possible_reasoning") or "")[:800] if verdict == "incorrect" else "",
                "misconception": str(grade.get("misconception") or grade.get("likely_misconception") or "")[:800] if verdict == "incorrect" else "",
                "correction_guidance": str(grade.get("correction_guidance") or grade.get("guided_correction") or "")[:1000] if verdict == "incorrect" else "",
                "guiding_question": str(grade.get("guiding_question") or "")[:500] if verdict == "incorrect" else "",
            })
            focus = [p for p, obs in observations.items() if obs['verdict'] != 'correct']
            outcome = verdict
            if focus:
                outcome = 'incorrect' if any(observations[p]['verdict'] == 'incorrect' for p in focus) else 'uncertain'
            history.append({'id': answer.question_id, 'outcome': outcome, 'focus': focus or list(observations),
                            'result': answer_results[-1], 'observations': observations, 'source': grading_source})
        if adaptive_mode:
            items, points = adaptive.pool(conn, student['id'], state['set_id'], material_id)
            if any(h['id'] not in items for h in history):
                raise HTTPException(409, '试卷内容已更新，请返回试卷中心')
            if len(history) < state['limit']:
                selected = adaptive.select_item(conn, items, points, history, assessment['learning_stage'])
                if selected:
                    return adaptive.issue(conn, assessment_id, material, items, state, selected)
            grading_source = '、'.join(dict.fromkeys(h['source'] for h in history))
        answer_results = [h['result'] for h in history]
        for entry in history:
            for point_id, obs in entry['observations'].items():
                results.setdefault(point_id, []).append(obs)
        point_results = []
        for point_id, scores in results.items():
            activity = 'paper_practice' if assessment['type'] == 'practice' else 'initial_assessment'
            point = _record_point(conn, student['id'], material_id, point_id, scores, activity, now,
                                  {'assessment_id': assessment_id, 'grading_source': grading_source})
            point_results.append(point)
            conn.execute("""UPDATE student_knowledge_followups SET status='superseded'
                WHERE student_id=? AND material_id=? AND knowledge_point_id=?
                AND status IN ('pending','ready','failed') AND assessment_id<>?""",
                (student['id'], material_id, point_id, assessment_id))
            if point['status'] in ('未掌握', '待确认'):
                reason = ('这次作答信息不足，换一道只考这个知识点的题再确认。' if point['status'] == '待确认'
                          else '用新题检查同一步骤，再判断是否需要检查前置知识。')
                conn.execute("""INSERT INTO student_knowledge_followups
                    (id,student_id,material_id,knowledge_point_id,assessment_id,result_json,created_at)
                    VALUES (?,?,?,?,?,?,?)""", (new_id('followup'), student['id'], material_id, point_id,
                    assessment_id, json.dumps({'reason': reason, 'kind': 'practice'}, ensure_ascii=False), now))
        weights = [_question_weight(by_id[h['id']]['difficulty']) for h in history]
        score = round(sum(a['score'] * w for a, w in zip(answer_results, weights)) / sum(weights))
        if adaptive_mode:
            grading_summary = f'本轮作答 {len(history)} 道题，涉及 {len(results)} 个知识点。未测到的内容会分批安排补测。'
        payload = {'answers': answer_results, 'grading_source': grading_source, 'summary': grading_summary,
                   'point_results': point_results, 'uncertain_points': [p['id'] for p in point_results if p['status'] == '待确认']}
        conn.execute("""UPDATE student_assessments SET status='completed',score=?,total=?,answers_json=?,completed_at=?
            WHERE id=?""", (score, len(history), json.dumps(payload, ensure_ascii=False), now, assessment_id))
        _refresh_progress(conn, student['id'], material_id, now)
    followups = db.query("""SELECT id,knowledge_point_id FROM student_knowledge_followups
        WHERE assessment_id=? AND student_id=? AND status='pending' """, (assessment_id, student['id']))
    for task in followups:
        _spawn(_run_followup_generation(task['id'], student['id'], material_id, assessment_id, task['knowledge_point_id']))
    if adaptive_mode:
        payload['questions'] = [dict(_followup_question_view(q, material), order=i) for i, q in enumerate(questions)]
    return {'ok': True, 'score': score, **payload, 'followup_count': len(followups),
            'message': '测评完成，已安排追踪题。' if followups else '测评完成，学习计划已更新。'}


@router.get("/student/assessments/{assessment_id}/report")
def student_assessment_report(assessment_id: str, session: TokenPayload = Depends(require_student_auth)):
    student = db.one("SELECT id FROM student_accounts WHERE auth_user_id=? AND status='active'", (session.user_id,))
    assessment = db.one("SELECT id,score,answers_json,status,completed_at FROM student_assessments WHERE id=? AND student_id=?", (assessment_id, student['id'] if student else ''))
    if not assessment:
        raise HTTPException(404, "测评报告不存在")
    if assessment['status'] != 'completed':
        raise HTTPException(409, '测评尚未完成，暂时没有报告')
    questions = db.query("""SELECT q.id question_id, q.question_type type, q.stem, qs.name paper_name
        FROM student_assessment_questions aq JOIN material_questions q ON q.id=aq.question_id
        JOIN material_question_sets qs ON qs.id=q.set_id
        WHERE aq.assessment_id=? ORDER BY aq.rowid""", (assessment_id,))
    try:
        payload = json.loads(assessment['answers_json'] or '{}')
    except (TypeError, json.JSONDecodeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    followups = db.query("SELECT f.id,f.status,f.result_json,kp.name knowledge_point_name FROM student_knowledge_followups f JOIN knowledge_points kp ON kp.id=f.knowledge_point_id WHERE f.assessment_id=? AND f.student_id=? ORDER BY f.created_at", (assessment_id, student['id']))
    for item in followups:
        try:
            item['result'] = json.loads(item.pop('result_json') or '{}')
        except (TypeError, json.JSONDecodeError):
            item['result'] = {}
    return {"id": assessment['id'], "status": assessment['status'], "score": assessment['score'], "completed_at": assessment['completed_at'], "grading_source": payload.get('grading_source', '系统判卷'), "summary": payload.get('summary', ''), "answers": payload.get('answers', []), "followups": followups,
            "questions": questions, "paper_name": questions[0]['paper_name'] if questions else '',
            "followup_count": sum(item['status'] in ('pending', 'ready', 'failed') for item in followups),
            "point_results": payload.get("point_results", []), "uncertain_points": payload.get("uncertain_points", [])}


def _stored_options(raw: str) -> list:
    try:
        options = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return []
    return options if isinstance(options, list) else []


def _followup_question_view(question: dict[str, Any], material: dict[str, Any]) -> dict[str, Any]:
    return {
        'question_id': str(question['id']),
        'knowledge_point_id': str(question['knowledge_point_id']),
        'knowledge_point_name': str(question.get('knowledge_point_name') or ''),
        'subject': material.get('subject') or '综合学习',
        'material_name': material.get('name') or '',
        'type': question.get('question_type') or '简答',
        'difficulty': question.get('difficulty') or '提高',
        'stem': question.get('stem') or '',
        'options': _stored_options(question.get('options_json') or '[]'),
    }


@router.get('/student/mistakes')
def student_mistakes(session: TokenPayload = Depends(require_student_auth)):
    student_id = _student_learning_context(session)['student']['id']
    # Rank only confirmed mistakes, but use all reliable attempts to detect later corrections.
    rows = db.query("""
        WITH attempts AS (
            SELECT aq.question_id, aq.student_answer AS answer, aq.is_correct AS correct,
                   a.completed_at, 'assessment' AS source
            FROM student_assessments a JOIN student_assessment_questions aq ON aq.assessment_id=a.id
            WHERE a.student_id=? AND a.status='completed' AND aq.is_correct IS NOT NULL
            UNION ALL
            SELECT json_extract(result_json,'$.question_id'), json_extract(result_json,'$.answer'),
                   json_extract(result_json,'$.verdict')='correct', completed_at, 'followup'
            FROM student_knowledge_followups WHERE student_id=? AND status='completed'
              AND json_valid(result_json) AND json_extract(result_json,'$.verdict') IN ('correct','incorrect')
        ), mistakes AS (
            SELECT *, count(*) OVER (PARTITION BY question_id) AS mistakes,
                   row_number() OVER (PARTITION BY question_id ORDER BY completed_at DESC) AS rank
            FROM attempts WHERE correct=0
        ), active AS (
            SELECT aq.question_id FROM student_assessments a JOIN student_assessment_questions aq ON aq.assessment_id=a.id
            WHERE a.student_id=? AND a.status='in_progress'
            UNION
            SELECT json_extract(question_ids_json,'$[0]') FROM student_knowledge_followups
            WHERE student_id=? AND status='ready' AND json_valid(question_ids_json)
        )
        SELECT w.question_id,w.answer,w.completed_at,w.source,w.mistakes,
               EXISTS(SELECT 1 FROM attempts t WHERE t.question_id=w.question_id AND t.correct=1
                      AND t.completed_at>w.completed_at) AS resolved,
               q.stem,q.options_json,q.question_type,q.answer AS reference_answer,q.explanation,
               kp.name AS point,m.subject,m.name AS material
        FROM mistakes w JOIN material_questions q ON q.id=w.question_id
        JOIN learning_materials m ON m.id=q.material_id JOIN knowledge_points kp ON kp.id=q.knowledge_point_id
        WHERE w.rank=1 AND NOT EXISTS(SELECT 1 FROM active WHERE active.question_id=w.question_id)
        ORDER BY w.completed_at DESC,w.question_id
    """, (student_id,) * 4)
    for row in rows:
        row['resolved'] = bool(row['resolved'])
        row['options'] = _stored_options(row.pop('options_json'))
    return rows


@router.get("/student/followups")
def student_followups(session: TokenPayload = Depends(require_student_auth)):
    student = db.one("SELECT id FROM student_accounts WHERE auth_user_id=? AND status='active'", (session.user_id,))
    if not student:
        raise HTTPException(403, "当前不是有效的学生账号")
    rows = db.query("""SELECT f.id,f.material_id,f.knowledge_point_id,f.assessment_id,f.status,
        f.question_ids_json,f.result_json,f.created_at,f.completed_at,
        m.name material_name,m.subject,m.grade,m.term,kp.name knowledge_point_name,kp.description AS lesson
        FROM student_knowledge_followups f
        JOIN learning_materials m ON m.id=f.material_id
        JOIN knowledge_points kp ON kp.id=f.knowledge_point_id
        WHERE f.student_id=? AND f.status IN ('pending','ready','failed','completed')
        AND (f.status='completed' OR (kp.status='published' AND m.status='published' AND EXISTS(
            SELECT 1 FROM student_materials sm WHERE sm.student_id=f.student_id
            AND sm.material_id=f.material_id AND sm.status='active')))
        ORDER BY CASE f.status WHEN 'ready' THEN 0 WHEN 'pending' THEN 1 ELSE 2 END, f.created_at DESC""", (student['id'],))
    output = []
    for row in rows:
        try:
            result = json.loads(row.pop('result_json') or '{}')
        except (TypeError, json.JSONDecodeError):
            result = {}
        try:
            question_ids = json.loads(row.pop('question_ids_json') or '[]')
        except (TypeError, json.JSONDecodeError):
            question_ids = []
        question = None
        if row['status'] == 'ready' and question_ids:
            question = db.one("""SELECT q.*,kp.name knowledge_point_name FROM material_questions q
                JOIN knowledge_points kp ON kp.id=q.knowledge_point_id WHERE q.id=?""", (str(question_ids[0]),))
        material = {'name': row['material_name'], 'subject': row['subject'], 'grade': row['grade'], 'term': row['term']}
        row['result'] = result
        row['question'] = _followup_question_view(question, material) if question else None
        output.append(row)
    return output


_LESSONS_IN_PROGRESS: set[str] = set()


@router.post('/student/followups/{followup_id}/lesson')
async def student_micro_lesson(followup_id: str, session: TokenPayload = Depends(require_student_auth)):
    task = db.one("""SELECT f.student_id,f.material_id,f.knowledge_point_id,f.result_json,f.status,
        s.campus_id,m.grade,m.subject,kp.name,kp.description
        FROM student_knowledge_followups f JOIN student_accounts s ON s.id=f.student_id
        JOIN student_materials sm ON sm.student_id=s.id AND sm.material_id=f.material_id
        JOIN learning_materials m ON m.id=f.material_id JOIN knowledge_points kp ON kp.id=f.knowledge_point_id
        WHERE f.id=? AND s.auth_user_id=? AND s.status='active' AND sm.status='active'
        AND m.status='published' AND kp.status='published' AND f.status IN ('ready','completed')""",
        (followup_id, session.user_id))
    if not task:
        raise HTTPException(404, '当前练习不可用，请返回今日学习')
    cached = json.loads(task['result_json']).get('micro_lesson')
    if cached:
        return cached
    if task['status'] != 'ready':
        raise HTTPException(409, '本次练习已结束，请查看题目解析')
    if followup_id in _LESSONS_IN_PROGRESS:
        raise HTTPException(409, '正在准备微课，请稍后再打开')
    previous = db.one("""SELECT r.score,r.detail,f.result_json,
        json_extract(CASE WHEN json_valid(r.detail) THEN r.detail ELSE '{}' END,'$.assessment_id') AS assessment_id
        FROM student_learning_records r
        LEFT JOIN student_knowledge_followups f ON f.student_id=r.student_id
        AND f.id=json_extract(CASE WHEN json_valid(r.detail) THEN r.detail ELSE '{}' END,'$.followup_id')
        WHERE r.student_id=? AND r.material_id=? AND r.knowledge_point_id=? AND json_valid(r.detail)
        ORDER BY r.created_at DESC,r.rowid DESC LIMIT 1""",
        (task['student_id'], task['material_id'], task['knowledge_point_id']))
    mistake = None
    if previous and previous['assessment_id'] and not previous['result_json']:
        mistake = db.one("""SELECT q.stem,q.options_json,aq.student_answer FROM student_assessment_questions aq
            JOIN student_assessments a ON a.id=aq.assessment_id JOIN material_questions q ON q.id=aq.question_id
            WHERE a.id=? AND a.student_id=? AND a.status='completed' AND aq.is_correct=0 AND q.material_id=?
            AND (q.knowledge_point_id=? OR EXISTS (SELECT 1 FROM material_question_knowledge_points link
                WHERE link.question_id=q.id AND link.knowledge_point_id=?)) ORDER BY q.order_index LIMIT 1""",
            (previous['assessment_id'], task['student_id'], task['material_id'], task['knowledge_point_id'], task['knowledge_point_id']))
    policy = get_model_policy(db)
    feature = 'personalized_teaching' if any(f['code'] == 'personalized_teaching' for f in policy['features']) else 'chat'
    model = policy['feature_models'].get(feature) or policy['default_model']
    if not model or model not in policy['enabled_models'] or model not in policy['priced_models']:
        raise HTTPException(503, '微课模型暂不可用，可以先独立练习')
    messages = lesson_messages(task, previous, mistake)
    limit = 1300
    estimated = sum(len(m['content'].encode()) for m in messages) + 64
    request_id = new_id('lesson')
    billing = CommercialService(db)
    try:
        billing.reserve(request_id, task['campus_id'], task['student_id'], '', model, feature, estimated, limit, student=True)
    except BillingError as exc:
        raise HTTPException(403, '微课暂不可用，请联系老师检查账户额度或模型配置') from exc
    _LESSONS_IN_PROGRESS.add(followup_id)
    try:
        response = await billing.call_newapi(model, messages, limit, 0.25)
        text = _response_text(response)
        lesson = MicroLesson.model_validate(_parse_json_payload(text))
        usage = response.get('usage') or {}
        inputs = int(usage.get('prompt_tokens') or usage.get('input_tokens') or 0)
        outputs = int(usage.get('completion_tokens') or usage.get('output_tokens') or 0)
        if inputs <= 0 or outputs <= 0:
            raise ValueError('missing usage')
        # Only charge if this request publishes the first lesson for a still-open task.
        with db.transaction() as conn:
            saved = conn.execute("""UPDATE student_knowledge_followups SET result_json=json_set(result_json,'$.micro_lesson',json(?))
                WHERE id=? AND student_id=? AND status='ready' AND json_extract(result_json,'$.micro_lesson') IS NULL""",
                (lesson.model_dump_json(), followup_id, task['student_id']))
            if not saved.rowcount:
                raise HTTPException(409, '练习已更新，请刷新页面')
            billing.settle(request_id, inputs, outputs, transaction=conn)
        return lesson.model_dump()
    except (asyncio.CancelledError, HTTPException):
        billing.fail(request_id, '微课请求取消或任务已更新')
        raise
    except Exception as exc:
        billing.fail(request_id, '微课生成失败')
        raise HTTPException(502, '微课暂时无法生成，可以先做练习或稍后重试') from exc
    finally:
        _LESSONS_IN_PROGRESS.discard(followup_id)


@router.post("/student/followups/{followup_id}/submit")
async def submit_student_followup(followup_id: str, body: AssessmentSubmit, session: TokenPayload = Depends(require_student_auth)):
    student = db.one("SELECT id FROM student_accounts WHERE auth_user_id=? AND status='active'", (session.user_id,))
    followup = db.one("""SELECT f.*,m.name material_name,m.subject,m.grade,m.term,COALESCE(a.learning_stage,'unknown') learning_stage
        FROM student_knowledge_followups f JOIN learning_materials m ON m.id=f.material_id
        JOIN student_assessments a ON a.id=f.assessment_id
        WHERE f.id=? AND f.student_id=?""", (followup_id, student['id'] if student else ''))
    if not followup:
        raise HTTPException(404, "追踪测评不存在")
    if followup['status'] != 'ready':
        raise HTTPException(409, "这道追踪题还没有准备好，或已经完成")
    try:
        question_ids = json.loads(followup['question_ids_json'] or '[]')
    except (TypeError, json.JSONDecodeError):
        question_ids = []
    if len(body.answers) != 1 or not question_ids or str(body.answers[0].question_id) != str(question_ids[0]):
        raise HTTPException(400, "请完成当前追踪题后再提交")
    question = db.one("""SELECT q.*,kp.name knowledge_point_name FROM material_questions q
        JOIN knowledge_points kp ON kp.id=q.knowledge_point_id WHERE q.id=?""", (str(question_ids[0]),))
    if not question:
        raise HTTPException(404, "追踪题不存在，请联系校区管理员")
    answer = body.answers[0]
    attachments = db.query("SELECT question_id,filename,mime_type,stored_path FROM student_followup_attachments WHERE followup_id=? AND student_id=? ORDER BY created_at", (followup_id, student['id']))
    if not str(answer.answer or '').strip() and not attachments:
        raise HTTPException(400, "请填写答案或上传手写解题照片")
    answer_map = {str(answer.question_id): str(answer.answer or '')}
    material = {
        'name': followup['material_name'], 'subject': followup['subject'],
        'grade': followup['grade'], 'term': followup['term'],
    }
    ai_grades, grading_source, grading_summary = await _ai_grade_assessment(
        material,
        [{**dict(question), 'question_id': str(question['id'])}],
        answer_map,
        str(followup.get('learning_stage') or 'unknown'),
        attachment_rows=attachments,
    )
    fallback_correct = _answer_correct(str(question['question_type']), question['answer'], answer.answer)
    grade = ai_grades.get(str(question['id']), {})
    verdict = str(grade.get('verdict') or ('correct' if fallback_correct else 'incorrect'))
    confidence = float(grade.get('confidence', 1.0 if _question_type(question['question_type']) in {'choice', 'multiple_choice', '判断', '填空'} else 0.35))
    score = int(grade.get('score', 100 if fallback_correct else 0))
    feedback = str(grade.get('feedback') or '')
    if not grade and (not answer.answer.strip() or _question_type(question['question_type']) in {'简答', 'written'}):
        verdict, confidence, score = 'uncertain', 0.35, 50
        feedback = '系统暂时无法可靠判断你的完整思路，建议结合解析再做一次。'
    if _needs_confirmation(verdict, confidence):
        verdict = 'uncertain'
        feedback = '这次作答还需要确认，请带上解题过程请老师核对。'
    score = max(0, min(100, score))
    point_id = str(question['knowledge_point_id'])
    now = utcnow()
    try:
        result_json = json.loads(followup['result_json'] or '{}')
    except (TypeError, json.JSONDecodeError):
        result_json = {}
    result_json.update({
        'explanation': question['explanation'], 'stem': question['stem'],
        'reference_answer': question['answer'],
        'question_id': str(question['id']), 'answer': answer.answer, 'score': score,
        'verdict': verdict, 'confidence': confidence, 'feedback': feedback,
        'likely_reason': str(grade.get('likely_reason') or grade.get('possible_reasoning') or '')[:800] if verdict == 'incorrect' else '',
        'misconception': str(grade.get('misconception') or grade.get('likely_misconception') or '')[:800] if verdict == 'incorrect' else '',
        'correction_guidance': str(grade.get('correction_guidance') or grade.get('guided_correction') or '')[:1000] if verdict == 'incorrect' else '',
        'guiding_question': str(grade.get('guiding_question') or '')[:500] if verdict == 'incorrect' else '',
        'grading_source': grading_source, 'summary': grading_summary,
    })
    next_prerequisite = None
    if verdict == 'uncertain':
        result_json['next_step'] = '请老师核对本题，或重新测评。'
    created_id = None
    with db.transaction() as conn:
        if not conn.execute("SELECT 1 FROM student_knowledge_followups WHERE id=? AND status='ready'", (followup_id,)).fetchone():
            raise HTTPException(409, '本题已提交，请刷新学习计划')
        guided = conn.execute("""SELECT json_extract(result_json,'$.micro_lesson') IS NOT NULL
            FROM student_knowledge_followups WHERE id=?""", (followup_id,)).fetchone()[0]
        guided = bool(guided) or body.viewed_lesson
        result_json['guided'] = guided
        visited = [*result_json.get('visited_points', []), point_id]
        if verdict == 'incorrect':
            next_prerequisite = _next_prerequisite(conn, student['id'], followup['material_id'], point_id, visited)
            result_json['next_step'] = (f"先检查前置知识：{next_prerequisite['name']}" if next_prerequisite
                                        else '继续巩固当前知识点')
        elif verdict == 'correct' and result_json.get('source_followup_id'):
            result_json['next_step'] = '这道基础题答对了，接下来可以回到原知识点尝试新题。'
        scores = [observation(question, verdict, score, confidence, feedback, guided=guided)]
        detail = {'score': score, 'verdict': verdict, 'confidence': confidence,
                  'kind': result_json.get('kind', 'practice'),
                  'assessment_id': followup['assessment_id'], 'followup_id': followup_id}
        point = _record_point(conn, student['id'], followup['material_id'], point_id, scores,
                              'followup_assessment', now, detail)
        if verdict != 'uncertain':
            result_json.update(mastery_after=point['mastery'], mastery_status=point['status'],
                               independent_correct=point['independent_correct'])
            if point['before'] is not None:
                result_json['mastery_before'] = point['before']
        _refresh_progress(conn, student['id'], followup['material_id'], now)
        conn.execute("UPDATE student_knowledge_followups SET status='completed',result_json=json_patch(result_json,?),completed_at=? WHERE id=?", (json.dumps(result_json, ensure_ascii=False), now, followup_id))
        if next_prerequisite:
            created_id = new_id('followup')
            probe = {'reason': f"先用一道基础题检查：{next_prerequisite['name']}。",
                     'kind': 'practice', 'source_followup_id': followup_id, 'visited_points': visited}
            conn.execute("""INSERT INTO student_knowledge_followups
                (id,student_id,material_id,knowledge_point_id,assessment_id,result_json,created_at)
                VALUES (?,?,?,?,?,?,?)""", (created_id, student['id'], followup['material_id'],
                next_prerequisite['id'], followup['assessment_id'], json.dumps(probe, ensure_ascii=False), now))
    if created_id:
        _spawn(_run_followup_generation(created_id, student['id'], followup['material_id'], followup['assessment_id'], next_prerequisite['id']))
    message = '追踪测评已完成，系统将先检查相关前置知识。' if next_prerequisite else '追踪测评已完成，系统已更新你的学习计划。'
    if verdict == 'uncertain':
        message = feedback
    return {'ok': True, 'score': score, 'verdict': verdict, 'confidence': confidence, 'grading_source': grading_source, 'summary': grading_summary, 'feedback': feedback, 'message': message}


@router.get("/student/learning-records")
def student_learning_records(limit: int = 100, session: TokenPayload = Depends(require_student_auth)):
    student = db.one("SELECT id FROM student_accounts WHERE auth_user_id=? AND status='active'", (session.user_id,))
    if not student:
        raise HTTPException(403, "当前不是有效的学生账号")
    return db.query("""SELECT r.id,r.material_id,r.subject,r.activity_type,r.knowledge_point_id,r.score,r.detail,r.created_at,
        m.name material_name,kp.name knowledge_point_name
        FROM student_learning_records r JOIN learning_materials m ON m.id=r.material_id
        LEFT JOIN knowledge_points kp ON kp.id=r.knowledge_point_id
        WHERE r.student_id=? ORDER BY r.created_at DESC LIMIT ?""", (student['id'], min(max(limit, 1), 500)))


@router.post("/client/login")
def client_login(body:LoginRequest):
    staff=db.one("""SELECT s.*,c.organization_id,c.name campus_name,c.status campus_status,o.name organization_name,o.status organization_status FROM staff_accounts s JOIN campuses c ON c.id=s.campus_id JOIN organizations o ON o.id=c.organization_id WHERE s.username=?""",(body.username.strip(),))
    if not staff or not verify_password(body.password,staff['password_hash']): raise HTTPException(401,"账号或密码错误")
    if staff['status']!='active' or staff['campus_status']!='active' or staff['organization_status']!='active': raise HTTPException(403,"账号、校区或机构已停用")
    now=utcnow()
    with db.transaction() as conn:
        device=conn.execute("SELECT * FROM devices WHERE device_code=?",(body.device_code,)).fetchone()
        if device and device['campus_id']!=staff['campus_id']: raise HTTPException(403,"该设备已绑定其他校区")
        if not device:
            count=conn.execute("SELECT COUNT(*) count FROM devices WHERE campus_id=? AND status='active'",(staff['campus_id'],)).fetchone()['count']
            limit=conn.execute("SELECT device_limit FROM campuses WHERE id=?",(staff['campus_id'],)).fetchone()['device_limit']
            if count>=limit: raise HTTPException(403,"校区设备数量已达上限")
            did=new_id('device'); conn.execute("INSERT INTO devices VALUES (?,?,?,?,?,?,?)",(did,staff['campus_id'],body.device_code,body.device_name or body.device_code,'active',now,now))
        else:
            if device['status']!='active': raise HTTPException(403,"设备已停用")
            did=device['id']; conn.execute("UPDATE devices SET last_seen_at=?,name=? WHERE id=?",(now,body.device_name or device['name'],did))
    token=create_session({"sub":staff['id'],"campus_id":staff['campus_id'],"organization_id":staff['organization_id'],"device_id":did,"role":staff['role'],"username":staff['username'],"display_name":staff['display_name']})
    return {"token":token,"user":{"id":staff['id'],"username":staff['username'],"display_name":staff['display_name'],"role":staff['role']},"campus":{"id":staff['campus_id'],"name":staff['campus_name']},"organization":{"id":staff['organization_id'],"name":staff['organization_name']}}


@router.get("/client/dashboard")
def client_dashboard(session:dict[str,Any]=Depends(require_client)):
    row=db.one("""SELECT c.*,o.name organization_name,w.balance,w.frozen FROM campuses c JOIN organizations o ON o.id=c.organization_id JOIN wallets w ON w.organization_id=o.id WHERE c.id=?""",(session['campus_id'],))
    if not row: raise HTTPException(404,"校区不存在")
    today=datetime.now(UTC).strftime('%Y-%m-%d')+'%'
    usage=db.one("SELECT COUNT(*) requests,COALESCE(SUM(actual_points),0) points FROM ai_requests WHERE campus_id=? AND status='success' AND created_at LIKE ?",(session['campus_id'],today))
    return {"organization_id":session['organization_id'],"campus_id":session['campus_id'],"organization":row['organization_name'],"campus":row['name'],"balance":row['balance'],"frozen":row['frozen'],"available":row['balance']-row['frozen'],"monthly_budget":row['monthly_budget'],"monthly_used":row['monthly_used'],"today":usage,"user":{"display_name":session['display_name'],"role":session['role']}}


@router.get("/client/ledger")
def client_ledger(limit:int=100,session:dict[str,Any]=Depends(require_client)):
    return db.query("SELECT l.* FROM wallet_ledger l JOIN wallets w ON w.id=l.wallet_id WHERE w.organization_id=? ORDER BY l.created_at DESC LIMIT ?",(session['organization_id'],min(limit,500)))


@router.get("/client/catalog")
def client_catalog(_:dict[str,Any]=Depends(require_client)):
    version=db.one("SELECT * FROM pricing_versions WHERE status='active' ORDER BY effective_at DESC LIMIT 1")
    policy=get_model_policy(db)
    features=db.query("SELECT code,name,multiplier,fixed_points,minimum_points FROM feature_prices WHERE pricing_version_id=? ORDER BY name",(version['id'],)) if version else []
    for feature in features:
        feature['model']=policy['feature_models'].get(feature['code']) or policy['default_model']
        feature['available']=bool(feature['model'] and feature['model'] in policy['enabled_models'] and feature['model'] in policy['priced_models'])
    return {"version":version,"models":[{"model":model} for model in policy['enabled_models']],"default_model":policy['default_model'],"features":features,"ai_feature_limits":db.query("SELECT * FROM ai_feature_limits WHERE enabled=1 ORDER BY name")}


@router.post("/client/ai/chat")
async def client_ai_chat(body:AIChatRequest,session:dict[str,Any]=Depends(require_client)):
    if not body.messages or len(body.messages)>200: raise HTTPException(400,"消息数量不合法")
    estimated_input=max(1,sum(len(str(m.get('content',''))) for m in body.messages)//3)
    policy=get_model_policy(db)
    assigned_model=policy['feature_models'].get(body.feature_code) or policy['default_model']
    if not assigned_model or assigned_model not in policy['enabled_models']:
        raise HTTPException(403,"管理员尚未给该功能指定可用模型")
    try:
        reserved=service.reserve(body.request_id,session['campus_id'],session['sub'],session['device_id'],assigned_model,body.feature_code,estimated_input,body.max_tokens)
        if reserved.get('duplicate'):
            if reserved.get('status')=='success': return {"duplicate":True,"usage":{"points":reserved['actual_points']}}
            raise BillingError("相同请求正在处理或已经失败")
        result=await service.call_newapi(assigned_model,body.messages,body.max_tokens,body.temperature)
        usage=result.get('usage') or {}
        input_tokens=int(usage.get('prompt_tokens') or usage.get('input_tokens') or estimated_input)
        output_tokens=int(usage.get('completion_tokens') or usage.get('output_tokens') or 0)
        settled=service.settle(body.request_id,input_tokens,output_tokens)
        return {"id":result.get('id'),"model":result.get('model',assigned_model),"choices":result.get('choices',[]),"usage":{"input_tokens":input_tokens,"output_tokens":output_tokens,"points":settled['actual_points'],"upstream_cost":settled['upstream_cost'],"balance":settled['balance']}}
    except BillingError as exc:
        service.fail(body.request_id,str(exc)); raise HTTPException(402,str(exc))
    except Exception as exc:
        service.fail(body.request_id,str(exc)); raise HTTPException(502,f"AI 服务异常: {exc}")
