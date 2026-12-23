"""A successful analyzer status must not mask findings or absent result evidence."""

from copy import deepcopy
import pytest
from scripts.check_codeql_results import check


def clean():
    return {
        "version": "2.1.0",
        "runs": [
            {
                "tool": {"driver": {"name": "CodeQL"}},
                "results": [],
                "invocations": [{"executionSuccessful": True}],
            }
        ],
    }


def test_clean_results_are_explicit():
    assert check(clean()) == 1


@pytest.mark.parametrize(
    "mutation", ["finding", "missing_results", "no_runs", "failed_invocation", "wrong_tool"]
)
def test_findings_and_missing_or_failed_analysis_refuse_clean_claim(mutation):
    document = deepcopy(clean())
    run = document["runs"][0]
    if mutation == "finding":
        run["results"] = [
            {"ruleId": "py/polynomial-redos", "message": {"text": "Synthetic finding"}}
        ]
    elif mutation == "missing_results":
        del run["results"]
    elif mutation == "no_runs":
        document["runs"] = []
    elif mutation == "failed_invocation":
        run["invocations"][0]["executionSuccessful"] = False
    else:
        run["tool"]["driver"]["name"] = "Unrelated"
    with pytest.raises(ValueError):
        check(document)
