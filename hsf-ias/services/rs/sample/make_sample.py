#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合成样本栅格生成器（docs/08 §2.5 冻结交付物；V-2 确定性可复现）。

64×64 栅格、6 个地块像元区（**R-15 重标定 2026-11-14**：land_parcel 实际地块集
L5306000001/0002/0003/0005/0006/0007——集群实测漂移，docs/23 §5.1；bbox 换算与标定记录
见 app/sample.py 模块 docstring 与 docs/22）、NDVI 梯度分布覆盖 §2.3 四级阈值
（0.72 旺长 / 0.50 正常 / 0.30 偏弱 / 0.12 长势差）。
生成逻辑唯一实现点为 services/rs/app/sample.py（_bands：red=base+噪声，
nir 由 NDVI 定义反解，random.Random(20261108) 确定性种子；SCENE_PLANS 同为 app.sample
唯一实现，本脚本仅导入再导出）——本脚本复用之并落 JSON，
供 seed_rs.py 经 POST /scenes 登记或离线检查样本分布。

用法（在仓库根或本目录）：
    python services/rs/sample/make_sample.py [输出目录]     # 缺省写 stdout
    python services/rs/sample/make_sample.py out.json       # 写单文件（两景合并 JSON）
"""
import json
import os
import sys
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))            # services/rs/sample
_RS = os.path.dirname(_HERE)                                 # services/rs
for _p in (os.path.join(_RS),                               # app 包根
           os.path.join(os.path.dirname(_RS), "common")):   # hsf_common（app.sample 传递依赖）
    if _p not in sys.path:
        sys.path.insert(0, _p)

from app.sample import (CELL, FALL_TARGET_PARCELS, H, PARCEL_ORDER,          # noqa: E402,F401
                        SCENE_PLANS, W, ZONES, _bands)


def make(scene_ndvi: dict[str, float]) -> dict:
    """单景 → /scenes 登记请求体（契约同 docs/08 §2.4 端点 1）。"""
    red, nir, _, _ = _bands(scene_ndvi)
    return {"source": "SAMPLE", "bands": {"red": red, "nir": nir},
            "cellSizeM": CELL, "width": W, "height": H}


def main(argv: list[str]) -> int:
    out = {"meta": {"size": [W, H], "cellSizeM": CELL, "zones": ZONES,
                    "parcelOrder": PARCEL_ORDER,
                    "fallTargets": list(FALL_TARGET_PARCELS),
                    "note": "R-15 重标定：NDVI 梯度覆盖 §2.3 四级阈值；第二景对 L5306000003/"
                            "L5306000005 双地块构造非农化预警降幅（R-13 多地块场景）"},
           "scenes": [{"sceneCode": code, "targetNdvi": ndvi_map, "payload": make(ndvi_map)}
                      for code, ndvi_map in SCENE_PLANS]}
    text = json.dumps(out, ensure_ascii=False)
    if argv and argv[0] not in ("-",):
        # 输入边界：path 只接受**本机调用方显式给**的输出路径（离线样例生成工具，非对外服务，
        # 不存在远端可控路径）；resolve 后不再要求它落在仓库内——工具按 CLI 惯例写到调用方
        # 指定的任意本机位置，这一自由是工具契约而非漏洞面。
        path = argv[0]
        out_abs = Path(path).resolve()
        os.makedirs(str(out_abs.parent), exist_ok=True)
        path = str(out_abs)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"make_sample: 两景样本已写入 {path}（{W}x{H}，cell={CELL}m）")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
