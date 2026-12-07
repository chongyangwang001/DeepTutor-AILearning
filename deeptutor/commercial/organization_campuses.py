"""Organization-scoped campus onboarding and first administrator creation."""

import re
import sqlite3
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .db import get_commercial_db, new_id, utcnow
from .security import hash_password


class CampusAdministratorCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)

    @field_validator("username", "display_name", mode="before")
    @classmethod
    def strip_names(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    @field_validator("password")
    @classmethod
    def valid_password(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("密码的 UTF-8 长度不能超过 72 字节")
        return value


class OrganizationCampusCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    code: str = Field(min_length=2, max_length=40)
    device_limit: int = Field(default=1, ge=1, le=10000)
    administrator: CampusAdministratorCreate

    @field_validator("name", "code", mode="before")
    @classmethod
    def strip_details(cls, value: Any) -> Any:
        return value.strip() if isinstance(value, str) else value

    @field_validator("code")
    @classmethod
    def valid_code(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            raise ValueError("校区编码只能包含字母、数字、下划线和横线")
        return value.upper()


def _active_organization(conn, organization_id: str):
    org = conn.execute("SELECT * FROM organizations WHERE id=?", (organization_id,)).fetchone()
    if not org or org["status"] != "active":
        raise HTTPException(403, "机构不存在或已停用")
    if org["expires_at"] and org["expires_at"] < utcnow():
        raise HTTPException(403, "机构服务已到期，请联系平台管理员")
    return org


def _insert_administrator(
    conn, campus_id: str, body: CampusAdministratorCreate, password_hash: str
):
    now = utcnow()
    conn.execute(
        "INSERT INTO staff_accounts VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            new_id("staff"),
            campus_id,
            body.username,
            password_hash,
            body.display_name,
            "campus_admin",
            "active",
            0,
            now,
            now,
        ),
    )


def build_organization_campus_router(require_organization: Callable) -> APIRouter:
    router = APIRouter()

    @router.post("/organization/campuses", status_code=201)
    def create_campus(body: OrganizationCampusCreate, session=Depends(require_organization)):
        db = get_commercial_db()
        campus_id = new_id("campus")
        password_hash = hash_password(body.administrator.password)
        try:
            with db.transaction() as conn:
                org = _active_organization(conn, session["organization_id"])
                used = conn.execute(
                    "SELECT COALESCE(SUM(device_limit),0) FROM campuses WHERE organization_id=?",
                    (org["id"],),
                ).fetchone()[0]
                if org["device_limit"] and used + body.device_limit > org["device_limit"]:
                    raise HTTPException(400, "校区设备上限合计不能超过机构设备总上限")
                now = utcnow()
                conn.execute(
                    "INSERT INTO campuses VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        campus_id,
                        org["id"],
                        body.code,
                        body.name,
                        "active",
                        0,
                        0,
                        "",
                        body.device_limit,
                        now,
                        now,
                    ),
                )
                _insert_administrator(conn, campus_id, body.administrator, password_hash)
        except sqlite3.IntegrityError:
            raise HTTPException(409, "校区编码或管理员登录账号已存在") from None
        db.audit(
            session["username"],
            "campus.create",
            "campus",
            campus_id,
            {
                "organization_id": session["organization_id"],
                "code": body.code,
                "admin_username": body.administrator.username,
            },
        )
        return db.one("SELECT * FROM campuses WHERE id=?", (campus_id,))

    @router.post("/organization/campuses/{campus_id}/admin-account", status_code=201)
    def create_first_administrator(
        campus_id: str, body: CampusAdministratorCreate, session=Depends(require_organization)
    ):
        db = get_commercial_db()
        password_hash = hash_password(body.password)
        try:
            with db.transaction() as conn:
                _active_organization(conn, session["organization_id"])
                campus = conn.execute(
                    "SELECT id,status FROM campuses WHERE id=? AND organization_id=?",
                    (campus_id, session["organization_id"]),
                ).fetchone()
                if not campus:
                    raise HTTPException(404, "校区不存在")
                if campus["status"] != "active":
                    raise HTTPException(403, "校区已停用")
                if conn.execute(
                    "SELECT 1 FROM staff_accounts WHERE campus_id=? AND role='campus_admin' AND status='active'",
                    (campus_id,),
                ).fetchone():
                    raise HTTPException(409, "该校区已有管理员，请进入校区管理员工")
                _insert_administrator(conn, campus_id, body, password_hash)
        except sqlite3.IntegrityError:
            raise HTTPException(409, "管理员登录账号已存在") from None
        db.audit(
            session["username"],
            "campus.admin.create",
            "campus",
            campus_id,
            {"username": body.username},
        )
        return {"ok": True, "username": body.username}

    return router
