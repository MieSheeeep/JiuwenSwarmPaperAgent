import json
import re
from pathlib import Path
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class OpenAICompatibleLLM:
    def __init__(self, config, run_dir):
        if not config.api_key or not config.model_name:
            raise ValueError("Live mode requires a provider API key and MODEL_NAME")
        self.config = config
        self.log = run_dir / "llm_calls.jsonl"
        self.endpoint = config.api_base_url.rstrip("/") + "/chat/completions"

    def complete(self, stage, skill, payload):
        # Every request has a new two-message context, including the cold review.
        body = {"model": self.config.model_name, "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system",
                              "content": f"Current stage: {stage}\n\n{skill}\nReturn a JSON object."},
                             {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]}
        request = Request(self.endpoint, data=json.dumps(body).encode("utf-8"),
                          headers={"Authorization": f"Bearer {self.config.api_key}",
                                   "Content-Type": "application/json"})
        start = perf_counter()
        event = {"stage": stage, "model": self.config.model_name, "usage": None, "status": "failed"}
        try:
            with urlopen(request, timeout=self.config.timeout) as response:
                data = json.load(response)
            event["usage"] = data.get("usage")
            choice = data["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ValueError(f"Model response was truncated at {stage}")
            answer = json.loads(choice["message"]["content"])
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
            event["elapsed_sec"] = perf_counter() - start
            with self.log.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(event) + "\n")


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


def _proposal(payload):
    topic, papers = payload["topic"], payload["papers"]
    matrix = [{
        "cite_key": paper["cite_key"],
        "method": re.split(r"(?<=[.!?])\s+", paper["abstract"], maxsplit=1)[0],
        "limitation": "The supplied abstract alone does not establish transfer to the proposed proxy protocol.",
    } for paper in papers]
    return {
        "review_matrix": matrix,
        "research_gaps": [
            f"For {topic}, the supplied records do not resolve how reliable versus noisy "
            "auxiliary evidence affects selection under a matched budget in a controlled proxy.",
            "Performance should be checked by reliability stratum to expose failures hidden by pooled means.",
        ],
        "candidate_ideas": [
            {"title": "Quality-aware evidence fusion", "method": "Condition fusion on an observable quality tag.",
             "tradeoff": "Evaluates a precise intervention but assumes the quality tag is available."},
            {"title": "Calibrated budget allocation", "method": "Allocate budget using dispersion estimates.",
             "tradeoff": "Makes resource use explicit but changes budget allocation and calibration together."},
        ],
        "selection_rationale": "Quality-conditioned fusion permits a matched-budget test and a clean gating ablation.",
        "proposal": {
            "title": f"{topic}: An Exploratory Proxy Benchmark",
            "research_question": f"For {topic}, can quality-aware fusion improve fixed-budget evidence selection "
                                 "under a controlled change in auxiliary-signal quality?",
            "hypothesis": "Quality-conditioned fusion increases mean top-k recall relative to fixed fusion.",
            "proposed_method": "Blend a primary signal and an auxiliary signal. Compare fixed weighting "
                               "with an observable-quality gate after diagnosing failures.",
            "baselines": ["Uniform selection", "Primary-signal-only ranking"],
            "ablation_plan": ["Remove the auxiliary signal", "Replace gating with fixed weighting"],
            "metrics": {"primary": {"name": "mean top-k recall", "direction": "max"},
                        "secondary": ["clean-stratum recall", "noisy-stratum recall", "standard error"]},
            "evidence_scope": "Offline rehearsal with deterministic synthetic ranking instances seeded by the topic.",
            "literature_source": payload["source"],
        },
    }


def _experiment_code(topic, version):
    source = _EXPERIMENT_SOURCE.read_text(encoding="utf-8")
    return {"code": source.replace("VERSION = 1", f"VERSION = {version}", 1)
            .replace('TOPIC = ""', f"TOPIC = {topic!r}", 1)}


def _diagnosis(payload):
    failure = payload["results"]["failure_analysis"]
    return {
        "cause": f"Fixed weighting produced recall of {failure['noisy_recall']:.3f} in the noisy "
                 f"stratum and {failure['clean_recall']:.3f} in the clean stratum. The generator "
                 "makes the auxiliary signal less reliable in the noisy stratum.",
        "improvement": "Decrease the auxiliary weight to 0.10 in the noisy stratum and raise it to 0.75 "
                       "in the clean stratum. Leave all trial instances and budgets fixed.",
        "prediction": "Mean top-k recall should improve and the noisy-stratum gap should narrow.",
        "confound": "The reliability flag is available by construction and could be hard to estimate in deployment.",
    }


def _write_section(payload):
    proposal, results = payload["proposal"], payload["results"]
    topic, section = proposal["topic"], payload["section"]
    protocol = results["protocol"]
    score = results["primary_metric"]["value"]
    uniform, signal, proposed = results["main_table"]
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
            f"{signal['Recall']:.3f} for the primary signal alone. Factor-removal ablations isolate "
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
            f"{proposal['research_question']} We operationalize this question as top-k recovery from "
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
            "assigns equal weights to both observations. Methods select exactly k items per trial."
        )
    elif section == "Experiments & Results":
        text = (
            f"We ran {protocol['trials']} trials over {protocol['candidates_per_trial']} candidates each, "
            f"keeping k at {protocol['budget']}. The code derives the random stream from a hash of the topic "
            "and reuses it across methods and versions. Recall is the selected fraction of the latent "
            "top-k set. The tables report the mean, its standard error, and stratum-specific means.\n\n"
            f"Uniform selection yielded mean recall of {uniform['Recall']:.3f}. The primary signal achieved "
            f"{signal['Recall']:.3f}, and the selected fusion method achieved {proposed['Recall']:.3f}. "
            f"In the ablation, a fixed auxiliary weight yielded {no_gate:.3f}. The selected method's noisy "
            f"and clean recalls were {failure['noisy_recall']:.3f} and {failure['clean_recall']:.3f}. "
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
    if "## Discussion & Limitations" not in payload["paper"] or not payload["papers"]:
        raise ValueError("The offline reviewer requires a complete draft and its bibliography")
    return {
        "scores": {"Novelty": 4, "Soundness": 6, "Experimental Rigor": 5, "Clarity": 7},
        "findings": [{
            "section": _SECTION_LIMITATION,
            "issue": "The robustness claims need to account for benchmark reuse during diagnosis and selection.",
            "recommendation": "State that the primary score is exploratory and describe an independent validation.",
        }],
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

    def complete(self, stage, skill, payload):
        start = perf_counter()
        status = "failed"
        try:
            answer = self._answer(stage, payload)
            status = "ok"
            return answer
        finally:
            if self.log is not None:
                with self.log.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps({
                        "stage": stage, "mode": "offline", "status": status,
                        "elapsed_sec": perf_counter() - start,
                    }) + "\n")

    @staticmethod
    def _answer(stage, payload):
        if stage == "search_terms":
            return _queries(payload["topic"])
        if stage == "research":
            return _proposal(payload)
        if stage == "draft_experiment":
            return _experiment_code(payload["proposal"]["topic"], 1)
        if stage == "diagnose_experiment":
            return _diagnosis(payload)
        if stage in {"evolve_experiment", "debug_experiment"}:
            version = 2 if stage == "evolve_experiment" or payload["version"] == "v2" else 1
            return _experiment_code(payload["proposal"]["topic"], version)
        if stage == "write_section":
            return _write_section(payload)
        if stage == "cold_review":
            return _review(payload)
        if stage == "revise_section":
            return _revision(payload)
        raise ValueError(f"Unknown stage: {stage}")
