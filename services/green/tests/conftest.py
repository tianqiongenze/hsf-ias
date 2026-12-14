# -*- coding: utf-8 -*-
"""gh 测试路径引导（对齐 HSF conftest 形态）：挂 gh_common 与本服务 app，防同名 app 串包。"""
import os
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent                    # services/<svc>/tests
_SVC = _HERE.parent                                        # services/<svc>
_ROOT = _SVC.parent.parent                                 # 仓库根
_COMMON = _ROOT / "services" / "common"                    # services/common

for _p in (str(_COMMON), str(_SVC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_OWN_APP = _SVC / "app"
_OTHER_ROOTS = [str(d) for d in (_ROOT / "services").iterdir()
                if d.is_dir() and d.name not in ("common", _SVC.name)]


@pytest.fixture(autouse=True)
def _isolate_app_package():
    """防跨服务同名 app 包串包（多服务同进程收集时）。"""
    yield


@pytest.fixture(autouse=True)
def _repin_service_path():
    """运行时再钉一次：跨服务测试运行时 import app.* 前把本服务根钉回 sys.path 首位，
    并清掉其他服务已缓存的 app 包（pytest_collectstart 只在收集时清理，运行时 import
    仍可能命中其他服务缓存的 app 包——green/iam 串包实测）。"""
    for _p in _OTHER_ROOTS:
        while _p in sys.path:
            sys.path.remove(_p)
        if _p in sys.modules and _p == str(_SVC):
            pass
    for name in [n for n in sys.modules if n == "app" or n.startswith("app.")]:
        f = getattr(sys.modules[name], "__file__", None)
        if f is None or not Path(str(f)).resolve().is_relative_to(_OWN_APP):
            del sys.modules[name]
    while str(_SVC) in sys.path:
        sys.path.remove(str(_SVC))
    sys.path.insert(0, str(_SVC))
    yield
    # 还原由下一个用例的 autouse 再处理


def pytest_collectstart(collector):
    path = getattr(collector, "path", None) or getattr(collector, "fspath", None)
    if path is None or not Path(str(path)).is_relative_to(_HERE):
        return
    for _p in _OTHER_ROOTS:
        while _p in sys.path:
            sys.path.remove(_p)
    while str(_SVC) in sys.path:
        sys.path.remove(str(_SVC))
    sys.path.insert(0, str(_SVC))
    for name in [n for n in sys.modules if n == "app" or n.startswith("app.")]:
        f = getattr(sys.modules[name], "__file__", None)
        if f is None or not Path(str(f)).resolve().is_relative_to(_OWN_APP):
            del sys.modules[name]
