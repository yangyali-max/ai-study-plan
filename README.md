# 智能学习计划制定系统

> AI 个性化 24 周学习计划生成与学习管理系统
> 首页填表 → 生成计划 → 学习管理 → 每日打卡 / 复盘 / AI 助教 / 作品集 / 数据备份

- 后端：Python 3.10+、FastAPI、SQLAlchemy、SQLite、openpyxl、httpx
- 前端：原生 HTML + CSS + JavaScript（无框架），响应式布局
- AI：统一 OpenAI 兼容适配层，默认接免费模型（智谱 GLM-4-Flash / 商汤 SenseNova），无 Key 自动降级本地 Mock
- 数据：本地 SQLite（`data/study.db`）+ `output/` Excel + `uploads/` 文件

📄 文档：[项目介绍（面试展示版）](docs/项目介绍.md) · [用户手册](docs/用户手册.md) · [图形化演示页](docs/showcase.html)（启动后访问 http://127.0.0.1:8000/showcase/showcase.html）

---

## 一、快速开始

```powershell
cd g:\Anaconda_envs\AI_learn\tare\learn_plan

# 1. 安装依赖（本机已建好 .venv，可跳过）
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. 配置 AI（可选，不配也能完整跑通 Mock 模式）
Copy-Item .env.example .env
#    编辑 .env，填入免费模型 Key（见第三节）

# 3. 启动
.\.venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000
```

访问：

- 电脑：http://127.0.0.1:8000
- 手机（同一 Wi‑Fi）：http://<电脑局域网IP>:8000 ，例如 http://192.168.1.13:8000

> 监听 `0.0.0.0` 才能被手机访问；若手机打不开，检查 Windows 防火墙是否允许 Python 的 8000 端口入站。

### 部署到公网（Docker / Hugging Face Spaces）

仓库已包含 `Dockerfile`，可直接构建运行：

```bash
docker build -t ai-study-plan .
docker run -p 8000:8000 --env-file .env ai-study-plan
```

Hugging Face Spaces 的 Docker / Gradio 空间需要付费 PRO；Render 目前要求绑卡。两者均不采用。

GitHub Codespaces（免费额度，不绑卡，推荐）：

1. 在 GitHub 仓库页点 **Code → Codespaces → Create codespace on main**
2. 首次启动会自动安装依赖并运行服务（配置见 `.devcontainer/devcontainer.json`）
3. 在 GitHub 账号的 **Settings → Codespaces → Secrets** 中添加 `LLM_API_KEY`（新建 codespace 时注入）
4. 打开 Codespace 的 **Ports** 面板，8000 端口已设为 Public，复制转发网址即可分享给他人
5. 免费额度（个人账号通常每月 60 小时 2 核）用尽或删除 Codespace 后服务停止

> 注意：Codespaces 的磁盘在实例停止后仍保留，但删除 Codespace 会丢失 `data/study.db`、`output/`、`uploads/`，请定期用系统内「导出 JSON / Excel」备份。不要把 Key 提交到仓库，使用 Codespaces Secret。

---

## 二、目录结构

```
learn_plan/
├── main.py                 # FastAPI 入口：静态页、CORS、异常处理、健康检查
├── requirements.txt
├── .env.example            # 配置模板（不含真实密钥）
├── .env                    # 本地真实配置（已被 .gitignore 忽略）
├── backup.ps1              # 本地备份脚本
├── app/
│   ├── config.py           # 固定学习时间、节奏、三阶段、24 周大纲
│   ├── db.py               # SQLite 模型、会话、额度、计划建议表与轻量迁移
│   ├── planner.py          # 24 周 → 168 天任务拆分
│   ├── ai.py               # 统一 AI 调用、错误分类、Mock 降级
│   ├── ai_config.py        # 环境变量配置（Key/地址/模型/额度阈值）
│   ├── ai_guard.py         # 频率、每日额度、输入长度、重复请求保护
│   ├── learning_memory.py  # StudentLearningMemory 长期学习记忆
│   ├── api.py              # 全部 /api 业务接口
│   └── excel.py            # 计划工作簿与学习统计工作簿
├── static/
│   ├── index.html / style.css / app.js      # 首页表单
│   └── learn.html / learn.css / learn.js    # 学习管理＋AI 助教
├── data/study.db           # 本地数据库
├── output/                 # 未来半年学习计划.xlsx
└── uploads/                # 资料库上传文件
```

---

## 三、AI 配置（免费优先，不产生费用）

复制 `.env.example` 为 `.env`，只填**免费**模型：

```ini
# 方案 A：智谱 GLM-4-Flash（永久免费，需实名，不绑卡）
LLM_API_KEY=你的Key
LLM_BASE_URL=https://open.bigmodel.cn/api/paas/v4
LLM_MODEL=glm-4-flash

# 方案 B：商汤 SenseNova Token Plan（公测免费）
# LLM_BASE_URL=https://api.sensenova.cn/compatible-mode/v1
# LLM_MODEL=<控制台核实后的免费模型名>

# 方案 C：Gemini OpenAI 兼容端点（需自行确认免费资格）
# LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
```

- 代码中不写死任何模型名与密钥，全部来自环境变量。
- 未配置 Key、超时（默认 90 秒）、401/403、402/429 额度耗尽、网络异常时，**自动降级 Mock**，接口返回 `ai_mode` 与 `ai_notice`，前端状态条显示「本地 Mock 模式，未调用真实 AI（原因：…）」。
- 不自动重试其他模型、不切换付费服务、不产生任何扣费。
- 修改 `.env` 后需重启服务。

### 免费额度保护（本系统自己的阈值）

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `AI_DAILY_REQUEST_LIMIT` | 30 | 每人每日 AI 请求上限 |
| `AI_PER_MINUTE_LIMIT` | 6 | 每分钟请求上限 |
| `AI_MAX_INPUT_LENGTH` | 2000 | 单次提问最大字符数 |
| `AI_MAX_OUTPUT_TOKENS` | 1600 | 单次回答最大 token |
| `LLM_TIMEOUT` | 90 | 单次请求超时（秒），免费模型首次响应较慢时可适当调大 |
| `FRONTEND_ALLOWED_ORIGIN` | 本地 8000 | CORS 允许来源 |

额度耗尽返回中文提示（HTTP 429），当天不再请求，次日自动恢复；提示中不引导升级付费模型。

---

## 四、核心功能

### 1. 首页（`/`）

- 表单：姓名、性别、年龄、学历、知识基础、学习习惯；学历默认「本科」。
- 校验：姓名非空且 ≤20 字、性别男/女、年龄 10–100、学历枚举、知识基础与学习习惯非空；失败返回 400 + 中文提示。
- 学历选「其他」：先劝退（不调用 AI、不写 Excel、不建账号），返回 `REJECTED` 与「重新填写 / 我仍然想学习」两个按钮；坚持后带 `force_continue=true` 继续生成。
- 正常提交：生成 24 周计划 → 写 Excel → 直接进入学习管理页（不显示中间结果页）。
- 已有身份码可输入后进入同一份数据。

### 2. 学习管理（`/learn`）

- 顶部：总体进度环、阶段、周次、累计学习天数、连续天数、身份码、提醒开关。
- 今日任务：默认展示当天；勾选保存完成日期；优先级圆点（高/中/低）；开始/结束计时；手动补录；心得笔记；调整至明日（保留原计划，次日新增补充任务）；自习日可选复习建议不计入完成率。
- 统计：整体完成率、高优先级完成率、连续学习天数、24 周进度。
- 24 周地图：24 张周卡片（主题、完成率、状态），点击查看该周每日任务。
- 阶段时间轴：三阶段目标、知识点、项目成果、完成度、阶段考核。
- 学习复盘：手动点击生成（不自动），含数据仪表盘 + AI 深度分析；历史复盘可查看，并纳入阶段成长报告。
- 资料库：课程链接 / 视频 / PDF / 文档 / 代码示例 / 笔记 / 项目案例；新增、编辑、删除、搜索、标签、关联任务；文件上传到 `uploads/`。
- 项目与作品集：AI 推荐项目 → 选择生成档案 → 记录技术栈、仓库、部署地址、过程、问题；状态完成时生成 AI 评价；作品集汇总。
- 阶段考核与毕业：评分 ≥80 + 项目完成 + 功能验收三项同时满足才通过；未通过生成补强任务并保留「待通过」；毕业报告含成绩、等级、雷达图、优势短板、岗位匹配、成长路线。
- 提醒：上课日与未完成高优先级任务提示；可调时间与开关；浏览器通知需授权；关闭浏览器后的推送需后端推送服务（未实现）。
- 数据：JSON 全量导出、Excel 学习统计导出（总体统计 / 每周统计 / 任务明细 / 复盘记录 / 阶段考核，全部居中、自动换行、按内容撑行高）、导入前校验、只补充缺失记录。

### 3. AI 助教

- 六类方向：计划管理、编程教学、代码审查、项目指导、学习诊断、能力评估。
- 多会话：新建 / 切换 / 清空 / 删除；消息支持搜索、收藏、复用问题。
- 交互：Markdown 渲染、代码块、复制回答、复制代码、重新生成、思考中状态、失败提示。
- 任务内嵌辅导：自动携带阶段、周次、任务名与要求、知识点、长期记忆。
- 教学风格随能力切换：初学者详细示例；进阶给思路；高阶做审查与诊断。
- 状态条展示真实模型名与今日剩余次数；Mock 时黄色提示条说明原因。

**长期学习记忆（StudentLearningMemory）**

- 档案、进度、薄弱点、项目经历、学习偏好、最近复盘。
- 按问题领域检索相关片段（上限 1400 字符），不把全部历史塞给模型。
- 识别历史反复出错的提问并主动提醒；发送前去标识化（不含姓名、身份码、恢复密钥）。

**计划调整建议（必须确认）**

- 「AI 计划建议」分析逾期任务 → 展示建议与「原计划日期 / 建议日期」对比表。
- 确认后才执行：原任务保留，次日新增补充任务；拒绝则不改动；历史记录可查。

---

## 五、固定业务规则（后端常量，前端不可改）

- 学习时间：上午 08:30—12:30、午休 12:30—14:30、下午 14:30—18:30、晚自习额外 2—3 小时。
- 节奏：两天上课、一天自习/休息，循环执行，不受星期几限制。
- 阶段（顺序固定）：
  1. 第 1–8 周：Vibe Coding 氛围编程，熟悉 AI 全栈项目开发流程
  2. 第 9–16 周：基于 Python 完成智能体 Agent 开发
  3. 第 17–24 周：Java 传统业务 + Python AI 模块的企业级前后端融合项目
- 周期固定 24 周；AI 只能个性化任务量、难度、复习频率、项目复杂度与辅导方式。
- 任务优先级：高 = 核心知识与关键实践；中 = 巩固练习；低 = 拓展阅读。

---

## 六、主要接口

| 分组 | 方法与路径 | 说明 |
| --- | --- | --- |
| 计划 | `POST /api/generate-plan` | 生成计划，`force_continue` 跳过劝退 |
| 身份 | `GET /api/identity`、`POST /api/identity/recover` | 身份信息、身份码恢复 |
| 首页数据 | `GET /api/bootstrap` | 学生、统计、周、阶段、今日任务、复盘 |
| 任务 | `GET /api/day`、`PATCH /api/tasks/{id}`、`POST /api/tasks/{id}/time`、`POST /api/tasks/{id}/postpone` | 查日、打卡/备注、计时、顺延 |
| 学习记录 | `POST /api/study-log` | 手动补录时长与心得 |
| 周/阶段 | `GET /api/weeks`、`GET /api/weeks/{n}`、`GET /api/stages` | 周地图、周详情、阶段时间轴 |
| 复盘 | `POST /api/reviews/generate`、`GET /api/reviews`、`GET /api/reviews/{id}` | 生成与历史 |
| AI | `GET /api/ai/status` | 配置、模型、额度（不含密钥） |
| AI | `POST /api/ai/chat` | 多轮对话，支持 `session_id` |
| AI | `GET/POST /api/ai/sessions`、`DELETE /api/ai/sessions/{id}`、`DELETE /api/ai/sessions/{id}/messages` | 会话管理 |
| AI | `GET /api/ai/messages`、`PATCH /api/ai/messages/{id}`、`POST /api/ai/messages/{id}/regenerate` | 消息、收藏、重新生成 |
| AI | `POST /api/tasks/{id}/tutoring` | 任务内嵌辅导 |
| AI | `POST/GET /api/ai/plan-suggestions`、`POST /api/ai/plan-suggestions/{id}/confirm|reject` | 计划建议与确认 |
| 项目 | `GET/POST /api/projects`、`PATCH/DELETE /api/projects/{id}`、`GET /api/projects/recommendations`、`GET /api/portfolio` | 项目档案与作品集 |
| 资料 | `GET/POST /api/resources`、`PATCH/DELETE /api/resources/{id}`、`POST /api/upload`、`GET /api/files/{name}` | 资料库与文件 |
| 考核 | `POST/GET /api/assessments`、`GET /api/graduation` | 阶段考核、毕业报告 |
| 设置 | `GET/PATCH /api/settings` | 提醒开关与时间 |
| 备份 | `GET /api/export/json`、`GET /api/export/excel`、`POST /api/import/json` | 导出导入 |

身份识别：请求头 `X-Student-Code` 或查询参数 `?code=`。

---

## 七、数据与备份

- 数据库：`data/study.db`（可用 `DB_PATH` 覆盖）。
- 计划文件：`output/未来半年学习计划.xlsx`，每次生成覆盖；被占用时另存带时间戳文件并提示。
- 上传文件：`uploads/`。
- 页面导出：JSON 全量、Excel 学习统计。
- 脚本备份：`powershell -ExecutionPolicy Bypass -File backup.ps1`，复制到 `backups/时间戳/`。
- 本地 SQLite 是「云端保存」的替代方案；跨设备正式同步可把连接串换成 PostgreSQL/MySQL。
- 手机与电脑访问同一后端即数据同步，依赖身份码，不做注册登录。

---

## 八、测试命令

```powershell
# 健康检查
Invoke-RestMethod http://127.0.0.1:8000/api/health

# 生成计划
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/generate-plan -ContentType "application/json" -Body '{"name":"张三","gender":"男","age":22,"education":"本科","knowledge_base":"0基础","study_habit":"晚上效率高"}'

# 学历「其他」劝退
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/generate-plan -ContentType "application/json" -Body '{"name":"李四","gender":"女","age":30,"education":"其他","knowledge_base":"0基础","study_habit":"周末学习"}'

# AI 状态（换成自己的身份码）
Invoke-RestMethod http://127.0.0.1:8000/api/ai/status -Headers @{"X-Student-Code"="你的身份码"}

# 普通对话
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/ai/chat -ContentType "application/json" -Headers @{"X-Student-Code"="你的身份码"} -Body '{"message":"Python 函数怎么理解","category":"code"}'
```

---

## 九、安全与隐私

- 真实 Key 只存在 `.env` 或部署环境 Secret；`.env` 已被 `.gitignore` 忽略，前端不接触 Key。
- CORS 仅允许配置来源（默认本地 8000），不开放任意代理。
- AI 输入限制长度、频率、每日次数，并拦截重复提交，防止误刷免费额度。
- 发送给模型的长期记忆已去标识化，不含姓名、身份码、恢复密钥。
- 不做注册登录；身份码 + 恢复密钥用于换设备访问与找回。

---

## 十、已知限制

1. 未部署公网与 Cloudflare Workers，外网访问需自行部署或内网穿透。
2. 浏览器关闭后无离线推送（需 Web Push / 短信 / 邮件服务）。
3. PDF 导出未实现，毕业报告目前为页面展示 + Excel/JSON 导出。
4. AI 无真实 Key 时为结构化 Mock，不是真实模型回答。
5. 手机访问依赖同一局域网与防火墙放行。
6. 长期记忆为关键词领域检索，非向量检索。

---

## 十一、后续可扩展

- 更换 PostgreSQL/MySQL 实现真正跨设备云端同步
- 接入 Web Push 或邮件提醒
- 毕业报告 PDF 导出（Playwright / WeasyPrint）
- 阶段考核接入自动判题与代码评测
- 资料库与 AI 助教打通 RAG 检索
