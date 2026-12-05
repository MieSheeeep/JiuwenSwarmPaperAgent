# sci_agent

Diagnose-and-Evolve Research Agent。在真实 Python 子进程中运行分类实验，把错题切片转化为下一代代码，冻结冠军后评估留出集，最后出图、成文和冷审。

## 快速运行

需要 Python 3.10+。在仓库根目录执行：

```sh
python -m pip install -r requirements.txt
python -m sci_agent doctor
python -m sci_agent run --mode demo --output runs/demo_run
python -m sci_agent web --runs-dir runs --port 8765
```

打开 http://127.0.0.1:8765。控制台可以启动 Demo 或 Live、切换历史运行、展开进化树并查看每个节点的假设、切片诊断、代码 Diff 和指标，以及双图、论文与冷审意见。命令行运行使用新的输出目录。

Demo 使用固定种子的 sklearn 双月合成基准和真实训练，API 调用数为零。进化依次使用未缩放逻辑回归、标准化加正则化三次多项式、直方图梯度提升与 MLP 软投票。首次运行故意触发预测方法拼写错误，供 Debug 自动修复。

## Live

在启动进程的环境中设置 `API_KEY`、`MODEL_NAME`，以及需要时的 `API_BASE_URL`。默认基址为 `https://api.openai.com/v1`。其他服务填入其 OpenAI 兼容基址，模型须支持 JSON 对象响应。

```sh
python -m sci_agent run --mode live --topic "Diagnose classification failures on nonlinear boundaries" --output runs/live_run
```

`--dataset moons` 选择内置二分类基准，`--max-rounds` 控制进化代数。Live 会执行模型生成的 Python。执行器提供进程、环境、工作目录和超时隔离。运行不受信任的代码时，请在具有文件系统和网络限制的独立环境中启动整个 Agent。

## 运行产物

- `evolution_tree.json`、`scripts/` 和 `diagnosis/` 保存谱系、代码哈希、Diff、错题证据和改进方案。
- `dataset/` 保存固定划分与哈希，`executions/` 保存子进程输出、预测和评测器计算的指标。
- `figures/`、`paper.md`、`paper.tex`、`cold_review.json` 和 `revision_diff.json` 保存写作结果。将 `iclr2025_conference.sty` 放到论文旁可启用 ICLR 模板，默认提供匿名文章样式。
- `skill_loads.jsonl` 记录阶段技能加载，Live 另在 `llm_calls.jsonl` 记录服务端返回的 token 用量与耗时。

```sh
python -m pytest -q --tb=short
```

[架构与评测协议](docs/ARCHITECTURE.md)
