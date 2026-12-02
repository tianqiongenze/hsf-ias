# ADR-HSF-031：Sentinel-2 L2A 真实影像与地理参考 ingest

| 项 | 内容 |
|---|---|
| 编号 | ADR-HSF-031 |
| 状态 | Proposed（2026-11-29 新增离线代码原型，测试未运行通过；无授权影像包绝对路径/资产存储/业务坐标基线，禁止部署上线） |
| 提出日 | 2026-11-29 |
| 关联 | docs/08 §1/§2.2/§2.3/§9；docs/02 §13；docs/25 §14；ADR-HSF-001/016/029 |

## 背景

基线时 `services/rs/app/ingest.py::geotiff_bands()` 是 `NotImplementedError`；2026-11-29 后工作区已有一个**未验证**的本地离线 Rasterio helper，不写 `rs_scene`、不走 REST、不持久化资产，也没有真实产品输入/CI 通过证据。当前 `rs_scene.bands` 仍把 synthetic sample 矩阵放 TiDB JSON，正常 API `ndvi.parcel_masks()` 仍使用简化线性映射和包围盒近似。故不能宣称真实 Sentinel CRS、transform、NoData/cloud QA 或地块覆盖验收。当前项目/会话目录未发现 `.tif/.tiff/.jp2/.SAFE` 文件；用户需提供绝对路径/产品元数据。

## Proposed decision

1. 产品候选限定为经权利人/数据负责人批准的 Sentinel-2 L2A `S2MSI2A` 产品；目录搜索和下载采用 CDSE 官方 API/用户账号。任何下载、缓存、公开地图或二次分发必须先确认许可、用途、保留期与署名要求。
2. 每个产品/场景绑定不可变元数据：product UUID/name、provider、L2A processing baseline、acquired/processing time、B04/B08 assets 的 checksum、CRS、affine transform、width/height/resolution、scale/offset/quantification、NoData、cloud/shadow mask、coverage AOI 和许可引用。
3. 原始 band assets 存入经批准的对象存储或隔离 read-only asset volume；TiDB 仅存元数据、asset ID、处理状态和地块级结果，不存高分辨率 tile 矩阵。上传/解包须有大小上限、路径穿越防护、格式白名单、校验和与隔离执行身份。
4. 新 geospatial pipeline 使用真实 CRS transform 与多边形 rasterization（或经评审的等价工具），对齐 B04/B08 网格、应用质量 mask/反射率 scaling、裁剪 HSF AOI；分析使用 WGS84 parcel source，展示时按受控地图坐标转换输出，不把分析 CRS 与前端地图 CRS 混为一谈。
5. 每个 processor/version 可重放；每个场景质量报告包含无效像元/cloud 覆盖、AOI 交叠面积、每 parcel 有效像元数、NDVI 分布与阈值版本。真实等级/预警必须多季节样本回测后由农艺 owner 签核，保留旧阈值版本与回滚。

## 影响 / 备选

- 需要确定对象存储技术、存储配额、备份/保留、CPU/内存预算、区域网络出口、CDSE 账号/令牌 owner 及现场地块坐标质量。
- 保持 HSF 现有 NDVI 与告警契约可向后兼容，但 `rs_scene` metadata、asset reference、process job 状态/错误契约和 NDVI mask 的语义需新版本设计；不能通过一次性“输入适配器替换”绕过存储和几何正确性评审。
- 若审批/离线传输更适合，可采用离线产品包人工导入；不允许通过无许可公共镜像/非合规底图绕过访问控制。
- 本 ADR 不引入 PostGIS/GeoServer；其引入仍需要数据量/空间函数需求、成本与新有状态服务评估并另立 ADR。

## Proposed DoR / DoD

**DoR**：产品包和许可、AOI/地块 CRS/有效性、对象存储/保留策略、metadata 字典、云掩膜和校准责任人、上线预算全部确定。

**DoD**：同一 L2A 包通过校验且 checksum 可复现；B04/B08 同网格/尺度检查通过；投影转换点与独立 GIS reference 对齐；真实 polygon mask 与人工抽样对照；完整 scene→NDVI→parcel stats→alert/E2E；无效包/越界 CRS/云覆盖过高被拒；分位数阈值/误报漏报报告与业务签核；资产备份/恢复、访问审计、保留删除和运营 runbook 验收。

## 验证 / 回退

- 单测构造本地小型 GeoTIFF fixture，覆盖 transform/CRS/NoData/错位网格/坏包；集成测试用获准 test asset；试点真实 tile 由授权业务方确认。
- 回退到已知 synthetic `SAMPLE` 模式只用于 dev/demo；生产 RS 页面明确标注“无真实影像/结果不可用于监管判断”。不删除已归档授权资产，除非保留/删除政策要求并完成审计。
