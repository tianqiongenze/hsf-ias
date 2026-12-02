"""FAO-56 Penman-Monteith 参照腾发量 ET₀ 与净灌溉需水（R-29，docs/24 §4 R-29 approach）。

docs/08 §触发条件项"外部气象数据源落地后启动"的落地形态：
  ① ET₀ = FAO-56 PM 标准公式（纯 CPU，numpy 不必需——标量运算，V-1 红线不触）；
  ② 气象源 = WEATHER_MODE 三档：off（缺省，保持冻结公式）、stub（开发/测试用确定性合成气象）、
     http（经授权的真实源，HTTPS WEATHER_URL + WEATHER_LAT/LON + 可选 WEATHER_TOKEN，canonical FAO 字段契约）；
  ③ 净灌溉需水：M_net = max(M_soil − Kc×ET₀×覆盖天数折算, 0)——冻结公式（07 号 §4.3
     M=667×h×γ×(θfc−θnow)/100）为土壤亏水基线，ET₀ 项为作物需水修正，二者取大不叠加，
     避免双重计数；Kc 按生育期简化三档（初期/中期/末期）。
无真实气象源时生产缺省为 off（M_net≡M_soil，与 v1.0 公式一致）；stub 只用于开发/测试，
输出恒带 data_class=SYNTHETIC，且 **永不进入灌溉决策链路**：advice_et0_mm() 只接受经许可
HTTPS 源（data_class=REAL），其余返回 0 退回冻结公式（docs/02 §13.2 原则 5 的可执行形态）。
http 模式还要求响应携带观测日期（observed_on/date 等于请求日）与可选 generated_at 新鲜度上限
（WEATHER_MAX_AGE_HOURS，缺省 48h）；请求或校验失败时不回退合成数据。
"""
import datetime as dt
import json
import math
import os
import threading
import time
import urllib.parse
import urllib.request

# Kc 三档（FAO-56 表 17 简化；作物缺省=粮饲通用，village/parcel 级可后补）
KC_STAGES = {"initial": 0.5, "mid": 1.0, "late": 0.7}

DEFAULTS = {
    "albedo": 0.23,          # FAO-56 缺省反照率
    "kc": KC_STAGES["mid"],
    "cover_days": 7,         # ET₀ 项折算天数（灌水周期）
}


def weather_mode() -> str:
    """WEATHER_MODE：off（安全缺省）/stub（开发测试）/http（已授权真实源）。"""
    return os.environ.get("WEATHER_MODE", "off").strip().lower()


def et0_penman_monteith(t_max_c: float, t_min_c: float, rh_mean_pct: float,
                        u2_ms: float, rs_mj_m2_day: float, lat_deg: float,
                        altitude_m: float, doy: int) -> float:
    """FAO-56 PM 日参照腾发量 ET₀（mm/day）。

    参数：日最高/最低温（℃）、平均相对湿度（%）、2m 风速（m/s）、太阳辐射
    （MJ/m²/day）、纬度（度）、海拔（m）、年积日。
    ETo = [0.408Δ(Rn−G) + γ(900/(T+273))u₂(eₛ−eₐ)] / [Δ+γ(1+0.34u₂)]，G=0（日尺度）。
    返回 mm/day，保留 2 位（负值截 0）。"""
    lat = math.radians(lat_deg)
    # ① 日地外辐射 Ra（FAO-56 式 21）
    dr = 1 + 0.033 * math.cos(2 * math.pi * doy / 365)
    delta = 0.409 * math.sin(2 * math.pi * doy / 365 - 1.39)
    ws = math.acos(max(-1.0, min(1.0, -math.tan(lat) * math.tan(delta))))
    ra = (24 * 60 / math.pi) * 0.0820 * dr * (
        ws * math.sin(lat) * math.sin(delta) +
        math.cos(lat) * math.cos(delta) * math.sin(ws))
    # ② 晴空辐射 Rso（式 37）与净长波 Rnl（式 39）
    rso = (0.75 + 2e-5 * altitude_m) * ra
    t_mean = (t_max_c + t_min_c) / 2
    es_tmax = 0.6108 * math.exp(17.27 * t_max_c / (t_max_c + 237.3))
    es_tmin = 0.6108 * math.exp(17.27 * t_min_c / (t_min_c + 237.3))
    es = (es_tmax + es_tmin) / 2
    ea = es * max(rh_mean_pct, 1.0) / 100.0
    sigma = 4.903e-9                                   # MJ K⁻⁴ m⁻² day⁻¹
    rnl = (sigma * ((t_max_c + 273.16) ** 4 + (t_min_c + 273.16) ** 4) / 2 *
           (0.34 - 0.14 * math.sqrt(max(ea, 0.0))) *
           (1.35 * min(rs_mj_m2_day / max(rso, 1e-6), 1.0) - 0.35))
    rn = (1 - DEFAULTS["albedo"]) * rs_mj_m2_day - rnl
    # ③ 风速 10m→2m 修正若需（调用方给 2m；此处按 FAO-56 式 47 防御性换算职责在调用方）
    # ④ 参数
    slope = 4098 * (0.6108 * math.exp(17.27 * t_mean / (t_mean + 237.3))) / ((t_mean + 237.3) ** 2)
    pressure = 101.3 * ((293 - 0.0065 * altitude_m) / 293) ** 5.26
    gamma = 0.000665 * pressure
    et0 = (0.408 * slope * rn + gamma * (900 / (t_mean + 273)) * u2_ms * (es - ea)) / \
          (slope + gamma * (1 + 0.34 * u2_ms))
    return round(max(et0, 0.0), 2)


def stub_daily_weather(day: dt.date | None = None) -> dict:
    """确定性合成日气象（stub 模式，V-2 同款契约先行）：按日积日的正弦年循环——
    同一天输入恒同输出（验收可复现）；不访问外网。输出恒定携带
    ``data_class=SYNTHETIC``，任何读取方都能判定它不是观测数据（docs/02 §13.2 原则 5）。"""
    day = day or dt.date.today()
    doy = day.timetuple().tm_yday
    # 年内温度循环：模拟北纬 25°（楚雄 530600）亚热带季风
    t_mean = 17 + 8 * math.sin(2 * math.pi * (doy - 105) / 365)
    t_max, t_min = t_mean + 6, t_mean - 6
    rh = 65 + 15 * math.sin(2 * math.pi * (doy - 200) / 365)      # 雨季偏湿
    rs = 22 * max(0.3, 0.55 + 0.35 * math.sin(2 * math.pi * (doy - 80) / 365))  # MJ/m²/day
    return {"t_max": round(t_max, 1), "t_min": round(t_min, 1),
            "rh_mean": round(max(rh, 20), 1), "u2": round(1.5 + 0.5 * math.sin(doy), 1),
            "rs": round(rs, 1), "doy": doy, "observed_on": day.isoformat(),
            "source": "stub", "data_class": "SYNTHETIC"}


_WEATHER_CACHE_TTL = 3600
_WEATHER_CACHE: dict[tuple[str, str], tuple[float, dict]] = {}
_WEATHER_CACHE_LOCK = threading.Lock()
DEFAULT_MAX_AGE_HOURS = 48.0


def max_age_hours() -> float:
    """WEATHER_MAX_AGE_HOURS：响应生成时刻距今的可接受上限（缺省 48h）。"""
    raw = os.environ.get("WEATHER_MAX_AGE_HOURS", "").strip()
    try:
        hours = float(raw) if raw else DEFAULT_MAX_AGE_HOURS
    except ValueError:
        raise RuntimeError("WEATHER_MAX_AGE_HOURS must be a number") from None
    if hours <= 0:
        raise RuntimeError("WEATHER_MAX_AGE_HOURS must be positive")
    return hours


def http_daily_weather(lat_deg: float, lon_deg: float | None = None,
                       day: dt.date | None = None) -> dict:
    """Fetch a provider-mapped daily weather record over HTTPS.

    The configured adapter endpoint must return canonical FAO inputs:
    t_max (C), t_min (C), rh_mean (%), u2 (m/s at 2m), rs (MJ/m2/day),
    ``observed_on`` (the observation date, or ``date``), and optionally doy and
    ``generated_at`` (ISO-8601). WEATHER_URL/WEATHER_TOKEN come from runtime secrets/config;
    no provider credential is embedded in code. Provider onboarding must map its
    licensed response into this contract before enabling WEATHER_MODE=http.
    Missing or mismatched observation dates and over-aged records are rejected
    (docs/06 WP-3 DoD: 来源/单位/freshness/quality checks).
    """
    url = os.environ.get("WEATHER_URL", "").strip()
    if not url.lower().startswith("https://"):
        raise RuntimeError("WEATHER_MODE=http requires an approved HTTPS WEATHER_URL")
    try:
        lat_deg = float(os.environ.get("WEATHER_LAT", lat_deg))
        lon_deg = float(os.environ["WEATHER_LON"] if lon_deg is None else lon_deg)
    except (KeyError, TypeError, ValueError):
        raise RuntimeError("WEATHER_MODE=http requires configured WEATHER_LAT and WEATHER_LON") from None
    if not (-90 <= lat_deg <= 90 and -180 <= lon_deg <= 180):
        raise RuntimeError("weather source coordinates are out of range")
    day = day or dt.date.today()
    key = (f"{lat_deg:.4f},{lon_deg:.4f}", day.isoformat())
    now = time.monotonic()
    with _WEATHER_CACHE_LOCK:
        cached = _WEATHER_CACHE.get(key)
        if cached and now - cached[0] < _WEATHER_CACHE_TTL:
            return dict(cached[1])

    token = os.environ.get("WEATHER_TOKEN", "").strip()
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        # 出站边界：url 只来自 WEATHER_URL 环境变量（部署期注入的**已授权**天气源，ADR-HSF-030/046
        # 门禁口径），查询参数经 urlencode 转义；失败即 RuntimeError fail-closed，不静默回退。
        query = urllib.parse.urlencode({"lat": lat_deg, "lon": lon_deg, "date": day.isoformat()})
        separator = "&" if urllib.parse.urlsplit(url).query else "?"
        request = urllib.request.Request(f"{url}{separator}{query}", headers=headers, method="GET")
        with urllib.request.urlopen(request, timeout=5.0) as response:
            raw = json.loads(response.read().decode("utf-8"))
        fields = ("t_max", "t_min", "rh_mean", "u2", "rs")
        weather = {name: float(raw[name]) for name in fields}
        weather["doy"] = int(raw.get("doy", day.timetuple().tm_yday))
    except Exception as e:
        raise RuntimeError(f"approved weather source request/contract failed: {type(e).__name__}") from e

    if (not all(math.isfinite(weather[k]) for k in fields)
            or weather["t_max"] < weather["t_min"]
            or not 0 <= weather["rh_mean"] <= 100
            or not 0 <= weather["u2"] <= 75
            or not 0 <= weather["rs"] <= 60
            or not 1 <= weather["doy"] <= 366):
        raise RuntimeError("weather source returned out-of-range FAO inputs")
    # freshness：观测日期必须可证明且等于请求日期；generated_at 存在则再卡上限
    observed_on = str(raw.get("observed_on") or raw.get("date") or "").strip()[:10]
    if not observed_on:
        raise RuntimeError("weather source must report observed_on/date (freshness unverifiable)")
    if observed_on != day.isoformat():
        raise RuntimeError(f"weather source {observed_on} is not the requested day {day.isoformat()}")
    generated_at = str(raw.get("generated_at") or "").strip()
    if generated_at:
        try:
            stamp = dt.datetime.fromisoformat(generated_at)
        except ValueError:
            raise RuntimeError("weather source generated_at is not ISO-8601") from None
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=dt.timezone.utc)
        limit = max_age_hours()
        age_h = (dt.datetime.now(dt.timezone.utc) - stamp).total_seconds() / 3600
        if age_h > limit:
            raise RuntimeError(f"weather source record is stale: {age_h:.1f}h > {limit:.1f}h")
    weather["observed_on"] = observed_on
    weather["lat"] = lat_deg              # 解析+校验单点在此，调用方不再重复读 env
    weather["source"] = "http"
    weather["data_class"] = "REAL"
    with _WEATHER_CACHE_LOCK:
        _WEATHER_CACHE[key] = (now, weather)
    return dict(weather)


def daily_et0(lat_deg: float = 25.04, altitude_m: float = 1780,
              day: dt.date | None = None) -> dict:
    """当日 ET₀ 及来源凭证 ``{et0_mm, source, data_class, observed_on}``。

    data_class 取 NONE（off，未启用气象）/SYNTHETIC（stub 合成，仅供开发与单测）/
    REAL（经许可 HTTPS 源且通过新鲜度与范围校验）。live 运行不得在授权源不可用时
    静默替换为合成值：请求或字段校验失败即抛出，让上层失败关闭。"""
    mode = weather_mode()
    if mode == "off":
        return {"et0_mm": 0.0, "source": "off", "data_class": "NONE", "observed_on": None}
    day = day or dt.date.today()
    if mode == "stub":
        w = stub_daily_weather(day)
    elif mode == "http":
        w = http_daily_weather(lat_deg, day=day)
    else:
        raise RuntimeError(f"unsupported WEATHER_MODE: {mode}")
    return {"et0_mm": et0_penman_monteith(w["t_max"], w["t_min"], w["rh_mean"], w["u2"],
                                          w["rs"], w.get("lat", lat_deg), altitude_m, w["doy"]),
            "source": w["source"], "data_class": w["data_class"],
            "observed_on": w["observed_on"]}


def advice_et0_mm(lat_deg: float = 25.04, altitude_m: float = 1780,
                  day: dt.date | None = None) -> float:
    """灌溉决策链路的唯一 ET₀ 入口：只有经许可真实源（REAL）才参与修正。

    NONE/SYNTHETIC 一律返回 0，使 M_net 退回 docs/07 §4.3 冻结的土壤水量公式——
    合成气象永不出现在给农户的建议量里（原则 5 的可执行形态）。"""
    record = daily_et0(lat_deg, altitude_m, day)
    return record["et0_mm"] if record["data_class"] == "REAL" else 0.0


def per_mu_m3_net(theta_now: float, params: dict, et0_mm: float | None = None,
                  kc: float | None = None, cover_days: int | None = None) -> float:
    """净灌溉需水 M_net（m³/亩）= max(M_soil − 10×Kc×ET₀×cover_days/面积折算… , 0)。

    量纲对齐：M_soil（07 号 §4.3 冻结公式，m³/亩）；作物需水项 = Kc×ET₀(mm/day)×
    cover_days×667/1000（mm→m³/亩：1mm×1亩=0.667m³）。取 max 不叠加（双重计数防御）。
    et0=None → 按决策链路入口 advice_et0_mm() 现算（合成/未授权源恒为 0）；
    M_soil≤0（土壤不亏水）→ 0（不灌溉）。"""
    et0_mm = advice_et0_mm() if et0_mm is None else et0_mm
    kc = kc or params.get("kc", DEFAULTS["kc"])
    days = cover_days or DEFAULTS["cover_days"]
    from .decision import per_mu_m3   # 延迟导入（decision 为冻结公式唯一实现方）
    m_soil = per_mu_m3(theta_now, params)
    crop_mm = kc * et0_mm * days                      # 作物需水（mm/周期）
    crop_m3_mu = crop_mm * 0.667                      # mm→m³/亩
    return round(max(m_soil - crop_m3_mu, 0.0), 1) if m_soil > 0 else 0.0
