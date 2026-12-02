from app import fallback


def test_cheapest_short_prompt_uses_nemotron():
    assert fallback.recommend("cheapest", "Say hi")["modelId"] == fallback.NEMOTRON


def test_balanced_coding_prompt_uses_largest_model():
    rec = fallback.recommend("balanced", "Why does this python function throw an error?")
    assert rec["modelId"] == fallback.DEEPSEEK
    assert rec["category"] == "coding"


def test_best_quality_always_uses_deepseek():
    assert fallback.recommend("best_quality", "x" * 5000)["modelId"] == fallback.DEEPSEEK


def test_alternatives_exclude_the_choice():
    rec = fallback.recommend("fastest", "Hello")
    assert rec["modelId"] not in rec["alternatives"]
    assert len(rec["alternatives"]) == 2


def test_every_rule_model_is_in_the_catalog():
    import json
    import pathlib

    catalog = json.loads((pathlib.Path(__file__).parents[2] / "infra" / "catalog.json").read_text())
    slugs = {m["SK"].removeprefix("MODEL#") for m in catalog}
    for models in fallback.RULES.values():
        assert set(models) <= slugs
