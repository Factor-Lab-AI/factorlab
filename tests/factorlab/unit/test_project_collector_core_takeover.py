"""Use only static collector preview with synthetic inputs."""

from test_project_collector_core_independent_schema import CODE, SPEC

from factorlab.production.collectors import CollectorError, preview_collector


def preview(prefix):
    try:
        preview_collector(SPEC, prefix + "\n" + CODE)
    except CollectorError as error:
        return str(error)
    return "accepted"


def test_query_equals():
    examples = [
        "# https://example.invalid/?api_key==SYNTHETIC_ONLY",
        "# ?page=1&token==SYNTHETIC_ONLY",
        "# ?access_token==SYNTHETIC_ONLY",
        '# ?page=1;password==SYNTHETIC_ONLY',
        '"https://example.invalid/?token==SYNTHETIC_ONLY"',
    ]
    assert [preview(note) for note in examples] == ["INVALID_SCRIPT"] * len(examples)


def test_comparisons_and_references():
    examples = [
        "# API_KEY==None",
        "# token == None means no next page",
        "# More pages? token==None means stop",
        "# ?page=1 API_KEY==None",
        "# ?api_key={API_KEY}&token={cursor}",
        '# token=os.environ["TOKEN"]',
    ]
    assert [preview(note) for note in examples] == ["accepted"] * len(examples)


def test_token_notes():
    notes = ["# if not token: break", "# Pagination token: next page cursor"]
    assert [preview(note) for note in notes] == ["accepted", "accepted"]


def test_credential_fields():
    fields = [
        "token: SYNTHETIC_ONLY",
        "access_token: SYNTHETIC_ONLY",
        "api_key: SYNTHETIC_ONLY",
        "Authorization: Bearer SYNTHETIC_ONLY",
        "header X-Auth-Token: SYNTHETIC_ONLY",
        "page: 2; TOKEN: SYNTHETIC_ONLY",
        "page: 2, token: SYNTHETIC_ONLY",
        "Pagination token: next page cursor; secret: SYNTHETIC_ONLY",
        'token: os.getenv("TOKEN", "SYNTHETIC_ONLY")',
        'token: os.getenv("TOKEN"); password: SYNTHETIC_ONLY',
    ]
    assert [preview("# " + field) for field in fields] == ["INVALID_SCRIPT"] * len(fields)


def test_field_references():
    notes = ['# token: os.getenv("TOKEN")', '# access_token: os.environ["TOKEN"]']
    assert [preview(note) for note in notes] == ["accepted", "accepted"]
