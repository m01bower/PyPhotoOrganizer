"""Item 8c: the filter sentences use plain words, never "Date Score", "reliable" folders or "status keyword"."""
from core.filters._photos import describe_rule


def _rule(kind, **extra):
    return {"type": "rule", "kind": kind, "negate": False, **extra}


def test_date_score_reads_how_sure_the_date_is():
    text = describe_rule(_rule("date_score", number_ranges=[{"min": 90, "max": None}]))
    assert "Date Score" not in text
    assert text.startswith("how sure the date is: ")


def test_folder_reliability_reads_in_plain_words():
    text = describe_rule(_rule("folder_reliability", number_ranges=[{"min": 90, "max": None}]))
    assert "reliab" not in text
    assert "name matches its photos" in text


def test_status_keyword_names_the_old_apps_tag():
    text = describe_rule(_rule("status_keyword", words=["To Be Indexed"]))
    assert "status keyword" not in text
    assert "old app's status tag" in text
