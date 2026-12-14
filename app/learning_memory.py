"""StudentLearningMemory：跨会话的长期学习记忆（由系统维护，不依赖模型上下文）。

数据来自现有 SQLite：学生档案、任务进度、复盘、项目、历史对话。
发送给外部模型前做去标识化（不发送真实姓名、身份码、恢复密钥等）。
"""

from datetime import date
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import ChatMessage, Project, Review, Student, Task
from .planner import classify_level

# 不同问题领域检索的记忆片段
DOMAIN_KEYWORDS: Dict[str, List[str]] = {
    "code": ["python", "java", "代码", "函数", "报错", "异常", "调试", "bug", "循环", "数组", "语法"],
    "frontend": ["前端", "html", "css", "javascript", "react", "页面", "样式", "组件"],
    "project": ["项目", "架构", "部署", "接口", "数据库", "全栈", "验收"],
    "plan": ["计划", "进度", "安排", "周", "任务", "调整", "复习"],
    "review": ["审查", "优化", "重构", "代码质量", "规范"],
    "diagnosis": ["薄弱", "不会", "落后", "诊断", "掌握"],
    "assessment": ["考核", "评分", "评估", "毕业", "能力"],
}

ERROR_HINTS = ("报错", "错误", "异常", "失败", "不生效", "跑不通", "traceback", "error", "exception")

LEVEL_TEXT = {
    "beginner": "初学者（需要详细解释与示例）",
    "intermediate": "进阶（给思路与分步提示）",
    "advanced": "高阶（优先代码审查与诊断）",
}


class StudentLearningMemory:
    """按需检索学生长期记忆，控制上下文长度，避免把全部历史塞给模型。"""

    def __init__(self, db: Session, student: Student) -> None:
        self.db = db
        self.student = student

    # ---------------- 基础档案 ----------------
    def profile(self) -> Dict[str, Any]:
        level = classify_level(self.student.knowledge_base or "")
        return {
            "学历": self.student.education,
            "编程基础": self.student.knowledge_base,
            "学习习惯": self.student.study_habit,
            "能力水平": LEVEL_TEXT[level],
            "起始日期": self.student.start_date.isoformat(),
        }

    # ---------------- 学习进度 ----------------
    def progress(self) -> Dict[str, Any]:
        tasks = list(
            self.db.scalars(
                select(Task).where(
                    Task.student_id == self.student.id, Task.is_optional.is_(False)
                )
            ).all()
        )
        done = [task for task in tasks if task.done]
        today = date.today()
        elapsed_weeks = max(1, ((today - self.student.start_date).days) // 7 + 1)
        current_week = min(24, elapsed_weeks)
        overdue = [
            task
            for task in tasks
            if not task.done and task.task_date < today
        ]
        return {
            "当前周次": current_week,
            "当前阶段": 1 if current_week <= 8 else 2 if current_week <= 16 else 3,
            "总体完成率": round(len(done) * 100 / len(tasks), 1) if tasks else 0.0,
            "已完成任务": len(done),
            "总任务": len(tasks),
            "逾期未完成任务": [task.title for task in overdue[:5]],
        }

    # ---------------- 知识薄弱点 ----------------
    def weak_points(self) -> Dict[str, Any]:
        overdue = list(
            self.db.scalars(
                select(Task).where(
                    Task.student_id == self.student.id,
                    Task.done.is_(False),
                    Task.is_optional.is_(False),
                    Task.priority == "high",
                    Task.task_date < date.today(),
                )
            ).all()
        )
        points: List[str] = []
        for task in overdue:
            for item in (task.knowledge_points or "").replace("，", ",").split(","):
                item = item.strip()
                if item and item not in points:
                    points.append(item)
        errors = self._error_messages()
        return {
            "未掌握知识点（逾期高优先级任务）": points[:6] or ["暂无明显逾期知识点"],
            "近期反复出错的提问": errors[:4] or ["暂无记录"],
        }

    def _error_messages(self) -> List[str]:
        messages = list(
            self.db.scalars(
                select(ChatMessage)
                .where(ChatMessage.student_id == self.student.id, ChatMessage.role == "user")
                .order_by(ChatMessage.id.desc())
                .limit(80)
            ).all()
        )
        result: List[str] = []
        for message in messages:
            content = (message.content or "").strip().replace("\n", " ")
            if any(hint in content.lower() for hint in ERROR_HINTS) and content not in result:
                result.append(content[:60])
        return result

    # ---------------- 项目经历 ----------------
    def projects(self) -> List[Dict[str, Any]]:
        rows = list(
            self.db.scalars(
                select(Project)
                .where(Project.student_id == self.student.id)
                .order_by(Project.id.desc())
                .limit(3)
            ).all()
        )
        return [
            {
                "名称": row.name,
                "技术栈": row.tech_stack,
                "状态": row.status,
                "问题与解决": (row.problems or "")[:120],
            }
            for row in rows
        ]

    # ---------------- 学习偏好 ----------------
    def preferences(self) -> Dict[str, Any]:
        habit = self.student.study_habit or ""
        if "晚" in habit:
            rhythm = "夜间效率更高，晚自习安排重点任务"
        elif "早" in habit or "白天" in habit:
            rhythm = "白天效率更高，上午安排核心难点"
        else:
            rhythm = "按固定三段式节奏学习"
        return {"学习节奏": rhythm, "讲解深度": LEVEL_TEXT[classify_level(self.student.knowledge_base or "")]}

    # ---------------- 最近复盘结论 ----------------
    def recent_reviews(self, limit: int = 2) -> List[str]:
        rows = list(
            self.db.scalars(
                select(Review)
                .where(Review.student_id == self.student.id)
                .order_by(Review.id.desc())
                .limit(limit)
            ).all()
        )
        return [(row.content or "")[:200] for row in rows]

    def detect_domain(self, question: str) -> str:
        text = (question or "").lower()
        scores = {
            domain: sum(1 for word in words if word in text)
            for domain, words in DOMAIN_KEYWORDS.items()
        }
        best = max(scores, key=scores.get)
        return best if scores[best] > 0 else "general"

    def retrieve(self, question: str, category: str, max_chars: int = 1400) -> str:
        """根据问题领域检索相关记忆，输出控制长度后的上下文。"""
        domain = category if category and category != "general" else self.detect_domain(question)
        sections: List[str] = []

        profile = self.profile()
        sections.append(
            "【学员档案】" + "；".join(f"{key}：{value}" for key, value in profile.items())
        )
        progress = self.progress()
        sections.append(
            "【学习进度】" + "；".join(f"{key}：{value}" for key, value in progress.items() if key != "逾期未完成任务")
        )
        if progress["逾期未完成任务"]:
            sections.append("【逾期任务】" + "、".join(progress["逾期未完成任务"]))

        if domain in {"code", "frontend", "review", "diagnosis", "general"}:
            weak = self.weak_points()
            sections.append(
                "【薄弱点】" + "；".join(f"{key}：{'、'.join(values)}" for key, values in weak.items())
            )
        if domain in {"project", "assessment", "general"}:
            projects = self.projects()
            if projects:
                sections.append(
                    "【项目经历】"
                    + "；".join(
                        f"{item['名称']}（{item['技术栈'] or '未填技术栈'}，{item['状态']}）"
                        for item in projects
                    )
                )
        if domain in {"plan", "diagnosis", "general"}:
            sections.append(
                "【学习偏好】" + "；".join(f"{key}：{value}" for key, value in self.preferences().items())
            )
        if domain in {"diagnosis", "assessment"}:
            reviews = self.recent_reviews()
            if reviews:
                sections.append("【最近复盘】" + " / ".join(review.replace("\n", " ") for review in reviews))

        text = "\n".join(sections)
        if len(text) > max_chars:
            text = text[:max_chars] + "…（已截断）"
        return text

    def as_context_block(self, question: str, category: str) -> str:
        """供提示词使用的记忆块（去标识化）。"""
        return (
            "【长期学习记忆（由学习系统维护，非模型记忆）】\n"
            + self.retrieve(question, category)
            + "\n注意：档案中不含真实姓名与身份信息，回答时用「你」称呼学员。"
        )
