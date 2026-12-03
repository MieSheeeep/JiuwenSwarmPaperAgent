# Paper Agent 快速使用手册（M3）

## 1. 离线一键生成（零外部依赖）

```bash
python -m research generate --study pilot_pruning \
  --literature-file tests/fixtures/sample_literature_pack.json \
  --output-dir output/runs/demo_offline
```

生成完成后核对：

```bash
python -m pytest -m "offline_core or e2e_offline" -q
```

## 2. 接入真实大模型（DeepSeek / OpenAI）

PowerShell：

```powershell
$env:API_KEY = "sk-your-key"
$env:API_BASE_URL = "https://api.deepseek.com"
$env:MODEL_NAME = "deepseek-chat"
python -m research generate --study pilot_pruning --output-dir output/runs/demo_live --enable-model
```

bash：

```bash
export API_KEY="sk-your-key"
export API_BASE_URL="https://api.deepseek.com"
export MODEL_NAME="deepseek-chat"
python -m research generate --study pilot_pruning --output-dir output/runs/demo_live --enable-model
```

- 密钥只从运行期环境变量读取，也可回退 `DEEPSEEK_API_KEY`、`OPENAI_API_KEY`。
- 默认预算护栏 `--max-budget-usd 0.50`；可用 `--model` 覆盖模型名。
- 探活或调用失败时自动降级并在 `generation_trace.json` 写明 `writer_mode` 与 `fallback_reasons`。
- 加 `--strict-live` 关闭降级：外部能力不可用立即非 0 退出。

## 3. 运行环境自检

```bash
python -m research doctor
python -m research doctor --skip-api-probe
python scripts/check_runtime_capabilities.py
```

输出 JSON：`python`、`openjiuwen`、`api`（含 `missing_api_key` 等错误码）、`pdflatex`。

## 4. 可选 PDF 编译

```bash
python -m research generate --study pilot_pruning --output-dir output/runs/demo_pdf --compile-pdf
```

- 有 `pdflatex`：产出 `paper.pdf`，`pdf_compile_mode=compiled_pdf`，触发 L4 PDF 审计。
- 缺失或失败：保留 `paper.md`/`paper.tex`/`.sty`/图件，日志写入 `verification/pdflatex_error.log`，`pdf_compile_mode=fallback_tex_only`。

## 5. 交付目录结构

```
<output-dir>/
├─ paper.md / paper.tex / iclr2026_conference.sty / references.json
├─ figures/                          # 实验生成图件（png/pdf）
├─ evidence/
│  ├─ results.jsonl                  # 原始结果行
│  ├─ summary.json                   # 分析摘要
│  ├─ analysis_register.json         # 指标登记（schema v1）
│  ├─ claim_register.json            # 论断-指标绑定
│  └─ llm_calls.jsonl                # 真实调用时生成（脱敏）
├─ review/
│  ├─ cold_review.json               # 隔离冷审结果
│  ├─ revision_diff.json             # 修订前后对比
│  └─ review_report.json             # 审稿报告契约
├─ verification/
│  ├─ verification_report.json       # 四层质检聚合
│  ├─ abstract.txt
│  └─ pdflatex_error.log             # 仅编译失败时
├─ generation_trace.json             # 全流程账本（含 fallback_reasons）
└─ GENERATION_REPORT.md              # 人类可读报告（末尾含质检表格）
```

## 6. 四层质检

| 层 | 内容 | 校验脚本 |
|---|---|---|
| L1 | 证据与统计一致性、孤立定量结论 | `validate_analysis_register.py` |
| L2 | 摘要结构、长度、AI 腔 | `check_abstract.py` |
| L3 | 审稿报告契约、隔离元数据 | `validate_review_report.py` |
| L4 | TeX 结构/引用/图表、可选 PDF | `audit_tex.py` / `audit_pdf.py` |

`overall_status` 只允许 `PASS`、`PASS_WITH_WARNINGS`；发现真实问题时修复生成逻辑，不放宽校验器。

## 7. 边界声明

- 文献阅读为摘要级，不能证明创新性。
- 实证重放条件于有限基准预测，不代表总体真值。
- `--use-sdk` 需要安装 `openjiuwen`，缺失时回退本地状态机。
- 超出内置执行器的主题返回 `implementation_required`，不生成实验结果。