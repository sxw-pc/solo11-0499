# 共塔实装、垂直作业与结构责任簿

离线记录一座训练塔的设施、登塔班组与运营方责任。需要 Python 3.11+ 和自带 SQLite。样例中的人员代号、塔段、风况、容量和扭矩全为虚构，判定只用于软件演示。

## 运行

```sh
python3 -B -m unittest
python3 -B -m towerops --help
python3 -B -m towerops mount receipt --help
work=$(mktemp -d)
python3 -B -m towerops demo --db "$work/demo.sqlite"
python3 -B -m towerops init --db "$work/tower.sqlite" --fixture fixtures/joint.json
python3 -B -m towerops mount status --db "$work/tower.sqlite"
```

`fixtures/mount.json` 可从申请走到换件及拆离。`fixtures/crew.json` 可独立办理勘察、冲突拒绝、停工和撤离。`fixtures/structure.json` 提供两代已验装的训练设备，可直接跑缺陷、复验、签收和撤证。`fixtures/joint.json` 从空实装、空人员账开始，所有上游业务状态由命令生成。`demo` 接收一个新库路径，输出 `steps`，其中包括预期失败。重复演示请用另一个新库路径。

## 写入与查询约定

每类写操作使用 `python3 -B -m towerops 模块 动作 --db 路径 --input JSON文件`。文件中的顶层对象包含 `id`（全库命令幂等键）、`actor`（合成操作者代号）、`at`（实际发生时间）。下面各表给出叠加在这三个公共字段上的完整动作 JSON。声明 `revision` 的字段取关联对象在查询中的整数 `revision`，新对象的版本通常就是创建结果的 `seq`。对同一对象后续结清或停工后，应重新读取版本。

返回 `ok`、`reason`、`evidence`，提交过的决定另有 `seq`、`accepted`、`command`。成功退出 `0`，输入解析或类型错误退出 `2`，领域决定拒绝退出 `3`，SQLite 故障或短时锁竞争退出 `4`。失败复验和隔离回执被作为事实保存。相同命令 ID 和规范化内容返回原结果，冲突内容返回 `ID_CONFLICT`。基础设施失败可以原样重试。

```sh
python3 -B -m towerops mount status --db "$work/tower.sqlite" --id r1
python3 -B -m towerops crew status --db "$work/demo.sqlite"
python3 -B -m towerops structure status --db "$work/demo.sqlite" --id proof-one
python3 -B -m towerops structure status --db "$work/demo.sqlite" --as-known-at 2031-02-03T23:10:00Z
python3 -B -m towerops structure status --db "$work/demo.sqlite" --as-known-seq 24
```

历史查询按服务已知时序截取账簿。`--as-known-at` 包含等于截止时间的全部提交，`--as-known-seq` 可精确截取同一时刻的提交前缀，两者可并用。`objects` 为实体当前版本，`decisions` 保存原请求及决定，`occupancy` 给出容量、计算证据和逐队救援及隔离引用。历史状态从事务内追加的实体事实重算，写入事务读取同事务维护的当前投影。SQLite 架构版本通过 `PRAGMA user_version` 保存。

## 合成单位和时钟

`area` 是整数合成迎风面积，`weight` 是整数合成线缆重量，支架的 `cable_percent` 用整数百分比把重量分配到承载组，分配后整数总量必须守恒。承载组 `[weight, wind]` 分别约束合成重量和合成迎风作用，迎风作用是面积乘方位风档系数。限值含等号。扭矩读数用合成整数单位，档中每个连接点有闭区间。

输入使用带时区 ISO 8601，服务归一为 UTC。资格、许可及风况采用 `[from, until)`。fixture 的 `clock` 锚定服务逻辑时钟，新提交的接受时间是上一接受时间与本命令 `at` 的较晚者。同刻用单调 `seq` 决定已知先后。迟到现场回执保留原发生时间，结合开工证据入账，并用接收时已知结论更新停工标志。午夜无需批处理。风况按适用区间内最高 `priority` 选择，同优先级不同档冲突，缺失和冲突均禁止新授权。更正用 `replaces` 和 `replaces_revision` 指向被替代证据，原证据仍可在历史前缀查到。恢复风况后须重新申领许可。

风况缺失、冲突或缺方位系数时，查询仍列出实物、预留、人员位置及救援占用。`occupancy.capacity_reason` 给出证据原因，各组 `actual` 和 `reserved` 保留已知重量，风作用为 `null`。若已知实装重量超过限值，`unload_required` 为 `true`，其余情况下为 `null`，表示尚不能确定。

## 附挂与实物

| 动作 | 示例字段 |
| --- | --- |
| `mount request` | `{"action":"install","bracket":"north","segment":"A","aspect":"N","device":"unit-a","operator":"operator-a","area":3,"weight":4,"work_order":"ticket-a"}` |
| `mount request` 换件 | `{"action":"replace","bracket":"north","device":"unit-a2","operator":"operator-a","area":3,"weight":4,"work_order":"ticket-b","target":"gen-a","target_revision":9}` |
| `mount request` 撤件 | `{"action":"remove","bracket":"north","device":"unit-a","operator":"operator-a","work_order":"ticket-c","target":"gen-a","target_revision":9}` |
| `mount reserve` | `{"request":"r1","revision":2,"until":"2031-02-04T02:00:00Z"}` |
| `mount start` | `{"request":"r1","revision":3,"permit":"p1","job":"j1","job_revision":4,"generation":"gen-a"}` |
| `mount receipt` 临固 | `{"action":"fix","start":"s1","generation":"gen-a","bracket":"north","evidence":"field-fix"}` |
| `mount receipt` 验装 | `{"action":"accept","start":"s1","generation":"gen-a","bracket":"north","evidence":"field-quality"}` |
| `mount receipt` 未安装 | `{"action":"not-installed","start":"s1","generation":"gen-a","bracket":"north","evidence":"field-unused"}` |
| `mount receipt` 拆离 | `{"action":"detach","start":"removal-start","generation":"gen-a","bracket":"north","evidence":"field-detach"}` |
| `mount offload` 整批离塔 | `{"batch":"offload-1","records":[{"evidence":"photo-1","at":"2031-02-03T23:20:00Z","candidates":["s1","s2"]}]}` |
| `mount attest` 补证 | `{"batch":"offload-1","narrow":{"photo-1":["s1"]}}` |
| `mount withdraw` | `{"request":"r1","revision":3}` |

申请 → 已预留 → 临固开工 → 转实物并结清预留。风险生效时已预留 → 保留，余额继续占用。撤回 → 释放未使用预留，未结开工例外，等待未安装或实际临固证据。实装代次 → 临固 → 验装 → 拆离，每步形成带 `previous` 的支架配置版本。撤件开工使用请求中的目标代次。验装先报 → 待关联 → 前置回执到达后生效或隔离。相同支架可以并存新旧代次。

整批离塔（卸件）：地面见证的离塔记录按批受理，`batch` 缺省取命令 `id`，同批后续记录用 `batch` 指向已有批次追加。每条记录携带证据编号、实际离塔时间和候选拆离开工号；受理时按拆离回执的规则核验候选（仍为未结拆离开工、设备代次与支架实装一致、发生时间不早于开工与临固），并锁定候选开工单与证据编号——其他批次引用报 `OFFLOAD_START_LOCKED` 或 `OFFLOAD_EVIDENCE_CONSUMED`，普通拆离回执报 `OFFLOAD_BATCH_PENDING` 隔离，未卷入批次的明确目标拆离仍走 `mount receipt`。整批必须存在同时成立的解释（每条记录分给一张开工单、每张开工单至多一条记录），否则整批拒绝。本簿采用整组证据粒度（`granularity: group`）：凡在每种解释中都被见证的开工单即按原拆离规则结清——生成拆离回执与支架配置、结清开工与许可、缺陷处置责任随实装转为 `removed`——凭据为该批证据整体（回执 `evidence_id` 为批次号），照片与开工单的逐一对应在唯一确定前不写死，留在批次 `attribution` 之外由 `mount attest` 补证缩小候选后细化；已结清的拆离只补全证据归属，不重复入账。`mount status` 的 `offload_batch` 对象与办理结果可见粒度、已结清开工单（`settled`）和仍待归属的证据编号（`pending`）。

以下示例可在上面初始化的空库直接运行。随后用表中 `crew permit`、`crew enter`、`mount start`、`mount receipt` 依次接续，每次先查询引用版本。

```sh
cat > "$work/request.json" <<'JSON'
{"id":"r1","actor":"operator-a","at":"2031-02-03T23:10:00Z","action":"install","bracket":"north","device":"unit-a","operator":"operator-a","area":3,"weight":4,"work_order":"ticket-a"}
JSON
python3 -B -m towerops mount request --db "$work/tower.sqlite" --input "$work/request.json"
cat > "$work/reserve.json" <<'JSON'
{"id":"p1","actor":"lead","at":"2031-02-03T23:10:00Z","request":"r1","revision":2,"until":"2031-02-04T02:00:00Z"}
JSON
python3 -B -m towerops mount reserve --db "$work/tower.sqlite" --input "$work/reserve.json"
```

## 登塔、撤离与交班

| 动作 | 示例字段 |
| --- | --- |
| `crew permit` 安装 | `{"plan":"high-install","leader":"lead","crew":["tech-high"],"request":"r1","mount_permit":"p1","until":"2031-02-04T02:00:00Z"}` |
| `crew permit` 勘察 | `{"plan":"low-survey","leader":"lead","crew":["scout"],"until":"2031-02-04T02:00:00Z"}` |
| `crew permit` 复核勘察 | `{"job":"j2","revision":10,"plan":"low-survey","until":"2031-02-04T02:00:00Z"}` |
| `crew enter` | `{"job":"j1","revision":4,"person":"tech-high"}` |
| `crew move` | `{"job":"j1","revision":12,"person":"tech-high","position_revision":5,"source":"high","target":"landing","evacuate":true}` |
| `crew exit` | `{"job":"j1","revision":12,"person":"tech-high","position_revision":13,"evidence":"ground-check"}` |
| `crew weather` 加入新档 | `{"band":"gust","priority":1,"from":"2031-02-03T23:20:00Z","until":"2031-02-04T02:00:00Z"}` |
| `crew weather` 更正 | `{"band":"calm","priority":1,"from":"2031-02-03T23:20:00Z","until":"2031-02-04T02:00:00Z","replaces":"gust-record","replaces_revision":12}` |
| `crew handoff` 提议 | `{"job":"j1","revision":12,"action":"propose","incoming":"relief","until":"2031-02-04T02:00:00Z"}` |
| `crew handoff` 签认 | `{"job":"j1","revision":12,"action":"sign","proposal":"shift-one","proposal_revision":14}` |

班组许可签发 → 逐人进入 → 逐段移动 → 逐人确认地面。`enter` 抵达路线的第一个空中节点，普通移动用 `evacuate:false`，沿图中与许可相符的有向边。停工后 → 保留位置和资源 → 按独立边撤离，或由原负责人复核同一作业。地面签认可以从具备地面边的当前节点执行。`landing` 是训练撤离通道节点，上一队退出前占用容量。交班提议 → 比较冻结版本 → 签认或报告具体过时项。签认者用其个人代号作为 `actor`。

例如可在 `crew.json` 空库先发 `low-survey` 再发 `drop-survey` 观察下落影响区冲突。进入下层后发布 `gust`，调用 `move` 到 `landing`，再调用 `exit`。联合高层安装的完整顺序和跨午夜签认可在 `test_late_fix_evacuation_and_midnight_handoff` 中执行。

## 缺陷、复验和运营方责任

| 动作 | 示例字段 |
| --- | --- |
| `structure defect` 发现 | `{"type":"corrosion","components":{"joint":"joint-v0"},"limits":{"main":[4,7]},"hard":true,"evidence":"observation"}` |
| `structure defect` 转为受限 | `{"action":"restrict","defect":"rust","revision":15}` |
| `structure reinforce` 开单 | `{"action":"open","defect":"rust","components":["joint"]}` |
| `structure reinforce` 安装材料 | `{"action":"install","defect":"rust","order":"order","revision":16,"component":"joint","previous":"joint-v0","batch":"batch-train","evidence":"material-photo"}` |
| `structure reinforce` 关闭工单 | `{"action":"close","defect":"rust","order":"order","revision":17}` |
| `structure reinforce` 候验 | `{"action":"candidate","defect":"rust","order":"order","revision":18}` |
| `structure verify` | `{"defect":"rust","component":"joint","version":"material","material":"material","torque":{"a":8,"b":14},"evidence":"inspection-sheet"}` |
| `structure revoke` | `{"inspection":"proof-one","revision":20,"evidence":"inspection-withdrawal"}` |
| `structure accept` | `{"generation":"gen-a","config":"quality-receipt","proof":"proof-one"}` |
| `structure restore` | `{"generation":"gen-a","config":"quality-receipt","proof":"proof-two","revision":22}` |

缺陷已发现 → 受限 → 待复验 → 解除 → 撤证后重新受限。发现即用 fixture 保守限值。材料安装命令 ID 成为新构件版本，工单关闭、候验与构件复验独立记录。各受影响构件必须全部通过，最后完成的复验命令 ID 成为证明。加固材料安装人与复验员用不同 `actor`，复验时间严格晚于材料安装。工单号、批次、版本、读数及独立观察证据均可检索。运营方签收 → 证明失效触发复核 → 该运营方引用有效新证明确认。被拆离的设备及其原始签收仍可追查。

从 `structure.json` 初始化可用 `seed-a`、`config-seed-a`、`operator-a` 和 `baseline` 直接试签。要演练联合闭环，可运行 `demo`，随后查询 `proof-one` 与 `gen-a`。两运营方独立恢复见 `test_revoked_proof_two_independent_restorations`。

## 首版范围

跨塔班组和救援调度、气象预报窗口规划、几何与冰荷载、离线多副本合并、承租变更与权责拆分、多方电子签署、拆下件返厂、跨年度额度分摊属于后续扩展。
