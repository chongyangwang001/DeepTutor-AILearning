"""Update a bounded, confidence-weighted estimate for each textbook skill."""

import hashlib
import json
import re
import sqlite3


def difficulty_weight(difficulty) -> int:
    value = str(difficulty or "基础").lower()
    if any(token in value for token in ("难", "综合", "挑战", "hard", "advanced")):
        return 3
    if any(token in value for token in ("中", "提高", "应用", "medium")):
        return 2
    return 1


def needs_confirmation(verdict: str, confidence: float) -> bool:
    return verdict == "uncertain" or confidence < 0.65


def stem_key(stem: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", "", stem).encode()).hexdigest()[:24]


def observation(question, verdict, score, confidence, feedback="", *, shared=False, guided=False):
    return {
        "stem_key": stem_key(question["stem"]),
        "difficulty": difficulty_weight(question["difficulty"]),
        "verdict": verdict,
        "score": score,
        "confidence": confidence,
        "feedback": feedback[:800],
        "shared": shared,
        "guided": guided,
    }


def estimate(conn: sqlite3.Connection, row, observations: list[dict]) -> tuple[int, str, dict]:
    """Discount old evidence once per batch. Keep the neutral prior out of stored counts."""
    previous = conn.execute(
        """
        SELECT detail FROM student_learning_records
        WHERE student_id=? AND material_id=? AND knowledge_point_id=?
          AND activity_type IN ('initial_assessment','paper_practice','followup_assessment')
        ORDER BY rowid DESC LIMIT 1
    """,
        (row["student_id"], row["material_id"], row["knowledge_point_id"]),
    ).fetchone()
    state = {}
    if previous:
        try:
            detail = json.loads(previous["detail"])
            if isinstance(detail, dict):
                state = detail.get("evidence") or {}
        except (ValueError, TypeError):
            pass
    if not state and row["status"] not in ("未测评", "待确认"):
        # Older installations have only an aggregate. It cannot prove independent successes.
        state = {"positive": row["mastery"] / 100, "negative": 1 - row["mastery"] / 100}

    reliable = [s for s in observations if not needs_confirmation(s["verdict"], s["confidence"])]
    if not reliable:
        return row["mastery"], "待确认", state

    positive = state.get("positive", 0) * 0.8
    negative = state.get("negative", 0) * 0.8
    recent = dict(state.get("recent", []))
    for item in reliable:
        key = item["stem_key"]
        level = item["difficulty"]
        fraction = item["score"] / 100
        weight = item["confidence"]
        if key in recent:
            weight *= 0.35
        if item["shared"] or item["guided"]:
            weight *= 0.5
        # A hard item gives stronger evidence on success, an easy one on failure.
        positive += weight * fraction * (1 + 0.25 * (level - 1))
        negative += weight * (1 - fraction) * (1 + 0.25 * (3 - level))
        independent = (
            not item["guided"]
            and not item["shared"]
            and item["verdict"] == "correct"
            and fraction >= 0.8
        )
        recent.pop(key, None)
        recent[key] = level if independent else 0
    scale = max(1, (positive + negative) / 6)
    positive, negative = positive / scale, negative / scale
    recent = dict(list(recent.items())[-8:])
    mastery = round(100 * (positive + 0.5) / (positive + negative + 1))
    successes = sum(level > 0 for level in recent.values())
    verified = successes >= 2 and max(recent.values()) >= 2
    if not verified:
        mastery = min(mastery, 79)
    status = "已掌握" if mastery >= 85 else ("基本掌握" if mastery >= 60 else "未掌握")
    # A separate, clearly graded probe can resolve a doubtful item in this paper.
    if len(reliable) < len(observations) and not any(not s["shared"] for s in reliable):
        status = "待确认"
    return (
        mastery,
        status,
        {
            "positive": positive,
            "negative": negative,
            "recent": list(recent.items()),
            "independent_correct": successes,
            "verified": verified,
        },
    )
