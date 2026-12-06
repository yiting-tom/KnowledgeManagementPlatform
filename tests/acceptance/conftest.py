import importlib
import os

import pytest

UNSET = ("未設定 KMP_DRIVER。請以 KMP_DRIVER=<module>:<factory> 指定受測系統的 driver；"
         "驗證測試框架本身可用 KMP_DRIVER=tests.acceptance.fake:make")


class _Unset:
    def __getattr__(self, name):
        pytest.fail(UNSET, pytrace=False)


@pytest.fixture(scope="session")
def system():
    """受測系統的 driver（tests/acceptance/driver.py 的 Driver）。"""
    spec = os.environ.get("KMP_DRIVER")
    if not spec:
        return _Unset()
    module, _, factory = spec.partition(":")
    return getattr(importlib.import_module(module), factory)()
