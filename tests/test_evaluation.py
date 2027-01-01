from evaluation import agent, retrieval


def test_evidence_is_found_despite_pdf_spacing():
    results = [{"text": "nothing"}, {"text": "Less than 1 y ear \n <0.50%>"}]
    assert retrieval.rank_of_evidence(results, "Less than 1 year <0.50%>") == 2
    assert retrieval.rank_of_evidence(results, "missing") is None


def test_summary():
    s = retrieval.summarise([1, 2, None, 5])
    assert (s["hit@1"], s["hit@3"], s["hit@5"]) == (0.25, 0.5, 0.75)
    assert s["MRR"] == (1 + 0.5 + 0.2) / 4


def test_answer_matching():
    assert agent.contains("You get ₹2,47,032.60 at 6.50%", 247032.55)
    assert agent.contains("The rate is 6.50%", 6.5)
    assert not agent.contains("The rate is 6.55%", 6.5)
    assert agent.contains("We don’t have it", ("don't have",))


def test_grading_tools():
    calls = [{"tool": "lookup_rates"}]
    assert agent.grade("6.5", calls, {"lookup_rates"}, [6.5]) == {"tool_ok": True, "answer_ok": True}
    assert not agent.grade("6.5", calls, set(), [6.5])["tool_ok"]


def test_quota_stop_keeps_earlier_answers(monkeypatch, tmp_path):
    monkeypatch.setattr(agent, "RESULTS", tmp_path / "r.json")
    monkeypatch.setattr(agent, "CASES", [("a", set(), lambda: ["x"]), ("b", set(), lambda: ["x"])])

    def ask(question, trace):
        if question == "b":
            raise RuntimeError("quota")
        return "x"

    results = agent.run(ask, {})
    assert list(results) == ["a"]
    agent.run(lambda q, t: "x", results)
    assert list(results) == ["a", "b"]
