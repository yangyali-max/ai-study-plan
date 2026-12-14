// 首页交互：表单校验 -> 提交生成计划 -> 劝退分支 -> 生成成功进入学习管理
const form = document.getElementById("plan-form");
const submitBtn = document.getElementById("submit-btn");
const resultCard = document.getElementById("result");
const resultTitle = document.getElementById("result-title");
const resultMessage = document.getElementById("result-message");
const resultExcel = document.getElementById("result-excel");
const resultPlan = document.getElementById("result-plan");
const rejectActions = document.getElementById("reject-actions");
const btnRefill = document.getElementById("btn-refill");
const btnContinue = document.getElementById("btn-continue");
const codeInput = document.getElementById("code-input");
const codeBtn = document.getElementById("code-btn");
const codeTip = document.getElementById("code-tip");

let lastPayload = null;

function showResult({ title, message, plan, excelPath, messageClass }) {
  resultCard.classList.remove("hidden");
  resultTitle.textContent = title;
  resultMessage.className = "message" + (messageClass ? " " + messageClass : "");
  resultMessage.textContent = message || "";
  resultExcel.textContent = excelPath ? "Excel 已保存：" + excelPath : "";
  resultPlan.textContent = plan || "";
  resultCard.scrollIntoView({ behavior: "smooth", block: "start" });
}

function collectFormData() {
  const genderInput = form.querySelector('input[name="gender"]:checked');
  return {
    name: document.getElementById("name").value.trim(),
    gender: genderInput ? genderInput.value : "",
    age: document.getElementById("age").value.trim(),
    education: document.getElementById("education").value,
    knowledge_base: document.getElementById("knowledge_base").value.trim(),
    study_habit: document.getElementById("study_habit").value.trim(),
  };
}

function validatePayload(payload) {
  if (!payload.name) return "请填写姓名";
  if (!payload.gender) return "请选择性别";
  if (!payload.age) return "请填写年龄";
  if (Number(payload.age) < 10 || Number(payload.age) > 100) return "年龄需在 10-100 之间";
  if (!payload.knowledge_base) return "请填写知识基础，无基础填 0基础";
  if (!payload.study_habit) return "请填写学习习惯";
  return "";
}

async function submitPlan(payload, forceContinue) {
  submitBtn.disabled = true;
  submitBtn.textContent = "生成中...";
  btnContinue.disabled = true;
  try {
    const response = await fetch("/api/generate-plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...payload,
        age: Number(payload.age),
        force_continue: Boolean(forceContinue),
      }),
    });
    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
      showResult({
        title: "提交失败",
        message: data.message || data.detail || "服务器处理失败，请稍后重试",
        messageClass: "error",
      });
      return;
    }

    if (data.code === "REJECTED") {
      rejectActions.classList.remove("hidden");
      showResult({
        title: "建议方向",
        message: data.message,
        messageClass: "rejected",
      });
      return;
    }

    rejectActions.classList.add("hidden");
    if (data.student_code) {
      // 生成成功后直接跳转，不在首页闪现结果卡片
      localStorage.setItem("study_code", data.student_code);
      localStorage.setItem("study_recovery_key", data.recovery_key || "");
      resultCard.classList.add("hidden");
      submitBtn.textContent = "正在进入学习管理…";
      window.location.replace(data.redirect || `/learn?code=${data.student_code}`);
      return;
    }
    showResult({
      title: "计划生成成功",
      message: data.message,
      plan: data.plan,
      excelPath: data.excel_path,
    });
  } catch (error) {
    showResult({
      title: "提交失败",
      message: "网络请求失败，请确认后端服务已启动：" + error.message,
      messageClass: "error",
    });
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = "生成半年学习计划";
    btnContinue.disabled = false;
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const payload = collectFormData();
  const error = validatePayload(payload);
  if (error) {
    showResult({ title: "提示", message: error, messageClass: "error" });
    return;
  }
  lastPayload = payload;
  rejectActions.classList.add("hidden");
  submitPlan(payload, false);
});

btnRefill.addEventListener("click", () => {
  rejectActions.classList.add("hidden");
  resultCard.classList.add("hidden");
  form.querySelectorAll("input").forEach((input) => {
    if (input.type !== "radio") input.value = "";
  });
  document.getElementById("name").focus();
});

btnContinue.addEventListener("click", () => {
  if (!lastPayload) return;
  rejectActions.classList.add("hidden");
  submitPlan(lastPayload, true);
});

codeBtn.addEventListener("click", async () => {
  const code = codeInput.value.trim().toUpperCase();
  if (!code) {
    codeTip.textContent = "请输入身份码";
    return;
  }
  try {
    const response = await fetch(`/api/identity/recover`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      codeTip.textContent = data.detail || data.message || "身份码不存在";
      return;
    }
    localStorage.setItem("study_code", code);
    window.location.href = `/learn?code=${code}`;
  } catch (error) {
    codeTip.textContent = "网络异常，请确认后端已启动";
  }
});
