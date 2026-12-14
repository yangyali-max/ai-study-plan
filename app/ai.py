"""统一 AI 服务：OpenAI 兼容接口 + 无 Key / 额度耗尽时的结构化 mock。

支持商汤 SenseNova、智谱 GLM 等免费 OpenAI 兼容服务；
模型名、地址、密钥全部来自环境变量（LLM_API_KEY / LLM_BASE_URL / LLM_MODEL）。
"""

import json
import logging
import os
from datetime import date
from typing import Any, Dict, List, Optional

import httpx

from .ai_config import load_config
from .config import RHYTHM, STAGES, STUDY_TIME
from .planner import LEVEL_HINTS, build_plan_markdown, classify_level

logger = logging.getLogger("ai-service")

SYSTEM_PROMPT = (
    "你是黑马程序员学习规划师与 AI 助教，熟悉 VibeCoding、Python 智能体 Agent 开发、"
    "Java + Python 前后端融合项目。用中文回答，保留英文编程术语并在首次出现时解释；"
    "代码、变量、函数、报错信息保留原文，英文报错需给出中文解释。"
    "教学风格随学员水平自动切换：初学者详细解释并给示例，进阶者给思路与分步提示，"
    "高阶者优先独立解决、你负责审查与诊断。不得擅自改变固定课程阶段与学习时间。"
)


def is_llm_configured() -> bool:
    return load_config().configured


def _set_meta(meta: Optional[Dict[str, Any]], mode: str, notice: str = "") -> None:
    if meta is not None:
        meta["mode"] = mode
        meta["notice"] = notice


def _classify_status(status_code: int) -> str:
    if status_code in (401, 403):
        return "鉴权失败或权限不足（请检查 Key 是否正确、是否有该模型权限）"
    if status_code == 402:
        return "免费额度已耗尽或该接口需要付费，已停止调用"
    if status_code == 429:
        return "请求过于频繁或免费额度已耗尽，已停止调用"
    if status_code == 404:
        return "接口地址或模型名称不存在（请检查 LLM_BASE_URL / LLM_MODEL）"
    if status_code >= 500:
        return "AI 服务端异常，请稍后再试"
    return f"接口返回异常状态码 {status_code}"


def call_llm(
    messages: List[Dict[str, str]],
    timeout: Optional[float] = None,
    max_tokens: Optional[int] = None,
    meta: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """调用 OpenAI 兼容接口；未配置或失败时返回 None，并写入 meta 说明原因。

    失败时不重试、不切换其他模型、不触发任何付费行为，直接由调用方降级到 mock。
    """
    config = load_config()
    if not config.configured:
        _set_meta(meta, "mock", f"当前使用本地 Mock 模式，未调用真实 AI（原因：{config.missing_reason}）")
        return None

    payload: Dict[str, Any] = {
        "model": config.model,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *messages],
        "temperature": 0.6,
        "max_tokens": max_tokens or config.max_output_tokens,
    }
    reason = ""
    try:
        with httpx.Client(timeout=timeout or config.timeout) as client:
            response = client.post(
                f"{config.base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {config.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
            if response.status_code >= 400:
                reason = _classify_status(response.status_code)
            else:
                data = response.json()
                content = (data["choices"][0]["message"]["content"] or "").strip()
                if content:
                    _set_meta(meta, "remote", "")
                    return content
                reason = "AI 返回了空内容"
    except httpx.TimeoutException:
        reason = f"请求超时（{config.timeout:.0f} 秒），已停止本次调用"
    except Exception as exc:  # 网络异常、JSON 解析失败等
        reason = f"网络或接口异常（{type(exc).__name__}）"

    logger.warning("调用 AI 失败，降级 mock：%s", reason)
    _set_meta(meta, "mock", f"当前使用本地 Mock 模式，未调用真实 AI（原因：{reason}）")
    return None


def mock_generate_plan(student_info: Dict[str, Any]) -> str:
    """无 Key / 调用失败时的 24 周示例计划（纯本地规则生成）。"""
    weeks = student_info.get("weeks") or []
    start = student_info.get("start_date") or date.today()
    return build_plan_markdown(student_info, weeks, "Mock 模式示例计划", start)


# ---------------------------------------------------------------------------
# 学习计划
# ---------------------------------------------------------------------------
def generate_plan_markdown(
    student: Dict[str, Any],
    weeks: List[Dict[str, Any]],
    start_date: date,
    meta: Optional[Dict[str, Any]] = None,
) -> str:
    """生成 24 周计划文本：真实模型优先，失败或未配置时用 mock。"""
    daily = "\n".join(f"- {label}" for label in STUDY_TIME.values())
    stages = "\n".join(
        f"{stage['stage_no']}. {stage['title']}（第 {stage['start_week']}-{stage['end_week']} 周）"
        for stage in STAGES
    )
    weekly = "\n".join(
        f"第 {week['week_no']} 周：{week['topic']}｜目标：{week['goal']}" for week in weeks
    )
    prompt = f"""请为以下学员生成一份 24 周 AI 全栈学习计划（Markdown）。

【学员信息】
姓名：{student['name']}；性别：{student['gender']}；年龄：{student['age']}；学历：{student['education']}
知识基础：{student['knowledge_base']}
学习习惯：{student['study_habit']}
启动日期：{start_date.isoformat()}

【固定学习时间（不可修改）】
{daily}
学习节奏：{RHYTHM}

【固定三阶段课程（不可修改顺序）】
{stages}

【24 周大纲（必须遵守，可细化不可更改主题顺序）】
{weekly}

【输出要求】
1. 按 24 周逐周给出：本周目标、关键知识点、实践任务、检查点。
2. 遵守两天上课、一天自习/休息的节奏，学习日包含上午、下午、晚自习三段安排。
3. 根据年龄、学历、知识基础、学习习惯调整任务量、难度、复习频率与项目复杂度。
4. 保留阶段项目与毕业项目要求，说明每阶段验收标准（≥80 分 + 项目完成 + 功能验收）。
5. 不得调整阶段顺序与固定学习时间，只能个性化任务与建议。"""
    content = call_llm([{"role": "user", "content": prompt}], meta=meta)
    if content:
        return f"# {student['name']} 的 24 周 AI 全栈学习计划\n\n{content}"
    return build_plan_markdown(student, weeks, "Mock 模式示例计划", start_date)


# ---------------------------------------------------------------------------
# AI 助教对话
# ---------------------------------------------------------------------------
CATEGORY_LABELS = {
    "plan": "计划管理",
    "code": "编程教学",
    "review": "代码审查",
    "project": "项目指导",
    "diagnosis": "学习诊断",
    "assessment": "能力评估",
    "general": "综合问答",
}


def assistant_reply(
    student: Dict[str, Any],
    user_message: str,
    category: str = "general",
    context: Optional[Dict[str, Any]] = None,
    memory_text: str = "",
    meta: Optional[Dict[str, Any]] = None,
) -> str:
    """AI 助教回复：真实模型优先，mock 提供结构化辅导。"""
    context = context or {}
    level = classify_level(student.get("knowledge_base", ""))
    context_text = ""
    if context:
        context_text = (
            f"\n当前进度：第 {context.get('current_week', 1)} 周 / 阶段 {context.get('stage_no', 1)}；"
            f"今日任务：{context.get('today_task', '')}；"
            f"近 7 天完成率：{context.get('completion', 0)}%。"
        )
    memory_block = f"\n{memory_text}\n" if memory_text else ""
    prompt = f"""学员信息：{student['age']} 岁，{student['education']}，知识基础：{student['knowledge_base']}，学习习惯：{student['study_habit']}。
学习层级：{level}（初学者要给详细解释与示例；中级给思路与分步提示；高阶优先让其独立解决，你负责代码审查与诊断）。
当前能力分类：{CATEGORY_LABELS.get(category, '综合问答')}。{context_text}{memory_block}
学员问题：{user_message}
请给出结构化回答（含要点、可执行步骤、可能的坑）。
若发现学员重复犯同类错误，请主动指出并给出针对性练习；若学员已熟练掌握，不要重复基础讲解。
不得未经确认修改 24 周固定计划，只能给建议。"""
    content = call_llm([{"role": "user", "content": prompt}], meta=meta)
    if content:
        return content
    return _mock_assistant_reply(student, user_message, category, context, level)


def _mock_assistant_reply(
    student: Dict[str, Any],
    message: str,
    category: str,
    context: Dict[str, Any],
    level: str,
) -> str:
    label = CATEGORY_LABELS.get(category, "综合问答")
    week = context.get("current_week", 1)
    task = context.get("today_task") or "今日主线任务"
    lines = [f"### AI 助教 · {label}（Mock 模式）", ""]
    lines.append(f"**你的问题**：{message}")
    lines.append("")
    if category == "code":
        lines.append("**解决思路**")
        lines.append("1. 先把问题缩小到一个最小可运行示例，确认报错的具体行。")
        lines.append("2. 阅读报错信息的关键词（文件、行号、异常类型），用最小改动验证假设。")
        lines.append("3. 调整后补一个自测用例，确保同类问题不再出现。")
        lines.append("")
        lines.append("**示例代码骨架**")
        lines.append("```python")
        lines.append("def solve(input_data):")
        lines.append("    # 先写清输入输出，再补实现")
        lines.append("    result = []")
        lines.append("    for item in input_data:")
        lines.append("        result.append(item)")
        lines.append("    return result")
        lines.append("```")
    elif category == "review":
        lines.append("**代码审查清单**")
        lines.append("1. 命名是否表达意图，函数是否只做一件事。")
        lines.append("2. 异常分支是否覆盖，是否有静默失败。")
        lines.append("3. 是否存在重复代码，能否抽成公共函数。")
        lines.append("4. 关键路径是否有测试或手工验证记录。")
    elif category == "project":
        lines.append("**项目推进建议**")
        lines.append("1. 先明确要验收的功能清单，再决定技术方案。")
        lines.append("2. 把项目拆成 3 个可演示的里程碑，每个里程碑都要能跑通。")
        lines.append("3. 保留接口契约文档，方便前后端联调。")
        lines.append(f"4. 结合你第 {week} 周的课程主题，优先完成与「{task}」相关的模块。")
    elif category == "plan":
        lines.append("**计划建议**")
        lines.append(f"1. 当前处于第 {week} 周，先保证高优先级任务完成，再补中低优先级。")
        lines.append("2. 若进度落后，使用「建议调整至明日」功能，经你确认后再调整，原计划保留。")
        lines.append("3. 固定节奏为两天上课、一天自习/休息，不建议打破该节奏。")
    elif category == "diagnosis":
        lines.append("**学习诊断**")
        lines.append(f"1. 近 7 天完成率约 {context.get('completion', 0)}%，重点关注未完成的高优先级任务。")
        lines.append("2. 若晚自习经常空转，把晚自习改为「先复习 30 分钟 + 再做 1 道练习」。")
        lines.append("3. 连续学习天数中断时，优先恢复节奏而不是补进度。")
    elif category == "assessment":
        lines.append("**能力评估**")
        lines.append("1. 阶段通过需要综合评分 ≥ 80 分 + 核心项目完成 + 功能验收通过。")
        lines.append("2. 建议用「知识测试 + 限时编程 + 项目验收 + 技术答辩」四项自评。")
    else:
        lines.append("**回答要点**")
        lines.append("1. 先澄清目标与当前卡点，再选择合适的工具与资料。")
        lines.append("2. 把大问题拆成能在 30 分钟内验证的小步骤。")
        lines.append("3. 每完成一步就记录结论，避免重复踩坑。")
    lines.append("")
    lines.append(LEVEL_HINTS[level])
    lines.append("")
    lines.append("> 说明：本条为本地 Mock 模式示例内容（未调用真实 AI），具体原因见页面顶部提示。")
    return "\n".join(lines)


def task_tutoring(
    student: Dict[str, Any],
    task: Dict[str, Any],
    week: Dict[str, Any],
    memory_text: str = "",
    meta: Optional[Dict[str, Any]] = None,
) -> str:
    """任务内嵌辅导：自动带入阶段、周次、任务目标与知识点。"""
    level = classify_level(student.get("knowledge_base", ""))
    memory_block = f"\n{memory_text}\n" if memory_text else ""
    prompt = f"""学员正在做任务：
阶段：{STAGES[max(week['stage_no'] - 1, 0)]['name']}；周次：第 {week['week_no']} 周（{week['topic']}）
任务：{task['title']}
任务要求：{task['description']}
知识点：{task['knowledge_points']}
学习层级：{level}{memory_block}
请给出：1）任务拆解步骤；2）关键知识点讲解；3）常见错误与排查方法；4）完成标准自检清单。
结合长期学习记忆，若该知识点此前反复出错，请优先提醒并给针对性练习。"""
    content = call_llm([{"role": "user", "content": prompt}], max_tokens=900, meta=meta)
    if content:
        return content
    lines = [
        f"### 任务辅导 · {task['title']}（Mock 模式）",
        "",
        f"**所属阶段**：阶段 {week['stage_no']} · 第 {week['week_no']} 周 · {week['topic']}",
        f"**优先级**：{'高' if task['priority'] == 'high' else '中' if task['priority'] == 'mid' else '低'}",
        "",
        "**任务拆解**",
        "1. 用 5 分钟读清任务要求，写下输入、输出与验收标准。",
        "2. 20 分钟完成最小可运行版本（只做核心功能）。",
        "3. 30 分钟补边界情况与错误处理。",
        "4. 最后 10 分钟自测并记录问题。",
        "",
        f"**关键知识点**：{task['knowledge_points']}",
        "",
        "**常见错误**",
        "- 直接复制 AI 生成的整段代码，没有逐行理解。",
        "- 没有先跑最小示例，导致报错难以定位。",
        "- 忘记处理空数据、异常输入等边界情况。",
        "",
        "**完成自检**",
        "- [ ] 核心功能可运行",
        "- [ ] 能口述实现思路",
        "- [ ] 处理了至少 2 个边界情况",
        "",
        LEVEL_HINTS[level],
        "",
        "> 说明：本条为本地 Mock 模式示例内容（未调用真实 AI），具体原因见页面顶部提示。",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 复盘 / 考核 / 项目 / 毕业
# ---------------------------------------------------------------------------
def review_report(student: Dict[str, Any], stats: Dict[str, Any], unfinished: List[str]) -> str:
    """每日复盘：数据由前端仪表盘展示，这里产出 AI 深度分析部分。"""
    level = classify_level(student.get("knowledge_base", ""))
    prompt = f"""为学员 {student['name']} 生成今日学习复盘分析（Markdown）。
数据：学习时长 {stats.get('minutes', 0)} 分钟；总任务完成率 {stats.get('completion', 0)}%；高优先级完成率 {stats.get('high_completion', 0)}%；连续学习 {stats.get('streak', 0)} 天。
未完成任务：{('、'.join(unfinished) if unfinished else '无')}。
学习层级：{level}。
请输出：今日学习总结、知识薄弱点、未完成任务原因分析、实践成果评价、次日改进建议。"""
    content = call_llm([{"role": "user", "content": prompt}])
    if content:
        return content
    lines = ["### AI 深度分析（Mock 模式）", ""]
    lines.append("**今日学习总结**")
    lines.append(
        f"今日累计学习 {stats.get('minutes', 0)} 分钟，任务完成率 {stats.get('completion', 0)}%，"
        f"高优先级任务完成率 {stats.get('high_completion', 0)}%，整体节奏保持得不错。"
    )
    lines.append("")
    lines.append("**知识薄弱点**")
    if unfinished:
        lines.append(f"- 未完成任务集中在：{'、'.join(unfinished)}，说明这部分知识点还需要再看一遍示例。")
    else:
        lines.append("- 今日任务全部完成，建议通过一次不看笔记的复述来验证掌握程度。")
    lines.append("")
    lines.append("**未完成任务原因**")
    lines.append("- 常见原因：任务预估时间偏短、被报错卡住、晚自习精力下降。")
    lines.append("")
    lines.append("**实践成果评价**")
    lines.append("- 实践任务能跑通即算达标；建议补充一次代码整理与注释，形成可展示的成果。")
    lines.append("")
    lines.append("**次日改进建议**")
    lines.append("1. 上午优先完成高优先级任务，晚自习只做复习与整理。")
    lines.append("2. 卡住超过 20 分钟立即向 AI 助教求助，描述清楚报错与已尝试方案。")
    lines.append(f"3. {LEVEL_HINTS[level]}")
    return "\n".join(lines)


def stage_assessment_feedback(
    student: Dict[str, Any], stage_no: int, score: float, passed: bool
) -> str:
    stage = STAGES[stage_no - 1]
    prompt = f"""学员 {student['name']} 参加阶段 {stage_no} 考核（{stage['name']}），得分 {score}，是否通过：{passed}。
请给出薄弱点分析、针对性补习任务（3 条）与二次考核建议。"""
    content = call_llm([{"role": "user", "content": prompt}])
    if content:
        return content
    lines = [f"### 阶段 {stage_no} 考核反馈（Mock 模式）", ""]
    lines.append(f"- 综合评分：{score} 分；结果：{'通过' if passed else '待通过'}")
    if passed:
        lines.append("- 已满足通过标准，建议整理阶段项目文档并进入下一阶段。")
        lines.append("- 补习建议：保持每周一次旧知识回顾，避免遗忘。")
    else:
        lines.append("**薄弱点分析**")
        lines.append(f"- 需重点补强：{'、'.join(stage['key_points'][:3])}")
        lines.append("**针对性补习任务**")
        lines.append("1. 重做阶段项目中的一个核心模块，不看参考代码。")
        lines.append("2. 完成 5 道基础题 + 2 道综合题，并写解题说明。")
        lines.append("3. 用 10 分钟向 AI 助教讲一遍项目架构，暴露理解盲区。")
        lines.append("**二次考核建议**")
        lines.append("- 3 天后进行二次考核，重点考察项目功能验收与代码讲解。")
        lines.append("- 未通过不阻断下一阶段，保留「待通过」记录与补强内容。")
    return "\n".join(lines)


def project_recommendations(student: Dict[str, Any], stage_no: int) -> List[Dict[str, Any]]:
    """按阶段推荐毕业项目方向（真实模型输出 JSON，失败回退内置候选）。"""
    pools = {
        1: [
            {
                "name": "AI 待办清单助手",
                "intro": "在待办清单基础上接入大模型，自动拆解任务并生成每日提醒。",
                "tech_stack": "HTML/CSS/JS + FastAPI + 大模型 API",
                "difficulty": "入门",
                "outcome": "可部署的任务管理小工具",
            },
            {
                "name": "AI 网页摘要器",
                "intro": "输入文章链接，自动抽正文并生成结构化摘要与要点卡片。",
                "tech_stack": "JavaScript + Python + 大模型 API",
                "difficulty": "入门",
                "outcome": "带前端页面的摘要工具",
            },
        ],
        2: [
            {
                "name": "企业知识库问答 Agent",
                "intro": "支持文档上传、检索增强与工具调用的问答智能体。",
                "tech_stack": "Python + FastAPI + 向量检索 + 大模型",
                "difficulty": "中等",
                "outcome": "可演示的 Agent 服务",
            },
            {
                "name": "个人学习教练 Agent",
                "intro": "基于学习记录生成诊断与练习推荐的多轮 Agent。",
                "tech_stack": "Python + Agent 框架 + SQLite",
                "difficulty": "中等",
                "outcome": "带记忆与工具调用的 Agent 项目",
            },
        ],
        3: [
            {
                "name": "企业工单系统 + AI 智能客服",
                "intro": "Java 负责工单业务，Python 提供 AI 分类与答复建议。",
                "tech_stack": "Spring Boot + MySQL + FastAPI + 前端",
                "difficulty": "进阶",
                "outcome": "可验收的前后端 + AI 融合项目",
            },
            {
                "name": "电商后台 + AI 智能运营助手",
                "intro": "Java 商品订单业务，Python 提供文案生成与数据分析。",
                "tech_stack": "Spring Boot + MySQL + FastAPI + 前端",
                "difficulty": "进阶",
                "outcome": "完整业务闭环 + AI 模块",
            },
        ],
    }
    candidates = pools.get(stage_no, pools[1])
    prompt = (
        f"为学员 {student['name']}（阶段 {stage_no}）推荐毕业项目，返回 JSON 数组，"
        f"每项包含 name/intro/tech_stack/difficulty/outcome，不得偏离固定课程体系。"
    )
    content = call_llm([{"role": "user", "content": prompt}])
    if content:
        try:
            start = content.find("[")
            parsed = json.loads(content[start:]) if start >= 0 else None
            if isinstance(parsed, list) and parsed:
                return parsed[:4]
        except Exception:
            logger.warning("项目推荐 JSON 解析失败，回退内置候选")
    return candidates


def graduation_report(student: Dict[str, Any], metrics: Dict[str, Any]) -> Dict[str, Any]:
    """毕业能力报告：AI 评语 + 结构化指标。"""
    prompt = f"""学员 {student['name']} 完成 24 周 AI 全栈学习，数据：{json.dumps(metrics, ensure_ascii=False)}。
请输出 Markdown 报告，包含学习成绩、能力等级、优势、短板、岗位匹配分析、职业成长路线。"""
    content = call_llm([{"role": "user", "content": prompt}])
    score = metrics.get("overall_completion", 0)
    if score >= 85:
        level, match = "A · 可独立交付", "AI 应用开发 / 全栈开发初级岗位"
    elif score >= 70:
        level, match = "B · 可协作交付", "AI 应用开发助理 / 初级后端开发"
    else:
        level, match = "C · 需继续补强", "开发实习生 / 继续强化项目"
    analysis = content or (
        f"**综合点评（Mock 模式）**\n\n"
        f"- 任务完成率 {metrics.get('overall_completion', 0)}%，高优先级完成率 {metrics.get('high_completion', 0)}%。\n"
        f"- 累计学习 {metrics.get('total_minutes', 0)} 分钟，连续学习 {metrics.get('streak', 0)} 天。\n"
        f"- 优势：能按节奏推进，项目实践有产出。\n"
        f"- 短板：面试表达与复杂问题拆解仍需练习。\n"
        f"- 建议：整理 2 个代表项目写成作品集，并每周做一次讲解演练。"
    )
    return {
        "level": level,
        "job_match": match,
        "analysis": analysis,
        "radar": [
            {"name": "基础知识", "value": min(95, 60 + int(score * 0.3))},
            {"name": "工程实践", "value": min(95, 55 + int(metrics.get("high_completion", 0) * 0.3))},
            {"name": "项目能力", "value": min(95, 50 + int(metrics.get("project_count", 0) * 12))},
            {"name": "AI 应用", "value": min(95, 55 + int(score * 0.32))},
            {"name": "自主调试", "value": min(95, 50 + int(metrics.get("streak", 0) * 2))},
        ],
    }
