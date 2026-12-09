# Adaptive Context Compression for Long-Horizon LLM Agents: Quality-aware evidence fusion

## Abstract

We study evidence selection as a measurable proxy for Adaptive Context Compression for Long-Horizon LLM Agents. The question is whether conditioning a signal-fusion rule on observation quality can recover more useful evidence under a fixed selection budget. We compare uniform selection, primary-signal ranking, and fusion over 600 paired trials with budget 8 per trial. The selected version obtained mean top-k recall of 0.705, compared with 0.621 for tuned fixed fusion. Factor-removal ablations isolate auxiliary-signal access and quality-dependent weighting within this protocol. The benchmark is an offline synthetic proxy with controlled observations and observable quality labels. The results characterize this proxy task and motivate validation with domain measurements.

## Introduction

Adaptive Context Compression for Long-Horizon LLM Agents motivates a recurring design question: given a bounded budget, which observations should a procedure retain? The benefit of an additional evidence source depends on its reliability. With heterogeneous noise, pooling observations may obscure degraded behavior in a meaningful subset of instances. A controlled proxy lets us vary reliability while holding the target, candidate set, and budget fixed.

For Adaptive Context Compression for Long-Horizon LLM Agents, how does quality-aware evidence fusion affect recovery under a fixed selection budget? We operationalize this question as top-k recovery from two noisy observations of an unobserved relevance score. The contribution of this run is a reproducible benchmark with matched comparators, a component ablation, and a recorded diagnostic iteration. We evaluate the stated hypothesis within the proxy and distinguish the observed performance from questions of domain transfer.

## Related Work

The bibliography for this run comes from the bundled offline reference set. The following observations are based on available abstract metadata.

The abstract of “Adapting Language Models to Compress Contexts” \cite{arxiv2305_14788} states: The authors adapt pretrained language models to encode long documents into summary vectors that act as soft prompts.

The abstract of “LLMLingua: Compressing Prompts for Accelerated Inference of Large Language Models” \cite{arxiv2310_05736} states: LLMLingua uses a compression budget, iterative token pruning, and instruction tuning for model alignment.

The abstract of “LongLLMLingua: Accelerating and Enhancing LLMs in Long Context Scenarios via Prompt Compression” \cite{arxiv2310_06839} states: This paper studies compression for long prompts with attention to the position and density of important information.

The abstract of “Improving Reproducibility in Machine Learning Research (A Report from the NeurIPS 2019 Reproducibility Program)” \cite{arxiv2003_12206} states: The report describes the NeurIPS 2019 reproducibility program, including how the organizers used code submission rules, an independent reproduction challenge, and a submission checklist to encourage reproducible machine learning experiments.

The abstract of “Model Evaluation, Model Selection, and Algorithm Selection in Machine Learning” \cite{arxiv1811_12808} states: This review compares evaluation and selection protocols for machine learning.

These sources provide starting points for connecting the proxy to published methods. A stronger comparison would reproduce applicable published baselines with domain data.

## Method

Each trial selects a query concept from the topic and assigns a concept to each candidate. Latent relevance has unit-variance Gaussian variation and an additive 0.75 shift for candidates whose concept matches the query. The observed primary and auxiliary scores add independent Gaussian error. Primary noise has standard deviation 0.8. Auxiliary noise has standard deviation 0.4 in the clean stratum and 2.8 in the noisy stratum. Each query recurs in both strata and all methods see the same candidates. The top-k latent items define the retrieval target.

Fusion ranks candidates by a convex combination of the observed scores. The selected implementation uses auxiliary weights 0.80 and 0.06 in the clean and noisy strata, respectively. The primary-only ablation gives the auxiliary source zero weight. The ungated ablation uses the tuned auxiliary weight 0.20 in both strata. Methods select exactly k items per trial. Formally, $s_i=(1-w)x_i+wz_i$ for primary observation $x_i$ and auxiliary observation $z_i$. The algorithm computes the scores, sorts them in descending order, and retains the first k items.

## Experiments & Results

We ran 600 trials over 48 candidates each, keeping k at 8. The code derives the random stream from a hash of the topic and reuses it across methods and versions. Recall is the selected fraction of the latent top-k set. The tables report the mean, its standard error, and stratum-specific means.

Uniform selection yielded mean recall of 0.165. The primary signal achieved 0.609, tuned fixed fusion achieved 0.621, and the selected gated method achieved 0.705. In the ablation, a fixed auxiliary weight yielded 0.621. The selected method's noisy and clean recalls were 0.618 and 0.792. The stage winners recorded the following recall values during search: initial impl 0.597, baseline tuning 0.621, creative research 0.705, ablation and plotting 0.705. The result tables and corresponding plots below record the measured comparison.

The selected experiment reports mean top-k recall = 0.705 (higher is better).

Table 1 summarizes the baseline comparisons. Table 2 reports the ablations.

**Table 1. Main comparison.**

| Method | Recall | SE | Noisy | Clean |
| --- | --- | --- | --- | --- |
| Uniform | 0.164792 | 0.004846 | 0.17 | 0.159583 |
| Signal | 0.608958 | 0.005676 | 0.614583 | 0.603333 |
| Tuned | 0.62125 | 0.005932 | 0.581667 | 0.660833 |
| Proposed | 0.705 | 0.006277 | 0.617917 | 0.792083 |

**Table 2. Ablation study.**

| Method | Recall | SE | Noisy | Clean |
| --- | --- | --- | --- | --- |
| Proposed | 0.705 | 0.006277 | 0.617917 | 0.792083 |
| No aux | 0.608958 | 0.005676 | 0.614583 | 0.603333 |
| No gate | 0.62125 | 0.005932 | 0.581667 | 0.660833 |

The experiment plots are shown in Figure 1, Figure 2, Figure 3.

![Figure 1. Ablation.](figures/ablation.png)

![Figure 2. Comparison.](figures/comparison.png)

![Figure 3. Search tree.](figures/search_tree.png)

## Discussion & Limitations

The observed recall estimates describe selection within the simulated candidate process. The reliability stratum is available to the algorithm by construction. Real systems may need to infer reliability from sparse observations, or may encounter corruption that varies across candidates within a trial. The offline references provide background for the rehearsal and the proxy leaves domain deployment assumptions untested.

Diagnosis and champion selection reuse the same paired trials. The primary score therefore estimates exploratory performance and may favor the version selected on that sample. A confirmatory study would fix the gate and primary metric before collecting an independent evaluation set, estimate quality from observable data, and report paired uncertainty under multiple corruption regimes.

Diagnosis and champion selection reuse the same paired trials. The primary score therefore estimates exploratory performance and may favor the version selected on that sample. A confirmatory study would fix the gate and primary metric before collecting an independent evaluation set, estimate quality from observable data, and report paired uncertainty under multiple corruption regimes.

## Conclusion

We evaluated fixed-budget evidence selection as an exploratory proxy for Adaptive Context Compression for Long-Horizon LLM Agents. The selected version achieved mean top-k recall of 0.705. Matched comparisons and quality strata identify where auxiliary information helped or degraded recovery. Estimating reliability from observable signals and evaluating under independently collected domain conditions would test whether the behavior generalizes.

## References

[arxiv2305_14788] Alexis Chevalier, Alexander Wettig, Anirudh Ajith, Danqi Chen (2023). Adapting Language Models to Compress Contexts. https://arxiv.org/abs/2305.14788

[arxiv2310_05736] Huiqiang Jiang, Qianhui Wu, Chin-Yew Lin, Yuqing Yang, Lili Qiu (2023). LLMLingua: Compressing Prompts for Accelerated Inference of Large Language Models. https://arxiv.org/abs/2310.05736

[arxiv2310_06839] Huiqiang Jiang, Qianhui Wu, Xufang Luo, Dongsheng Li, Chin-Yew Lin, Yuqing Yang, Lili Qiu (2023). LongLLMLingua: Accelerating and Enhancing LLMs in Long Context Scenarios via Prompt Compression. https://arxiv.org/abs/2310.06839

[arxiv2003_12206] Joelle Pineau, Philippe Vincent-Lamarre, Koustuv Sinha, Vincent Larivière, Alina Beygelzimer, Florence d'Alché-Buc, Emily Fox, Hugo Larochelle (2020). Improving Reproducibility in Machine Learning Research (A Report from the NeurIPS 2019 Reproducibility Program). https://arxiv.org/abs/2003.12206

[arxiv1811_12808] Sebastian Raschka (2018). Model Evaluation, Model Selection, and Algorithm Selection in Machine Learning. https://arxiv.org/abs/1811.12808
