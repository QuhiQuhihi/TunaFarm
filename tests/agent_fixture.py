"""Public comparison rendered before a synthetic FINOS Agent question."""

from tuna_farm.research_agent import DisplayedComparison

DASHBOARD = "6c168129-e66c-4903-959f-5aedbc7cb9bb"


def displayed(params):
    guard = DisplayedComparison(DASHBOARD)
    guard.record(params, 1500, 1600)
    return guard
