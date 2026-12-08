import pytest

from familiar_eval.suites import build_generated


@pytest.fixture(scope="session")
def suite(tmp_path_factory):
    return build_generated(tmp_path_factory.mktemp("tb") / "testbed", seed=1)
