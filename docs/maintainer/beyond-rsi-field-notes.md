---
title: Beyond-RSI 探索图升级记录
description: BeyondEngine 的实测案例、问题复核方法与验收建议，涵盖技能传递、实验基线和多父优化关系。
---

# Beyond-RSI 升级记录 · BeyondEngine / MiniCPM-o 4.5

2026-12-24，Hexagon V81，Flow 双向 SDPA。记录面向调度、工具接入及评测维护者。状态仅针对这两次运行。时间为 UTC+8。

| 运行 | 实验基线 | 用途 |
|---|---|---|
| et-overlap-1224 / R2 | af9655c | 旧探索，已停止。初始四个方向由操作方提供 |
| be-cpm-skills-1224 / R2 | 758bb3c | 新探索，先取证再提出假设。agents 树 b0e9808a8673ffcfaeda16543644f4ac0e09c6cf |

Beyond-RSI 源码检查点为 7e87bf32。以下事件号和 Job ID 只在对应图中有意义。两个 R2 属于不同的图。

## P0 · 在决策前把 Skills 交给 B

**现象**　调度者 B 的协议要求它不执行命令，只返回操作 JSON。仅给 B 一串工作区文件名，无法保证它已获取文件内容。旧图缺少新版诊断和内核优化技能是启动方的版本管理失误。旧图任务也预先指定了四个方向。不能据此判断 B 忽略了已有技能或模型本身缺乏研究能力。

**证据**　Beyond-RSI 的 hmz/src/hmz/daemon/api/graph.py 在 1276–1354 行构造 B 的决策提示。新图首次决策创建 shared-skills-baseline，J1 负责读文件并运行诊断，B 等待摘要。J1 的 shared.log、skills.md、wa.log 和 tasks.json 位于图的 V1/build/V1-J1/。Worker 已读文件和 B 已采纳方法是两项独立检查。

**建议**　启动时从指定提交加载项目声明的技能清单，传给 B 受限的只读内容或带版本的摘要。保留 Worker 执行测量的分工，区分材料里的指令与数据。记录每份文件的提交、相对路径、摘要和接收角色。不要通过开放 B 的任意命令权限来解决。

**验收**　构造两个版本内容不同的技能，核对 B 第一次选题时收到的是指定版本。缺文件、摘要截断或缺少诊断证据时明确展示缺口。允许先派取证任务。首个实现任务能追溯到一次测量和一条具体方法。

### 已复现 · 只交付报告路径会多消耗一次任务

新图 J1 已在编译机执行仓库的 diagnose.py，并通过 4 项 Profile 和 4 项 Diagnosis 测试。其 skills.md 写明了两个技能名和逐条操作规则。但事件 12 中的完整 J1 answer（5132 字符）只有报告路径和部分发现，未含 diagnose-hexagon-speed、optimize-hexagon-kernels 两个名字。B 在事件 16 单独派发 J2 补传，事件 24 才收到内联规则。J2 没有重跑实验。该案例中遗漏发生在 Worker 提交结果时，没有证据认定是消息被截断。

建议把技能名、证据摘要、输入版本和关键限制做成报告字段。Worker 完成时做必填校验，缺项可在原会话补齐。B 需要时按 artifact ID 读取已登记的小型文本产物，限制在当前任务目录内。验收时重放 J1，B 能取得四项规则且不必再开 J2。

## P0 · 启动基线和性能证据要能相互核对

**现象**　图按提交建立隔离工作区，启动后才在别处添加的文件不会出现在已有任务中。旧图 13:43 启动，诊断和内核优化技能分别约于 13:59、14:01 在另一个工作区创建。把当前分支目录同步后也不会改变旧图的 base。新图 J1 还发现当前模型的历史采集文件缺少可核验的构建提交。随仓库提供的示例和新基线的单次插桩数据不能混作同一次测量。

**建议**　BeyondEngine 侧已提供 bash agents/check_shared.sh。Beyond-RSI 可在创建 Visit 时对照预期基线和技能树，记录实际 HEAD、模型分支和父候选。采集工具另存构建来源、设备、形状、mask、二进制与输入标识、计时范围、插桩模式、父版本及重复次数。只在离线实验中记录，线上不扫描大权重。

**验收**　用旧基线启动时，明确展示与目标树的差异。新实验从正确提交派生，旧实验仍可重放。无来源的报告只能作为线索。测速结果必须关联关闭插桩的同配置回放，trace 只能解释机制。

## P1 · 区分验证通过、负结果和可合入

**现象**　旧图 J11 在 status 中标为 verified。事件 120 的结论是认可负结果，明确不建议晋级。单读 verified 容易误报成成功加速。另一个例子是 J16 的 T984 整图收益与多长度单算子收益，二者分母不同。

**建议**　分别记录证据审核状态、精度、单算子收益、整图收益、跨长度回退和晋级建议。将未测试、无显著收益、退化和被中止分开。保留负结果以便后续组合实验使用。

**验收**　回放 J11，界面和机器摘要都显示证据有效、没有可复现的加速、未晋级。回放 J16，留出集与整图各自显示基线、样本数和范围。

## P1 · 给提案记录来源，并检查每代是否重新诊断

**观察**　旧图 E5–E8 主要在重组已有方案。原任务聚焦 overlap 且要求逐字节一致，这可能是合理选择。以下改进属于待验证的设计建议。

**建议**　边记录来源（用户、操作方、B、Worker 或共同提出）、父版本、测量 ID、假设、预期变化、反例和失败判据。分别统计新机制、组合、参数搜索和补测。父节点关键路径改变后，下一代重新判断瓶颈。避免仅用边数评价研究质量。

**验收**　新图中外部 H1–H5 单独计数。Worker 已提出过的方向也要注明，不能算作 B 独立发现。若要严格衡量自主提案能力，另开盲测，在展示外部想法之前冻结提案。本轮已提前发送外部假设，不能作为盲测。

### 已复现 · 创建边的角色不能代表想法的来源

新图 E1–E3 来自 J1 的 Worker。E4 的 by 字段是 B，但内容来自操作方 H1。E5 同样标为 B，提出在 HVX 上交错处理独立 FP32 Softmax 行，属于 B 在本次运行中自行提出的方案。仅按 by 统计会把两种来源混在一起。保留创建者，另设 origin 和来源事件 ID，组合边允许多个父假设。

## 本轮外部假设跟踪

截至 15:49，五项均已通过 steer 送达。E4 已选中，V2/J3 在事件 28 收到 H1 实现和验证任务。H2–H5 尚未确认分别开工。此处是派发记录，性能结论以独立复测为准。

| ID | 假设 | 验证重点 |
|---|---|---|
| H1 | 将 FP16 概率写入已失效的 FP32 分数区，PV 直接消费 VTCM 数据 | 先保留原变换，再单独测直接打包。隔离 PV 激活流量，检查别名、对齐、尾行和跨线程可见性 |
| H2 | Worker 数与同时存活的分数槽数解耦 | 最后消费者释放、活跃峰值、队列阻塞、回退 |
| H3 | 固定 K/V 遍历次数与总填充 Tile 数，均衡 query 组 | 同时比较尾部、首组启动、整图时延和变长输入 |
| H4 | PV 直接写回最终行布局 | 比较省下的 scatter 与关键队列新增的跨行写出成本 |
| H5 | 在线 Softmax 的可行性 | 先查归约顺序与逐字节约束是否兼容，保留反例，不放宽精度 |

## 复核命令

在保留图历史的本地 Beyond-RSI 环境运行，无需重新启动任务。本文的 hmz/src/ 路径相对于 Beyond-RSI。agents/、算子源码和候选提交属于 BeyondEngine。下方通过图元数据找到实验工作区，复核候选需要该工作区仍可访问对应 Git 对象。

```bash
hmz graph show be-cpm-skills-1224 --json | jq '{repo,base,branch}'
hmz graph status be-cpm-skills-1224 --json | jq '{jobs,edges}'
hmz graph metrics be-cpm-skills-1224 --json
hmz graph history et-overlap-1224 --json | jq '.events[]|select(.seq==120)'
```

## P0 · 区分提案路径、代码继承与多方案组合

2026-12-24 15:52（UTC+8）只读审计。将 hmz graph show 返回的 visits、edges 和 jobs 按 ID 连接，并用每个子工作区的 git rev-parse HEAD 复核。结论限定在这三份图的当前快照。

| Graph | Visit 数 | 显式 from_job | base 等于指定候选，且子工作区 HEAD 相同 | 多来源组合记录 |
|---|---:|---:|---:|---|
| be-cpm-skills-1224 | 5 | 0 | 尚无继承样本 | 0 |
| et-overlap-1224 | 9 | 5 | 5/5 | 0 |
| et-flow-605c628-1223 | 18 | 14 | 14/14 | 0 |

**兄弟实验**　新图 V1 是证据收集，未修改内核。V2–V5 均从 758bb3c 开始。V2/H1 消除 P 回读，V3/B1 交错处理 FP32 行，V4/H2 调整分数槽与 K/V 复用，V5/H5 只检查在线归约的数值可行性。H1 和 H2 共享分数区生命周期，H1 与待选 E2 在同一传输上是竞争方案。H5 与 H1 改变的是同一数据流的不同边界。相同起点只能证明代码基线可比，不能保证算法正交，也不能证明组合增益。四个工作任务仍在运行。

**单父继承**　hmz/src/hmz/daemon/api/graph.py 1122–1181 行中 via 指定选中的提案路径。未提供 from_job 时使用图共享分支当时的 tip。指定单个 from_job 才从该审核任务的 candidate 检出。after 检查先决 Visit 已发布，不会合并补丁。审核结果为 rejected 也可被用作研究起点。调用方应记录选择原因。当前检查未强制 from_job 一定来自 via 指向的来源 Visit，建议将跨来源情况显式标注。hmz/src/hmz/cli/graph_map.py 135–178 行按 via 和 source 以树形式挂接。提案边与代码来源应分层显示。

**可复现的缺边**　et-overlap-1224 的 V6/E8 把 V2 的初始 DMA 合链和对齐写回与 V3 的尾部 PV 交接组合。V6 的 from_job=J14，base=042533f。J22 冻结候选 d5ef649 的唯一 Git 父提交是 042533f。V3/J15 的 dcbb864 不是其 Git 祖先。比较 dcbb864 与 d5ef649 的 attention_private.hpp 完全相同，attention_sync_process.cc 只有 3 行增、2 行删，包含交接尾部由 10 行改为 8 行和适用条件调整。V6 的报告也明确描述该组合。应标为从 V3 改编，不能标成原样合并。J22 已被停止，独立性能验证未完成。

```mermaid
flowchart LR
    R["af9655c"] --> H["V2 / 042533f"]
    R --> C["V3 / dcbb864"]
    H -->|from_job J14| X["V6 / d5ef649"]
    C -.->|改编自 V3，当前图缺少此边| X
```

**建议与验收**　保留一个可检出的主基线，增加结构化的多来源输入，按候选哈希登记每项来源及方式（继承、应用补丁、改编或仅参考）。组合实验用独立节点保存最终代码树、补丁差异和复现命令。只把实际贡献代码或机制的输入计入组合关系。拒绝环和无效引用，确保图视图、CLI 和导出结果都能从 V2、V3 正反向找到同一个 V6。旧记录可人工补注，保留原始事件，禁止按标题自动证明合并。

在同一父版本、数据和设备条件下测基线、A、B、A+B 四组。比较组合相对 A、相对 B 和相对基线的收益，计算时间交互项 t(A+B) − t(A) − t(B) + t(基线)。若组合时改了 B 的参数，需补测同参数的 B 单独版本。缺组则标记无法归因。互斥方案只做对照，不强求组合。

```bash
hmz graph show et-overlap-1224 --json | jq '.visits.V6, .edges.E8, .jobs.J14, .jobs.J15, .jobs.J22'
engine=$(hmz graph show et-overlap-1224 --json | jq -er .repo)
git -C "$engine" show -s --format='%h %p' d5ef649
git -C "$engine" diff --stat dcbb864 d5ef649 -- source/backend/hexagon/htp-ops-lib/src/dsp/attention_{private.hpp,sync_process.cc}
```

## P1 · 区分提案暂缓、并发容量和设备等待

新图 16:11（UTC+8）观测到 E8/H3 的 decision 为 deferred，未创建 Visit。B 的决策说明在等待 J5 提供可改变分块分布的合法上限，且四个并发名额已占用。此时根本没有 H3 的设备请求。

同时，运行中的 J3/J4/J5/J8 确实在争用手机。16:11:09 左右，J4 持有一份设备租约约 14 秒，同一 Job 另有三次请求在等，J3 两次、J5 和 J8 各一次。约 7 秒后持有者已变为 J3。单次快照不能证明锁泄漏或饥饿。hmz/src/hmz/daemon/api/graph.py 358–370 行已要求按操作或不可拆分的 A/B 对加锁。此次操作方同时要求所有 ADB 命令使用独占租约和本地排他 flock，因此连只读查询也串行，不能归因于框架默认行为。

建议在状态视图分别展示提案依赖、并发容量、设备请求排队时间和实际持锁时间。按 Job 聚合在途请求并标明自身排队，另计每个设备命令的等待与持有分布。验收用同一任务并发提交多个命令、另一任务只提交一个命令的场景，确认只有一个独占持有者，能识别等待原因，且整组回放之间允许其他任务获得锁。

### 16:21 更正与调度要求

用户明确要求只有速度测量独占手机。原始启动目标把所有手机命令写为 exclusive，并套了一层默认排他的 flock。进一步核对发现调度者提示也有冲突。hmz/src/hmz/daemon/api/graph.py 1304–1311 行先允许并发安全的 shared，再要求每次手机操作都使用 exclusive。设备层已有 shared:remote 支持，可参考 hmz/tests/integration/test_daemon_graph.py。应同时修正项目启动模板、B 的提示、Worker 包装脚本及本机文件锁，避免内外两层模式不一致。

- 性能测速、影响计时结论的 Profile 和校准、不可分割的 A/B 测速对使用 exclusive 和 flock -x。
- 精度、内存、非计时验证、只读查询及各任务私有目录的部署和回收使用 shared 和 flock -s。同一设备必须使用同一 ID 和同一个锁文件。共享数据只读，写入互不冲突。非隔离的全机指标要标记并发干扰。
- 编译、数据分析、等待期间不持有手机租约。混合脚本拆开测速和其他阶段。
- 本轮已通过 steer 更正。验证时区分 B 收到指导和在途 Worker 实际换用新模式。目前不能根据指导已写入就断言在途脚本已改变。

验收时并行发起两个不同私有目录下的非测速请求，证明它们同时持有共享租约和共享文件锁。测速请求必须等两者释放，测速期间新的非测速请求不得交叠。还应检查在途任务能否收到更正，避免需要中断并重启。
16:22 B 确认现有调度操作无法改写在途任务或直接向其 Worker 发消息。J3、J4、J5、J8 将继续使用旧脚本，新派发的任务才应用更正。

## 12 月 24 日修复复核

下表描述源码行为。上文的事件和旧进程保持原样。这里没有追认任何旧实验的组合关系、精度或收益。

| 项目 | 已有行为 | 边界 |
|---|---|---|
| 决策前交付技能 | B 首轮和会话刷新时收到图初始提交中 AGENTS.md 直接链接的 agents/ Markdown，记录接收角色、commit、agents 树、路径和 blob。Worker 与验证者同时收到 Visit 基线和树差异 | 只交付项目声明的内容。参考材料作为数据，不能扩大权限。收到材料不代表已采用方法 |
| 取证 | 子任务自动收到 from_job 和直接提案 Worker 的历史原始回复，保留截断及失败标志。B 按顺序收到本轮指导的事件号，提示要求引用采集任务、方法、输入限制和可证伪条件 | 仅快照 Worker 明确登记的本任务小文件，不扫描其他产物 |
| 观察运行 | 控制台 /graph 区分 deferred、queued、running，按 Job 合并在途设备请求，展示每次等待和持锁秒数与同任务阻塞。/research 单列审核和发布状态 | 旧记录没有分项时长或同任务标记。新版在 Job 结束时保存分项时长 |
| 继承 | /graph、/research、终端图和详情从代码父节点显示子 Visit，提案来源与代码来源不同会标明双方 | 仅 from_job 是主基线，via 不能证明有第二份代码贡献，after 仅约束发布顺序 |
| 手机并发 | 调度与执行提示、启动示例及 device-locks 驱动模板统一为非测速共享和测速独占。沿用显式设备请求和现有公平队列 | 任意 shell 脚本仍须正确声明用途。不会猜测命令含义或降低显式独占请求的权限 |

### 引用范围与自查

在项目根 AGENTS.md 使用普通 Markdown 直接链接，例如 `[Diagnosis](agents/diagnosis/speed/hexagon/SKILL.md)`。只读 Git 对象，不递归加载链接。最多 6 个去重路径，每个文件超过 64 KiB 跳过，最多传递前 12288 个字符。清单本身使用同一文件上限。记录缺失、过长、空文件和非文本等缺口。拒绝符号链接、绝对路径、父目录及外部 URL。旧图仍以原提交为准。

检查 Worker 真实收到的版本时，按 `graph history` 中的 started 事件查看 task 内的 Pinned project references，对照 graph show 中的 base 和 Visit 的 base。引用版本可以用 `git -C "$engine" rev-parse "$base:agents"` 复核。不要把任务全文上传到公开日志。

在具备测试依赖和 coganchor 的隔离仓库中执行

```bash
python -m pytest -n2 -q hmz/tests/unit/runtime/test_graph*.py hmz/tests/unit/cli/test_graph*.py hmz/tests/integration/test_daemon_graph.py
```

- `test_planner_uses_committed_project_guides` 在初始化后提交另一版内容，检查 B 和 Worker 看见的原版、缺文件、截断及越界链接处理。
- `test_phone_shared_readers_and_timing_barrier` 用两个独立工作目录、同一设备别名和宿主锁文件，运行真实 daemon 与 CLI。两个共享读者同时进入，独占请求等待所有读者退出，后到读者等待独占请求退出。设备工作由受控进程模拟。
- `test_code_parent_and_proposal_parent_are_independent` 检查跨来源、二级提案和反向查找。`test_graph` 复核子任务中父候选的验证证据和提案的原始测量。
- `test_graph_waits_separate_proposals_admission_and_command_contention` 同时构造提案暂缓、主机容量限制和同 Job 手机排队。

### 第二轮协议升级（源码已实现）

已同步更新 OpenRPC、图事件与报告 Schema、CLI 手册及回归测试。新增字段均可选。旧事件缺失字段按未知处理，运行中的旧 daemon 保持原行为。

| 位置 | 新增能力 | 校验 |
|---|---|---|
| graph.visit | 可选 inputs，记录其他来源的 Job、Visit、冻结 candidate、apply / adapt / reference 和证据。主基线仍为 from_job | 只接受已存在的完成审核任务，拒绝重复、自引用或环。reference 不计入贡献。声明和复核分开，不自动合并 |
| graph.edge | 可选 origin、source_events、parent_jobs、mechanism、falsification。保留 by 表示决策者 | 引用必须属于当前图且早于本次提案。缺失记录不纳入 B 自主发现统计 |
| HMZ_RESULT 与 HMZ_MEASURE | 可选 skills、build、samples、assessment。采样按范围、形状、设备、插桩模式分组，记录父构建、次数、精度、回退和晋级建议 | 成对基线与候选配置一致，trace 不得单独证明加速。已登记的小型文本附件按任务内 ID 取回 |
| graph.device | status 可选指导版本和更新摘要。settlement 的 commands 增加单次 wait_ms 和 held_ms | 只向当前图和当前轮任务交付。Worker 在命令边界主动拉取，区分可读取和已轮询。是否采纳仍需核对后续动作。不改写运行中的脚本或已有租约 |

### 四项复核方法

1. 在新测试图先独立审核 A、B、C 三份候选。下面假定 J2 是 A 的验证任务、J3 是 B、J4 是 C，E1 是已选提案。只在允许写入新图时使用 visit，不要修改历史案例。

```bash
hmz graph visit "$G" AB "Combine A and adapted B" --via E1 --from-job J2 \
    --inputs adapt:J3,reference:J4 --json
hmz graph status "$G" --json | jq '.lineage'
```

   只有 A 被检出。子任务实现改编后，独立验证者可在 HMZ_MEASURE 的 contributions 中以 J3 为键记录核对依据。当前候选通过审核后，adapt 边才有 review_job、result 和 evidence。C 永远只作引用。父任务在创建子节点前已经结束，不能引用未来节点或补写历史。这个流程能记录贡献，无法自动证明组合增益，四组对照仍需独立测量。

2. Worker 可在当前工作区的 `build/V1-J1/` 下写入 `rules.md`，在 HMZ_RESULT 的 artifacts 数组中登记该文件名。daemon 完成时冻结文本并提供给 B。以真实 Visit 和 Job 编号替换示例编号。每个任务至多四个 UTF-8 文本，每个上限 8192 字节，扩展名限 md、txt、json。不要登记敏感信息。以下命令检查冻结内容。

```bash
hmz graph show "$G" --json | jq '.jobs.J1.attachments | fromjson?'
hmz graph summary "$G" --json | jq '{origins,mechanisms}'
```

3. 用 `hmz graph metrics "$G" --json` 查看 records 内的 build、skills、samples 与 assessment。每个样本绑定同一范围、同一输入和同一设备上的基线与候选。trace 单独不能支持速度判定。存在跨长度回退时不能建议晋级。判定来自报告者，不能替代独立复测。发布仍需单独授权。
4. 在有设备上下文的在途任务中使用 `hmz device status`。只返回本轮最近一条指导，超过 4096 字符有截断标记。Job 的 guidance_revision 与 guidance_read 一致表示已轮询。命令行子进程只接收版本信息，不接收指导正文。任务结束后用以下命令区分排队、持有与测量。持锁区间还包含启动前台命令等开销。

```bash
hmz graph status "$G" --json | jq '.jobs[] | {job, guidance_revision, guidance_read, device_leases, commands}'
hmz graph metrics "$G" --json | jq '.commands'
```

回归入口包括 `test_graph_reviewed_combination_and_evidence`、`test_phone_shared_readers_and_timing_barrier` 和 `test_paired_evidence_binds_build_and_rejects_unsupported_claims`。使用隔离 daemon 与测试代理，不需要模型权重和实际手机。

### 本轮验证

2026-12-24 在隔离的 Linux 环境中执行以下回归，527 项通过，耗时 174.05 秒。Ruff 检查和格式核对通过。测试使用隔离的 Python 3.13 环境、Git、coganchor 和 scdoc。

```bash
python -m pytest -n2 -q --tb=short \
  hmz/tests/unit/runtime/test_graph*.py hmz/tests/unit/cli/test_graph*.py \
  hmz/tests/unit/cli/test_{tree,help}.py hmz/tests/unit/rpc/test_openrpc.py \
  hmz/tests/unit/daemon/test_methods.py hmz/tests/integration/test_daemon_graph.py \
  hmz/tests/integration/test_core_cli_pages.py
```

这些回归覆盖协议解析、事件重放、图调度、真实文件锁与前台命令，未连接正在运行的生产 daemon。尚需用一次新的真实模型探索核对选题质量、指导采纳和整图收益。

## 已验证 · Copilot 并发启动与 GitHub API 限流

**现场证据**　2026-12-24 18:03:04.657 至 18:03:06.422（UTC+8），本机同一 Copilot CLI 进程使用已有 PAT 查询 GitHub 用户名，收到 6 个请求 ID 不同的 403，均为 `API rate limit exceeded`。查询发布列表也失败两次，日志给出的重置时间为 18:09:52。这里的 `user login` 指用户名。日志无法证明交互登录次数超限，也无法确定谁消耗了此前的额度。本机保留的 10 张探索图中，事件的 `agent` 字段只出现 Codex。

**启动路径**　`runtime/graph_sessions.py` 可续用调度对话。`daemon/api/graph.py` 的 `_run` 为每个执行或验证任务单独调用 `chats.start` 和 `chats.rest`。`coganchor/agents/acp.py` 在同一会话内复用连接。共用[登录凭据](https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/authenticate-copilot-cli)仍可能重复查询身份，多个进程还会消耗同一用户的 [GitHub API 额度](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)。

**复用范围**　同一个 Agent 只保留一个空闲的 Copilot 进程，最多 60 秒。只有支持并确认 `session/close`，且工作目录、启动命令、账号、环境、设备令牌和沙箱策略一致，才会复用。每次新开会话，过滤其他会话的延迟消息。跨宿主、跨工作区、跨读写权限的 Worker 和 Verifier 各自启动进程，避免继承其他任务的权限。没有新增监听端口。

**跨进程保护**　同一个运行目录下按有效凭据的摘要分组，无环境令牌时用配置账号。每组首次启动和冷却结束只放行一个探测。正常情况下相邻冷启动至少间隔 2 秒，滚动一小时最多 240 次。这个本地预算统计进程数，GitHub 统计请求数。不同机器、同一用户的不同令牌、外部工具仍可能消耗同一份 GitHub 额度。

**身份缓存**　Linux 本地沙箱将 XDG 缓存重定向到每个 Agent 的临时目录。对已有环境令牌的 Worker，`CopilotIdentity` 按凭据、配置账号和 GitHub 主机隔离，在 CLI 握手成功、发出首个提示前保存一份原生 `copilot-user-cache.json`。后续 Worker 各自拿到文件副本，CLI 继续校验原始键和时间。只接受 10 分钟内、大小不超过 256 KiB 的单用户 v1 响应。缓存过期只放行一个刷新者。登录配置、会话、可执行包和管理策略均不复制。自定义 `COPILOT_CACHE_HOME` 或无环境令牌时沿用 CLI 自身缓存行为。

**失败恢复**　收到明确限流信号后优先按[服务端重试指引](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api)等待。实测 CLI 可能只在自身日志写入 403，ACP 仅返回 `-32000 Authentication required`。已提供令牌时，此类启动失败会清掉被拒绝的缓存，按 60 秒起步、最多一小时的指数退避执行。每个任务最多尝试三次握手，仍失败才返回错误。已经发出 `session/prompt` 的任务不会被这套机制重放。待启动任务可取消，已在推理的任务继续运行。排队期间不持有启动文件锁。普通权限拒绝不触发冷却。

### 2026-12-24 实测

Linux，Copilot CLI 1.0.129，隔离的临时仓库和测试 daemon。对照代码为 `7e87bf32` 的 ACP 实现。

| 场景 | 观测 |
|---|---|
| 真实服务，`graph init → visit → work` | 单次启动，模型回传指定标记，图任务状态为 `worked` |
| 真实服务，同一 Agent 连续两次推理 | 同一个进程，两个会话 ID。第二个会话回答 FRESH，未复述前次随机标记。停止后子进程数为 0 |
| 真实 CLI，四个独立进程，测试身份接口统一返回 403 | 首轮从 4 次启动、12 次身份请求降到 1 次启动、3 次请求。第 60 秒仍为 3 次，第 69 秒累计 6 次，第二次失败后冷却 120 秒 |
| 真实 CLI，首个任务恢复，两次独立实验 | 首次启动使用测试凭据连接返回 403 的本机接口，第二次使用真实账号连接线上服务。两次实验的启动间隔为 62.76 秒和 62.69 秒，每次都只发送一次 `session/prompt`，模型返回指定标记 |
| 真实服务，8 个 Worker 一起提交 | 8 个独立工作区、8 个 CLI、7 次缓存命中，峰值 6 个模型请求同时在途，49.4 秒内 8 项全部返回指定标记 |
| 真实服务，6 批长测 | 每 120 秒提交 3 个新 Worker。629.3 秒内 18 项全部返回对应标记，18 个独立 CLI，17 次缓存命中，无启动失败 |
| 真实 CLI 连接本机身份服务，每组 120 个独立进程 | 身份查询从 120 次降到 1 次，减少 99.17%。两组管理策略查询均为 120 次。独立启动累计 35.1 秒，启用缓存和启动保护累计 252.3 秒，包含同凭据冷启动至少间隔 2 秒的等待 |

身份接口的请求数来自本机 HTTPS 服务，全部使用虚构凭据。将 `COPILOT_GH_HOST` 指向该服务并返回 403，会重现 CLI 日志中的 `Failed to fetch PAT user login`。对照组和实验组都分 12 批，每批 10 个真实 CLI 进程，分别使用空的临时目录，只运行到 ACP 初始化。对照组独立启动，实验组经过 Beyond 的启动限制和身份缓存。每个进程的管理策略请求单独计数。

线上验证使用独立临时仓库、短文本回显任务和随机标记，禁止调用工具。线上缓存命中按启动前成功提供有效副本统计，无法由此推断 GitHub 收到的 HTTP 请求数。常规回归用隔离的替身，无需账号即可运行 `python -m pytest -q hmz/tests/integration/test_agents_copilot_starts.py`。

最终相关回归 651 项通过，1 项仅适用 macOS 的用例在 Linux 跳过。五个相关 Python 文件均通过 Ruff 检查和格式核对。对照日志用同一计时起点，第二组耗时由 287.4 秒减去第一组 35.1 秒得到。
