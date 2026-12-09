import base64
import hashlib
import json
import re
from pathlib import Path
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .jiuwen_bridge import JiuwenRailGuard


class BudgetExceededError(RuntimeError):
    """Raised when a live LLM call would exceed the configured budget."""


class OpenAICompatibleLLM:
    def __init__(self, config, run_dir):
        if not config.api_key or not config.model_name:
            raise ValueError("Live mode requires a provider API key and MODEL_NAME")
        self.config = config
        self.log = run_dir / "llm_calls.jsonl"
        self.rail_guard = JiuwenRailGuard(run_dir)
        self.endpoint = config.api_base_url.rstrip("/") + "/chat/completions"
        self.spent_calls = 0
        self.spent_tokens = 0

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

    def complete(self, stage, skill, payload):
        return self._complete(stage, skill, json.dumps(payload, ensure_ascii=False),
                              self.config.model_name, self.endpoint, self.config.api_key)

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

    def _complete(self, stage, skill, content, model, endpoint, api_key):
        # Reject the call before doing any network work once a budget is exhausted.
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
        request = None
        data = None
        try:
            request = Request(endpoint, data=json.dumps(body).encode("utf-8"),
                              headers={"Authorization": f"Bearer {api_key}",
                                       "Content-Type": "application/json"})
            self.rail_guard.verify(audit.summary, json.loads(request.data)["messages"])
            with urlopen(request, timeout=self.config.timeout) as response:
                data = json.load(response)
            event["usage"] = data.get("usage")
            self._record_usage(event["usage"])
            choice = data["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ValueError(f"Model response was truncated at {stage}")
            answer = _parse_json_object(choice["message"]["content"])
            if not isinstance(answer, dict):
                raise ValueError("Model response must be a JSON object")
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
                sent = json.loads(request.data)["messages"] if request is not None else body["messages"]
                self.rail_guard.finish(audit, sent, event["usage"], data)
            except Exception:
                event["status"] = "failed"
                raise
            finally:
                event["rail_guard"] = audit.summary
                event["elapsed_sec"] = perf_counter() - start
                with self.log.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(event) + "\n")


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
    words = re.findall(r"[^\W_]+", topic.casefold())
    keywords = [word for word in words if word not in _STOPWORDS]
    chunks = [" ".join(keywords[i:i + 2]) for i in range(0, min(len(keywords), 6), 2)]
    if not chunks:
        chunks = ["scientific methodology"]
    groups = list(dict.fromkeys(chunk[:120] for chunk in chunks))
    if len(groups) < 2:
        groups.append(keywords[0] if len(keywords) == 2 else f"{groups[0]}, benchmark")
    return {"queries": groups[:3]}


def _breakdown(payload):
    topic = payload["topic"]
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
    terms = [term for term in re.findall(r"[a-z][a-z0-9_-]{3,}", payload["topic"].casefold())]
    reviews = []
    for paper in payload["papers"]:
        haystack = (paper.get("title", "") + " " + paper.get("abstract", "")).casefold()
        hits = sum(1 for term in terms if term in haystack)
        relevance = 4 if hits >= 3 else 3 if hits >= 1 else 2
        reviews.append({
            "cite_key": paper["cite_key"], "relevance": relevance,
            "use": "compare" if hits >= 1 else "context",
            "limitation": "Abstract-only metadata; full text not audited offline.",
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
    papers = payload["papers"][:2]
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
            clean = parent["proposed_auxiliary_weight_clean"]
            noisy = parent["proposed_auxiliary_weight_noisy"]
            weights = (round(min(1.0, clean + 0.05), 4), round(max(0.01, noisy - 0.01), 4))
        else:
            weights = ((0.65, 0.15), (0.8, 0.06))[step % 2]
    else:
        if action == "improve":
            return {"action": "stop_stage"}
        weights = (parent["proposed_auxiliary_weight_clean"], parent["proposed_auxiliary_weight_noisy"])
    source = _EXPERIMENT_SOURCE.read_text(encoding="utf-8")
    for original, replacement in (
        ('TOPIC = ""', f"TOPIC = {topic!r}"),
        ("STAGE = 'initial_impl'", f"STAGE = {stage!r}"),
        ("WEIGHTS = (0.50, 0.50)", f"WEIGHTS = {weights!r}"),
        ("BASELINE_WEIGHT = 0.50", f"BASELINE_WEIGHT = {fixed!r}"),
    ):
        source = source.replace(original, replacement, 1)
    return {"code": source, "rationale": f"{action.capitalize()} with clean/noisy weights {weights}."}


def _write_section(payload):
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


def _review(payload):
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
    for finding in payload["findings"]:
        if finding["section"] == _SECTION_LIMITATION:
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

    def __init__(self, run_dir=None):
        self.log = Path(run_dir) / "llm_calls.jsonl" if run_dir is not None else None
        self.rail_guard = JiuwenRailGuard(run_dir) if self.log is not None else None

    def complete(self, stage, skill, payload):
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
            return {"Decision": "Reject" if payload["mean_overall"] < 5 else "Borderline reject"}
        if stage == "repair_latex":
            return {"latex": payload["latex"]}
        if stage == "revise_section":
            return _revision(payload)
        raise ValueError(f"Unknown stage: {stage}")
