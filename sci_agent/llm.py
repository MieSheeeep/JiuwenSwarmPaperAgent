import json
from time import perf_counter
from urllib.request import Request, urlopen


class OpenAICompatibleLLM:
    def __init__(self, config, run_dir):
        if not config.api_key or not config.model_name:
            raise ValueError("Live mode requires API_KEY and MODEL_NAME")
        self.config = config
        self.log = run_dir / "llm_calls.jsonl"
        self.endpoint = config.api_base_url.rstrip("/") + "/chat/completions"

    def complete(self, stage, skill, payload):
        # Every request has a new two-message context, including the cold review.
        body = {"model": self.config.model_name, "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": skill + "\nReturn a JSON object."},
                             {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]}
        request = Request(self.endpoint, data=json.dumps(body).encode("utf-8"),
                          headers={"Authorization": f"Bearer {self.config.api_key}",
                                   "Content-Type": "application/json"})
        start = perf_counter()
        event = {"stage": stage, "usage": None, "status": "failed"}
        try:
            with urlopen(request, timeout=self.config.timeout) as response:
                data = json.load(response)
            event["usage"] = data.get("usage")
            answer = json.loads(data["choices"][0]["message"]["content"])
            if not isinstance(answer, dict):
                raise ValueError("Model response must be a JSON object")
            event["status"] = "ok"
            return answer
        finally:
            event["elapsed_sec"] = perf_counter() - start
            with self.log.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(event) + "\n")


SCRIPT = """import os

import numpy as np
{imports}

with np.load(os.environ["SCI_TRAIN"], allow_pickle=False) as train:
    x_train, y_train = train["x"], train["y"]
with np.load(os.environ["SCI_EVAL"], allow_pickle=False) as evaluation:
    x_eval = evaluation["x"]

model = {model}
model.fit(x_train, y_train)
np.save(os.environ["SCI_PREDICTIONS"], {prediction})
"""

MODELS = (
    ("from sklearn.linear_model import LogisticRegression",
     "LogisticRegression(max_iter=1000)"),
    ("""from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import PolynomialFeatures, StandardScaler""",
     """make_pipeline(StandardScaler(), PolynomialFeatures(degree=3, include_bias=False),
                      LogisticRegression(C=0.05, max_iter=1000))"""),
    ("""from sklearn.ensemble import HistGradientBoostingClassifier, VotingClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler""",
     """VotingClassifier([
    ("hist", HistGradientBoostingClassifier(max_iter=140, random_state=1729)),
    ("mlp", make_pipeline(StandardScaler(), MLPClassifier(
        hidden_layer_sizes=(48, 24), max_iter=500, early_stopping=True, random_state=1729))),
], voting="soft")"""),
)


class DemoScriptedLLM:
    def complete(self, stage, skill, payload):
        if stage == "hypothesis":
            return {
                "observation": "The moons benchmark has curved class geometry and a wide nuisance feature.",
                "hypothesis": "Nonlinear classifiers will reduce errors in the shared horizontal band.",
                "alternative": "Noise around the boundary may dominate errors.",
                "falsifier": "A nonlinear candidate fails to reduce the overlap slice error rate on diag_dev.",
            }
        if stage == "debug":
            if "AttributeError" not in payload["stderr"] or "predictt" not in payload["stderr"]:
                return {"code": payload["code"]}
            return {"code": payload["code"].replace("predictt(", "predict(")}
        if stage in {"draft", "improve"}:
            generation = payload["generation"]
            imports, model = MODELS[generation - 1]
            prediction = "model.predictt(x_eval)" if stage == "draft" else "model.predict(x_eval)"
            return {"code": SCRIPT.format(imports=imports, model=model, prediction=prediction)}
        if stage == "diagnose":
            if payload["generation"] == 1:
                return {
                    "cause": "A straight decision boundary underfits curved geometry. The wide nuisance feature is a competing scale explanation.",
                    "improvement": "Standardize inputs and add regularized cubic interactions.",
                    "prediction": "The overlap_x error rate should fall relative to the linear baseline.",
                    "confound": "Scaling and feature expansion change together, so their effects cannot be attributed individually.",
                }
            return {
                "cause": "The regularized polynomial model leaves residual errors around curved class overlap.",
                "improvement": "Fit a histogram boosting and scaled neural-network soft-voting ensemble.",
                "prediction": "The middle_y and overlap_x error rates should fall relative to the polynomial candidate.",
                "confound": "Model capacity and ensembling change together, and irreducible noise can remain.",
            }
        if stage == "write":
            return {"emphasis": "diagnosis"}
        if stage == "cold_review":
            return {"findings": ["State that the predefined slices overlap and that coupled model changes prevent causal attribution."],
                    "revision": "limitations"}
        if stage == "revise":
            return {"revision": "limitations"}
        raise ValueError(f"Unknown stage: {stage}")
