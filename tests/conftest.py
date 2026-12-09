"""Pytest fixtures and configuration for looloomi-ai tests."""

import sys
import os
from pathlib import Path

# Add project root to path (parent of src/)
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
# ⚠️ `src/` 必须排在仓库根**前面**(11-16):仓库根下有一个运行时产物目录 `data/`
# (cash_sleeve 的 csv),它是 namespace package —— `import data` 一旦先撞上它,`data` 就被
# 解析成 `<repo>/data`,路由里那种 `from data.market.data_layer import ...` 再也找不到
# `data.market`(namespace package 先到先得,之后改 sys.path 也救不回来)。
# 单独跑一份测试是绿的、全量收集时炸,就是顺序问题:某个测试直接 import 了路由,那时
# `src/` 还不在 sys.path 上。
sys.path.insert(0, str(PROJECT_ROOT / "src"))

# S-903(11-23):带着 GIT_DIR / GIT_WORK_TREE 跑测试 ⇒ 测试里在临时目录起的 git 全打在真仓库上
# (那天在本地 main 上落了一个 99 个文件的提交)。进程一开始就删掉这些变量,并说出来。
from tests._git_env import scrub_git_env  # noqa: E402

_scrubbed = scrub_git_env()
if _scrubbed:
    print(f"⚠ tests/conftest.py:删掉了会把 git 指到别处的环境变量 {_scrubbed}(S-903)", file=sys.stderr)

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _no_live_market_snapshot(request, monkeypatch):
    """S-908(11-23):带着库凭证跑预检的那台机器上,`market_snapshot.latest()` 读到的是**线上真实的快照**。
    测「CoinGecko 失败 → CMC 兜底」的测试于是拿到线上的数、不是自己的假回包 —— 表里还没有行的时候是绿的,
    第一批行落表(14:56 UTC)之后预检红在 `test_cmc_provider`(15:11)。沙盒里没有凭证,所以看不见。
    测试不读生产:默认把它关掉;测它本身的那一份(`tests/test_market_snapshot.py`)自己接假读,不走这里。"""
    if request.module.__name__.rsplit(".", 1)[-1] == "test_market_snapshot":
        yield
        return
    import src.data.market.market_snapshot as _ms

    async def _none(*a, **k):
        return None

    async def _no_closes(*a, **k):
        return {}

    monkeypatch.setattr(_ms, "latest", _none)
    # S-909:正式 CIS 的第二层读收盘批次(`close_batches`)—— 同一个道理,测试里默认读到「没有」;
    # 要测第二层的(`tests/test_cis_snapshot_layer.py`)自己把批次递进去。
    monkeypatch.setattr(_ms, "close_batches", _no_closes)
    yield


@pytest.fixture(autouse=True)
def _no_live_database(request, monkeypatch):
    """S-987(12-09):带着库凭证的机器上,十来个测试读到的是**线上真实的表** —— `portfolio_targets_daily`、`live_account_daily`、
    `allocation_nav_daily`、`feature_matrix_daily`、`joint_forecast_daily`、`ohlcv_daily`(都是测试没接假的那条读路径);两个情景用例
    每轮对生产台账发 758 次写请求。S-908 当时只关了 `market_snapshot` 一个函数;这里关在所有读写共用的那一层:
    测试里 `store._supabase_request_with_retry` 默认立刻回 None(和断路器打开时一样,每个调用方本来就把 None 当「没有数据」)。
    要用真库的测试登记在 `tests.ONLINE_BY_DESIGN`;要测这一层本身的,自己把它换掉(后换的覆盖这里)。
    没 import 过 store 的测试不为此去 import 它(那一类碰不到库;真碰到了还有 tests/__init__.py 的闸)。"""
    import sys as _sys

    from tests import ONLINE_BY_DESIGN
    _store = _sys.modules.get("src.api.store")
    if _store is None or request.node.nodeid in ONLINE_BY_DESIGN:
        yield
        return

    async def _no_data(method, url, **kwargs):
        return None

    monkeypatch.setattr(_store, "_supabase_request_with_retry", _no_data)
    yield


@pytest.fixture
def client():
    """Create a test client for the FastAPI app."""
    # Import main after path setup
    from src.api.main import app
    return TestClient(app)


@pytest.fixture
def internal_token():
    """Internal token for protected endpoints."""
    return os.environ.get("INTERNAL_TOKEN", "test-internal-token")
