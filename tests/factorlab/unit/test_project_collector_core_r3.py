"""Offline preview only. Never invoke the proposed collector."""
from test_project_collector_core_independent_schema import CODE, SPEC
from factorlab.production.collectors.schema import CollectorError, preview_collector


def review(comment):
    try:
        preview_collector(SPEC, "# " + comment + "\n" + CODE)
    except CollectorError as error:
        return str(error)
    return "accepted"


def test_bearer():
    declarations = ["Authorization: Bearer SYNTHETIC_ONLY", "authorization : bEaReR\tSYNTHETIC_ONLY",
                    "BEARER SYNTHETIC_ONLY"]
    assert [review(text) for text in declarations] == ["INVALID_SCRIPT"] * len(declarations)


def test_colon():
    declarations = ["api_key: SYNTHETIC_ONLY", "X-Api-Key\t :\tSYNTHETIC_ONLY",
                    "PASSWORD : 'SYNTHETIC_ONLY'", "secret:SYNTHETIC_ONLY",
                    "access_token : SYNTHETIC_ONLY", "API_KEY=SYNTHETIC_ONLY"]
    assert [review(text) for text in declarations] == ["INVALID_SCRIPT"] * len(declarations)


def test_comparison():
    notes = ["token == None means no next page", "API_KEY==None", "token_count=5",
             "Read the API key from the environment", "password != None"]
    assert [review(text) for text in notes] == ["accepted"] * len(notes)


def test_environment():
    references = ['token=os.environ["TOKEN"]', 'token = os.getenv("TOKEN")',
                  "api_key = os.environ.get('API_KEY')", 'token = os.getenv( "TOKEN" )  # optional']
    bad = ['token = os.getenv("TOKEN", "SYNTHETIC_ONLY")',
           "token=os.environ.get('TOKEN', 'SYNTHETIC_ONLY')",
           'token=os.environ["TOKEN"]; password=SYNTHETIC_ONLY',
           'api_key: SYNTHETIC_ONLY; token=os.getenv("TOKEN")',
           'token = os.getenv("TOKEN") or "SYNTHETIC_ONLY"']
    assert ([review(s) for s in references], [review(s) for s in bad]) == (
        ["accepted"] * len(references), ["INVALID_SCRIPT"] * len(bad))


def test_defaultvalue():
    notes = ['os.getenv("TOKEN", "SYNTHETIC_ONLY")', "os.environ.get('API_KEY', 'SYNTHETIC_ONLY')"]
    assert [review(s) for s in notes] == ["INVALID_SCRIPT"] * len(notes)


def test_scope():
    # A query value may start with "=". Only source comparisons are exempt.
    spec = dict(SPEC, description="https://example.invalid/?api_key==SYNTHETIC_ONLY")
    try:
        preview_collector(spec, CODE)
    except CollectorError as error:
        result = str(error)
    else:
        result = "accepted"
    assert result == "INVALID_SPEC"
