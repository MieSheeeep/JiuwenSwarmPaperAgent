import pytest

from sci_agent.bfts import STAGES, BestFirstTreeSearch, StageBudget
from sci_agent.ideation import IdeationAgent
from sci_agent.llm import OfflineMockLLM
from sci_agent.skills import Skills
from sci_agent.tree import SolutionTree


def test_progressive_stage_order_and_best_first(tmp_path):
    assert tuple(STAGES) == ("initial_impl", "baseline_tuning",
                            "creative_research", "ablation_and_plotting")
    tree = SolutionTree(tmp_path)
    stage = "baseline_tuning"
    seed = tree.add("initial_impl", "draft")
    search = BestFirstTreeSearch(tree, stage, StageBudget(10, 2, 1), seed)
    assert search.select() == ("draft", seed)
    failed = tree.add(stage, "draft", seed)
    failed.status = "buggy"
    assert search.select() == ("draft", seed)
    first = tree.add(stage, "draft", seed)
    first.status = "ok"
    first.primary_metric = {"direction": "min", "value": 0.5}
    assert search.select() == ("debug", failed)
    repair = tree.add(stage, "debug", failed)
    repair.status = "buggy"
    assert search.select() == ("improve", first)
    improved = tree.add(stage, "improve", first)
    improved.status = "ok"
    improved.primary_metric = {"direction": "min", "value": 0.4}
    assert search.select() == ("improve", improved)
    assert repair.debug_depth == 1


def test_ideation_scores_and_ranks_all_candidates(tmp_path):
    class Rescorer(OfflineMockLLM):
        @staticmethod
        def _answer(stage, payload):
            answer = OfflineMockLLM._answer(stage, payload)
            if stage == "novelty_reflection" and "Rank agreement" in payload["candidate"]["title"]:
                answer["scores"] = dict.fromkeys(answer["scores"], 10)
            return answer

    papers, idea = IdeationAgent(Rescorer(), Skills(tmp_path), tmp_path).run("Context compression")
    assert "Rank agreement" in idea["title"]
    assert len(idea["candidates"]) == 3
    totals = [sum(candidate["scores"].values()) for candidate in idea["candidates"]]
    assert totals == sorted(totals, reverse=True)
    keys = {paper["cite_key"] for paper in papers}
    assert all(set(candidate["cite_keys"]) <= keys for candidate in idea["candidates"])


def test_invalid_budget():
    with pytest.raises(ValueError):
        StageBudget(2, 3)
