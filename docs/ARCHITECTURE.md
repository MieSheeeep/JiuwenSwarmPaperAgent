# 架构

```mermaid
flowchart LR
    E["Explorer<br/>Hypothesis / Draft / Debug"] --> D["Diagnostician<br/>Slice analysis / Improve / Select"]
    D -->|diag_dev 诊断和改进计划| E
    E --> T["SolutionTree<br/>谱系、哈希、Diff、指标"]
    D --> T
    T -->|冠军冻结后比较 test| W["Writer<br/>统计、出图、成文、冷审"]
```

## 实验协议

训练样本与 `diag_dev`、`select_dev`、`test` 的行 ID 两两不交。评测进程收到训练数据和当次评测特征，评测标签由父进程保管。父进程根据预测生成 `metrics.json`。诊断阶段同时生成 `error_cases.json` 和带分母的 `error_slices.json`。开发集和留出集的完整 NPZ 在最终评测后归档，运行开始时已冻结其内容和哈希。

Explorer 将初稿和至多两次修复各记为独立节点。Diagnostician 根据 `diag_dev` 的预定义特征带、类别和错例抽样生成诊断，并让 Explorer 生成子代。候选生成结束后，按 `select_dev` 准确率降序和节点 ID 升序裁决。基线和冠军代码哈希冻结后，各访问一次 `test`。若基线获胜，则复用其一次评测。进化图以散点标出已评测的留出成绩。

Writer 从评测指标和树中读取权威数值，并用同一批测试样本计算准确率差的配对 bootstrap 区间。冷审使用一条独立的 LLM 请求，输入为成稿和指标摘要。修订按审阅意见选择限定段落，生成双格式论文和可核对的 Diff。

## 设计来源

- AIDE 将代码修改和实验结果组织成搜索树。[AIDE](https://arxiv.org/abs/2502.13138)
- AI Scientist-v2 以渐进式实验树支持自动化研究。[AI Scientist-v2](https://arxiv.org/abs/2504.08066)
- Eureka 通过执行反馈迭代生成代码。这里的反馈由实验错题和切片统计提供。[Eureka](https://arxiv.org/abs/2310.12931)
