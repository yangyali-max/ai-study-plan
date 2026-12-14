"""业务 API：计划生成、今日任务、打卡计时、复盘、AI 助教、项目、资料、备份。"""

import json
import logging
import os
import re
import secrets
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import ai
from .ai_guard import AIRequestBlocked, check_request, mark_error, usage_summary
from .config import (
    EDUCATION_OPTIONS,
    REJECT_MESSAGE,
    STAGES,
    TOTAL_WEEKS,
    stage_of_week,
)
from .db import (
    AIUsage,
    Assessment,
    ChatMessage,
    ChatSession,
    PlanSuggestion,
    Project,
    Resource,
    Review,
    Student,
    StudyLog,
    Task,
    Week,
    get_db,
)
from .excel import PLAN_RELATIVE, build_stats_workbook, save_plan_excel
from .learning_memory import StudentLearningMemory
from .planner import build_tasks, build_weeks

logger = logging.getLogger("api")
router = APIRouter(prefix="/api")

BASE_DIR = Path(__file__).resolve().parent.parent
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

FIELD_LABELS = {
    "name": "姓名",
    "gender": "性别",
    "age": "年龄",
    "education": "学历",
    "knowledge_base": "知识基础",
    "study_habit": "学习习惯",
}


# ---------------------------------------------------------------------------
# 请求模型
# ---------------------------------------------------------------------------
class StudentInfo(BaseModel):
    model_config = {"str_strip_whitespace": True}

    name: str = Field(..., description="姓名")
    gender: str = Field(..., description="性别：男/女")
    age: int = Field(..., description="年龄：10-100")
    education: str = Field(..., description="学历")
    knowledge_base: str = Field(..., description="知识基础")
    study_habit: str = Field(..., description="学习习惯")
    force_continue: bool = Field(False, description="学历为其他时，是否坚持学习")

    @field_validator("name")
    @classmethod
    def check_name(cls, value: str) -> str:
        if not value:
            raise ValueError("姓名不能为空")
        if len(value) > 20:
            raise ValueError("姓名长度不能超过 20 个字符")
        return value

    @field_validator("gender")
    @classmethod
    def check_gender(cls, value: str) -> str:
        if value not in ("男", "女"):
            raise ValueError("性别必须为「男」或「女」")
        return value

    @field_validator("age")
    @classmethod
    def check_age(cls, value: int) -> int:
        if value < 10 or value > 100:
            raise ValueError("年龄必须是 10-100 之间的整数")
        return value

    @field_validator("education")
    @classmethod
    def check_education(cls, value: str) -> str:
        if value not in EDUCATION_OPTIONS:
            raise ValueError("学历必须为：硕士及以上、本科、专升本、专科、其他")
        return value

    @field_validator("knowledge_base")
    @classmethod
    def check_knowledge(cls, value: str) -> str:
        if not value:
            raise ValueError("知识基础不能为空，无基础请填写「0基础」")
        return value

    @field_validator("study_habit")
    @classmethod
    def check_habit(cls, value: str) -> str:
        if not value:
            raise ValueError("学习习惯不能为空")
        return value


class TaskUpdate(BaseModel):
    done: Optional[bool] = None
    note: Optional[str] = None


class TimeIn(BaseModel):
    seconds: int = 0
    minutes: int = 0


class StudyLogIn(BaseModel):
    date: Optional[str] = None
    minutes: int = 0
    note: str = ""


class ReviewIn(BaseModel):
    date: Optional[str] = None


class ChatIn(BaseModel):
    message: str
    category: str = "general"
    task_id: Optional[int] = None
    session_id: Optional[int] = None


class StarIn(BaseModel):
    starred: bool


class ProjectIn(BaseModel):
    stage_no: int = 1
    name: str
    intro: str = ""
    tech_stack: str = ""
    repo_url: str = ""
    deploy_url: str = ""
    screenshot_url: str = ""
    code_path: str = ""
    process: str = ""
    problems: str = ""
    status: str = "planned"


class ResourceIn(BaseModel):
    stage_no: int = 0
    domain: str = "通用"
    type: str = "link"
    title: str
    url: str = ""
    note: str = ""
    tags: str = ""
    task_id: Optional[int] = None


class SettingsIn(BaseModel):
    reminder_enabled: Optional[bool] = None
    reminder_time: Optional[str] = None


class AssessmentIn(BaseModel):
    kind: str = "stage"
    stage_no: int = 1
    score: float = 0
    project_done: bool = False
    acceptance_passed: bool = False


class IdentityIn(BaseModel):
    code: str
    recovery_key: Optional[str] = None


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
def _gen_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "LX" + "".join(secrets.choice(alphabet) for _ in range(6))


def _gen_recovery_key() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    blocks = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4)]
    return "-".join(blocks)


def current_student(
    x_student_code: Optional[str] = Header(None, alias="X-Student-Code"),
    code: Optional[str] = Query(None),
    db: Session = Depends(get_db),
) -> Student:
    student_code = (x_student_code or code or "").strip().upper()
    if not student_code:
        raise HTTPException(status_code=401, detail="缺少身份码，请先在首页生成学习计划")
    student = db.scalars(select(Student).where(Student.code == student_code)).first()
    if not student:
        raise HTTPException(status_code=401, detail="身份码无效，请检查后重新输入")
    return student


def _parse_date(value: Optional[str]) -> date:
    if not value:
        return date.today()
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式必须为 YYYY-MM-DD")


def _pct(done: int, total: int) -> int:
    return int(round(done * 100 / total)) if total else 0


def _task_dict(task: Task) -> Dict[str, Any]:
    return {
        "id": task.id,
        "week_no": task.week_no,
        "day_no": task.day_no,
        "cycle_day": task.cycle_day,
        "date": task.task_date.isoformat(),
        "slot": task.slot,
        "title": task.title,
        "description": task.description,
        "priority": task.priority,
        "is_optional": task.is_optional,
        "knowledge_points": task.knowledge_points,
        "done": task.done,
        "done_date": task.done_date.isoformat() if task.done_date else None,
        "minutes": task.minutes,
        "note": task.note,
    }


def _student_dict(student: Student) -> Dict[str, Any]:
    return {
        "id": student.id,
        "code": student.code,
        "name": student.name,
        "gender": student.gender,
        "age": student.age,
        "education": student.education,
        "knowledge_base": student.knowledge_base,
        "study_habit": student.study_habit,
        "start_date": student.start_date.isoformat(),
        "reminder_enabled": student.reminder_enabled,
        "reminder_time": student.reminder_time,
    }


def _all_tasks(db: Session, student_id: int) -> List[Task]:
    return list(
        db.scalars(
            select(Task).where(Task.student_id == student_id).order_by(Task.day_no, Task.id)
        ).all()
    )


def _compute_stats(db: Session, student: Student, tasks: Optional[List[Task]] = None) -> Dict[str, Any]:
    tasks = tasks if tasks is not None else _all_tasks(db, student.id)
    core = [t for t in tasks if not t.is_optional]
    done = [t for t in core if t.done]
    high = [t for t in core if t.priority == "high"]
    high_done = [t for t in high if t.done]
    logs = list(db.scalars(select(StudyLog).where(StudyLog.student_id == student.id)).all())
    total_minutes = sum(t.minutes for t in tasks) + sum(log.manual_minutes for log in logs)

    active_dates = {t.done_date for t in tasks if t.done and t.done_date}
    active_dates |= {log.log_date for log in logs if log.manual_minutes > 0 or log.note}

    streak = 0
    cursor = date.today()
    while cursor in active_dates:
        streak += 1
        cursor -= timedelta(days=1)

    today = date.today()
    day_index = max(1, (today - student.start_date).days + 1)
    current_week = min(TOTAL_WEEKS, max(1, (day_index - 1) // 7 + 1))
    semester_progress = min(100, int(round(day_index * 100 / 168)))

    return {
        "overall_completion": _pct(len(done), len(core)),
        "high_completion": _pct(len(high_done), len(high)),
        "total_tasks": len(core),
        "done_tasks": len(done),
        "total_minutes": total_minutes,
        "streak": streak,
        "current_week": current_week,
        "stage_no": stage_of_week(current_week),
        "semester_progress": semester_progress,
        "study_days": len(active_dates),
        "today": today.isoformat(),
    }


def _week_summaries(db: Session, student: Student, tasks: List[Task]) -> List[Dict[str, Any]]:
    weeks = list(
        db.scalars(
            select(Week).where(Week.student_id == student.id).order_by(Week.week_no)
        ).all()
    )
    by_week: Dict[int, List[Task]] = {}
    for task in tasks:
        by_week.setdefault(task.week_no, []).append(task)

    today = date.today()
    current_week = min(TOTAL_WEEKS, max(1, ((today - student.start_date).days) // 7 + 1))
    result = []
    for week in weeks:
        week_tasks = [t for t in by_week.get(week.week_no, []) if not t.is_optional]
        done = [t for t in week_tasks if t.done]
        high = [t for t in week_tasks if t.priority == "high"]
        high_done = [t for t in high if t.done]
        if week.week_no < current_week:
            status = "已完成" if week_tasks and len(done) == len(week_tasks) else "已结束"
        elif week.week_no == current_week:
            status = "进行中"
        else:
            status = "未开始"
        result.append(
            {
                "week_no": week.week_no,
                "stage_no": week.stage_no,
                "topic": week.topic,
                "goal": week.goal,
                "key_points": week.key_points,
                "total": len(week_tasks),
                "done": len(done),
                "completion": _pct(len(done), len(week_tasks)),
                "high_completion": _pct(len(high_done), len(high)),
                "status": status,
            }
        )
    return result


def _get_week(db: Session, student: Student, week_no: int) -> Week:
    week = db.scalars(
        select(Week).where(Week.student_id == student.id, Week.week_no == week_no)
    ).first()
    if not week:
        raise HTTPException(status_code=404, detail="周计划不存在")
    return week


# ---------------------------------------------------------------------------
# 学习计划生成
# ---------------------------------------------------------------------------
@router.post("/generate-plan")
def generate_plan(payload: StudentInfo, db: Session = Depends(get_db)) -> Dict[str, Any]:
    student_info = payload.model_dump()
    # 学历「其他」且未坚持：不调用大模型、不写 Excel、不建库
    if student_info["education"] == "其他" and not student_info["force_continue"]:
        return {"code": "REJECTED", "message": REJECT_MESSAGE, "can_continue": True}

    start_date = date.today()
    code = _gen_code()
    while db.scalars(select(Student).where(Student.code == code)).first():
        code = _gen_code()
    recovery_key = _gen_recovery_key()

    student = Student(
        code=code,
        recovery_key=recovery_key,
        name=student_info["name"],
        gender=student_info["gender"],
        age=student_info["age"],
        education=student_info["education"],
        knowledge_base=student_info["knowledge_base"],
        study_habit=student_info["study_habit"],
        start_date=start_date,
    )
    db.add(student)
    db.flush()

    weeks = build_weeks(student_info)
    for week in weeks:
        db.add(
            Week(
                student_id=student.id,
                week_no=week["week_no"],
                stage_no=week["stage_no"],
                topic=week["topic"],
                goal=week["goal"],
                key_points=week["key_points"],
            )
        )
    tasks = build_tasks(student_info, weeks, start_date)
    for task in tasks:
        db.add(Task(student_id=student.id, **task))

    plan_meta: Dict[str, Any] = {}
    plan = ai.generate_plan_markdown(student_info, weeks, start_date, meta=plan_meta)
    source = "大模型生成" if plan_meta.get("mode") == "remote" else "mock 规则模板"
    db.commit()

    excel_path = ""
    try:
        excel_path = save_plan_excel(
            {**student_info, "code": code, "start_date": start_date.isoformat()}, plan, source
        )
    except Exception as exc:  # Excel 失败不应阻断进入学习管理
        logger.exception("保存 Excel 失败")
        raise HTTPException(status_code=500, detail=f"保存 Excel 失败：{exc}") from exc

    message = f"{student.name} 的 24 周学习计划已生成。"
    if excel_path != PLAN_RELATIVE:
        message += f"（原文件正被占用，已另存为 {excel_path}；关闭 Excel 后重新生成即可覆盖原文件）"

    return {
        "code": "SUCCESS",
        "message": message,
        "plan": plan,
        "excel_path": excel_path,
        "student_code": code,
        "recovery_key": recovery_key,
        "redirect": f"/learn?code={code}",
        "ai_mode": plan_meta.get("mode", "mock"),
        "ai_notice": plan_meta.get("notice", ""),
    }


# ---------------------------------------------------------------------------
# 身份识别
# ---------------------------------------------------------------------------
@router.get("/identity")
def identity(student: Student = Depends(current_student)) -> Dict[str, Any]:
    return {
        "student": _student_dict(student),
        "recovery_key_masked": student.recovery_key[:4] + "-****-****-" + student.recovery_key[-4:],
    }


@router.post("/identity/recover")
def recover_identity(payload: IdentityIn, db: Session = Depends(get_db)) -> Dict[str, Any]:
    student = db.scalars(select(Student).where(Student.code == payload.code.strip().upper())).first()
    if not student:
        raise HTTPException(status_code=404, detail="身份码不存在")
    if payload.recovery_key and payload.recovery_key.strip() != student.recovery_key:
        raise HTTPException(status_code=400, detail="恢复密钥不正确")
    return {
        "code": "SUCCESS",
        "verified": bool(payload.recovery_key),
        "student": _student_dict(student),
    }


# ---------------------------------------------------------------------------
# 学习管理首页数据
# ---------------------------------------------------------------------------
@router.get("/bootstrap")
def bootstrap(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> Dict[str, Any]:
    tasks = _all_tasks(db, student.id)
    stats = _compute_stats(db, student, tasks)
    weeks = _week_summaries(db, student, tasks)
    today_tasks = [t for t in tasks if t.task_date == date.today()]
    log = db.scalars(
        select(StudyLog).where(
            StudyLog.student_id == student.id, StudyLog.log_date == date.today()
        )
    ).first()
    review = db.scalars(
        select(Review).where(
            Review.student_id == student.id, Review.review_date == date.today()
        )
    ).first()
    return {
        "student": _student_dict(student),
        "stats": stats,
        "today_tasks": [_task_dict(t) for t in today_tasks],
        "today_log": {
            "manual_minutes": log.manual_minutes if log else 0,
            "note": log.note if log else "",
        },
        "today_review_id": review.id if review else None,
        "weeks": weeks,
        "stages": [
            {
                **stage,
                "week_progress": _stage_progress(stage["stage_no"], weeks),
            }
            for stage in STAGES
        ],
        "llm_enabled": ai.is_llm_configured(),
    }


def _stage_progress(stage_no: int, weeks: List[Dict[str, Any]]) -> int:
    stage_weeks = [w for w in weeks if w["stage_no"] == stage_no]
    total = sum(w["total"] for w in stage_weeks)
    done = sum(w["done"] for w in stage_weeks)
    return _pct(done, total)


@router.get("/day")
def day_tasks(
    date_str: Optional[str] = Query(None, alias="date"),
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    target = _parse_date(date_str)
    tasks = list(
        db.scalars(
            select(Task)
            .where(Task.student_id == student.id, Task.task_date == target)
            .order_by(Task.id)
        ).all()
    )
    log = db.scalars(
        select(StudyLog).where(
            StudyLog.student_id == student.id, StudyLog.log_date == target
        )
    ).first()
    review = db.scalars(
        select(Review).where(Review.student_id == student.id, Review.review_date == target)
    ).first()
    core = [t for t in tasks if not t.is_optional]
    return {
        "date": target.isoformat(),
        "cycle_day": tasks[0].cycle_day if tasks else 0,
        "week_no": tasks[0].week_no if tasks else 0,
        "tasks": [_task_dict(t) for t in tasks],
        "completion": _pct(len([t for t in core if t.done]), len(core)),
        "high_completion": _pct(
            len([t for t in core if t.priority == "high" and t.done]),
            len([t for t in core if t.priority == "high"]),
        ),
        "manual_minutes": log.manual_minutes if log else 0,
        "note": log.note if log else "",
        "review_id": review.id if review else None,
    }


@router.patch("/tasks/{task_id}")
def update_task(
    task_id: int,
    payload: TaskUpdate,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    task = db.get(Task, task_id)
    if not task or task.student_id != student.id:
        raise HTTPException(status_code=404, detail="任务不存在")
    if payload.done is not None:
        task.done = payload.done
        task.done_date = date.today() if payload.done else None
    if payload.note is not None:
        task.note = payload.note
    db.commit()
    return {"code": "SUCCESS", "task": _task_dict(task)}


@router.post("/tasks/{task_id}/time")
def add_task_time(
    task_id: int,
    payload: TimeIn,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    task = db.get(Task, task_id)
    if not task or task.student_id != student.id:
        raise HTTPException(status_code=404, detail="任务不存在")
    minutes = payload.minutes + int(payload.seconds // 60)
    if minutes <= 0:
        raise HTTPException(status_code=400, detail="学习时长必须大于 0 分钟")
    task.minutes += minutes
    db.commit()
    return {"code": "SUCCESS", "task": _task_dict(task)}


def _add_supplement_task(db: Session, student: Student, task: Task) -> Task:
    """保留原计划，在次日新增一条补充任务。"""
    tomorrow = task.task_date + timedelta(days=1)
    supplement = Task(
        student_id=student.id,
        week_no=task.week_no,
        day_no=min(task.day_no + 1, 168),
        cycle_day=task.cycle_day,
        task_date=tomorrow,
        slot=task.slot,
        title=task.title + "（补充）",
        description="原计划任务顺延补充：" + task.description,
        priority=task.priority,
        is_optional=False,
        knowledge_points=task.knowledge_points,
    )
    db.add(supplement)
    task.note = (task.note + " " if task.note else "") + f"已于 {date.today().isoformat()} 确认调整至明日"
    return supplement


@router.post("/tasks/{task_id}/postpone")
def postpone_task(
    task_id: int,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """未完成任务调整至明日：保留原计划，新增补充任务（前端已二次确认）。"""
    task = db.get(Task, task_id)
    if not task or task.student_id != student.id:
        raise HTTPException(status_code=404, detail="任务不存在")
    if task.done:
        raise HTTPException(status_code=400, detail="已完成的任务无需调整")
    if task.is_optional:
        raise HTTPException(status_code=400, detail="自习/休息日的可选复习建议不计入任务，无需调整")

    if task.task_date + timedelta(days=1) > student.start_date + timedelta(days=167):
        raise HTTPException(status_code=400, detail="已到计划最后一天，无法再顺延")

    supplement = _add_supplement_task(db, student, task)
    db.commit()
    return {"code": "SUCCESS", "new_task": _task_dict(supplement), "original": _task_dict(task)}


@router.post("/study-log")
def upsert_study_log(
    payload: StudyLogIn,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    target = _parse_date(payload.date)
    if payload.minutes < 0:
        raise HTTPException(status_code=400, detail="补录时长不能为负数")
    log = db.scalars(
        select(StudyLog).where(
            StudyLog.student_id == student.id, StudyLog.log_date == target
        )
    ).first()
    if not log:
        log = StudyLog(student_id=student.id, log_date=target, manual_minutes=0, note="")
        db.add(log)
    if payload.minutes:
        log.manual_minutes = payload.minutes
    log.note = payload.note
    db.commit()
    return {
        "code": "SUCCESS",
        "manual_minutes": log.manual_minutes,
        "note": log.note,
    }


@router.get("/weeks")
def list_weeks(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> Dict[str, Any]:
    tasks = _all_tasks(db, student.id)
    return {"weeks": _week_summaries(db, student, tasks), "stages": STAGES}


@router.get("/weeks/{week_no}")
def week_detail(
    week_no: int,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    week = _get_week(db, student, week_no)
    tasks = list(
        db.scalars(
            select(Task)
            .where(Task.student_id == student.id, Task.week_no == week_no)
            .order_by(Task.day_no, Task.id)
        ).all()
    )
    days: Dict[int, List[Dict[str, Any]]] = {}
    for task in tasks:
        days.setdefault(task.day_no, []).append(_task_dict(task))
    return {
        "week": {
            "week_no": week.week_no,
            "stage_no": week.stage_no,
            "topic": week.topic,
            "goal": week.goal,
            "key_points": week.key_points,
        },
        "days": [
            {
                "day_no": day_no,
                "date": items[0]["date"],
                "cycle_day": items[0]["cycle_day"],
                "tasks": items,
            }
            for day_no, items in sorted(days.items())
        ],
    }


@router.get("/stages")
def stages(student: Student = Depends(current_student), db: Session = Depends(get_db)) -> Dict[str, Any]:
    tasks = _all_tasks(db, student.id)
    weeks = _week_summaries(db, student, tasks)
    assessments = list(
        db.scalars(select(Assessment).where(Assessment.student_id == student.id)).all()
    )
    passed_stages = {a.stage_no for a in assessments if a.kind == "stage" and a.passed}
    return {
        "stages": [
            {
                **stage,
                "progress": _stage_progress(stage["stage_no"], weeks),
                "assessment_passed": stage["stage_no"] in passed_stages,
            }
            for stage in STAGES
        ]
    }


# ---------------------------------------------------------------------------
# 复盘
# ---------------------------------------------------------------------------
@router.post("/reviews/generate")
def generate_review(
    payload: ReviewIn,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    target = _parse_date(payload.date)
    tasks = list(
        db.scalars(
            select(Task)
            .where(Task.student_id == student.id, Task.task_date == target)
            .order_by(Task.id)
        ).all()
    )
    if not tasks:
        raise HTTPException(status_code=400, detail="当天没有学习任务，暂不能生成复盘")
    core = [t for t in tasks if not t.is_optional]
    done = [t for t in core if t.done]
    high = [t for t in core if t.priority == "high"]
    high_done = [t for t in high if t.done]
    log = db.scalars(
        select(StudyLog).where(
            StudyLog.student_id == student.id, StudyLog.log_date == target
        )
    ).first()
    minutes = sum(t.minutes for t in tasks) + (log.manual_minutes if log else 0)
    stats = _compute_stats(db, student)
    day_stats = {
        "date": target.isoformat(),
        "minutes": minutes,
        "completion": _pct(len(done), len(core)),
        "high_completion": _pct(len(high_done), len(high)),
        "streak": stats["streak"],
        "done_tasks": len(done),
        "total_tasks": len(core),
    }
    unfinished = [t.title for t in core if not t.done]
    content = ai.review_report(_student_dict(student), day_stats, unfinished)

    review = db.scalars(
        select(Review).where(
            Review.student_id == student.id, Review.review_date == target
        )
    ).first()
    if not review:
        review = Review(student_id=student.id, review_date=target)
        db.add(review)
    review.stats_json = json.dumps(day_stats, ensure_ascii=False)
    review.content = content
    db.commit()
    return {"code": "SUCCESS", "review": _review_dict(review), "stats": day_stats}


def _review_dict(review: Review) -> Dict[str, Any]:
    try:
        stats = json.loads(review.stats_json)
    except Exception:
        stats = {}
    return {
        "id": review.id,
        "date": review.review_date.isoformat(),
        "stats": stats,
        "content": review.content,
        "created_at": review.created_at.strftime("%Y-%m-%d %H:%M"),
    }


@router.get("/reviews")
def list_reviews(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> Dict[str, Any]:
    reviews = list(
        db.scalars(
            select(Review)
            .where(Review.student_id == student.id)
            .order_by(Review.review_date.desc())
        ).all()
    )
    return {"reviews": [_review_dict(r) for r in reviews]}


@router.get("/reviews/{review_id}")
def review_detail(
    review_id: int,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    review = db.get(Review, review_id)
    if not review or review.student_id != student.id:
        raise HTTPException(status_code=404, detail="复盘记录不存在")
    return {"review": _review_dict(review)}


# ---------------------------------------------------------------------------
# AI 助教
# ---------------------------------------------------------------------------
@router.get("/ai/status")
def ai_status(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """返回 AI 配置与今日额度使用情况（不包含任何密钥）。"""
    return usage_summary(db, student.id)


def _get_or_create_session(
    db: Session, student: Student, session_id: Optional[int], first_message: str
) -> ChatSession:
    if session_id:
        session = db.get(ChatSession, session_id)
        if not session or session.student_id != student.id:
            raise HTTPException(status_code=404, detail="对话不存在")
        return session
    session = ChatSession(
        student_id=student.id, title=(first_message[:24] or "新对话"), updated_at=datetime.now()
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session


@router.post("/ai/chat")
def ai_chat(
    payload: ChatIn,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="请输入问题内容")
    try:
        _, usage_row = check_request(db, student.id, message)
    except AIRequestBlocked as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)

    session = _get_or_create_session(db, student, payload.session_id, message)
    stats = _compute_stats(db, student)
    today_task_titles = "、".join(
        t.title
        for t in db.scalars(
            select(Task).where(Task.student_id == student.id, Task.task_date == date.today())
        ).all()
    )
    context = {
        "current_week": stats["current_week"],
        "stage_no": stats["stage_no"],
        "today_task": today_task_titles,
        "completion": stats["overall_completion"],
    }
    if payload.task_id:
        task = db.get(Task, payload.task_id)
        if task and task.student_id == student.id:
            context["today_task"] = task.title

    memory = StudentLearningMemory(db, student)
    meta: Dict[str, Any] = {}
    reply = ai.assistant_reply(
        _student_dict(student),
        message,
        payload.category,
        context,
        memory_text=memory.as_context_block(message, payload.category),
        meta=meta,
    )
    if meta.get("mode") == "mock":
        mark_error(db, usage_row, meta.get("notice", "已降级为 mock"))
    else:
        usage_row.last_error = ""
        db.commit()

    user_msg = ChatMessage(
        student_id=student.id,
        session_id=session.id,
        role="user",
        content=message,
        category=payload.category,
        task_id=payload.task_id,
        ai_mode=meta.get("mode", "mock"),
    )
    bot_msg = ChatMessage(
        student_id=student.id,
        session_id=session.id,
        role="assistant",
        content=reply,
        category=payload.category,
        task_id=payload.task_id,
        ai_mode=meta.get("mode", "mock"),
    )
    session.updated_at = datetime.now()
    db.add_all([user_msg, bot_msg])
    db.commit()
    return {
        "code": "SUCCESS",
        "session_id": session.id,
        "ai_mode": meta.get("mode", "mock"),
        "notice": meta.get("notice", ""),
        "messages": [_chat_dict(user_msg), _chat_dict(bot_msg)],
    }


def _chat_dict(message: ChatMessage) -> Dict[str, Any]:
    return {
        "id": message.id,
        "session_id": message.session_id,
        "role": message.role,
        "content": message.content,
        "category": message.category,
        "task_id": message.task_id,
        "starred": message.starred,
        "ai_mode": message.ai_mode or "",
        "created_at": message.created_at.strftime("%m-%d %H:%M"),
    }


def _session_dict(session: ChatSession, count: int = 0) -> Dict[str, Any]:
    return {
        "id": session.id,
        "title": session.title,
        "message_count": count,
        "updated_at": session.updated_at.strftime("%m-%d %H:%M"),
    }


@router.get("/ai/sessions")
def list_sessions(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> Dict[str, Any]:
    sessions = list(
        db.scalars(
            select(ChatSession)
            .where(ChatSession.student_id == student.id)
            .order_by(ChatSession.updated_at.desc())
        ).all()
    )
    counts = dict(
        db.execute(
            select(ChatMessage.session_id, func.count(ChatMessage.id))
            .where(ChatMessage.student_id == student.id)
            .group_by(ChatMessage.session_id)
        ).all()
    )
    return {"sessions": [_session_dict(s, counts.get(s.id, 0)) for s in sessions]}


@router.post("/ai/sessions")
def create_session(
    payload: Optional[Dict[str, Any]] = None,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    title = str((payload or {}).get("title") or "新对话")[:24]
    session = ChatSession(student_id=student.id, title=title, updated_at=datetime.now())
    db.add(session)
    db.commit()
    return {"code": "SUCCESS", "session": _session_dict(session, 0)}


@router.delete("/ai/sessions/{session_id}")
def delete_session(
    session_id: int,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    session = db.get(ChatSession, session_id)
    if not session or session.student_id != student.id:
        raise HTTPException(status_code=404, detail="对话不存在")
    db.query(ChatMessage).filter(
        ChatMessage.student_id == student.id, ChatMessage.session_id == session_id
    ).delete()
    db.delete(session)
    db.commit()
    return {"code": "SUCCESS"}


@router.delete("/ai/sessions/{session_id}/messages")
def clear_session(
    session_id: int,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    session = db.get(ChatSession, session_id)
    if not session or session.student_id != student.id:
        raise HTTPException(status_code=404, detail="对话不存在")
    db.query(ChatMessage).filter(
        ChatMessage.student_id == student.id, ChatMessage.session_id == session_id
    ).delete()
    session.updated_at = datetime.now()
    db.commit()
    return {"code": "SUCCESS"}


@router.get("/ai/messages")
def list_messages(
    search: Optional[str] = None,
    starred: Optional[bool] = None,
    category: Optional[str] = None,
    session_id: Optional[int] = None,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    query = select(ChatMessage).where(ChatMessage.student_id == student.id)
    if session_id:
        query = query.where(ChatMessage.session_id == session_id)
    if category and category != "all":
        query = query.where(ChatMessage.category == category)
    if starred:
        query = query.where(ChatMessage.starred.is_(True))
    if search:
        query = query.where(ChatMessage.content.contains(search))
    messages = list(db.scalars(query.order_by(ChatMessage.id)).all())
    return {"messages": [_chat_dict(m) for m in messages]}


@router.post("/ai/messages/{message_id}/regenerate")
def regenerate_message(
    message_id: int,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """重新生成某条 AI 回答（基于同会话上一条提问）。"""
    target = db.get(ChatMessage, message_id)
    if not target or target.student_id != student.id or target.role != "assistant":
        raise HTTPException(status_code=404, detail="可重新生成的回答不存在")
    question = db.scalars(
        select(ChatMessage)
        .where(
            ChatMessage.student_id == student.id,
            ChatMessage.session_id == target.session_id,
            ChatMessage.role == "user",
            ChatMessage.id < target.id,
        )
        .order_by(ChatMessage.id.desc())
    ).first()
    if not question:
        raise HTTPException(status_code=400, detail="找不到对应的提问")
    try:
        _, usage_row = check_request(db, student.id, question.content, dedupe=False)
    except AIRequestBlocked as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)

    memory = StudentLearningMemory(db, student)
    meta: Dict[str, Any] = {}
    reply = ai.assistant_reply(
        _student_dict(student),
        question.content,
        target.category,
        {},
        memory_text=memory.as_context_block(question.content, target.category),
        meta=meta,
    )
    if meta.get("mode") == "mock":
        mark_error(db, usage_row, meta.get("notice", "已降级为 mock"))
    else:
        usage_row.last_error = ""
        db.commit()
    target.content = reply
    target.ai_mode = meta.get("mode", "mock")
    target.created_at = datetime.now()
    db.commit()
    return {
        "code": "SUCCESS",
        "ai_mode": meta.get("mode", "mock"),
        "notice": meta.get("notice", ""),
        "message": _chat_dict(target),
    }


@router.patch("/ai/messages/{message_id}")
def star_message(
    message_id: int,
    payload: StarIn,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    message = db.get(ChatMessage, message_id)
    if not message or message.student_id != student.id:
        raise HTTPException(status_code=404, detail="消息不存在")
    message.starred = payload.starred
    db.commit()
    return {"code": "SUCCESS", "message": _chat_dict(message)}


@router.post("/tasks/{task_id}/tutoring")
def task_tutoring(
    task_id: int,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    task = db.get(Task, task_id)
    if not task or task.student_id != student.id:
        raise HTTPException(status_code=404, detail="任务不存在")
    week = _get_week(db, student, task.week_no)
    week_dict = {
        "week_no": week.week_no,
        "stage_no": week.stage_no,
        "topic": week.topic,
        "goal": week.goal,
    }
    try:
        _, usage_row = check_request(db, student.id, f"{task.title}{task.description}")
    except AIRequestBlocked as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    memory = StudentLearningMemory(db, student)
    meta: Dict[str, Any] = {}
    content = ai.task_tutoring(
        _student_dict(student),
        _task_dict(task),
        week_dict,
        memory_text=memory.as_context_block(task.title, "code"),
        meta=meta,
    )
    if meta.get("mode") == "mock":
        mark_error(db, usage_row, meta.get("notice", "已降级为 mock"))
    else:
        usage_row.last_error = ""
        db.commit()
    message = ChatMessage(
        student_id=student.id,
        role="assistant",
        content=content,
        category="code",
        task_id=task.id,
        ai_mode=meta.get("mode", "mock"),
    )
    db.add(message)
    db.commit()
    return {
        "code": "SUCCESS",
        "ai_mode": meta.get("mode", "mock"),
        "notice": meta.get("notice", ""),
        "message": _chat_dict(message),
    }


# ---------------------------------------------------------------------------
# AI 计划调整建议（必须用户确认后才执行）
# ---------------------------------------------------------------------------
PLAN_CHANGE_HELP = "以下建议不会自动执行，需要你确认后才会应用。"


@router.post("/ai/plan-suggestions")
def create_plan_suggestion(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> Dict[str, Any]:
    """AI 根据逾期未完成任务给出调整建议，原计划保留，等待用户确认。"""
    overdue = list(
        db.scalars(
            select(Task)
            .where(
                Task.student_id == student.id,
                Task.done.is_(False),
                Task.is_optional.is_(False),
                Task.task_date <= date.today(),
            )
            .order_by(Task.task_date)
            .limit(5)
        ).all()
    )
    if not overdue:
        return {"code": "SUCCESS", "suggestion": None, "message": "当前没有需要调整的逾期任务"}

    changes = [
        {
            "task_id": task.id,
            "title": task.title,
            "from_date": task.task_date.isoformat(),
            "to_date": (task.task_date + timedelta(days=1)).isoformat(),
        }
        for task in overdue
    ]
    original_summary = "；".join(
        f"{item['from_date']} {item['title']}" for item in changes
    )
    prompt = (
        "以下是学员逾期未完成的任务，请给出简明的调整建议（不超过 200 字），"
        "说明为什么要顺延、如何避免再次逾期，不得改变固定阶段顺序与学习时间：\n"
        + "\n".join(f"- {item['from_date']} {item['title']}" for item in changes)
    )
    meta: Dict[str, Any] = {}
    try:
        _, usage_row = check_request(db, student.id, prompt)
    except AIRequestBlocked as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    memory = StudentLearningMemory(db, student)
    suggestion = ai.call_llm(
        [{"role": "user", "content": prompt + "\n" + memory.as_context_block("计划调整", "plan")}],
        meta=meta,
    )
    if not suggestion:
        suggestion = (
            f"检测到 {len(changes)} 项逾期任务。建议保留原计划记录，将未完成任务顺延到次日作为补充任务，"
            "并优先完成高优先级项；连续逾期时先降低单日任务量，而不是压缩复习时间。"
        )
    if meta.get("mode") == "mock":
        mark_error(db, usage_row, meta.get("notice", "已降级为 mock"))
    else:
        usage_row.last_error = ""
        db.commit()
    record = PlanSuggestion(
        student_id=student.id,
        status="pending",
        suggestion=suggestion,
        changes_json=json.dumps(changes, ensure_ascii=False),
        original_summary=original_summary,
    )
    db.add(record)
    db.commit()
    return {
        "code": "SUCCESS",
        "suggestion": _plan_suggestion_dict(record),
        "ai_mode": meta.get("mode", "mock"),
        "notice": meta.get("notice", ""),
    }


def _plan_suggestion_dict(record: PlanSuggestion) -> Dict[str, Any]:
    return {
        "id": record.id,
        "status": record.status,
        "suggestion": record.suggestion,
        "changes": json.loads(record.changes_json or "[]"),
        "original_summary": record.original_summary,
        "created_at": record.created_at.strftime("%m-%d %H:%M"),
    }


@router.get("/ai/plan-suggestions")
def list_plan_suggestions(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> Dict[str, Any]:
    records = list(
        db.scalars(
            select(PlanSuggestion)
            .where(PlanSuggestion.student_id == student.id)
            .order_by(PlanSuggestion.id.desc())
            .limit(20)
        ).all()
    )
    return {"suggestions": [_plan_suggestion_dict(r) for r in records]}


@router.post("/ai/plan-suggestions/{suggestion_id}/confirm")
def confirm_plan_suggestion(
    suggestion_id: int,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """用户确认后才真正调整：原任务保留，新增次日补充任务。"""
    record = db.get(PlanSuggestion, suggestion_id)
    if not record or record.student_id != student.id:
        raise HTTPException(status_code=404, detail="建议不存在")
    if record.status != "pending":
        raise HTTPException(status_code=400, detail="该建议已处理")
    created: List[Dict[str, Any]] = []
    for item in json.loads(record.changes_json or "[]"):
        task = db.get(Task, item.get("task_id"))
        if not task or task.student_id != student.id or task.done:
            continue
        supplement = _add_supplement_task(db, student, task)
        created.append(_task_dict(supplement))
    record.status = "accepted"
    db.commit()
    return {"code": "SUCCESS", "created": created, "suggestion": _plan_suggestion_dict(record)}


@router.post("/ai/plan-suggestions/{suggestion_id}/reject")
def reject_plan_suggestion(
    suggestion_id: int,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    record = db.get(PlanSuggestion, suggestion_id)
    if not record or record.student_id != student.id:
        raise HTTPException(status_code=404, detail="建议不存在")
    record.status = "rejected"
    db.commit()
    return {"code": "SUCCESS", "suggestion": _plan_suggestion_dict(record)}


# ---------------------------------------------------------------------------
# 项目档案与作品集
# ---------------------------------------------------------------------------
def _project_dict(project: Project) -> Dict[str, Any]:
    return {
        "id": project.id,
        "stage_no": project.stage_no,
        "name": project.name,
        "intro": project.intro,
        "tech_stack": project.tech_stack,
        "repo_url": project.repo_url,
        "deploy_url": project.deploy_url,
        "screenshot_url": project.screenshot_url,
        "code_path": project.code_path,
        "process": project.process,
        "problems": project.problems,
        "ai_review": project.ai_review,
        "status": project.status,
        "created_at": project.created_at.strftime("%Y-%m-%d"),
        "completed_at": project.completed_at.strftime("%Y-%m-%d") if project.completed_at else "",
    }


@router.get("/projects")
def list_projects(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> Dict[str, Any]:
    projects = list(
        db.scalars(
            select(Project)
            .where(Project.student_id == student.id)
            .order_by(Project.stage_no, Project.id)
        ).all()
    )
    return {"projects": [_project_dict(p) for p in projects]}


@router.get("/projects/recommendations")
def project_recommendations(
    stage: int = 1,
    student: Student = Depends(current_student),
) -> Dict[str, Any]:
    stage = min(3, max(1, stage))
    return {"recommendations": ai.project_recommendations(_student_dict(student), stage)}


@router.post("/projects")
def create_project(
    payload: ProjectIn,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    project = Project(student_id=student.id, **payload.model_dump())
    db.add(project)
    db.commit()
    return {"code": "SUCCESS", "project": _project_dict(project)}


@router.patch("/projects/{project_id}")
def update_project(
    project_id: int,
    payload: Dict[str, Any],
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    project = db.get(Project, project_id)
    if not project or project.student_id != student.id:
        raise HTTPException(status_code=404, detail="项目不存在")
    allowed = {
        "stage_no", "name", "intro", "tech_stack", "repo_url", "deploy_url",
        "screenshot_url", "code_path", "process", "problems", "ai_review", "status",
    }
    for key, value in payload.items():
        if key in allowed:
            setattr(project, key, value)
    if payload.get("status") == "done" and not project.completed_at:
        project.completed_at = datetime.now()
        project.ai_review = ai.stage_assessment_feedback(
            _student_dict(student), min(3, max(1, project.stage_no)), 85, True
        )
    db.commit()
    return {"code": "SUCCESS", "project": _project_dict(project)}


@router.delete("/projects/{project_id}")
def delete_project(
    project_id: int,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    project = db.get(Project, project_id)
    if not project or project.student_id != student.id:
        raise HTTPException(status_code=404, detail="项目不存在")
    db.delete(project)
    db.commit()
    return {"code": "SUCCESS"}


@router.get("/portfolio")
def portfolio(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> Dict[str, Any]:
    projects = list(
        db.scalars(
            select(Project).where(Project.student_id == student.id).order_by(Project.stage_no)
        ).all()
    )
    return {
        "student": _student_dict(student),
        "projects": [_project_dict(p) for p in projects],
        "done_count": len([p for p in projects if p.status == "done"]),
    }


# ---------------------------------------------------------------------------
# 资料库与文件
# ---------------------------------------------------------------------------
def _resource_dict(resource: Resource) -> Dict[str, Any]:
    return {
        "id": resource.id,
        "stage_no": resource.stage_no,
        "domain": resource.domain,
        "type": resource.type,
        "title": resource.title,
        "url": resource.url,
        "file_path": resource.file_path,
        "note": resource.note,
        "tags": resource.tags,
        "task_id": resource.task_id,
        "created_at": resource.created_at.strftime("%Y-%m-%d"),
    }


@router.get("/resources")
def list_resources(
    search: Optional[str] = None,
    stage: Optional[int] = None,
    type: Optional[str] = None,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    query = select(Resource).where(Resource.student_id == student.id)
    if stage is not None:
        query = query.where(Resource.stage_no == stage)
    if type and type != "all":
        query = query.where(Resource.type == type)
    if search:
        query = query.where(
            Resource.title.contains(search)
            | Resource.tags.contains(search)
            | Resource.note.contains(search)
        )
    items = list(db.scalars(query.order_by(Resource.id.desc())).all())
    return {"resources": [_resource_dict(r) for r in items]}


@router.post("/resources")
def create_resource(
    payload: ResourceIn,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="资料标题不能为空")
    resource = Resource(student_id=student.id, **payload.model_dump())
    db.add(resource)
    db.commit()
    return {"code": "SUCCESS", "resource": _resource_dict(resource)}


@router.patch("/resources/{resource_id}")
def update_resource(
    resource_id: int,
    payload: Dict[str, Any],
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    resource = db.get(Resource, resource_id)
    if not resource or resource.student_id != student.id:
        raise HTTPException(status_code=404, detail="资料不存在")
    for key in ("stage_no", "domain", "type", "title", "url", "note", "tags", "task_id"):
        if key in payload:
            setattr(resource, key, payload[key])
    db.commit()
    return {"code": "SUCCESS", "resource": _resource_dict(resource)}


@router.delete("/resources/{resource_id}")
def delete_resource(
    resource_id: int,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    resource = db.get(Resource, resource_id)
    if not resource or resource.student_id != student.id:
        raise HTTPException(status_code=404, detail="资料不存在")
    db.delete(resource)
    db.commit()
    return {"code": "SUCCESS"}


@router.post("/upload")
def upload_file(
    file: UploadFile = File(...),
    stage_no: int = Form(0),
    domain: str = Form("通用"),
    note: str = Form(""),
    tags: str = Form(""),
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    safe_name = re.sub(r"[^\w.\-\u4e00-\u9fa5]", "_", file.filename or "file")
    stored_name = f"{student.code}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{safe_name}"
    target = UPLOAD_DIR / stored_name
    with target.open("wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    resource = Resource(
        student_id=student.id,
        stage_no=stage_no,
        domain=domain,
        type="file",
        title=safe_name,
        url=f"/api/files/{stored_name}",
        file_path=str(target.relative_to(BASE_DIR)),
        note=note,
        tags=tags,
    )
    db.add(resource)
    db.commit()
    return {"code": "SUCCESS", "resource": _resource_dict(resource)}


@router.get("/files/{filename}")
def get_file(filename: str) -> FileResponse:
    path = UPLOAD_DIR / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="文件不存在")
    return FileResponse(path, filename=filename)


# ---------------------------------------------------------------------------
# 阶段考核 / 毕业报告
# ---------------------------------------------------------------------------
@router.post("/assessments")
def create_assessment(
    payload: AssessmentIn,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    passed = (
        payload.score >= 80 and payload.project_done and payload.acceptance_passed
    )
    feedback = ai.stage_assessment_feedback(
        _student_dict(student),
        min(3, max(1, payload.stage_no)),
        payload.score,
        passed,
    )
    assessment = Assessment(
        student_id=student.id,
        kind=payload.kind,
        stage_no=payload.stage_no,
        score=payload.score,
        project_done=payload.project_done,
        acceptance_passed=payload.acceptance_passed,
        passed=passed,
        feedback=feedback,
    )
    db.add(assessment)
    db.commit()
    return {
        "code": "SUCCESS",
        "passed": passed,
        "feedback": feedback,
        "assessment_id": assessment.id,
    }


@router.get("/assessments")
def list_assessments(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> Dict[str, Any]:
    items = list(
        db.scalars(
            select(Assessment)
            .where(Assessment.student_id == student.id)
            .order_by(Assessment.created_at.desc())
        ).all()
    )
    return {
        "assessments": [
            {
                "id": a.id,
                "kind": a.kind,
                "stage_no": a.stage_no,
                "score": a.score,
                "project_done": a.project_done,
                "acceptance_passed": a.acceptance_passed,
                "passed": a.passed,
                "feedback": a.feedback,
                "created_at": a.created_at.strftime("%Y-%m-%d %H:%M"),
            }
            for a in items
        ]
    }


@router.get("/graduation")
def graduation(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> Dict[str, Any]:
    tasks = _all_tasks(db, student.id)
    stats = _compute_stats(db, student, tasks)
    projects = list(
        db.scalars(select(Project).where(Project.student_id == student.id)).all()
    )
    assessments = list(
        db.scalars(select(Assessment).where(Assessment.student_id == student.id)).all()
    )
    metrics = {
        **stats,
        "project_count": len([p for p in projects if p.status == "done"]),
        "assessment_count": len([a for a in assessments if a.passed]),
    }
    report = ai.graduation_report(_student_dict(student), metrics)
    return {"metrics": metrics, "report": report, "portfolio": [_project_dict(p) for p in projects]}


# ---------------------------------------------------------------------------
# 提醒设置 / 备份导出导入
# ---------------------------------------------------------------------------
@router.get("/settings")
def get_settings(student: Student = Depends(current_student)) -> Dict[str, Any]:
    return {
        "reminder_enabled": student.reminder_enabled,
        "reminder_time": student.reminder_time,
    }


@router.patch("/settings")
def update_settings(
    payload: SettingsIn,
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    if payload.reminder_enabled is not None:
        student.reminder_enabled = payload.reminder_enabled
    if payload.reminder_time:
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", payload.reminder_time):
            raise HTTPException(status_code=400, detail="提醒时间格式必须为 HH:MM")
        student.reminder_time = payload.reminder_time
    db.commit()
    return {
        "code": "SUCCESS",
        "reminder_enabled": student.reminder_enabled,
        "reminder_time": student.reminder_time,
    }


@router.get("/export/json")
def export_json(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> JSONResponse:
    tasks = _all_tasks(db, student.id)
    reviews = list(db.scalars(select(Review).where(Review.student_id == student.id)).all())
    chats = list(
        db.scalars(select(ChatMessage).where(ChatMessage.student_id == student.id)).all()
    )
    projects = list(
        db.scalars(select(Project).where(Project.student_id == student.id)).all()
    )
    resources = list(
        db.scalars(select(Resource).where(Resource.student_id == student.id)).all()
    )
    logs = list(db.scalars(select(StudyLog).where(StudyLog.student_id == student.id)).all())
    assessments = list(
        db.scalars(select(Assessment).where(Assessment.student_id == student.id)).all()
    )
    payload = {
        "exported_at": datetime.now().isoformat(),
        "student": {
            **_student_dict(student),
            "recovery_key": student.recovery_key,
        },
        "tasks": [_task_dict(t) for t in tasks],
        "study_logs": [
            {"date": log.log_date.isoformat(), "manual_minutes": log.manual_minutes, "note": log.note}
            for log in logs
        ],
        "reviews": [_review_dict(r) for r in reviews],
        "chat_messages": [_chat_dict(m) for m in chats],
        "projects": [_project_dict(p) for p in projects],
        "resources": [_resource_dict(r) for r in resources],
        "assessments": [
            {
                "kind": a.kind,
                "stage_no": a.stage_no,
                "score": a.score,
                "project_done": a.project_done,
                "acceptance_passed": a.acceptance_passed,
                "passed": a.passed,
                "feedback": a.feedback,
            }
            for a in assessments
        ],
    }
    filename = f"backup_{student.code}_{datetime.now().strftime('%Y%m%d_%H%M')}.json"
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/export/excel")
def export_excel(
    student: Student = Depends(current_student), db: Session = Depends(get_db)
) -> StreamingResponse:
    tasks = _all_tasks(db, student.id)
    stats = _compute_stats(db, student, tasks)
    weeks = _week_summaries(db, student, tasks)
    reviews = list(
        db.scalars(select(Review).where(Review.student_id == student.id)).all()
    )
    assessments = list(
        db.scalars(select(Assessment).where(Assessment.student_id == student.id)).all()
    )
    review_rows = [
        {
            "review_date": r.review_date.isoformat(),
            "stats_json": r.stats_json,
            "content": r.content,
        }
        for r in reviews
    ]
    assessment_rows = [
        {
            "kind": a.kind,
            "stage_no": a.stage_no,
            "score": a.score,
            "project_done": a.project_done,
            "acceptance_passed": a.acceptance_passed,
            "passed": a.passed,
            "feedback": a.feedback,
            "created_at": a.created_at.strftime("%Y-%m-%d %H:%M"),
        }
        for a in assessments
    ]
    buffer = build_stats_workbook(
        _student_dict(student),
        weeks,
        [_task_dict(t) for t in tasks],
        review_rows,
        assessment_rows,
        stats,
    )
    filename = f"learning_stats_{student.code}.xlsx"
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/import/json")
async def import_json(
    file: UploadFile = File(...),
    confirm: bool = Form(False),
    student: Student = Depends(current_student),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    if not confirm:
        raise HTTPException(status_code=400, detail="导入前需要确认，避免覆盖现有记录")
    try:
        data = json.loads((await file.read()).decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="备份文件不是合法的 JSON")
    if not isinstance(data, dict) or "student" not in data:
        raise HTTPException(status_code=400, detail="备份文件结构不正确，缺少 student 字段")

    restored = {"resources": 0, "projects": 0, "reviews": 0}
    existing_titles = {r.title for r in db.scalars(
        select(Resource).where(Resource.student_id == student.id)
    ).all()}
    for item in data.get("resources", []):
        title = str(item.get("title", "")).strip()
        if not title or title in existing_titles:
            continue
        db.add(
            Resource(
                student_id=student.id,
                stage_no=int(item.get("stage_no", 0) or 0),
                domain=str(item.get("domain", "通用")),
                type=str(item.get("type", "link")),
                title=title,
                url=str(item.get("url", "")),
                note=str(item.get("note", "")),
                tags=str(item.get("tags", "")),
            )
        )
        existing_titles.add(title)
        restored["resources"] += 1

    existing_projects = {p.name for p in db.scalars(
        select(Project).where(Project.student_id == student.id)
    ).all()}
    for item in data.get("projects", []):
        name = str(item.get("name", "")).strip()
        if not name or name in existing_projects:
            continue
        db.add(
            Project(
                student_id=student.id,
                stage_no=int(item.get("stage_no", 1) or 1),
                name=name,
                intro=str(item.get("intro", "")),
                tech_stack=str(item.get("tech_stack", "")),
                repo_url=str(item.get("repo_url", "")),
                deploy_url=str(item.get("deploy_url", "")),
                process=str(item.get("process", "")),
                problems=str(item.get("problems", "")),
                status=str(item.get("status", "planned")),
            )
        )
        existing_projects.add(name)
        restored["projects"] += 1

    existing_reviews = {r.review_date for r in db.scalars(
        select(Review).where(Review.student_id == student.id)
    ).all()}
    for item in data.get("reviews", []):
        try:
            review_date = datetime.strptime(str(item.get("date")), "%Y-%m-%d").date()
        except Exception:
            continue
        if review_date in existing_reviews:
            continue
        db.add(
            Review(
                student_id=student.id,
                review_date=review_date,
                stats_json=json.dumps(item.get("stats", {}), ensure_ascii=False),
                content=str(item.get("content", "")),
            )
        )
        existing_reviews.add(review_date)
        restored["reviews"] += 1

    db.commit()
    return {
        "code": "SUCCESS",
        "message": "导入完成，已有记录全部保留（仅补充缺失数据）",
        "restored": restored,
    }
