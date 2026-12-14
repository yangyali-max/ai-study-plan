"""SQLite + SQLAlchemy 数据层：学习任务、打卡、复盘、AI 对话、项目、资料、身份码等。"""

import os
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
)
from sqlalchemy.orm import declarative_base, sessionmaker

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = Path(os.getenv("DB_PATH") or (DATA_DIR / "study.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    f"sqlite:///{DB_PATH.as_posix()}",
    connect_args={"check_same_thread": False},
    future=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
Base = declarative_base()


class Student(Base):
    """匿名学生账户：身份码 + 恢复密钥。"""

    __tablename__ = "students"

    id = Column(Integer, primary_key=True)
    code = Column(String(16), unique=True, index=True, nullable=False)
    recovery_key = Column(String(32), nullable=False)
    name = Column(String(20), nullable=False)
    gender = Column(String(4), nullable=False)
    age = Column(Integer, nullable=False)
    education = Column(String(16), nullable=False)
    knowledge_base = Column(String(200), nullable=False)
    study_habit = Column(String(200), nullable=False)
    start_date = Column(Date, nullable=False, default=date.today)
    reminder_enabled = Column(Boolean, nullable=False, default=True)
    reminder_time = Column(String(8), nullable=False, default="08:20")
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class Week(Base):
    __tablename__ = "weeks"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), index=True, nullable=False)
    week_no = Column(Integer, nullable=False)
    stage_no = Column(Integer, nullable=False)
    topic = Column(String(80), nullable=False)
    goal = Column(Text, nullable=False)
    key_points = Column(Text, nullable=False)


class Task(Base):
    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), index=True, nullable=False)
    week_no = Column(Integer, nullable=False, index=True)
    day_no = Column(Integer, nullable=False, index=True)  # 1-168
    cycle_day = Column(Integer, nullable=False)  # 1/2 上课，3 自习/休息
    task_date = Column(Date, nullable=False, index=True)
    slot = Column(String(12), nullable=False)  # morning/afternoon/evening
    title = Column(String(160), nullable=False)
    description = Column(Text, nullable=False, default="")
    priority = Column(String(8), nullable=False, default="mid")  # high/mid/low
    is_optional = Column(Boolean, nullable=False, default=False)
    knowledge_points = Column(Text, nullable=False, default="")
    done = Column(Boolean, nullable=False, default=False)
    done_date = Column(Date, nullable=True)
    minutes = Column(Integer, nullable=False, default=0)
    note = Column(Text, nullable=False, default="")


class StudyLog(Base):
    """每日学习记录：手动补录时长与当日心得。"""

    __tablename__ = "study_logs"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), index=True, nullable=False)
    log_date = Column(Date, nullable=False, index=True)
    manual_minutes = Column(Integer, nullable=False, default=0)
    note = Column(Text, nullable=False, default="")


class Review(Base):
    __tablename__ = "reviews"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), index=True, nullable=False)
    review_date = Column(Date, nullable=False, index=True)
    stats_json = Column(Text, nullable=False, default="{}")
    content = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class ChatSession(Base):
    """AI 助教会话：一次连续多轮对话。"""

    __tablename__ = "chat_sessions"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), index=True, nullable=False)
    title = Column(String(80), nullable=False, default="新对话")
    created_at = Column(DateTime, nullable=False, default=datetime.now)
    updated_at = Column(DateTime, nullable=False, default=datetime.now)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), index=True, nullable=False)
    session_id = Column(Integer, nullable=True, index=True)
    role = Column(String(10), nullable=False)  # user/assistant
    content = Column(Text, nullable=False)
    category = Column(String(16), nullable=False, default="general")
    task_id = Column(Integer, nullable=True)
    starred = Column(Boolean, nullable=False, default=False)
    ai_mode = Column(String(12), nullable=False, default="")  # remote/mock
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class AIUsage(Base):
    """每日 AI 调用计数，用于免费额度保护。"""

    __tablename__ = "ai_usage"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), index=True, nullable=False)
    usage_date = Column(Date, nullable=False, index=True)
    request_count = Column(Integer, nullable=False, default=0)
    last_error = Column(String(200), nullable=False, default="")


class PlanSuggestion(Base):
    """AI 学习计划调整建议：需用户确认后才执行。"""

    __tablename__ = "plan_suggestions"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), index=True, nullable=False)
    status = Column(String(12), nullable=False, default="pending")  # pending/accepted/rejected
    suggestion = Column(Text, nullable=False, default="")
    changes_json = Column(Text, nullable=False, default="[]")
    original_summary = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class Project(Base):
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), index=True, nullable=False)
    stage_no = Column(Integer, nullable=False, default=1)
    name = Column(String(120), nullable=False)
    intro = Column(Text, nullable=False, default="")
    tech_stack = Column(String(200), nullable=False, default="")
    repo_url = Column(String(300), nullable=False, default="")
    deploy_url = Column(String(300), nullable=False, default="")
    screenshot_url = Column(String(300), nullable=False, default="")
    code_path = Column(String(300), nullable=False, default="")
    process = Column(Text, nullable=False, default="")
    problems = Column(Text, nullable=False, default="")
    ai_review = Column(Text, nullable=False, default="")
    status = Column(String(16), nullable=False, default="planned")  # planned/doing/done
    created_at = Column(DateTime, nullable=False, default=datetime.now)
    completed_at = Column(DateTime, nullable=True)


class Resource(Base):
    __tablename__ = "resources"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), index=True, nullable=False)
    stage_no = Column(Integer, nullable=False, default=0)  # 0 表示通用
    domain = Column(String(60), nullable=False, default="通用")
    type = Column(String(20), nullable=False, default="link")  # link/video/pdf/doc/code/note/case/file
    title = Column(String(160), nullable=False)
    url = Column(String(500), nullable=False, default="")
    file_path = Column(String(500), nullable=False, default="")
    note = Column(Text, nullable=False, default="")
    tags = Column(String(200), nullable=False, default="")
    task_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.now)


class Assessment(Base):
    """阶段考核与毕业考核记录。"""

    __tablename__ = "assessments"

    id = Column(Integer, primary_key=True)
    student_id = Column(Integer, ForeignKey("students.id"), index=True, nullable=False)
    kind = Column(String(16), nullable=False, default="stage")  # stage/graduate
    stage_no = Column(Integer, nullable=False, default=0)
    score = Column(Float, nullable=False, default=0)
    project_done = Column(Boolean, nullable=False, default=False)
    acceptance_passed = Column(Boolean, nullable=False, default=False)
    passed = Column(Boolean, nullable=False, default=False)
    feedback = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=datetime.now)


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _migrate_columns()


def _migrate_columns() -> None:
    """轻量迁移：为已有 SQLite 表补充新增列（不做复杂迁移）。"""
    with engine.connect() as conn:
        columns = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info(chat_messages)")]
        if "session_id" not in columns:
            conn.exec_driver_sql("ALTER TABLE chat_messages ADD COLUMN session_id INTEGER")
        if "ai_mode" not in columns:
            conn.exec_driver_sql("ALTER TABLE chat_messages ADD COLUMN ai_mode VARCHAR(12) DEFAULT ''")
        conn.commit()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
