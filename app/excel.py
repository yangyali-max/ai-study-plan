"""Excel 导出：学习计划工作簿与学习统计工作簿。"""

import logging
import math
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

logger = logging.getLogger("excel")

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_DIR = BASE_DIR / "output"
PLAN_FILE = OUTPUT_DIR / "未来半年学习计划.xlsx"
PLAN_RELATIVE = "output/未来半年学习计划.xlsx"
MAX_CELL_LENGTH = 30000

HEADER_FILL = PatternFill("solid", fgColor="4472C4")
HEADER_FONT = Font(bold=True, color="FFFFFF")
SOFT_FILL = PatternFill("solid", fgColor="EEF2FB")


def _split_cell_text(text: str) -> List[str]:
    chunks: List[str] = []
    for line in text.splitlines():
        line = line.rstrip()
        if not line.strip():
            continue
        for i in range(0, len(line), MAX_CELL_LENGTH):
            chunks.append(line[i:i + MAX_CELL_LENGTH])
    return chunks


def _write_plan_sheet(sheet, plan: str) -> None:
    sheet["A1"] = "完整学习计划（Markdown）"
    sheet["A1"].font = Font(bold=True, color="FFFFFF", size=12)
    sheet["A1"].fill = HEADER_FILL
    sheet["A1"].alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[1].height = 24
    for row_index, line in enumerate(_split_cell_text(plan), start=2):
        cell = sheet.cell(row=row_index, column=1, value=line)
        is_heading = line.lstrip().startswith("#")
        cell.font = Font(bold=True, size=12 if is_heading else 11, color="1F3864" if is_heading else "1F2933")
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if is_heading:
            cell.fill = SOFT_FILL
    sheet.column_dimensions["A"].width = 110
    sheet.freeze_panes = "A2"


def save_plan_excel(student: Dict[str, Any], plan: str, source: str) -> str:
    """保存 output/未来半年学习计划.xlsx（学习计划页在前，学生信息页在后）。"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()

    plan_sheet = workbook.active
    plan_sheet.title = "学习计划"
    _write_plan_sheet(plan_sheet, plan)

    info_sheet = workbook.create_sheet("学生信息")
    info_sheet["A1"], info_sheet["B1"] = "项目", "内容"
    for cell in (info_sheet["A1"], info_sheet["B1"]):
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center")

    rows = [
        ("姓名", student["name"]),
        ("性别", student["gender"]),
        ("年龄", student["age"]),
        ("学历", student["education"]),
        ("知识基础", student["knowledge_base"]),
        ("学习习惯", student["study_habit"]),
        ("身份码", student.get("code", "")),
        ("起始日期", str(student.get("start_date", ""))),
        ("生成时间", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ("Excel 路径", PLAN_RELATIVE),
        ("生成来源", source),
    ]
    for row_index, (key, value) in enumerate(rows, start=2):
        info_sheet.cell(row=row_index, column=1, value=key).font = Font(bold=True)
        cell = info_sheet.cell(row=row_index, column=2, value=value)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    info_sheet.column_dimensions["A"].width = 16
    info_sheet.column_dimensions["B"].width = 80

    workbook.active = 0
    try:
        workbook.save(PLAN_FILE)
        return PLAN_RELATIVE
    except PermissionError:
        # 目标文件被 Excel/WPS 打开时另存一份，避免静默失败
        fallback = OUTPUT_DIR / f"未来半年学习计划_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        workbook.save(fallback)
        logger.warning("目标文件被占用，已另存为 %s", fallback.name)
        return f"output/{fallback.name}"


def _autosize(sheet, widths: Dict[str, int]) -> None:
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width


CENTER_ALIGN = Alignment(horizontal="center", vertical="center", wrap_text=True)
THIN_BORDER = Border(
    left=Side(style="thin", color="D9D9D9"),
    right=Side(style="thin", color="D9D9D9"),
    top=Side(style="thin", color="D9D9D9"),
    bottom=Side(style="thin", color="D9D9D9"),
)


def _text_lines(text: Any, width: float) -> int:
    """按列宽估算换行后的行数（中文按 2 个字符宽计算）。"""
    if text is None or text == "":
        return 1
    capacity = max(6.0, float(width) - 1.5)
    total = 0
    for part in str(text).split("\n"):
        visual = sum(2 if ord(ch) > 127 else 1 for ch in part)
        total += max(1, math.ceil(visual / capacity))
    return total


def _finalize_sheet(sheet, widths: Dict[str, int]) -> None:
    """设置列宽、文字居中、细边框、冻结首行，并按内容自动撑开行高。"""
    _autosize(sheet, widths)
    for row in sheet.iter_rows():
        for cell in row:
            cell.alignment = CENTER_ALIGN
            cell.border = THIN_BORDER
    sheet.freeze_panes = "A2"
    for row in sheet.iter_rows():
        row_index = row[0].row
        if row_index == 1:
            sheet.row_dimensions[row_index].height = 26
            continue
        lines = 1
        for cell in row:
            width = widths.get(cell.column_letter, 12)
            lines = max(lines, _text_lines(cell.value, width))
        # 每行 15.5 磅，上限为 Excel 允许的 409 磅
        sheet.row_dimensions[row_index].height = min(409, max(22, lines * 15.5 + 4))


def _split_goal(goal: str) -> tuple:
    """把「本周目标（【建议】…）」拆成目标与建议两段。"""
    marker = "（【"
    if marker in goal and goal.rstrip().endswith("）"):
        main, rest = goal.split(marker, 1)
        return main.strip(), "【" + rest.rstrip()[:-1]
    return goal, ""


def _style_header(sheet, headers: List[str]) -> None:
    for index, title in enumerate(headers, start=1):
        cell = sheet.cell(row=1, column=index, value=title)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")


def build_stats_workbook(
    student: Dict[str, Any],
    weeks: List[Dict[str, Any]],
    tasks: List[Dict[str, Any]],
    reviews: List[Dict[str, Any]],
    assessments: List[Dict[str, Any]],
    stats: Dict[str, Any],
) -> BytesIO:
    """导出学习统计 Excel（总体统计 / 每周统计 / 任务明细 / 复盘记录 / 阶段考核）。"""
    workbook = Workbook()

    summary = workbook.active
    summary.title = "总体统计"
    _style_header(summary, ["指标", "数值"])
    summary_rows = [
        ("姓名", student["name"]),
        ("身份码", student["code"]),
        ("起始日期", str(student["start_date"])),
        ("总体完成率", f"{stats.get('overall_completion', 0)}%"),
        ("高优先级完成率", f"{stats.get('high_completion', 0)}%"),
        ("累计学习时长（分钟）", stats.get("total_minutes", 0)),
        ("连续学习天数", stats.get("streak", 0)),
        ("当前周次", stats.get("current_week", 1)),
        ("当前阶段", stats.get("stage_no", 1)),
        ("已完成任务数", stats.get("done_tasks", 0)),
        ("总任务数", stats.get("total_tasks", 0)),
    ]
    for row_index, (key, value) in enumerate(summary_rows, start=2):
        summary.cell(row=row_index, column=1, value=key).font = Font(bold=True)
        summary.cell(row=row_index, column=2, value=value)
    _finalize_sheet(summary, {"A": 24, "B": 40})

    week_sheet = workbook.create_sheet("每周统计")
    _style_header(week_sheet, ["周次", "阶段", "本周主题", "本周目标", "任务数", "已完成", "完成率", "高优先级完成率"])
    for row_index, week in enumerate(weeks, start=2):
        goal_text, advice = _split_goal(str(week["goal"]))
        # 目标与建议分两行显示
        goal_cell_value = f"{goal_text}\n{advice}" if advice else goal_text
        week_sheet.cell(row=row_index, column=1, value=week["week_no"])
        week_sheet.cell(row=row_index, column=2, value=week["stage_no"])
        week_sheet.cell(row=row_index, column=3, value=week["topic"])
        week_sheet.cell(row=row_index, column=4, value=goal_cell_value)
        week_sheet.cell(row=row_index, column=5, value=week.get("total", 0))
        week_sheet.cell(row=row_index, column=6, value=week.get("done", 0))
        week_sheet.cell(row=row_index, column=7, value=f"{week.get('completion', 0)}%")
        week_sheet.cell(row=row_index, column=8, value=f"{week.get('high_completion', 0)}%")
    _finalize_sheet(week_sheet, {"A": 8, "B": 8, "C": 24, "D": 46, "E": 10, "F": 10, "G": 10, "H": 16})

    task_sheet = workbook.create_sheet("任务明细")
    _style_header(task_sheet, ["日期", "周次", "天序号", "时段", "任务", "优先级", "完成", "完成日期", "学习分钟", "备注"])
    for row_index, task in enumerate(tasks, start=2):
        task_sheet.cell(row=row_index, column=1, value=str(task["date"]))
        task_sheet.cell(row=row_index, column=2, value=task["week_no"])
        task_sheet.cell(row=row_index, column=3, value=task["day_no"])
        task_sheet.cell(row=row_index, column=4, value=task["slot"])
        task_sheet.cell(row=row_index, column=5, value=task["title"])
        task_sheet.cell(row=row_index, column=6, value=task["priority"])
        task_sheet.cell(row=row_index, column=7, value="是" if task["done"] else "否")
        task_sheet.cell(row=row_index, column=8, value=str(task["done_date"] or ""))
        task_sheet.cell(row=row_index, column=9, value=task["minutes"])
        task_sheet.cell(row=row_index, column=10, value=task["note"])
    _finalize_sheet(task_sheet, {"A": 12, "B": 8, "C": 8, "D": 10, "E": 50, "F": 8, "G": 8, "H": 12, "I": 10, "J": 30})

    review_sheet = workbook.create_sheet("复盘记录")
    _style_header(review_sheet, ["日期", "数据统计", "AI 分析"])
    for row_index, review in enumerate(reviews, start=2):
        review_sheet.cell(row=row_index, column=1, value=str(review["review_date"]))
        review_sheet.cell(row=row_index, column=2, value=review["stats_json"])
        review_sheet.cell(row=row_index, column=3, value=review["content"])
    _finalize_sheet(review_sheet, {"A": 12, "B": 40, "C": 100})

    assessment_sheet = workbook.create_sheet("阶段考核")
    _style_header(assessment_sheet, ["类型", "阶段", "得分", "项目完成", "功能验收", "是否通过", "反馈", "时间"])
    for row_index, item in enumerate(assessments, start=2):
        assessment_sheet.cell(row=row_index, column=1, value=item["kind"])
        assessment_sheet.cell(row=row_index, column=2, value=item["stage_no"])
        assessment_sheet.cell(row=row_index, column=3, value=item["score"])
        assessment_sheet.cell(row=row_index, column=4, value="是" if item["project_done"] else "否")
        assessment_sheet.cell(row=row_index, column=5, value="是" if item["acceptance_passed"] else "否")
        assessment_sheet.cell(row=row_index, column=6, value="是" if item["passed"] else "否")
        assessment_sheet.cell(row=row_index, column=7, value=item["feedback"])
        assessment_sheet.cell(row=row_index, column=8, value=item["created_at"])
    _finalize_sheet(assessment_sheet, {"A": 10, "B": 8, "C": 8, "D": 10, "E": 10, "F": 10, "G": 60, "H": 20})

    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return buffer
