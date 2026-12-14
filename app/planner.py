"""24 周学习计划拆分：生成周计划与每日任务（两天上课 + 一天自习/休息）。"""

from datetime import date, timedelta
from typing import Any, Dict, List

from .config import (
    RHYTHM,
    STAGES,
    STUDY_TIME,
    TOTAL_DAYS,
    TOTAL_WEEKS,
    WEEK_PLAN,
    cycle_day_of,
    stage_of_week,
)

LEVEL_HINTS = {
    "beginner": "【起步建议】先看示例再动手，遇到报错逐行读提示，不急着追求速度",
    "intermediate": "【进阶建议】先自己实现一版，再对照参考实现查漏补缺",
    "advanced": "【高阶建议】优先独立完成，AI 只用于代码审查与方案诊断",
}


def classify_level(knowledge_base: str) -> str:
    """根据知识基础粗略判断学习层级，用于调整任务难度与辅导方式。"""
    text = (knowledge_base or "").lower()
    if any(word in text for word in ("0基础", "零基础", "没基础", "无基础")):
        return "beginner"
    advanced_words = ("项目", "工作", "实习", "熟练", "框架", "spring", "django", "flask", "agent")
    if any(word in text for word in advanced_words):
        return "advanced"
    return "intermediate"


def build_weeks(student: Dict[str, Any]) -> List[Dict[str, Any]]:
    """构建 24 周周计划（阶段顺序固定，只有任务量与难度随基础调整）。"""
    level = classify_level(student.get("knowledge_base", ""))
    hint = LEVEL_HINTS[level]
    weeks: List[Dict[str, Any]] = []
    for week_no, topic, goal, key_points, practice in WEEK_PLAN:
        weeks.append(
            {
                "week_no": week_no,
                "stage_no": stage_of_week(week_no),
                "topic": topic,
                "goal": f"{goal}（{hint}）",
                "key_points": key_points,
                "practice": practice,
            }
        )
    return weeks


def _slot_label(slot: str) -> str:
    if slot == "morning":
        return STUDY_TIME["morning"]
    if slot == "afternoon":
        return STUDY_TIME["afternoon"]
    return STUDY_TIME["evening"]


def _class_day_tasks(student: Dict[str, Any], week: Dict[str, Any], cycle_day: int) -> List[Dict[str, Any]]:
    """上课日任务：上午核心知识、下午动手实践、晚自习巩固（第二天追加拓展）。"""
    level = classify_level(student.get("knowledge_base", ""))
    habit = student.get("study_habit", "")
    day2 = cycle_day == 2

    morning_title = (
        f"第{week['week_no']}周 · {week['topic']}：核心知识精讲"
        if not day2
        else f"第{week['week_no']}周 · {week['topic']}：进阶要点与难点突破"
    )
    afternoon_title = (
        f"第{week['week_no']}周 · {week['topic']}：动手实践"
        if not day2
        else f"第{week['week_no']}周 · 项目实践：{week['practice']}"
    )

    tasks = [
        {
            "slot": "morning",
            "title": morning_title,
            "description": (
                f"学习关键知识点：{week['key_points']}。跟随讲解完成课堂示例，"
                f"把要点整理进资料库笔记。{LEVEL_HINTS[level]}"
            ),
            "priority": "high",
            "knowledge_points": week["key_points"],
        },
        {
            "slot": "afternoon",
            "title": afternoon_title,
            "description": (
                f"今日实践任务：{week['practice']}。独立完成代码并提交一次可运行结果，"
                f"记录遇到的问题与解决方式。"
            ),
            "priority": "high",
            "knowledge_points": week["key_points"],
        },
        {
            "slot": "evening",
            "title": f"第{week['week_no']}周 · 晚自习：巩固与复盘",
            "description": (
                f"复习今日知识点并完成 2 道针对性练习；整理错题与笔记。"
                f"结合你的习惯（{habit}）安排节奏，建议先复习再预习。"
            ),
            "priority": "mid",
            "knowledge_points": week["key_points"],
        },
    ]

    if day2:
        tasks.append(
            {
                "slot": "evening",
                "title": f"第{week['week_no']}周 · 拓展阅读（可选加分）",
                "description": f"阅读与「{week['topic']}」相关的官方文档或优秀源码，写下 3 条收获。",
                "priority": "low",
                "knowledge_points": week["key_points"],
            }
        )
    return tasks


def _rest_day_tasks(week: Dict[str, Any]) -> List[Dict[str, Any]]:
    """自习/休息日：只给可选复习建议，不计入完成率。"""
    return [
        {
            "slot": "morning",
            "title": f"第{week['week_no']}周 · 自习日复习建议（可选）",
            "description": (
                f"今天按节奏安排自习或休息，不做强制任务。可选复习：回顾本周目标「{week['goal']}」，"
                f"重做一次本周练习，或整理 1 条学习心得。"
            ),
            "priority": "low",
            "knowledge_points": week["key_points"],
            "is_optional": True,
        }
    ]


def build_tasks(
    student: Dict[str, Any], weeks: List[Dict[str, Any]], start_date: date
) -> List[Dict[str, Any]]:
    """把 24 周拆成 168 天的任务清单。"""
    tasks: List[Dict[str, Any]] = []
    for week in weeks:
        for index in range(1, 8):
            day_no = (week["week_no"] - 1) * 7 + index
            if day_no > TOTAL_DAYS:
                break
            cycle_day = cycle_day_of(day_no)
            task_date = start_date + timedelta(days=day_no - 1)
            raw_tasks = (
                _rest_day_tasks(week)
                if cycle_day == 3
                else _class_day_tasks(student, week, cycle_day)
            )
            for task in raw_tasks:
                tasks.append(
                    {
                        "week_no": week["week_no"],
                        "day_no": day_no,
                        "cycle_day": cycle_day,
                        "task_date": task_date,
                        "slot": task["slot"],
                        "title": task["title"],
                        "description": task["description"],
                        "priority": task["priority"],
                        "is_optional": task.get("is_optional", False),
                        "knowledge_points": task["knowledge_points"],
                    }
                )
    return tasks


def build_plan_markdown(
    student: Dict[str, Any],
    weeks: List[Dict[str, Any]],
    mode_label: str,
    start_date: date,
) -> str:
    """生成用于 Excel 与页面展示的完整 24 周计划文本（Markdown）。"""
    level = classify_level(student.get("knowledge_base", ""))
    lines: List[str] = []
    lines.append(f"# 【{mode_label}】{student['name']} 的 24 周 AI 全栈学习计划")
    lines.append(f"> 学员：{student['name']}（{student['gender']}，{student['age']} 岁，{student['education']}）")
    lines.append(f"> 知识基础：{student['knowledge_base']}；学习习惯：{student['study_habit']}")
    lines.append(f"> 计划周期：24 周（共 168 天），启动日期：{start_date.isoformat()}")
    lines.append("")
    lines.append("## 一、固定学习时间（不可修改）")
    lines.append(f"- {STUDY_TIME['morning']}")
    lines.append(f"- {STUDY_TIME['lunch']}")
    lines.append(f"- {STUDY_TIME['afternoon']}")
    lines.append(f"- {STUDY_TIME['evening']}")
    lines.append(f"- 学习节奏：{RHYTHM}（第 1、2 天上课，第 3 天自习/休息，循环执行）")
    lines.append("")
    lines.append("## 二、固定课程阶段（不可修改顺序）")
    for stage in STAGES:
        lines.append(
            f"### {stage['name']}（第 {stage['start_week']}-{stage['end_week']} 周）"
        )
        lines.append(f"- 阶段目标：{stage['goal']}")
        lines.append(f"- 关键知识点：{'、'.join(stage['key_points'])}")
        lines.append(f"- 阶段项目：{stage['project']}")
        lines.append(f"- 预期成果：{stage['outcome']}")
    lines.append("")
    lines.append("## 三、24 周周计划")
    for week in weeks:
        lines.append(f"### 第 {week['week_no']} 周（阶段 {week['stage_no']}）：{week['topic']}")
        lines.append(f"- 本周目标：{week['goal']}")
        lines.append(f"- 关键知识点：{week['key_points']}")
        lines.append(f"- 实践内容：{week['practice']}")
        lines.append(
            "- 每日节奏：上课日 上午核心知识 + 下午动手实践 + 晚自习巩固；"
            "每 3 天安排 1 天自习/休息（仅可选复习建议，不计入完成率）"
        )
    lines.append("")
    lines.append("## 四、个性化安排")
    if level == "beginner":
        lines.append("- 零基础起步：前 4 周压缩任务量，保证每天下午的实践量，晚自习优先消化当日内容。")
    elif level == "advanced":
        lines.append("- 已有基础：减少基础演示，把时间投入到 Agent 与企业级融合项目的进阶实现。")
    else:
        lines.append("- 有一定基础：基础内容以练习代替听课，重点投入项目实践与代码质量提升。")
    lines.append(f"- 学习习惯：{student['study_habit']}，把最费脑的任务放在效率最高的时段。")
    lines.append("")
    lines.append("## 五、任务优先级与统计口径")
    lines.append("- 高优先级：核心知识与关键实践，必须完成。")
    lines.append("- 中优先级：巩固练习与复习任务。")
    lines.append("- 低优先级：拓展阅读与额外练习，可选完成。")
    lines.append("- 自习/休息日的复习建议为可选内容，不计入任务完成率。")
    lines.append("")
    lines.append("## 六、阶段考核与毕业要求")
    lines.append("- 阶段通过标准：综合评分 ≥ 80 分 + 核心项目完成 + 功能验收通过，三项同时满足。")
    lines.append("- 未通过：AI 分析薄弱点，生成补习任务，安排二次考核，不阻断进入下一阶段。")
    lines.append("- 24 周结束：知识测试、限时独立编程、毕业项目验收、AI 技术答辩四项毕业考核。")
    lines.append("- 最终交付：毕业能力报告（成绩、能力雷达、优势短板、作品集、岗位匹配、成长路线）。")
    return "\n".join(lines)
