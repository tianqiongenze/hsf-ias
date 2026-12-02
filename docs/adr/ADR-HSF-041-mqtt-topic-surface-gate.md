# ADR-HSF-041：MQTT 主题面是第三张契约面——文档、代码模板、broker 授权必须三方对齐

| 字段 | 值 |
|---|---|
| 状态 | **Proposed**（2026-11-30 第十四轮登记，待平台 owner 认可；未部署，未做真机联调） |
| 日期 | 2026-11-30 |
| 关联 | `docs/28` **G-17**（第三半边由本 ADR 闭合，剩余见"未覆盖"）、新增 **AB-28**、新增 **G-20**；`docs/07` §2.1.1；`docs/25` §17.17；`docs/27` §6 第九件与 CTR-12；ADR-HSF-018（分账号最小 ACL）、ADR-HSF-029（伞形边界）、ADR-HSF-030（下行恒关）、ADR-HSF-039（REST 面同构规则）、ADR-HSF-040（空面必红与参数纪律） |

## 背景

`docs/28` G-17 把"契约面是否被机器核对过"拆成三半：GraphQL SDL（第七轮闭合）、REST 端点（第十二轮
闭合）、**MQTT 主题面**（本轮前一直开放）。开放的那半年里，主题的正确性只存在于两份人写的东西之间：
`docs/07` §2.1 的主题表和 `hsf-ias/k8s/30-mqtt.yaml` 的 mosquitto 授权块，加上代码里三个 `TOPIC_*` 常量。

第十四轮开始取证时（`hsf-ias/logs/mqtt_surface.txt`、`mqtt_surface2.txt`）就撞到两类问题：

1. **文档与授权不一致**：`docs/28` TB-3 行把上行通道写成 `hsf/data/#`（该通道从未存在，broker ACL 不放开），而代码模板、ACL、其余全部文档用的都是 `hsf/sensor/…`；`hsf/data` 作为路径前缀只出现在 `services/rs/app/rehearsal.py:9` 的服务器磁盘路径
   `/opt/hsf/data/sentinel2`。这是一条对外承诺了、但 broker 根本不放行的通道。
2. **同形串不是同一种东西**：`hsf/…` 形状的串在文档里同时是文件路径（`hsf/docs/04`）、镜像名
   （`hsf/iot:2.0.6`）、用户名简写（`hsf/hsf-sim/hsf-iot/S530600114213810`，实为 `cut -d: -f1 passwd` 的
   并列写法）和真主题。天真正则的命中率约 1/3，直接把这种"命中"当契约核对结果是假绿。

## 决策

1. **新增离线门禁 `hsf-ias/scripts/mqtt_topic_check.py`**，与 `rest_contract_check.py` 同构、同样只读：
   不 import 服务、不连 broker、不发报文、不写仓库内文件。三面各自实读——代码面走 AST（名字含 `TOPIC`
   的字符串常量，值为斜杠路径才算主题模板），授权面走 `k8s/30-mqtt.yaml` 的 `acl` 块
   （`topic|pattern` + `read|write|readwrite`，注释行不算），文档面走 `README.md` + `docs/*.md` +
   `docs/adr/*.md` + `hsf-ias/services/*/README.md`。
2. **主题匹配用 MQTT 语义而非字符串相等**：`+` 匹配一层，`#` 匹配本层及以深；`{x}`/`<x>`/`%u`/`...`
   一律规范成单层通配。因此文档写 `hsf/sensor/S530600114213810/soil_moisture`、代码写
   `hsf/sensor/{device_code}/{metric}`、ACL 写 `hsf/sensor/#` 三者互相命中，参数名不参与比较。
3. **同形串按正向规则排除，不写文件名黑名单**：① 去掉首段后能在仓库里逐级解析到真实目录/文件的串是
   文件路径；② 末段带源码/文档后缀的是文件路径；③ 只有两段的串是命名空间词而非模板，只计入命名空间
   证据。被排除项计数打印为 `dropped`，排除规则若过严导致零命中，由 `E_MQTT_BLIND_DOCS` 兜住——
   与 ADR-HSF-040「空面必红」同一口径。
4. **命名空间与例外的唯一来源是 `hsf-ias/contracts/mqtt_surface.json`**（人工登记）：`sensor` 为
   `acl: open`，`cmd` 与 `alert` 为 `acl: closed`（仅预留命名），台账一条 `kind: not-a-topic` 收
   `docs/08:267` 的用户名简写。三面出现未声明的第二段命名空间即 `E_MQTT_NS_UNDECLARED`；声明了却三面
   皆无证据即 `E_MQTT_NS_DEAD`；`ref` 在文档里查不到即 `E_MQTT_LEDGER_REF`；台账条目已无必要
   （主题已落地或文档已不提）即 `E_MQTT_LEDGER_UNUSED`。
5. **授权面单独判定，安全语义优先于文档语义**：`acl: open` 命名空间下的代码模板必须被某条 ACL 行按
   方向覆盖（订阅类常量要 `read`，发布类要 `write`/`readwrite`）否则 `E_MQTT_ACL_UNMATCHED`；
   ACL 行在代码与文档里都匹配不到东西则 `E_MQTT_ACL_STALE`；**声明 `acl: closed` 的命名空间一旦出现
   可匹配的 read/write 行则 `E_MQTT_ACL_OPEN_CONTRADICTION`**——这条专门盯 `hsf/cmd`：ADR-HSF-030 是
   Proposed、`ACTUATION_ACCEPTED=False`，任何"文档没改但清单放开写权限"的变更必须让 CI 变红。
6. **影子层不得被读成已上线**：`acl: closed` 命名空间的主题在每个文档行出现时，同一行必须带关闭标记
   （预留/不实现/不放开/恒关/冻结/Proposed/`ACTUATION_ACCEPTED`…），否则 `E_MQTT_CLOSED_CLAIM`。
   本轮据此在 `docs/25:682` 与 `docs/28:97` 的主题名旁补上了"ACL 恒关不放开/下行 ACL 不放开"字样，
   并把 `docs/28` TB-3 的 `hsf/data/#`（该通道不存在，ACL 不放开）改为 `hsf/sensor/#`——改文档以符合清单事实，不是放宽规则。
7. **点分领域事件名不冒充 MQTT 主题**：不冒充 MQTT 主题**：`services/project/app/domain.py:38` 的 `hsf.project.created` 写进
   `hsf_biz.domain_event.topic` 列（`repo.py:238`），属 `docs/03` §4.7 事件字典，不是 broker 路径。门禁把
   三面分成 `topics` / `events` / `ns_roots` 分开统计，并有一条夹具用例锁住归类（元组前缀常量
   `TOPIC_PREFIX = ("hsf","sensor")` 只作命名空间证据，不当模板）。
8. **门禁自己也要被门禁**：`selftest` 的夹具仓库带非空断言——合成仓库的 ACL 与契约若因路径写歪而读不到，
   29 条用例会"在同一个错误前提上一齐变绿"，故夹具自身空面即红（本轮真实发生过：`joinpath(*REL, …)`
   把字符串 `"hsf-ias"` 拆成单字符目录，契约与 ACL 全部没建出来，十六条用例一起假绿）。
9. **发布面即命令面**（ADR-HSF-040 决策 3 延伸）：`doc_surface.py` 自动发现 `scripts/*.py`，新工具落进
   `scripts/` 就要求 `check` / `selftest` 两种调用在文档或 CI 里可抄；本轮已并入 `ci.sh contract` 段并在
   `docs/07` §2.1.1 写出调用式。

## 验证

| 项 | 命令 | 期望 | 现场 |
|---|---|---|---|
| 夹具 | `python hsf-ias/scripts/mqtt_topic_check.py selftest` | PASS 且 cases 非空 | `hsf-ias/logs/mqtt_selftest_r7.txt`（修夹具前为 `cases=26 violations=12`，见 `mqtt_selftest_r1.txt`） |
| 真仓库 | `python hsf-ias/scripts/mqtt_topic_check.py check .` | OK 三面非空 | `hsf-ias/logs/mqtt_check_r6.txt` |
| 首个红（发现真实漂移） | 同上，登记台账前 | exit=1 | `hsf-ias/logs/mqtt_check_r2.txt`（10 条，含 `hsf/data/#` 假通道）（该通道从未存在，broker ACL 不放开） |
| 空根必红 | `... check hsf-ias/logs/emptybox` | exit=1 三条 BLIND | `hsf-ias/logs/mqtt_blind.txt` |
| 多余参数必红 | `... check . /tmp/extra` | exit=2 打印 USAGE | `hsf-ias/logs/mqtt_argred.txt` |
| 全量门禁 | `bash hsf-ias/scripts/ci.sh all` | 全段 exit=0 | `hsf-ias/logs/ci_r14_*.txt` |

## 未覆盖

- **真机语义未验**：本门禁只读静态源码与清单，不连 broker。`pattern readwrite hsf/sensor/%u/#` 的 `%u`
  展开、`hsf-sim` 是否真的写不进 `hsf/cmd/…`，仍只有 `docs/08` §4 的历史实测记录，属需要维护窗口的
  外部输入（G-20 记此限）。
- **`hsf/cmd` 转开放不是本门禁能批准的**：即便将来 ACL 加了 `hsf/cmd` 行，也必须先有 ADR-HSF-030 转
  Accepted（HAZOP、现场 owner、急停/override 责任），否则本门禁会以 `E_MQTT_ACL_OPEN_CONTRADICTION` 红掉。
- **点分事件名字典未机检**：`docs/03` §4.7 的 `hsf.*` 事件名与消费方是否一致，仍是 G-17 之外的独立面，
  本轮只保证不被误当 MQTT 主题统计。
- **网关 supergraph 组合**仍是 G-17 的最后一半（需线上网关或本地 compose，非离线可闭）。
- 门禁不校验 QoS/retain 口径，也不校验 payload schema（`docs/07` §2.2 冻结 JSON 仍靠人工与单测）。
