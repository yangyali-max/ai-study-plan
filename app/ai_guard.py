"""AI 请求保护：频率、每日额度、输入长度、重复提交与额度耗尽处理。

这些阈值是本系统自己的保护上限，不代表任何厂商的官方免费额度。
额度用尽时直接停止请求并返回中文提示，绝不自动切换收费模型。
"""

import hashlib
import threading
import time
from datetime import date
from typing import Dict, List, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from .ai_config import AIConfig, load_config
from .db import AIUsage


class AIRequestBlocked(Exception):
    """请求被本地保护规则拦截，status_code 用于 HTTP 响应。"""

    def __init__(self, message: str, status_code: int = 429) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


_lock = threading.Lock()
_recent_hits: Dict[int, List[float]] = {}
_recent_texts: Dict[str, float] = {}

DEDUPE_WINDOW_SECONDS = 20.0
MINUTE_WINDOW_SECONDS = 60.0


def _cleanup(now: float) -> None:
    for key, stamps in list(_recent_hits.items()):
        stamps = [item for item in stamps if now - item < MINUTE_WINDOW_SECONDS]
        if stamps:
            _recent_hits[key] = stamps
        else:
            _recent_hits.pop(key, None)
    for key, stamp in list(_recent_texts.items()):
        if now - stamp > DEDUPE_WINDOW_SECONDS:
            _recent_texts.pop(key, None)


def _usage_row(db: Session, student_id: int) -> AIUsage:
    row = db.scalars(
        select(AIUsage).where(AIUsage.student_id == student_id, AIUsage.usage_date == date.today())
    ).first()
    if not row:
        row = AIUsage(student_id=student_id, usage_date=date.today(), request_count=0)
        db.add(row)
        db.commit()
    return row


def check_request(
    db: Session, student_id: int, text: str, dedupe: bool = True
) -> Tuple[AIConfig, AIUsage]:
    """校验是否允许发起 AI 请求，通过后计入当日额度。"""
    config = load_config()
    if len(text) > config.max_input_chars:
        raise AIRequestBlocked(
            f"问题过长（{len(text)} 字），请压缩到 {config.max_input_chars} 字以内再提问", 400
        )

    row = _usage_row(db, student_id)
    if row.request_count >= config.daily_limit:
        raise AIRequestBlocked(
            f"今日 AI 请求次数已用完（上限 {config.daily_limit} 次/天）。"
            "这是本系统为保护免费额度设置的阈值，请明天再试，或继续使用本地 Mock 模式学习。",
            429,
        )

    now = time.time()
    digest = hashlib.sha1(f"{student_id}:{text}".encode("utf-8")).hexdigest()
    with _lock:
        _cleanup(now)
        stamps = _recent_hits.setdefault(student_id, [])
        if len(stamps) >= config.per_minute_limit:
            raise AIRequestBlocked(
                f"提问过于频繁（每分钟最多 {config.per_minute_limit} 次），请稍后再试", 429
            )
        if dedupe and digest in _recent_texts:
            raise AIRequestBlocked("检测到重复提问，请勿重复提交相同内容", 400)
        stamps.append(now)
        _recent_texts[digest] = now

    row.request_count += 1
    db.commit()
    return config, row


def mark_error(db: Session, row: AIUsage, message: str) -> None:
    row.last_error = message[:200]
    db.commit()


def usage_summary(db: Session, student_id: int) -> Dict[str, object]:
    config = load_config()
    row = _usage_row(db, student_id)
    return {
        "configured": config.configured,
        "model": config.model if config.configured else "",
        "base_url": config.base_url if config.configured else "",
        "missing_reason": config.missing_reason,
        "daily_limit": config.daily_limit,
        "used_today": row.request_count,
        "remaining_today": max(0, config.daily_limit - row.request_count),
        "max_input_chars": config.max_input_chars,
        "max_output_tokens": config.max_output_tokens,
        "last_error": row.last_error,
    }
