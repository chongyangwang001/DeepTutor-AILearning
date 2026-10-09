from __future__ import annotations

from typing import Any
import json

import yaml

from .db import get_commercial_db
from .settings import get_model_policy, native_model_id
from .service import CommercialService
from .db import new_id, utcnow

CAPABILITY_FEATURES = {
    "chat": "chat",
    "deep_question": "exam_analysis",
    "deep_solve": "chat",
    "deep_research": "learning_report",
    "visualize": "chat",
    "mastery_path": "learning_report",
    "math_animator": "chat",
}



def ensure_student_workspace_chinese(auth_user_id: str) -> None:
    """Initialize/repair a commercial student's personal workspace in Chinese."""
    from deeptutor.multi_user.paths import ensure_user_workspace, scope_for_user
    from deeptutor.services.path_service import PathService
    root = ensure_user_workspace(auth_user_id)
    service = PathService(workspace_root=root)
    interface_path = service.get_settings_file("interface")
    interface: dict[str, Any] = {}
    if interface_path.exists():
        try:
            loaded = json.loads(interface_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                interface = loaded
        except Exception:
            interface = {}
    interface.setdefault("theme", "snow")
    interface["language"] = "zh"
    description = str(interface.get("sidebar_description") or "")
    if not description or "Data Intelligence Lab" in description:
        interface["sidebar_description"] = "AI 智能学习空间"
    interface_path.parent.mkdir(parents=True, exist_ok=True)
    interface_path.write_text(json.dumps(interface, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    main_path = service.get_settings_file("main")
    main: dict[str, Any] = {}
    if main_path.exists():
        try:
            loaded = yaml.safe_load(main_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                main = loaded
        except Exception:
            main = {}
    main.setdefault("system", {})["language"] = "zh"
    main_path.write_text(yaml.safe_dump(main, allow_unicode=True, sort_keys=False), encoding="utf-8")

def get_student_account(auth_user_id: str) -> dict[str, Any] | None:
    if not auth_user_id:
        return None
    return get_commercial_db().one(
        "SELECT s.*,c.organization_id,c.status campus_status,o.status organization_status,w.balance,w.frozen "
        "FROM student_accounts s JOIN campuses c ON c.id=s.campus_id "
        "JOIN organizations o ON o.id=c.organization_id JOIN wallets w ON w.organization_id=o.id "
        "WHERE s.auth_user_id=?",
        (auth_user_id,),
    )


def get_student_llm_selection(auth_user_id: str, capability: str) -> dict[str, str] | None:
    account = get_student_account(auth_user_id)
    if not account or account["status"] != "active" or account["campus_status"] != "active" or account["organization_status"] != "active":
        return None
    policy = get_model_policy()
    feature = CAPABILITY_FEATURES.get(capability, "chat")
    model = policy["feature_models"].get(feature) or policy["default_model"]
    if not model or model not in policy["enabled_models"] or model not in policy["priced_models"]:
        return None
    return {"profile_id": "commercial-new-api", "model_id": native_model_id(model)}


def ensure_student_can_start(auth_user_id: str) -> dict[str, Any] | None:
    account = get_student_account(auth_user_id)
    if not account:
        return None
    if account["status"] != "active" or account["campus_status"] != "active" or account["organization_status"] != "active":
        raise RuntimeError("学生账号、校区或机构已停用")
    available = int(account["balance"] or 0) - int(account["frozen"] or 0)
    if available <= 0:
        raise RuntimeError("校区余额不足，请联系校区管理员充值")
    return account


def bill_student_turn(auth_user_id: str, capability: str, model: str, prompt_tokens: int, completion_tokens: int, turn_id: str) -> dict[str, Any] | None:
    account = get_student_account(auth_user_id)
    if not account:
        return None
    db = get_commercial_db()
    service = CommercialService(db)
    feature = CAPABILITY_FEATURES.get(capability, "chat")
    with db.transaction() as conn:
        organization = conn.execute("SELECT price_multiplier FROM organizations WHERE id=?", (account["organization_id"],)).fetchone()
        if not organization:
            return {"charged": False, "reason": "机构不存在"}
        snapshot = service.current_pricing(conn, model, feature, float(organization["price_multiplier"]))
        cost, points = service.calculate(snapshot, max(0, int(prompt_tokens)), max(0, int(completion_tokens)))
        from datetime import UTC, datetime
        day = datetime.now(UTC).strftime("%Y-%m-%d") + "%"
        if account["daily_limit"]:
            used = conn.execute("SELECT COALESCE(SUM(actual_points),0) used FROM ai_requests WHERE staff_id=? AND status='success' AND created_at LIKE ?", (account["id"], day)).fetchone()["used"]
            if int(used) + points > int(account["daily_limit"]):
                return {"charged": False, "reason": "已超过学生每日点数上限", "points": points}
        wallet = conn.execute("SELECT * FROM wallets WHERE organization_id=?", (account["organization_id"],)).fetchone()
        available = int(wallet["balance"]) - int(wallet["frozen"])
        if available < points:
            return {"charged": False, "reason": "余额不足", "points": points, "balance": int(wallet["balance"])}
        before = int(wallet["balance"]); after = before - points; request_id = f"native-{turn_id}"
        conn.execute("UPDATE wallets SET balance=?,updated_at=? WHERE id=?", (after, utcnow(), wallet["id"]))
        conn.execute("UPDATE campuses SET monthly_used=monthly_used+?,updated_at=? WHERE id=?", (points, utcnow(), account["campus_id"]))
        request_row = conn.execute("SELECT id FROM ai_requests WHERE request_id=?", (request_id,)).fetchone()
        request_db_id = request_row["id"] if request_row else new_id("aireq")
        if request_row:
            conn.execute("UPDATE ai_requests SET status='success',input_tokens=?,output_tokens=?,upstream_cost=?,actual_points=?,completed_at=? WHERE id=?", (prompt_tokens, completion_tokens, cost, points, utcnow(), request_db_id))
        else:
            conn.execute("INSERT INTO ai_requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (request_db_id, request_id, account["organization_id"], account["campus_id"], account["id"], "", feature, model, "success", prompt_tokens, completion_tokens, cost, 0, points, str(snapshot), "", utcnow(), utcnow()))
        conn.execute("INSERT INTO wallet_ledger VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (new_id("ledger"), wallet["id"], new_id("txn"), "consume", -points, before, after, "native_turn", request_db_id, f"学生学习 / {capability}", account["auth_user_id"], utcnow()))
        return {"charged": True, "points": points, "balance": after, "upstream_cost": cost, "model": model}

