"""Keep `homemaker-evolve`'s configuration from leaking between tests.

`evolve.main` configures the search by writing module globals in `driver` and
`operators` and `HOMEMAKER_*` environment variables. That is right for the
subprocess it is written for and wrong in a test session, where a later test
inherits whatever an earlier one configured. The leak went unnoticed while every
CLI default equalled its library default. It showed when §39.277 made the cut
bridge and the `pieces` guard the CLI's defaults: an operator test written for the
retype bridge passed alone and failed after any test that ran `evolve.main`.
"""
import os

import pytest

from homemaker_layout import driver, operators

_GLOBALS = [
    (operators, "CORE_UNDIVIDE_REPAIRED"),
    (operators, "BRIDGE_OUTSIDE_COST"),
    (operators, "BRIDGE_CUT"),
    (driver, "GUARD_CONNECTION"),
    (driver, "GUARD_DOUBLE_LOADED"),
    (driver, "SEED_SOLVER"),
    (driver, "LABEL_WRITEBACK"),
    (driver, "AIM_UNDIVIDE"),
    (operators, "ADJACENCY_AS_SCORED"),
]


# Taken once, at import, before any test or fixture has run `evolve.main`: a
# per-test snapshot would capture what a module-scoped fixture had already
# configured (test_move_log's does), and restore the leak rather than undo it.
_PRISTINE_ENV = {k: v for k, v in os.environ.items() if k.startswith("HOMEMAKER_")}
_PRISTINE = [(m, name, getattr(m, name)) for m, name in _GLOBALS if hasattr(m, name)]


def _restore():
    for k in [k for k in os.environ if k.startswith("HOMEMAKER_")]:
        if k not in _PRISTINE_ENV:
            del os.environ[k]
    os.environ.update(_PRISTINE_ENV)
    for m, name, value in _PRISTINE:
        setattr(m, name, value)


@pytest.fixture(autouse=True)
def _restore_search_configuration():
    _restore()
    yield
    _restore()
