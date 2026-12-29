from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator

from deeptutor.services.path_service import get_path_service


def utcnow() -> str:
    return datetime.now(UTC).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


SCHEMA = r"""
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS organizations (
 id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'active', contact_name TEXT NOT NULL DEFAULT '',
 phone TEXT NOT NULL DEFAULT '', price_multiplier REAL NOT NULL DEFAULT 1,
 expires_at TEXT NOT NULL DEFAULT '', device_limit INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS organization_accounts (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, display_name TEXT NOT NULL,
 role TEXT NOT NULL DEFAULT 'organization_admin', status TEXT NOT NULL DEFAULT 'active',
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS organization_campus_allocations (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 campus_id TEXT NOT NULL UNIQUE REFERENCES campuses(id), allocated_points INTEGER NOT NULL DEFAULT 0,
 allocated_devices INTEGER NOT NULL DEFAULT 0, warning_points INTEGER NOT NULL DEFAULT 0,
 updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS campuses (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'active',
 monthly_budget INTEGER NOT NULL DEFAULT 0, monthly_used INTEGER NOT NULL DEFAULT 0,
 budget_month TEXT NOT NULL DEFAULT '', device_limit INTEGER NOT NULL DEFAULT 10,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS staff_accounts (
 id TEXT PRIMARY KEY, campus_id TEXT NOT NULL REFERENCES campuses(id),
 username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, display_name TEXT NOT NULL,
 role TEXT NOT NULL DEFAULT 'teacher', status TEXT NOT NULL DEFAULT 'active',
 daily_limit INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
 id TEXT PRIMARY KEY, campus_id TEXT NOT NULL REFERENCES campuses(id),
 device_code TEXT NOT NULL UNIQUE, name TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'active',
 last_seen_at TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS student_accounts (
 id TEXT PRIMARY KEY, campus_id TEXT NOT NULL REFERENCES campuses(id),
 auth_user_id TEXT NOT NULL UNIQUE, username TEXT NOT NULL UNIQUE,
 student_no TEXT NOT NULL DEFAULT '', display_name TEXT NOT NULL, grade TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL DEFAULT 'active', daily_limit INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_student_campus ON student_accounts(campus_id);
CREATE TABLE IF NOT EXISTS student_materials (
 id TEXT PRIMARY KEY, student_id TEXT NOT NULL REFERENCES student_accounts(id),
 material_id TEXT NOT NULL REFERENCES learning_materials(id), status TEXT NOT NULL DEFAULT 'active',
 selected_at TEXT NOT NULL, UNIQUE(student_id, material_id)
);
CREATE TABLE IF NOT EXISTS student_subject_progress (
 id TEXT PRIMARY KEY, student_id TEXT NOT NULL REFERENCES student_accounts(id),
 material_id TEXT NOT NULL REFERENCES learning_materials(id), subject TEXT NOT NULL DEFAULT '',
 progress_percent INTEGER NOT NULL DEFAULT 0, plan_json TEXT NOT NULL DEFAULT '{}',
 last_studied_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL,
 UNIQUE(student_id, material_id)
);
CREATE TABLE IF NOT EXISTS student_knowledge_mastery (
 id TEXT PRIMARY KEY, student_id TEXT NOT NULL REFERENCES student_accounts(id),
 material_id TEXT NOT NULL REFERENCES learning_materials(id), knowledge_point_id TEXT NOT NULL REFERENCES knowledge_points(id),
 mastery INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0, correct_attempts INTEGER NOT NULL DEFAULT 0,
 status TEXT NOT NULL DEFAULT '未测评', last_tested_at TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL,
 UNIQUE(student_id, material_id, knowledge_point_id)
);
CREATE TABLE IF NOT EXISTS student_assessments (
 id TEXT PRIMARY KEY, student_id TEXT NOT NULL REFERENCES student_accounts(id), type TEXT NOT NULL DEFAULT 'initial',
 status TEXT NOT NULL DEFAULT 'in_progress', material_ids TEXT NOT NULL DEFAULT '[]', score INTEGER NOT NULL DEFAULT 0,
 total INTEGER NOT NULL DEFAULT 0, answers_json TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, completed_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS material_question_sets (
 id TEXT PRIMARY KEY, material_id TEXT NOT NULL REFERENCES learning_materials(id),
 name TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL DEFAULT 'draft',
 question_count INTEGER NOT NULL DEFAULT 0, generated_by TEXT NOT NULL DEFAULT '',
 reviewed_by TEXT NOT NULL DEFAULT '', review_note TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_question_sets_material ON material_question_sets(material_id, version DESC);
CREATE TABLE IF NOT EXISTS material_questions (
 id TEXT PRIMARY KEY, set_id TEXT NOT NULL REFERENCES material_question_sets(id),
 material_id TEXT NOT NULL REFERENCES learning_materials(id), knowledge_point_id TEXT NOT NULL REFERENCES knowledge_points(id),
 question_type TEXT NOT NULL DEFAULT 'choice', stem TEXT NOT NULL, options_json TEXT NOT NULL DEFAULT '[]',
 answer TEXT NOT NULL DEFAULT '', explanation TEXT NOT NULL DEFAULT '', difficulty TEXT NOT NULL DEFAULT '基础',
 order_index INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'draft', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_material_questions_set ON material_questions(set_id, order_index);
CREATE TABLE IF NOT EXISTS material_question_knowledge_points (
 question_id TEXT NOT NULL REFERENCES material_questions(id) ON DELETE CASCADE,
 knowledge_point_id TEXT NOT NULL REFERENCES knowledge_points(id),
 role TEXT NOT NULL DEFAULT 'assessed',
 weight REAL NOT NULL DEFAULT 1,
 PRIMARY KEY(question_id, knowledge_point_id)
);
CREATE INDEX IF NOT EXISTS idx_question_knowledge_points_point ON material_question_knowledge_points(knowledge_point_id);
CREATE TABLE IF NOT EXISTS student_assessment_questions (
 id TEXT PRIMARY KEY, assessment_id TEXT NOT NULL REFERENCES student_assessments(id),
 question_id TEXT NOT NULL REFERENCES material_questions(id), student_answer TEXT NOT NULL DEFAULT '',
 is_correct INTEGER, answered_at TEXT NOT NULL DEFAULT '', UNIQUE(assessment_id, question_id)
);
CREATE TABLE IF NOT EXISTS student_assessment_attachments (
 id TEXT PRIMARY KEY, assessment_id TEXT NOT NULL REFERENCES student_assessments(id),
 student_id TEXT NOT NULL REFERENCES student_accounts(id), question_id TEXT NOT NULL DEFAULT '',
 filename TEXT NOT NULL DEFAULT '', mime_type TEXT NOT NULL DEFAULT '', stored_path TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_assessment_attachments ON student_assessment_attachments(assessment_id, question_id);
CREATE TABLE IF NOT EXISTS student_knowledge_followups (
 id TEXT PRIMARY KEY, student_id TEXT NOT NULL REFERENCES student_accounts(id), material_id TEXT NOT NULL REFERENCES learning_materials(id),
 knowledge_point_id TEXT NOT NULL REFERENCES knowledge_points(id), assessment_id TEXT NOT NULL REFERENCES student_assessments(id),
 status TEXT NOT NULL DEFAULT 'pending', question_ids_json TEXT NOT NULL DEFAULT '[]', result_json TEXT NOT NULL DEFAULT '{}',
 created_at TEXT NOT NULL, completed_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS student_followup_attachments (
 id TEXT PRIMARY KEY, followup_id TEXT NOT NULL REFERENCES student_knowledge_followups(id),
 student_id TEXT NOT NULL REFERENCES student_accounts(id), question_id TEXT NOT NULL DEFAULT '',
 filename TEXT NOT NULL DEFAULT '', mime_type TEXT NOT NULL DEFAULT '', stored_path TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_followup_attachments ON student_followup_attachments(followup_id, question_id);
CREATE TABLE IF NOT EXISTS student_learning_records (
 id TEXT PRIMARY KEY, student_id TEXT NOT NULL REFERENCES student_accounts(id), material_id TEXT NOT NULL,
 subject TEXT NOT NULL DEFAULT '', activity_type TEXT NOT NULL, knowledge_point_id TEXT NOT NULL DEFAULT '',
 score INTEGER NOT NULL DEFAULT 0, detail TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_learning_point_history
 ON student_learning_records(student_id, material_id, knowledge_point_id);
CREATE TABLE IF NOT EXISTS material_requests (
 id TEXT PRIMARY KEY, student_id TEXT NOT NULL REFERENCES student_accounts(id),
 name TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '', grade TEXT NOT NULL DEFAULT '',
 note TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending',
 admin_note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_material_requests_status ON material_requests(status, created_at DESC);
CREATE TABLE IF NOT EXISTS wallets (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL UNIQUE REFERENCES organizations(id),
 balance INTEGER NOT NULL DEFAULT 0, frozen INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wallet_ledger (
 id TEXT PRIMARY KEY, wallet_id TEXT NOT NULL REFERENCES wallets(id),
 transaction_no TEXT NOT NULL UNIQUE, type TEXT NOT NULL, amount INTEGER NOT NULL,
 balance_before INTEGER NOT NULL, balance_after INTEGER NOT NULL,
 reference_type TEXT NOT NULL DEFAULT '', reference_id TEXT NOT NULL DEFAULT '',
 description TEXT NOT NULL DEFAULT '', operator TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recharge_orders (
 id TEXT PRIMARY KEY, organization_id TEXT NOT NULL REFERENCES organizations(id),
 amount_yuan REAL NOT NULL, points INTEGER NOT NULL, bonus_points INTEGER NOT NULL DEFAULT 0,
 status TEXT NOT NULL, payment_method TEXT NOT NULL DEFAULT 'manual', note TEXT NOT NULL DEFAULT '',
 operator TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pricing_versions (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, points_per_yuan REAL NOT NULL,
 global_multiplier REAL NOT NULL, minimum_points INTEGER NOT NULL DEFAULT 1,
 status TEXT NOT NULL DEFAULT 'active', effective_at TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS model_prices (
 id TEXT PRIMARY KEY, pricing_version_id TEXT NOT NULL REFERENCES pricing_versions(id),
 model TEXT NOT NULL, input_yuan_per_million REAL NOT NULL DEFAULT 0,
 output_yuan_per_million REAL NOT NULL DEFAULT 0, fixed_yuan REAL NOT NULL DEFAULT 0,
 model_multiplier REAL NOT NULL DEFAULT 1, UNIQUE(pricing_version_id, model)
);
CREATE TABLE IF NOT EXISTS feature_prices (
 id TEXT PRIMARY KEY, pricing_version_id TEXT NOT NULL REFERENCES pricing_versions(id),
 code TEXT NOT NULL, name TEXT NOT NULL, multiplier REAL NOT NULL DEFAULT 1,
 fixed_points INTEGER NOT NULL DEFAULT 0, minimum_points INTEGER NOT NULL DEFAULT 1,
 UNIQUE(pricing_version_id, code)
);
CREATE TABLE IF NOT EXISTS ai_requests (
 id TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE, organization_id TEXT NOT NULL,
 campus_id TEXT NOT NULL, staff_id TEXT NOT NULL, device_id TEXT NOT NULL DEFAULT '',
 feature_code TEXT NOT NULL, model TEXT NOT NULL, status TEXT NOT NULL,
 input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,
 upstream_cost REAL NOT NULL DEFAULT 0, frozen_points INTEGER NOT NULL DEFAULT 0,
 actual_points INTEGER NOT NULL DEFAULT 0, pricing_snapshot TEXT NOT NULL DEFAULT '{}',
 error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, completed_at TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS audit_logs (
 id TEXT PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL, target_type TEXT NOT NULL,
 target_id TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS commercial_settings (
 key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '', encrypted INTEGER NOT NULL DEFAULT 0,
 updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_feature_limits (
 code TEXT PRIMARY KEY, name TEXT NOT NULL, min_points INTEGER NOT NULL DEFAULT 0,
 max_points INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1,
 note TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS learning_materials (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '', grade TEXT NOT NULL DEFAULT '',
 term TEXT NOT NULL DEFAULT '', version TEXT NOT NULL DEFAULT '', filename TEXT NOT NULL DEFAULT '',
 stored_path TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'uploaded',
 extracted_count INTEGER NOT NULL DEFAULT 0, matched_count INTEGER NOT NULL DEFAULT 0,
 created_count INTEGER NOT NULL DEFAULT 0, graph_status TEXT NOT NULL DEFAULT 'pending',
 graph_report TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_points (
 id TEXT PRIMARY KEY, canonical_key TEXT NOT NULL UNIQUE, name TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '',
 grade TEXT NOT NULL DEFAULT '', term TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL DEFAULT 'draft', metadata TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS material_knowledge_points (
 material_id TEXT NOT NULL REFERENCES learning_materials(id), knowledge_point_id TEXT NOT NULL REFERENCES knowledge_points(id),
 source_name TEXT NOT NULL DEFAULT '', match_type TEXT NOT NULL DEFAULT 'new', confidence REAL NOT NULL DEFAULT 0,
 PRIMARY KEY(material_id, knowledge_point_id)
);
CREATE TABLE IF NOT EXISTS knowledge_relations (
 id TEXT PRIMARY KEY, from_point_id TEXT NOT NULL REFERENCES knowledge_points(id),
 to_point_id TEXT NOT NULL REFERENCES knowledge_points(id), relation_type TEXT NOT NULL DEFAULT 'prerequisite',
 confidence REAL NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT 'ai', status TEXT NOT NULL DEFAULT 'draft',
 explanation TEXT NOT NULL DEFAULT '',
 UNIQUE(from_point_id, to_point_id, relation_type)
);
CREATE TABLE IF NOT EXISTS material_outline_nodes (
 id TEXT PRIMARY KEY, material_id TEXT NOT NULL REFERENCES learning_materials(id),
 parent_id TEXT NOT NULL DEFAULT '', title TEXT NOT NULL, outline_level INTEGER NOT NULL DEFAULT 1,
 source_page INTEGER NOT NULL DEFAULT 0, order_index INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_material_outline ON material_outline_nodes(material_id, order_index);
CREATE TABLE IF NOT EXISTS ai_content_jobs (
 id TEXT PRIMARY KEY, material_id TEXT NOT NULL REFERENCES learning_materials(id), job_type TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending', request_id TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '{}',
 error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_campus_org ON campuses(organization_id);
CREATE INDEX IF NOT EXISTS idx_org_accounts_org ON organization_accounts(organization_id);
CREATE INDEX IF NOT EXISTS idx_staff_campus ON staff_accounts(campus_id);
CREATE INDEX IF NOT EXISTS idx_ledger_wallet ON wallet_ledger(wallet_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_campus ON ai_requests(campus_id, created_at DESC);
"""


class CommercialDatabase:
    def __init__(self, path: str | Path | None = None):
        if path is None:
            configured = os.getenv("DEEPTUTOR_COMMERCIAL_DB", "").strip()
            path = Path(configured) if configured else get_path_service().workspace_root / "system" / "commercial.db"
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_lock = threading.Lock()
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        with self._init_lock:
            conn = self.connect()
            try:
                conn.executescript(SCHEMA)
                relation_columns = {row[1] for row in conn.execute("PRAGMA table_info(knowledge_relations)").fetchall()}
                if "explanation" not in relation_columns:
                    conn.execute("ALTER TABLE knowledge_relations ADD COLUMN explanation TEXT NOT NULL DEFAULT ''")
                conn.execute("""INSERT OR IGNORE INTO material_question_knowledge_points
                    (question_id,knowledge_point_id,role,weight)
                    SELECT id,knowledge_point_id,'primary',1.0 FROM material_questions""")
                columns = {row[1] for row in conn.execute("PRAGMA table_info(organizations)").fetchall()}
                if "expires_at" not in columns:
                    conn.execute("ALTER TABLE organizations ADD COLUMN expires_at TEXT NOT NULL DEFAULT ''")
                if "device_limit" not in columns:
                    conn.execute("ALTER TABLE organizations ADD COLUMN device_limit INTEGER NOT NULL DEFAULT 0")
                student_material_columns = {row[1] for row in conn.execute("PRAGMA table_info(student_materials)").fetchall()}
                if "learning_stage" not in student_material_columns:
                    conn.execute("ALTER TABLE student_materials ADD COLUMN learning_stage TEXT NOT NULL DEFAULT 'unknown'")
                assessment_columns = {row[1] for row in conn.execute("PRAGMA table_info(student_assessments)").fetchall()}
                if "learning_stage" not in assessment_columns:
                    conn.execute("ALTER TABLE student_assessments ADD COLUMN learning_stage TEXT NOT NULL DEFAULT 'unknown'")
                existing = conn.execute("SELECT id FROM pricing_versions WHERE status='active' LIMIT 1").fetchone()
                if not existing:
                    now = utcnow(); vid = new_id("price")
                    conn.execute("INSERT INTO pricing_versions VALUES (?,?,?,?,?,?,?,?)", (vid,"默认价格",1000,3.0,1,"active",now,now))
                    models = [
                        ("deepseek-chat", 1.0, 2.0), ("deepseek-reasoner", 4.0, 16.0),
                        ("gpt-4.1-mini", 3.0, 12.0), ("gpt-4.1", 15.0, 60.0),
                    ]
                    for model, inp, out in models:
                        conn.execute("INSERT INTO model_prices VALUES (?,?,?,?,?,?,?)", (new_id("model"),vid,model,inp,out,0,1))
                    features = [
                        ("chat","AI问答",1,0,1), ("essay_review","作文批改",1.2,50,100),
                        ("exam_analysis","试卷分析",1.5,100,200), ("learning_report","学情报告",1.8,200,300),
                    ]
                    for code,name,mult,fixed,minimum in features:
                        conn.execute("INSERT INTO feature_prices VALUES (?,?,?,?,?,?,?)", (new_id("feature"),vid,code,name,mult,fixed,minimum))

                # AI 功能的机构侧参考消耗区间。学生端不显示这些数值。
                default_limits = [
                    ("diagnostic_exam", "生成诊断试卷", 4, 12, "题量、难度和知识点范围"),
                    ("reinforcement_exam", "生成巩固试卷", 3, 10, "题量和题型"),
                    ("similar_questions", "生成相似题", 1, 4, "题目数量和解析长度"),
                    ("error_analysis", "错题分析", 1, 8, "错题数量和答案复杂度"),
                    ("knowledge_diagnosis", "知识点诊断", 2, 6, "测试记录和分析范围"),
                    ("prerequisite_trace", "前置知识追溯", 1, 5, "追溯层级和节点数量"),
                    ("personalized_teaching", "个性化教学", 2, 8, "教学深度和历史上下文"),
                    ("followup_chat", "继续讲解", 1, 3, "对话轮数和上下文长度"),
                    ("learning_plan", "学习计划", 1, 4, "计划周期和知识点数量"),
                    ("learning_report", "学情总结", 1, 4, "统计周期和分析维度"),
                    ("subjective_grading", "主观题批改", 1, 5, "答案长度和评分维度"),
                    ("material_extract", "教材知识点提取", 10, 100, "文件页数和文本长度"),
                    ("knowledge_graph", "知识图谱生成", 8, 80, "节点和关系数量"),
                    ("graph_check", "知识图谱检查", 5, 50, "节点和关系数量"),
                ]
                for code, name, min_points, max_points, note in default_limits:
                    conn.execute(
                        "INSERT OR IGNORE INTO ai_feature_limits(code,name,min_points,max_points,enabled,note,updated_at) VALUES (?,?,?,?,1,?,?)",
                        (code, name, min_points, max_points, note, utcnow()),
                    )

                # Make textbook diagnostic generation a first-class model
                # assignment in the operations console. Existing databases
                # receive this row through the idempotent migration as well.
                active_pricing = conn.execute(
                    "SELECT id FROM pricing_versions WHERE status='active' ORDER BY effective_at DESC LIMIT 1"
                ).fetchone()
                if active_pricing:
                    conn.execute(
                        "INSERT OR IGNORE INTO feature_prices (id,pricing_version_id,code,name,multiplier,fixed_points,minimum_points) VALUES (?,?,?,?,?,?,?)",
                        (new_id("feature"), active_pricing["id"], "diagnostic_exam", "教材诊断试卷", 1.5, 0, 1),
                    )

                # Repair legacy Chinese labels that were once written as question
                # marks by an incorrectly encoded Windows shell. This migration
                # is idempotent and only touches known built-in records.
                feature_names = {
                    "chat": "AI问答",
                    "essay_review": "作文批改",
                    "exam_analysis": "试卷分析",
                    "learning_report": "学情报告",
                }
                for code, name in feature_names.items():
                    row = conn.execute(
                        "SELECT id,name FROM feature_prices WHERE code=?", (code,)
                    ).fetchone()
                    if row and ("\u003f" in str(row["name"]) or "\ufffd" in str(row["name"])):
                        conn.execute(
                            "UPDATE feature_prices SET name=? WHERE code=?", (name, code)
                        )
                for row in conn.execute("SELECT id,name FROM pricing_versions").fetchall():
                    name = str(row["name"] or "")
                    if not name or "\u003f" in name or "\ufffd" in name:
                        conn.execute(
                            "UPDATE pricing_versions SET name=? WHERE id=?",
                            ("默认价格", row["id"]),
                        )
                conn.commit()
            finally:
                conn.close()

    def query(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        conn = self.connect()
        try:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    def one(self, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        conn = self.connect()
        try:
            row = conn.execute(sql, params).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def audit(self, actor: str, action: str, target_type: str, target_id: str = "", detail: Any = None) -> None:
        with self.transaction() as conn:
            conn.execute("INSERT INTO audit_logs VALUES (?,?,?,?,?,?,?)", (new_id("audit"),actor,action,target_type,target_id,json.dumps(detail or {},ensure_ascii=False),utcnow()))


_instance: CommercialDatabase | None = None
_instance_lock = threading.Lock()


def get_commercial_db() -> CommercialDatabase:
    global _instance
    if _instance is None:
        with _instance_lock:
            if _instance is None:
                _instance = CommercialDatabase()
    return _instance
