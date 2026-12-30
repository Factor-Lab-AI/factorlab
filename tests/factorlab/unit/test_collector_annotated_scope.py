"""Static preview only. Never execute the supplied snippets."""
from test_collector_sibling_scope import BAD, SPEC, api, observe


def normalize_with(statement):
    return BAD.replace("def normalize(raw):\n    return Ratio(raw)",
                       f"def normalize(raw):\n    {statement}\n    return raw")


def test_evaluated_assignment_targets():
    targets = [
        "Ratio[0]: int = raw", "Ratio.value: int = raw", "raw[Ratio]: int = 1",
        "raw[Ratio.start:]: int = raw", "Ratio.value: int", "raw[Ratio]: int",
    ]
    accepted = [stmt for stmt in targets
                if observe(api.preview_collector, SPEC, normalize_with(stmt)) != "INVALID_SCRIPT"]
    assert not accepted, accepted


def test_bound_targets_and_annotations():
    valid = [
        normalize_with("Ratio: int = raw"),
        normalize_with("raw[0]: Ratio = 1"),
        normalize_with("raw.value: Ratio = 1"),
        normalize_with("Ratio[0]: int = raw").replace("normalize(raw)", "normalize(raw, Ratio)"),
        normalize_with("Ratio = raw; Ratio.value: int = 1"),
        normalize_with("from fractions import Fraction as Ratio; raw[Ratio]: int = 1"),
        normalize_with("Ratio: int"),
    ]
    assert all(isinstance(observe(api.preview_collector, SPEC, code), dict) for code in valid)


def test_annotation_alone_does_not_bind_a_global():
    invalid = [
        "Ratio: int\n" + BAD,
        "Ratio: int\n" + normalize_with("raw[Ratio]: int = 1"),
        "Ratio: int\n" + BAD.replace("def normalize(raw):", "def normalize(raw):\n    global Ratio"),
    ]
    results = [observe(api.preview_collector, SPEC, code) for code in invalid]
    assert results == ["INVALID_SCRIPT"] * len(invalid), [type(result).__name__ for result in results]


def test_real_bindings_survive_module_annotations():
    valid = [
        "Ratio: int = 1\n" + BAD,
        "Ratio: int\nRatio = backup = 1\n" + BAD,
        "Ratio = 1\nRatio: int\n" + BAD,
        "Ratio: int\nfrom fractions import Fraction as Ratio\n" + BAD,
        "import fractions as Ratio\nRatio: object\n" + normalize_with("raw[Ratio.Fraction]: int = 1"),
        "Ratio: object\ndef Ratio(value): return value\n" + BAD,
        "Ratio: int\ndef install():\n    global Ratio\n    Ratio = 1\n" + BAD,
        "Ratio: int\n" + BAD.replace("normalize(raw)", "normalize(raw, Ratio)"),
        "Ratio: int\n" + BAD.replace("    from fractions", "    global Ratio\n    from fractions"),
        "int: object\n" + BAD.replace("Ratio", "int"),
        "Ratio: int\n" + normalize_with("local: Ratio"),
        "Ratio: int\n" + normalize_with("def nested(Ratio): return lambda: Ratio"),
    ]
    assert all(isinstance(observe(api.preview_collector, SPEC, code), dict) for code in valid)
