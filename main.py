"""智能学习计划制定系统 —— FastAPI 应用入口。

页面：/ 首页表单，/learn 学习管理首页
接口：/api/* 见 app/api.py
"""

import logging
import os
from pathlib import Path
from typing import Dict

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import FIELD_LABELS, router
from app.db import init_db

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("app")

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
OUTPUT_DIR = BASE_DIR / "output"

app = FastAPI(title="智能学习计划制定系统", version="2.0.0")

# 仅允许配置的前端来源跨域访问，避免把接口变成任意第三方代理
_allowed = (os.getenv("FRONTEND_ALLOWED_ORIGIN") or "").strip()
_origins = [_allowed] if _allowed else ["http://127.0.0.1:8000", "http://localhost:8000"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-Student-Code"],
)


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """把请求校验错误转换成 400 + 中文友好提示。"""
    message = "提交的信息有误，请检查后重新提交"
    for error in exc.errors():
        loc = error.get("loc") or ()
        field = next((str(item) for item in reversed(loc) if str(item) in FIELD_LABELS), "")
        label = FIELD_LABELS.get(field, "请求参数")
        err_type = error.get("type", "")
        msg = str(error.get("msg", ""))
        ctx_error = (error.get("ctx") or {}).get("error")

        if isinstance(ctx_error, ValueError):
            message = str(ctx_error)
        elif err_type in ("int_parsing", "int_type", "int_from_float", "float_parsing"):
            message = f"{label}必须是整数"
        elif err_type == "missing":
            message = f"{label}不能为空"
        elif err_type == "json_invalid":
            message = "请求体必须是合法的 JSON"
        elif msg.startswith("Value error, "):
            message = msg[len("Value error, "):]
        else:
            message = f"{label}格式不正确"
        break
    return JSONResponse(status_code=400, content={"code": "INVALID", "message": message})


app.include_router(router)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
# 项目介绍（含架构图/演示脚本）静态页，供面试展示
app.mount("/showcase", StaticFiles(directory=str(BASE_DIR / "docs"), html=True), name="showcase")


@app.on_event("startup")
def on_startup() -> None:
    init_db()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    logger.info("数据库初始化完成：%s", BASE_DIR / "data" / "study.db")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/learn", include_in_schema=False)
def learn_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "learn.html")


@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/output/{filename}", include_in_schema=False)
def download_output(filename: str) -> FileResponse:
    path = OUTPUT_DIR / filename
    if not path.exists():
        return JSONResponse(status_code=404, content={"code": "NOT_FOUND", "message": "文件不存在"})
    return FileResponse(path, filename=filename)
