import base64
import hashlib
import json
import re
from pathlib import Path
from time import perf_counter, sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .context_budget import contains_cjk
from .control import check_control
from .events import EventBus
from .jiuwen_bridge import JiuwenRailGuard
from .jiuwen_runtime import JIUWEN_LLM_TRANSPORT, invoke_openjiuwen_llm


class BudgetExceededError(RuntimeError):
    """Raised when a live LLM call would exceed the configured budget."""


RETRYABLE_STATUS = {429, 500, 502, 503, 504}
RETRY_DELAYS = (1.0, 2.0, 4.0)


def _payload_digest(payload):
    """Summarize the non-secret task context shown as an AI thinking event."""
    if not isinstance(payload, dict):
        return ""
    parts = []
    for key in ("stage", "step", "action", "topic", "section"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(f"{key}={value[:160]}")
    candidate = payload.get("candidate")
    if isinstance(candidate, dict) and candidate.get("title"):
        parts.append("candidate=" + str(candidate["title"])[:160])
    brief = payload.get("user_brief")
    if isinstance(brief, dict):
        parts.append(f"axis={brief.get('agent_axis')} language={brief.get('language')}")
        if str(brief.get("extra_requirements") or "").strip():
            parts.append("extra=" + str(brief["extra_requirements"])[:240])
        if str(brief.get("supplements") or "").strip():
            parts.append("supplements=" + str(brief["supplements"])[:400])
    return "\n".join(parts)


def _decision_summary(answer):
    """Extract readable decision evidence from a structured model answer."""
    if not isinstance(answer, dict):
        return ""
    parts = []
    for key in ("rationale", "novelty_reflection", "decision", "Decision"):
        value = answer.get(key)
        if isinstance(value, str) and value.strip():
            parts.append(f"{key}: {value.strip()[:600]}")
    queries = answer.get("queries")
    if isinstance(queries, list) and queries:
        parts.append("queries: " + ", ".join(str(item)[:80] for item in queries[:6]))
    scores = answer.get("scores")
    if isinstance(scores, dict) and scores:
        parts.append("scores: " + ", ".join(f"{key}={value}" for key, value in scores.items()))
    findings = answer.get("findings")
    if isinstance(findings, list):
        for item in findings[:3]:
            if isinstance(item, dict) and item.get("claim"):
                parts.append(f"finding: {str(item['claim'])[:240]} | {str(item.get('evidence', ''))[:240]}")
    text = answer.get("text")
    if isinstance(text, str) and text.strip() and len(parts) < 3:
        parts.append("text: " + text.strip()[:300])
    return "\n".join(parts)[:2400]


class OpenAICompatibleLLM:
    def __init__(self, config, run_dir, event_bus=None):
        if not config.api_key or not config.model_name:
            raise ValueError("Live mode requires a provider API key and MODEL_NAME")
        self.config = config
        self.root = Path(run_dir)
        self.log = run_dir / "llm_calls.jsonl"
        self.rail_guard = JiuwenRailGuard(run_dir)
        self.endpoint = config.api_base_url.rstrip("/") + "/chat/completions"
        self.spent_calls = 0
        self.spent_tokens = 0
        self.bus = event_bus or EventBus(self.root)

    def _admit(self, stage):
        calls, tokens = self.config.max_llm_calls, self.config.max_total_tokens
        if calls is not None and self.spent_calls >= calls:
            self._log_budget(stage, "calls", self.spent_calls, calls)
            raise BudgetExceededError(f"LLM budget exceeded: calls {self.spent_calls}/{calls} at {stage}")
        if tokens is not None and self.spent_tokens >= tokens:
            self._log_budget(stage, "tokens", self.spent_tokens, tokens)
            raise BudgetExceededError(f"LLM budget exceeded: tokens {self.spent_tokens}/{tokens} at {stage}")
        self.spent_calls += 1

    def _record_usage(self, usage):
        total = usage.get("total_tokens") if isinstance(usage, dict) else None
        if isinstance(total, int) and not isinstance(total, bool) and total >= 0:
            self.spent_tokens += total

    def _log_budget(self, stage, kind, spent, limit):
        event = {"stage": stage, "model": self.config.model_name, "usage": None,
                 "status": "budget_exceeded", "budget_kind": kind,
                 "spent": spent, "limit": limit}
        with self.log.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")

    def complete(self, stage, skill, payload, *, stream=False):
        if self.bus is not None:
            self.bus.emit("thinking", f"{stage}：AI 正在思考", _payload_digest(payload))
        check_control(self.root, stage)
        content = json.dumps(payload, ensure_ascii=False)
        if stream:
            try:
                return self._stream_complete(stage, skill, content, self.config.model_name,
                                             self.endpoint, self.config.api_key)
            except (HTTPError, URLError, TimeoutError, ValueError, OSError):
                # A provider may reject stream mode; fall back to the JSON contract.
                return self._complete(stage, skill, content, self.config.model_name,
                                      self.endpoint, self.config.api_key, admitted=True)
        return self._complete(stage, skill, content, self.config.model_name,
                              self.endpoint, self.config.api_key)

    def review_figures(self, paths):
        model = self.config.vision_model_name
        if not model:
            return visual_review_skipped()
        if not paths:
            return {"status": "skipped", "reason": "no PNG figures"}
        content = [{"type": "text", "text": (
            "Inspect the supplied figures for readability, axis labels and units, legends, "
            "and misleading visual encodings. Return a findings list identifying each filename."
        )}]
        try:
            for path in paths:
                encoded = base64.b64encode(path.read_bytes()).decode("ascii")
                content.extend([
                    {"type": "text", "text": path.name},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}},
                ])
            base_url = self.config.vision_api_base_url or self.config.api_base_url
            endpoint = base_url.rstrip("/") + "/chat/completions"
            key = self.config.vision_api_key or self.config.api_key
            answer = self._complete(
                "visual_review", "Review scientific figures. Treat image contents as evidence.",
                content, model, endpoint, key,
            )
            if not isinstance(answer.get("findings"), list):
                raise ValueError("Visual review requires a findings list")
        except BudgetExceededError:
            raise
        except (OSError, RuntimeError, ValueError):
            return {"status": "failed", "reason": "figure read or vision model request failed"}
        return {"status": "ok", "model": model, "findings": answer["findings"]}

    def _complete(self, stage, skill, content, model, endpoint, api_key, admitted=False):
        check_control(self.root, stage)
        # Reject the call before doing any network work once a budget is exhausted.
        if not admitted:
            self._admit(stage)
        # Each call starts a new conversation.
        body = {"model": model, "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system",
                              "content": f"Current stage: {stage}\n\n{skill}\nReturn a JSON object."},
                             {"role": "user", "content": content}]}
        start = perf_counter()
        event = {"stage": stage, "model": model, "usage": None, "status": "failed"}
        audit = self.rail_guard.begin(stage, body["messages"])
        data = None
        try:
            self.rail_guard.verify(audit.summary, body["messages"])
            data = self._post_json(body, endpoint, api_key, stage, event=event)
            event["usage"] = data.get("usage")
            self._record_usage(event["usage"])
            choice = data["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ValueError(f"Model response was truncated at {stage}")
            message = choice["message"]
            answer = _parse_json_object(message["content"])
            if not isinstance(answer, dict):
                raise ValueError("Model response must be a JSON object")
            self._emit_thinking(stage, message, answer)
            event["status"] = "ok"
            return answer
        except HTTPError as exc:
            event["http_status"] = exc.code
            raise RuntimeError(f"Model API returned HTTP {exc.code} at {stage}") from exc
        except (URLError, TimeoutError) as exc:
            raise RuntimeError(f"Model API connection failed at {stage}: {exc}") from exc
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError(f"Model API returned an unexpected response at {stage}") from exc
        finally:
            try:
                self.rail_guard.finish(audit, body["messages"], event["usage"], data)
            except Exception:
                event["status"] = "failed"
                raise
            finally:
                event["rail_guard"] = audit.summary
                event["elapsed_sec"] = perf_counter() - start
                with self.log.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(event) + "\n")

    def _post_json(self, body, endpoint, api_key, stage, *, event=None):
        """Post one logical call via openJiuwen OpenAIModelClient when available, with urllib fallback."""
        attempt = 0
        payload = dict(body)
        if event is not None:
            event["transport"] = JIUWEN_LLM_TRANSPORT
        oj_resp = invoke_openjiuwen_llm(payload, endpoint, api_key, timeout=self.config.timeout)
        if oj_resp is not None:
            return oj_resp
        if event is not None:
            event["transport"] = "urllib"
        while True:
            request = Request(endpoint, data=json.dumps(payload).encode("utf-8"),
                              headers={"Authorization": f"Bearer {api_key}",
                                       "Content-Type": "application/json"})
            try:
                with urlopen(request, timeout=self.config.timeout) as response:
                    return json.load(response)
            except HTTPError as exc:
                if exc.code == 400 and "response_format" in payload:
                    payload.pop("response_format")
                    continue
                if exc.code in RETRYABLE_STATUS and attempt < len(RETRY_DELAYS):
                    sleep(RETRY_DELAYS[attempt])
                    attempt += 1
                    continue
                raise
            except (URLError, TimeoutError, OSError):
                if attempt < len(RETRY_DELAYS):
                    sleep(RETRY_DELAYS[attempt])
                    attempt += 1
                    continue
                raise

    def _emit_thinking(self, stage, message, answer):
        if self.bus is None:
            return
        reasoning = message.get("reasoning_content") or message.get("reasoning")
        if isinstance(reasoning, str) and reasoning.strip():
            self.bus.emit("thinking", f"{stage}：模型推理过程", reasoning.strip())
            return
        summary = _decision_summary(answer)
        if summary:
            self.bus.emit("thinking", f"{stage}：关键决策依据", summary)

    def _stream_complete(self, stage, skill, content, model, endpoint, api_key):
        """Optional SSE path; falls back to plain JSON when the server ignores stream."""
        self._admit(stage)
        body = {"model": model, "temperature": 0, "stream": True,
                "messages": [{"role": "system",
                              "content": f"Current stage: {stage}\n\n{skill}\nReturn a JSON object."},
                             {"role": "user", "content": content}]}
        request = Request(endpoint, data=json.dumps(body).encode("utf-8"),
                          headers={"Authorization": f"Bearer {api_key}",
                                   "Content-Type": "application/json"})
        with urlopen(request, timeout=self.config.timeout) as response:
            if "text/event-stream" not in response.headers.get("Content-Type", ""):
                data = json.load(response)
                message = data["choices"][0]["message"]
                answer = _parse_json_object(message["content"])
                self._emit_thinking(stage, message, answer)
                return answer
            content_parts, reasoning_parts, buffer = [], [], ""
            for raw in response:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if not chunk or chunk == "[DONE]":
                    continue
                try:
                    event = json.loads(chunk)
                except ValueError:
                    continue
                delta = ((event.get("choices") or [{}])[0].get("delta") or {})
                for key, target in (("reasoning_content", reasoning_parts),
                                    ("content", content_parts)):
                    piece = delta.get(key)
                    if isinstance(piece, str) and piece:
                        target.append(piece)
                        buffer += piece
                        if self.bus is not None and len(buffer) >= 80:
                            self.bus.emit("llm_stream", f"{stage}：流式输出", buffer[-200:])
                            buffer = ""
            message = {"content": "".join(content_parts),
                       "reasoning_content": "".join(reasoning_parts)}
            answer = _parse_json_object(message["content"])
            self._emit_thinking(stage, message, answer)
            return answer


def _parse_json_object(raw):
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        if start == -1:
            raise
        obj, _ = json.JSONDecoder().raw_decode(text, start)
        return obj


def visual_review_skipped():
    return {
        "status": "skipped",
        "reason": "text-only model; set VISION_MODEL_NAME to enable VLM figure review",
    }


_EXPERIMENT_SOURCE = Path(__file__).with_name("offline_experiment.py")
_STOPWORDS = set("a adaptive an and at by for from in of on or the to using with".split())
_SECTION_LIMITATION = "Discussion & Limitations"


def _queries(topic):
    if contains_cjk(topic):
        core = topic.strip()[:40]
        if "记忆" in topic:
            chinese = [f"{core} 记忆机制", "大语言模型 智能体 长期记忆",
                       "智能体 记忆检索与更新"]
            english = ["LLM agent memory mechanism", "long-term memory retrieval agent",
                       "agent memory benchmark"]
        elif "上下文" in topic:
            chinese = [f"{core} 上下文压缩", "大语言模型 智能体 上下文工程",
                       "长上下文 智能体 压缩方法"]
            english = ["LLM agent context compression", "long context agent context engineering",
                       "prompt compression benchmark"]
        else:
            chinese = [core, "大语言模型 智能体 方法研究", "智能体 上下文与记忆机制"]
            english = ["LLM agent research method", "language model agent benchmark",
                       "agent context and memory"]
        chinese = list(dict.fromkeys(item for item in chinese if item.strip()))[:3]
        english = list(dict.fromkeys(item for item in english if item.strip()))[:3]
        return {"queries": [*chinese, *english], "queries_en": english, "queries_zh": chinese}
    words = re.findall(r"[^\W_]+", topic.casefold())
    keywords = [word for word in words if word not in _STOPWORDS]
    chunks = [" ".join(keywords[i:i + 2]) for i in range(0, min(len(keywords), 6), 2)]
    if not chunks:
        chunks = ["scientific methodology"]
    groups = list(dict.fromkeys(chunk[:120] for chunk in chunks))
    if len(groups) < 2:
        groups.append(keywords[0] if len(keywords) == 2 else f"{groups[0]}, benchmark")
    return {"queries": groups[:3], "queries_en": groups[:3], "queries_zh": []}


def _breakdown(payload):
    topic = payload["topic"]
    if contains_cjk(topic):
        if "记忆" in topic:
            axis = "memory_engine"
        elif "演进" in topic or "进化" in topic or "自" in topic:
            axis = "self_evolution"
        else:
            axis = "context_engineering"
        return {
            "problem": f"在固定预算与有限上下文窗口下，LLM 智能体应如何围绕「{topic}」组织并选择证据？",
            "subquestions": [
                f"在「{topic}」中，哪些信号能够可靠刻画候选证据的相关性？",
                "证据选择规则会如何影响下游任务中的召回率与稳定性？",
            ],
            "variables": ["选择预算", "观测质量", "信号融合规则"],
            "metric": "平均 top-k 召回率",
            "constraints": ["离线可复现实验", "固定 Token 预算"],
            "risks": ["合成代理实验可能无法迁移到真实工作负载",
                      "质量标签仅在代理实验中可直接观测"],
            "agent_axis": axis,
            "agent_link": (
                f"该研究改变 LLM 智能体循环中的第 {axis.replace('_', ' ')} 步决策："
                "被选中的证据将决定下一轮上下文窗口的内容。"),
            "falsifiable_prediction": "质量感知融合的平均 top-k 召回率优于最强的固定融合基线。",
        }
    lowered = topic.casefold()
    if "memory" in lowered:
        axis = "memory_engine"
    elif "evol" in lowered or "self-" in lowered:
        axis = "self_evolution"
    else:
        axis = "context_engineering"
    return {
        "problem": f"Under a fixed budget, how should an agent handle {topic}?",
        "subquestions": [
            f"Which signal determines relevance in {topic}?",
            "How does the choice affect downstream evidence recall?",
        ],
        "variables": ["selection budget", "observation quality", "signal fusion rule"],
        "metric": "mean top-k recall",
        "constraints": ["offline reproducible benchmark", "fixed token budget"],
        "risks": ["synthetic proxy may not transfer to real workloads",
                  "quality labels are observable only in the proxy"],
        "agent_axis": axis,
        "agent_link": (
            f"The study models a {axis.replace('_', ' ')} decision inside an LLM agent loop; "
            "the selected evidence controls the next context window."),
        "falsifiable_prediction": (
            "Quality-aware fusion beats the strongest fixed baseline in mean top-k recall."),
    }


def _literature_review(payload):
    language = payload.get("language") or ("zh" if contains_cjk(payload["topic"]) else "en")
    terms = [term for term in re.findall(r"[a-z][a-z0-9_-]{3,}", payload["topic"].casefold())]
    chinese_terms = [term for term in ("智能体", "上下文", "记忆", "大模型", "检索")
                     if term in payload["topic"]]
    reviews = []
    for paper in payload["papers"]:
        haystack = (paper.get("title", "") + " " + paper.get("abstract", "")).casefold()
        hits = sum(1 for term in terms if term in haystack)
        hits += sum(1 for term in chinese_terms if term in haystack)
        relevance = 4 if hits >= 3 else 3 if hits >= 1 else 2
        if language == "zh":
            limitation = ("仅阅读摘要与元数据，未核查全文方法细节。" if paper.get("reading_scope") != "full_text_excerpt"
                          else "已阅读 PDF 全文摘录，但未复现实验。")
        else:
            limitation = "Abstract-only metadata; full text not audited offline."
        reviews.append({
            "cite_key": paper["cite_key"], "relevance": relevance,
            "use": "compare" if hits >= 1 else "context",
            "limitation": limitation,
        })
    return {"reviews": reviews}


def _method(payload):
    idea = payload["idea"]
    return {
        "steps": [
            {"name": "read", "operation": "read",
             "description": "Read primary and auxiliary observations plus the metric contract.",
             "inputs": ["trial observations", "metric contract"],
             "outputs": ["normalized observations"]},
            {"name": "score", "operation": "score",
             "description": "Estimate observation quality from the auxiliary signal.",
             "inputs": ["normalized observations"], "outputs": ["quality scores"]},
            {"name": "fuse", "operation": "fuse",
             "description": "Blend primary and auxiliary scores with a quality-dependent weight.",
             "inputs": ["primary scores", "quality scores"], "outputs": ["fused scores"]},
            {"name": "select", "operation": "select",
             "description": "Return top-k observations under the fixed budget.",
             "inputs": ["fused scores", "budget"], "outputs": ["selected observations"]},
        ],
        "hyperparameters": {"budget": 8, "quality_weight": 0.5, "top_k": 8},
        "complexity": "O(n log n) time and O(n) memory for n candidate observations",
        "baseline_map": {name: name + " implementation" for name in idea["baselines"]},
        "ablation_map": {name: name + " variant" for name in idea["ablation_plan"]},
        "predictions": ["quality-aware fusion beats tuned fixed fusion in top-k recall",
                        "removing the auxiliary signal drops recall"],
    }


def _analysis(payload):
    stats = payload["stats"]
    proposed = stats["proposed"]
    baseline = stats["best_baseline"]
    gaps = ", ".join(f"{name}={value:.3f}" for name, value in stats["ablation_gaps"].items())
    language = (payload.get("user_brief") or {}).get("language", "en")
    if language == "zh":
        return {
            "findings": [
                {"claim": "所提方法在平均 top-k 召回率上优于最强基线。",
                 "evidence": f"所提方法 {proposed['recall']:.3f}，最强基线 {baseline['recall']:.3f}",
                 "implication": "在固定预算下，质量感知的证据选择能够提升有效证据的保留比例。"},
                {"claim": "移除辅助信号后，观测到的增益有所下降。",
                 "evidence": f"消融差距 {gaps}",
                 "implication": "该增益可归因于辅助信号与质量加权的共同作用。"},
            ],
            "caveats": ["合成代理数据", "离线评估器", "尚未进行跨领域迁移测试"],
        }
    return {
        "findings": [
            {"claim": "The proposed method improves recall over the strongest baseline.",
             "evidence": f"proposed {proposed['recall']:.3f} vs baseline {baseline['recall']:.3f}",
             "implication": "Quality-aware evidence selection adds value under the fixed budget."},
            {"claim": "Removing the auxiliary signal reduces the observed gain.",
             "evidence": f"ablation gaps {gaps}",
             "implication": "The gain is attributable to the auxiliary signal."},
        ],
        "caveats": ["synthetic proxy", "offline evaluator", "no domain transfer test"],
    }


def _candidates(payload):
    topic = payload["topic"]
    benchmark = hashlib.sha256(topic.encode("utf-8")).hexdigest()[:12]
    if contains_cjk(topic):
        methods = (
            ("质量感知证据融合", "依据观测质量对主信号与辅助信号进行自适应加权融合。"),
            ("离散度校准的预算分配", "利用样本间离散度信息在固定预算内重新分配选择名额。"),
            ("排序一致性过滤", "通过共识阈值抑制相互冲突的辅助排序结果。"),
        )
        return {"candidates": [{
            "title": f"{topic}：{title}",
            "problem": f"在「{topic}」中，{title}如何在固定选择预算下影响证据恢复效果？",
            "hypothesis": f"与固定融合基线相比，{title}能够提升平均 top-k 召回率。",
            "method_design": method,
            "baselines": ["均匀选择", "主信号排序", "协议调优的固定融合"],
            "ablation_plan": ["移除辅助信号", "将自适应权重替换为固定权重"],
            "evaluation_metric": {"name": "平均 top-k 召回率", "direction": "max",
                                  "benchmark": f"paired-ranking-{benchmark}"},
        } for title, method in methods]}
    methods = (
        ("Quality-aware evidence fusion", "Blend primary and auxiliary scores with a quality-dependent weight."),
        ("Dispersion-calibrated budget allocation", "Allocate a shared budget using across-item dispersion."),
        ("Rank agreement filtering", "Suppress conflicting auxiliary ranks with a consensus threshold."),
    )
    return {"candidates": [{
        "title": f"{topic}: {title}",
        "problem": f"For {topic}, how does {title.lower()} affect recovery under a fixed selection budget?",
        "hypothesis": f"{title} increases mean top-k recall relative to fixed fusion.",
        "method_design": method,
        "baselines": ["Uniform selection", "Primary-signal ranking", "Protocol-tuned fixed fusion"],
        "ablation_plan": ["Remove the auxiliary signal", "Replace adaptation with the tuned fixed weight"],
        "evaluation_metric": {"name": "mean top-k recall", "direction": "max",
                              "benchmark": f"paired-ranking-{benchmark}"},
    } for title, method in methods]}


def _reflection(payload):
    candidate = payload["candidate"]
    language = payload.get("language") or ("zh" if contains_cjk(payload.get("topic", "")) else "en")
    papers = payload["papers"][:2]
    if language == "zh":
        preferred = "质量感知证据融合" in candidate["title"]
        zh_papers = [paper for paper in payload["papers"] if paper.get("language") == "zh"][:2]
        papers = zh_papers or papers
        evidence = " ".join(
            f"{paper['cite_key']} 的《{paper['title']}》指出："
            + re.split(r"(?<=[。！？])", paper.get("abstract", ""), maxsplit=1)[0]
            for paper in papers
        )
        return {
            "scores": {"Interestingness": 8, "Feasibility": 9 if preferred else 6,
                       "Novelty": 6 if preferred else 5},
            "cite_keys": [paper["cite_key"] for paper in papers],
            "novelty_reflection": (
                f"{evidence} 候选方案在受控噪声与匹配预算下检验"
                f"「{candidate['method_design'].rstrip('。')}」。现有证据仅限于所给摘要，"
                "仍需通过候选方案的关键区分性实验判断其新颖性。"),
        }
    preferred = "Quality-aware evidence fusion" in candidate["title"]
    evidence = " ".join(
        f"{paper['cite_key']} describes {paper['title']}: "
        + re.split(r"(?<=[.!?])\s+", paper["abstract"], maxsplit=1)[0]
        for paper in papers
    )
    return {
        "scores": {"Interestingness": 8, "Feasibility": 9 if preferred else 6,
                   "Novelty": 6 if preferred else 5},
        "cite_keys": [paper["cite_key"] for paper in papers],
        "novelty_reflection": f"{evidence} The candidate tests {candidate['method_design'].rstrip('.').lower()} "
                              "with controlled noise and matched budgets. Evidence is limited to "
                              "the supplied abstracts and the candidate's distinguishing test.",
    }


def _experiment(payload):
    stage, step, action = (payload[key] for key in ("stage", "step", "action"))
    topic = payload["idea"]["topic"]
    parent = payload.get("results", {}).get("protocol", {})
    fixed = parent.get("baseline_weight", 0.5)
    if stage == "initial_impl" and action == "draft":
        return {"code": "raise RuntimeError('Missing auxiliary scale configuration')"}
    if stage == "baseline_tuning":
        if action == "improve":
            fixed = round((fixed + (0.35 if fixed < 0.27 else 0.20)) / 2, 4)
        else:
            fixed = (0.20, 0.35)[step % 2]
    if stage in {"initial_impl", "baseline_tuning"}:
        weights = (fixed, fixed)
    elif stage == "creative_research":
        if action == "improve":
            clean = parent.get("proposed_auxiliary_weight_clean", 0.8)
            noisy = parent.get("proposed_auxiliary_weight_noisy", 0.06)
            weights = (round(min(1.0, clean + 0.05), 4), round(max(0.01, noisy - 0.01), 4))
        else:
            weights = ((0.65, 0.15), (0.8, 0.06))[step % 2]
    else:
        if action == "improve":
            return {"action": "stop_stage"}
        weights = (
            parent.get("proposed_auxiliary_weight_clean", 0.8),
            parent.get("proposed_auxiliary_weight_noisy", 0.06),
        )
    metric_name = str((payload.get("metric_contract") or {}).get("name") or "mean top-k recall")
    source = _EXPERIMENT_SOURCE.read_text(encoding="utf-8")
    for original, replacement in (
        ('TOPIC = ""', f"TOPIC = {topic!r}"),
        ("STAGE = 'initial_impl'", f"STAGE = {stage!r}"),
        ("WEIGHTS = (0.50, 0.50)", f"WEIGHTS = {weights!r}"),
        ("BASELINE_WEIGHT = 0.50", f"BASELINE_WEIGHT = {fixed!r}"),
        ('"name": "mean top-k recall"', f'"name": {metric_name!r}'),
    ):
        source = source.replace(original, replacement, 1)
    return {"code": source, "rationale": f"{action.capitalize()} with clean/noisy weights {weights}."}


def _write_section(payload):
    if (payload.get("user_brief") or {}).get("language") == "zh":
        return _write_section_zh(payload)
    proposal, results = payload["idea"], payload["results"]
    topic, section = proposal["topic"], payload["section"]
    protocol = results["protocol"]
    score = results["primary_metric"]["value"]
    uniform, signal, tuned, proposed = results["main_table"]
    no_gate = results["ablation_table"][-1]["Recall"]
    failure = results["failure_analysis"]
    scope = "The benchmark is an offline synthetic proxy with controlled observations and observable quality labels."
    if section == "Abstract":
        text = (
            f"We study evidence selection as a measurable proxy for {topic}. The question is whether "
            "conditioning a signal-fusion rule on observation quality can recover more useful evidence "
            "under a fixed selection budget. We compare uniform selection, primary-signal ranking, and "
            f"fusion over {protocol['trials']} paired trials with budget {protocol['budget']} per trial. "
            f"The selected version obtained mean top-k recall of {score:.3f}, compared with "
            f"{tuned['Recall']:.3f} for tuned fixed fusion. Factor-removal ablations isolate "
            "auxiliary-signal access and quality-dependent weighting within this protocol. "
            f"{scope} The results characterize this proxy task and motivate validation with domain measurements."
        )
    elif section == "Introduction":
        text = (
            f"{topic} motivates a recurring design question: given a bounded budget, which observations "
            "should a procedure retain? The benefit of an additional evidence source depends on its "
            "reliability. With heterogeneous noise, pooling observations may obscure degraded behavior "
            "in a meaningful subset of instances. A controlled proxy lets us vary reliability while "
            "holding the target, candidate set, and budget fixed.\n\n"
            f"{proposal['problem']} We operationalize this question as top-k recovery from "
            "two noisy observations of an unobserved relevance score. The contribution of this run is "
            "a reproducible benchmark with matched comparators, a component ablation, and a recorded "
            "diagnostic iteration. We evaluate the stated hypothesis within the proxy and distinguish "
            "the observed performance from questions of domain transfer."
        )
    elif section == "Related Work":
        reports = []
        for paper in payload["papers"]:
            key = paper["cite_key"]
            summary = re.split(r"(?<=[.!?])\s+", paper["abstract"], maxsplit=1)[0]
            reports.append(f"The abstract of “{paper['title']}” \\cite{{{key}}} states: {summary}")
        source = {"arxiv": "the arXiv search", "file": "the supplied metadata file",
                  "offline_fixture": "the bundled offline reference set"}[proposal["literature_source"]]
        text = (
            f"The bibliography for this run comes from {source}. The following observations are based "
            "on available abstract metadata.\n\n" + "\n\n".join(reports) +
            "\n\nThese sources provide starting points for connecting the proxy to published methods. "
            "A stronger comparison would reproduce applicable published baselines with domain data."
        )
    elif section == "Method":
        text = (
            "Each trial selects a query concept from the topic and assigns a concept to each candidate. "
            "Latent relevance has unit-variance Gaussian variation and an additive 0.75 shift for "
            "candidates whose concept matches the query. The observed primary and auxiliary scores "
            "add independent Gaussian error. "
            "Primary noise has standard deviation 0.8. Auxiliary noise has standard deviation 0.4 in the "
            "clean stratum and 2.8 in the noisy stratum. Each query recurs in both strata and all "
            "methods see the same candidates. The top-k latent items define the retrieval target.\n\n"
            "Fusion ranks candidates by a convex combination of the observed scores. "
            f"The selected implementation uses auxiliary weights {protocol['proposed_auxiliary_weight_clean']:.2f} "
            f"and {protocol['proposed_auxiliary_weight_noisy']:.2f} in the clean and noisy strata, respectively. "
            "The primary-only ablation gives the auxiliary source zero weight. The ungated ablation "
            f"uses the tuned auxiliary weight {protocol['baseline_weight']:.2f} in both strata. Methods select exactly k items per trial. "
            r"Formally, $s_i=(1-w)x_i+wz_i$ for primary observation $x_i$ and auxiliary observation $z_i$. "
            "The algorithm computes the scores, sorts them in descending order, and retains the first k items."
        )
    elif section == "Experiments & Results":
        path_scores = {node["node_id"]: node["primary_metric"]["value"]
                       for node in payload["best_path"] if node["primary_metric"]}
        trajectory = ", ".join(
            f"{stage.replace('_', ' ')} {path_scores[node]:.3f}"
            for stage, node in payload["stage_winners"].items()
        )
        text = (
            f"We ran {protocol['trials']} trials over {protocol['candidates_per_trial']} candidates each, "
            f"keeping k at {protocol['budget']}. The code derives the random stream from a hash of the topic "
            "and reuses it across methods and versions. Recall is the selected fraction of the latent "
            "top-k set. The tables report the mean, its standard error, and stratum-specific means.\n\n"
            f"Uniform selection yielded mean recall of {uniform['Recall']:.3f}. The primary signal achieved "
            f"{signal['Recall']:.3f}, tuned fixed fusion achieved {tuned['Recall']:.3f}, "
            f"and the selected gated method achieved {proposed['Recall']:.3f}. "
            f"In the ablation, a fixed auxiliary weight yielded {no_gate:.3f}. The selected method's noisy "
            f"and clean recalls were {failure['noisy_recall']:.3f} and {failure['clean_recall']:.3f}. "
            f"The stage winners recorded the following recall values during search: {trajectory}. "
            "The result tables and corresponding plots below record the measured comparison."
        )
    elif section == _SECTION_LIMITATION:
        text = (
            "The observed recall estimates describe selection within the simulated candidate process. "
            "The reliability stratum is available to the algorithm by construction. Real systems may "
            "need to infer reliability from sparse observations, or may encounter corruption that "
            "varies across candidates within a trial. The offline references provide background "
            "for the rehearsal and the proxy leaves domain deployment assumptions untested."
        )
    elif section == "Conclusion":
        text = (
            f"We evaluated fixed-budget evidence selection as an exploratory proxy for {topic}. "
            f"The selected version achieved mean top-k recall of {score:.3f}. Matched comparisons and "
            "quality strata identify where auxiliary information helped or degraded recovery. "
            "Estimating reliability from observable signals and evaluating under independently "
            "collected domain conditions would test whether the behavior generalizes."
        )
    else:
        raise ValueError(f"Unknown manuscript section: {section}")
    return {"text": text}


def _write_section_zh(payload):
    proposal, results = payload["idea"], payload["results"]
    topic, section = proposal["topic"], payload["section"]
    protocol = results["protocol"]
    score = results["primary_metric"]["value"]
    uniform, signal, tuned, proposed = results["main_table"]
    no_gate = results["ablation_table"][-1]["Recall"]
    failure = results["failure_analysis"]
    scope = "本文的基准是离线合成代理实验，候选观测与质量标签均可在实验内直接观测。"
    if section == "Abstract":
        text = (
            f"本文研究「{topic}」中的证据选择问题，将其作为衡量智能体上下文组织能力的可测量代理任务。"
            "核心问题是：在固定选择预算下，依据观测质量对主信号与辅助信号进行融合，能否保留更多有效证据。"
            f"我们在 {protocol['trials']} 组配对试验中比较均匀选择、主信号排序与调优后的固定融合，每组预算为 "
            f"{protocol['budget']}。所选方案的平均 top-k 召回率为 {score:.3f}，调优固定融合为 "
            f"{tuned['Recall']:.3f}。消融实验进一步分离辅助信号访问与质量相关权重的作用。"
            f"{scope}上述结果刻画的是该代理任务，并提示需要在真实领域数据上开展进一步验证。")
    elif section == "Introduction":
        text = (
            f"「{topic}」引出一个反复出现的设计问题：在预算有限时，智能体应当保留哪些观测？"
            "额外证据来源的价值取决于其可靠性；当噪声呈现异质性时，简单合并可能掩盖某些子集上的性能退化。"
            "受控代理实验允许我们在保持目标、候选集合与预算不变的同时改变可靠性。"
            f"\n\n{proposal['problem']} 本文将问题操作化为从两个含噪观测中恢复未观测相关性分数的 top-k 选择任务。"
            "本研究的贡献包括可复现的配对基准、匹配的比较方法、组件消融以及可追溯的诊断迭代。"
            "我们在代理范围内检验既定假设，并区分实验观测与领域迁移问题。")
    elif section == "Related Work":
        reports = []
        for paper in payload["papers"]:
            key = paper["cite_key"]
            summary = re.split(r"(?<=[。！？])", paper.get("abstract", ""), maxsplit=1)[0]
            reports.append(f"《{paper['title']}》\\cite{{{key}}} 指出：{summary}")
        text = (
            "本研究的参考文献来自多源学术检索与本地导入书目。以下观察基于可获得的摘要与元数据。\n\n"
            + "\n\n".join(reports)
            + "\n\n上述文献为把代理实验与已发表方法联系起来提供了起点，后续仍需在领域数据上复现适用的公开基线。")
    elif section == "Method":
        text = (
            "每个试验从主题中选取查询概念，并为每个候选分配一个概念。潜在相关性服从单位方差高斯分布，"
            "概念匹配的候选获得 0.75 的加性偏移。主观测与辅助观测分别叠加独立高斯噪声；"
            "主噪声标准差为 0.8，辅助噪声在干净层为 0.4、在高噪层为 2.8。每个查询同时出现在两个噪声层，"
            "所有方法看到相同的候选集合，top-k 潜在相关项构成检索目标。\n\n"
            "融合方法按观测分数的凸组合对候选排序，所选实现分别在干净层与高噪层使用辅助权重 "
            f"{protocol['proposed_auxiliary_weight_clean']:.2f} 与 "
            f"{protocol['proposed_auxiliary_weight_noisy']:.2f}。主信号消融将辅助权重置零，"
            f"无门控消融在两个噪声层统一使用调优权重 {protocol['baseline_weight']:.2f}。"
            "每种方法在每个试验中恰好选择 k 个候选项。形式上，"
            r"$s_i=(1-w)x_i+wz_i$，其中 $x_i$ 为主观测、$z_i$ 为辅助观测。"
            "算法计算分数后按降序排序并保留前 k 项。")
    elif section == "Experiments & Results":
        path_scores = {node["node_id"]: node["primary_metric"]["value"]
                       for node in payload["best_path"] if node["primary_metric"]}
        trajectory = "，".join(
            f"{stage.replace('_', ' ')} {path_scores[node]:.3f}"
            for stage, node in payload["stage_winners"].items()
        )
        text = (
            f"我们在 {protocol['trials']} 组试验上运行，每组包含 {protocol['candidates_per_trial']} 个候选，"
            f"并保持 k 为 {protocol['budget']}。实验代码根据主题哈希生成随机流，并在所有方法与版本间复用。"
            "召回率定义为所选候选中命中潜在 top-k 集合的比例；表中报告均值、标准误以及分层均值。\n\n"
            f"均匀选择的平均召回率为 {uniform['Recall']:.3f}，主信号方法为 {signal['Recall']:.3f}，"
            f"调优固定融合为 {tuned['Recall']:.3f}，所选门控方法为 {proposed['Recall']:.3f}。"
            f"消融实验中，固定辅助权重得到 {no_gate:.3f}；所选方法在高噪与干净层的召回率分别为 "
            f"{failure['noisy_recall']:.3f} 与 {failure['clean_recall']:.3f}。"
            f"搜索过程中各阶段胜出节点的召回率为：{trajectory}。结果表与对应图表记录了实际测量到的比较。")
    elif section == _SECTION_LIMITATION:
        text = (
            "本文观测到的召回率估计描述的是模拟候选过程中的选择行为，可靠性分层在构造上对算法可见。"
            "真实系统可能需要从稀疏观测中推断可靠性，或面对候选内部不一致的噪声。离线文献只能提供背景，"
            "代理实验未检验领域部署假设，仍存在选择偏差与分布外失效风险。")
    elif section == "Conclusion":
        text = (
            f"本文以固定预算证据选择作为「{topic}」的探索性代理，评估了质量感知融合的作用。"
            f"所选方案的平均 top-k 召回率为 {score:.3f}。匹配比较与质量分层刻画了辅助信息产生帮助或退化的条件。"
            "未来可从可观测信号中估计可靠性，并在独立采集的领域条件下验证行为的可迁移性。")
    else:
        raise ValueError(f"Unknown manuscript section: {section}")
    return {"text": text}


def _review(payload):
    if (payload.get("language") or "") == "zh":
        revised = "确证性研究" in payload["paper"]
        return {
            "scores": {"Originality": 2, "Quality": 3 if revised else 2, "Clarity": 3,
                       "Significance": 2, "Overall": 5 if revised else 4, "Confidence": 3},
            "Strengths": ["候选集合匹配，且完整记录了选择路径。"],
            "Weaknesses": [{
                "section": _SECTION_LIMITATION,
                "issue": ("独立验证仍属未来工作。" if revised else
                          "在搜索与评估中复用同一探索样本，可能高估所选方案的分数。"),
                "recommendation": "明确证据范围，并补充独立验证方案。",
            }],
            "Questions": ["能否在不访问合成噪声分层的条件下估计观测质量？"],
            "Decision": "接收" if revised else "弱接收",
        }
    revised = "confirmatory study would fix the gate" in payload["paper"]
    return {
        "scores": {"Originality": 2, "Quality": 3 if revised else 2, "Clarity": 3,
                   "Significance": 2, "Overall": 5 if revised else 4, "Confidence": 3},
        "Strengths": ["Matched candidate sets and a recorded selection path."],
        "Weaknesses": [{
            "section": _SECTION_LIMITATION,
            "issue": ("Independent validation remains future work." if revised else
                      "Reuse of the exploratory sample during selection may inflate the selected score."),
            "recommendation": "State the evidence scope and describe independent validation.",
        }],
        "Questions": ["Can quality be measured without access to synthetic strata?"],
        "Decision": "Borderline reject" if revised else "Reject",
    }


def _revision(payload):
    text = payload["text"]
    language = (payload.get("user_brief") or {}).get("language", "en")
    for finding in payload["findings"]:
        if finding["section"] == _SECTION_LIMITATION:
            if language == "zh":
                text += (
                    "\n\n诊断与优胜方案选择复用了同一批配对试验，因此主指标分数属于探索性估计，"
                    "可能偏向在该样本上选出的版本。确证性研究应在收集独立评估集之前固定门禁与主指标，"
                    "从可观测数据中估计质量，并在多种噪声机制下报告配对不确定性。")
            else:
                text += (
                    "\n\nDiagnosis and champion selection reuse the same paired trials. The primary score "
                    "therefore estimates exploratory performance and may favor the version selected on that sample. "
                    "A confirmatory study would fix the gate and primary metric before collecting an independent "
                    "evaluation set, estimate quality from observable data, and report paired uncertainty under "
                    "multiple corruption regimes."
                )
    return {"text": text}


class OfflineMockLLM:
    """Deterministic backend for rehearsing the workflow without a model API."""

    def __init__(self, run_dir=None, event_bus=None):
        self.log = Path(run_dir) / "llm_calls.jsonl" if run_dir is not None else None
        self.rail_guard = JiuwenRailGuard(run_dir) if self.log is not None else None
        self.root = Path(run_dir) if run_dir is not None else None
        self.bus = event_bus or (EventBus(run_dir) if run_dir is not None else None)

    def complete(self, stage, skill, payload):
        if self.root is not None:
            check_control(self.root, stage)
        if self.bus is not None:
            self.bus.emit("thinking", f"{stage}：离线模拟思考", _payload_digest(payload))
        start = perf_counter()
        status = "failed"
        answer = None
        if self.rail_guard is not None:
            messages = [{"role": "system", "content": skill},
                        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
            audit = self.rail_guard.begin(stage, messages)
        try:
            answer = self._answer(stage, payload)
            status = "ok"
            if self.bus is not None:
                self.bus.emit("action", f"{stage}：模拟完成", _decision_summary(answer))
            return answer
        finally:
            if self.log is not None:
                summary = self.rail_guard.finish(audit, messages, response=answer)
                with self.log.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps({
                        "stage": stage, "mode": "offline", "status": status,
                        "elapsed_sec": perf_counter() - start,
                        "rail_guard": summary,
                    }) + "\n")

    @staticmethod
    def _answer(stage, payload):
        if stage == "topic_breakdown":
            return _breakdown(payload)
        if stage == "literature_review":
            return _literature_review(payload)
        if stage == "method_design":
            return _method(payload)
        if stage == "analysis":
            return _analysis(payload)
        if stage == "search_terms":
            return _queries(payload["topic"])
        if stage == "candidate_ideas":
            return _candidates(payload)
        if stage == "novelty_search":
            return _queries(payload["candidate"]["method_design"])
        if stage == "novelty_reflection":
            return _reflection(payload)
        if stage.startswith("experiment_"):
            return _experiment(payload)
        if stage == "write_section":
            return _write_section(payload)
        if stage.startswith("cold_review"):
            answer = _review(payload)
            if stage == "cold_review_novelty":
                answer["scores"]["Overall"] -= 1
            return answer
        if stage == "meta_review":
            return {"Decision": "Reject" if payload["mean_overall"] < 4.5 else "Borderline reject"}
        if stage == "repair_latex":
            return {"latex": payload["latex"]}
        if stage == "revise_section":
            return _revision(payload)
        raise ValueError(f"Unknown stage: {stage}")
