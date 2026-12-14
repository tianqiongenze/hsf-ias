"""R-29 ET0 模块单测：FAO-56 PM 数值校验（FAO-56 手册例 18 参考值）、stub 确定性、
M_net 语义（max 不叠加/不亏水为 0/off 模式等价 v1.0）、来源分级与新鲜度门禁（原则 5）。
http 模式的出站取数在测试里换成假实现（守卫本身由 services/common/tests/test_outbound.py 承重）；
末尾另有一条用真实守卫证明：主机指向环回地址时 et0 fail-closed 且不回退合成气象。"""
import ast
import datetime as dt
import pathlib
import urllib.parse

import pytest

from app import decision, et0


def _payload(**over):
    body = {"t_max": 24, "t_min": 12, "rh_mean": 65, "u2": 1.8, "rs": 18.0,
            "observed_on": dt.date.today().isoformat()}
    for key, value in over.items():
        if value is None:
            body.pop(key, None)
        else:
            body[key] = value
    return body


def _ok_response():
    return _payload()


def _http_mode(monkeypatch):
    monkeypatch.setenv("WEATHER_MODE", "http")
    monkeypatch.setenv("WEATHER_URL", "https://weather.example.test/daily")
    monkeypatch.setenv("WEATHER_LAT", "25.04")
    monkeypatch.setenv("WEATHER_LON", "101.54")
    monkeypatch.delenv("WEATHER_MAX_AGE_HOURS", raising=False)
    et0._WEATHER_CACHE.clear()


def _fake_payload(monkeypatch, over):
    monkeypatch.setattr(et0.outbound, "get_json",
                        lambda url, headers, timeout: _payload(**over))


def test_pm_fao56_reference_value():
    """FAO-56 手册例 18（第 74 页，星号标注例）：Tmax=21.5/Tmin=12.3/RHmean=64/
    u2=10m 2.078→2m 换算后 1.9/RS=22.86（n=9.25）/纬度 50.84°/海拔 100m/7 月 6 日
    → ETo≈3.9 mm/day。换算：u2 = 2.078×4.87/ln(67.8×10−5.42)≈1.90。"""
    u2 = 2.078 * 4.87 / 4.92   # FAO-56 式 47 数值代入
    et0_val = et0.et0_penman_monteith(21.5, 12.3, 64, round(u2, 2), 22.86,
                                      50.84, 100, 187)
    assert 3.6 <= et0_val <= 4.2   # 手册给 3.9；实现按日尺度 G=0 标准链路，允许 ±0.3 容差


def test_et0_nonnegative_and_clamped():
    assert et0.et0_penman_monteith(30, 20, 30, 3.0, 30.0, 25.0, 1800, 200) > 0
    assert et0.et0_penman_monteith(5, -5, 90, 0.5, 2.0, 50.0, 100, 15) >= 0


def test_stub_weather_deterministic():
    d = dt.date(2026, 7, 1)
    w1, w2 = et0.stub_daily_weather(d), et0.stub_daily_weather(d)
    assert w1 == w2 and w1["doy"] == 182
    assert 5 <= w1["t_min"] < w1["t_mean" if "t_mean" in w1 else "t_max"]


def test_mnet_equals_msoil_when_et0_zero():
    """off 模式/ET0=0 → M_net≡M_soil（行为与 v1.0 逐字节等价——验收口径不漂移）。"""
    params = {"depth": 0.3, "gamma": 1.4, "fc": 55}
    m_soil = decision.per_mu_m3(38, params)
    assert et0.per_mu_m3_net(38, params, et0_mm=0.0) == m_soil == round(
        667 * 0.3 * 1.4 * (55 - 38) / 100, 1)


def test_mnet_max_not_summed():
    """ET0 项>0 → M_net < M_soil（取差不叠加）；土壤不亏水 → 0。"""
    params = {"depth": 0.3, "gamma": 1.4, "fc": 55}
    m_soil = decision.per_mu_m3(38, params)
    m_net = et0.per_mu_m3_net(38, params, et0_mm=5.0, kc=1.0, cover_days=7)
    assert 0 <= m_net < m_soil                                  # 作物需水修正生效
    assert et0.per_mu_m3_net(56, params, et0_mm=5.0) == 0.0     # 超田间持水 → 不灌溉


def test_weather_mode_records_source_class(monkeypatch):
    """原则 5（真实与合成严格隔离）：每个 ET₀ 值必须自带来源类别，读取即可判定。"""
    monkeypatch.setenv("WEATHER_MODE", "off")
    off = et0.daily_et0()
    assert off["et0_mm"] == 0.0 and off["source"] == "off" and off["data_class"] == "NONE"
    monkeypatch.setenv("WEATHER_MODE", "stub")
    stub = et0.daily_et0()
    assert stub["et0_mm"] > 0 and stub["source"] == "stub"
    assert stub["data_class"] == "SYNTHETIC"


def test_advice_et0_refuses_synthetic_weather(monkeypatch):
    """合成气象不得进入灌溉决策链路：stub 模式下建议用 ET₀ 项恒为 0（等价冻结公式）。"""
    monkeypatch.setenv("WEATHER_MODE", "stub")
    assert et0.daily_et0()["et0_mm"] > 0            # 开发/单测仍可显式取合成值
    assert et0.advice_et0_mm() == 0.0               # 决策链路取不到
    assert et0.per_mu_m3_net(38, {"depth": 0.3, "gamma": 1.4, "fc": 55}) == \
        decision.per_mu_m3(38, {"depth": 0.3, "gamma": 1.4, "fc": 55})


def test_advice_et0_accepts_real_source(monkeypatch):
    monkeypatch.setenv("WEATHER_MODE", "http")
    monkeypatch.setenv("WEATHER_URL", "https://weather.example.test/daily")
    monkeypatch.setenv("WEATHER_LAT", "25.04")
    monkeypatch.setenv("WEATHER_LON", "101.54")
    et0._WEATHER_CACHE.clear()
    monkeypatch.setattr(et0.outbound, "get_json",
                        lambda url, headers, timeout: _ok_response())
    assert et0.advice_et0_mm() > 0


def test_http_weather_adapter_uses_https_and_canonical_payload(monkeypatch):
    calls = []
    monkeypatch.setenv("WEATHER_URL", "https://weather.example.test/daily?k=1")
    monkeypatch.setenv("WEATHER_TOKEN", "test-token")
    monkeypatch.setenv("WEATHER_LAT", "25.04")
    monkeypatch.setenv("WEATHER_LON", "101.54")
    monkeypatch.setenv("WEATHER_MODE", "http")
    et0._WEATHER_CACHE.clear()
    monkeypatch.setattr(et0.outbound, "get_json",
                        lambda url, headers, timeout: (calls.append((url, headers, timeout))
                                                       or _payload()))
    rec = et0.daily_et0()
    assert rec["et0_mm"] > 0 and len(calls) == 1
    assert rec["data_class"] == "REAL" and rec["source"] == "http"
    url, headers, timeout = calls[0]
    assert url.startswith("https://weather.example.test/daily?k=1&")     # 已有查询串用 & 续接
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert query["lat"] == ["25.04"] and query["lon"] == ["101.54"]
    assert query["date"] == [dt.date.today().isoformat()]
    assert headers == {"Authorization": "Bearer test-token"}
    assert timeout == 5.0
    assert et0.daily_et0()["et0_mm"] == rec["et0_mm"] and len(calls) == 1  # bounded local cache


def test_http_weather_refuses_loopback_host_without_touching_network(monkeypatch):
    """真实守卫在 et0 调用路径上生效：WEATHER_URL 指向环回地址 → 出站前即拒，fail-closed，
    既不发出请求也不回退合成气象（ADR-HSF-047，docs/28 G-02 代码半边）。"""
    monkeypatch.setenv("WEATHER_MODE", "http")
    monkeypatch.setenv("WEATHER_URL", "https://127.0.0.1/daily")
    monkeypatch.setenv("WEATHER_LAT", "25.04")
    monkeypatch.setenv("WEATHER_LON", "101.54")
    et0._WEATHER_CACHE.clear()
    with pytest.raises(RuntimeError, match="approved weather source request/contract failed"):
        et0.daily_et0()
    with pytest.raises(RuntimeError):
        et0.daily_et0()               # 缓存里没有上一次失败的残留


def test_http_weather_guard_rejection_is_not_cached(monkeypatch):
    monkeypatch.setenv("WEATHER_MODE", "http")
    monkeypatch.setenv("WEATHER_URL", "https://weather.example.test/daily")
    monkeypatch.setenv("WEATHER_LAT", "25.04")
    monkeypatch.setenv("WEATHER_LON", "101.54")
    et0._WEATHER_CACHE.clear()
    monkeypatch.setattr(et0.outbound, "get_json",
                        lambda url, headers, timeout: (_ for _ in ()).throw(
                            et0.outbound.OutboundError("outbound response status 302")))
    with pytest.raises(RuntimeError, match="failed"):
        et0.daily_et0()
    assert et0._WEATHER_CACHE == {}  # 被拒的响应不进本地缓存


def test_http_weather_refuses_http_url(monkeypatch):
    monkeypatch.setenv("WEATHER_MODE", "http")
    monkeypatch.setenv("WEATHER_URL", "http://weather.example.test/daily")
    with pytest.raises(RuntimeError, match="HTTPS"):
        et0.daily_et0()


def test_http_weather_does_not_fallback_to_stub(monkeypatch):
    """未授权/不可用时只能失败关闭，绝不允许悄悄退回合成气象。"""
    monkeypatch.setenv("WEATHER_MODE", "http")
    monkeypatch.delenv("WEATHER_URL", raising=False)
    with pytest.raises(RuntimeError, match="HTTPS"):
        et0.daily_et0()


def test_http_weather_requires_observation_date(monkeypatch):
    """无观测日期的响应无法证明新鲜度 → 拒绝（不得当作当日观测）。"""
    _http_mode(monkeypatch)
    _fake_payload(monkeypatch, {"observed_on": None})
    with pytest.raises(RuntimeError, match="observed_on"):
        et0.daily_et0()


def test_http_weather_rejects_other_day(monkeypatch):
    """观测日期与请求日期不符（陈旧或未来）→ 拒绝。"""
    _http_mode(monkeypatch)
    _fake_payload(monkeypatch, {"observed_on": "2020-01-01"})
    with pytest.raises(RuntimeError, match="not the requested day"):
        et0.daily_et0()


def test_http_weather_rejects_stale_generated_at(monkeypatch):
    """generated_at 超出 WEATHER_MAX_AGE_HOURS → 判为陈旧数据并拒绝。"""
    _http_mode(monkeypatch)
    monkeypatch.setenv("WEATHER_MAX_AGE_HOURS", "6")
    stale = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=7)).isoformat()
    _fake_payload(monkeypatch, {"generated_at": stale})
    with pytest.raises(RuntimeError, match="stale"):
        et0.daily_et0()


def test_http_weather_accepts_fresh_generated_at(monkeypatch):
    _http_mode(monkeypatch)
    fresh = dt.datetime.now(dt.timezone.utc).isoformat()
    _fake_payload(monkeypatch, {"generated_at": fresh})
    assert et0.daily_et0()["data_class"] == "REAL"


def test_http_weather_bad_latitude_is_diagnosable(monkeypatch):
    """配置错误必须给出可诊断的失败，而不是裸 ValueError：lat 解析归适配层单点负责。"""
    _http_mode(monkeypatch)
    monkeypatch.setenv("WEATHER_LAT", "not-a-number")
    with pytest.raises(RuntimeError, match="WEATHER_LAT"):
        et0.daily_et0()


def test_live_write_path_never_calls_weather_layer():
    """AST 证明：灌溉建议落库链路（repo.py）当前不引用气象层——真实源接入前，
    写路径不得引入外部 HTTP 依赖（R-23 阈值窗口与 R-29 DoR 未关闭）。"""
    src = pathlib.Path(et0.__file__).with_name("repo.py").read_text(encoding="utf-8")
    names = set()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ImportFrom) and node.module == "et0":
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    offenders = {"daily_et0", "advice_et0_mm", "http_daily_weather", "per_mu_m3_net",
                 "stub_daily_weather", "et0_penman_monteith", "weather_mode"}
    assert names & offenders == set(), names & offenders
