# Task Coordinator · 每日工作协调者

用一个主对话安排一天的工作。执行者负责制作，独立审阅者检查实际成果，协调者把需要你决定的问题和通过审阅的结果带回来。第二天换个对话，也可以从本地交接记录继续。

适用于 **Codex** 和 **DeepSeek Harness**。记忆、任务板和日报使用 Python 标准库与 SQLite，按项目隔离。跨对话投递依赖宿主提供的工具与用户授权。

## 长期节省模式

在技能目录运行 `python -I scripts/relay.py policy economy` 启用，运行 `python -I scripts/relay.py policy` 查看，使用 `policy standard` 恢复。新安装默认保留标准行为。权限、个人配置、记忆和未读事件保持原状。

| 目标 | 使用方式 |
| --- | --- |
| 少唤醒主对话 | 内部进度与返修留在收件箱。最终交付或确需下游接手时加 `--handoff`。真实阻断仍提醒 |
| 少读上下文 | `python -I scripts/daily.py brief` 按事项生成短交接，支持 `--project` 和 `--key` |
| 少做重复工作 | 优先本地脚本，获准的脱敏文字可交已有 DeepSeek Flash 桥接。关键开发与审阅留给 Codex |
| 观察效果 | `python -I scripts/usage.py` 统计本地回报和唤醒请求。可选 `--tokens --ensure` 每日生成本地快照 |

详见[节省模式与统计口径](references/economy.md)。外部模型和个人桥接器需另行配置，技能不会上传统计或自动开通模型服务。唤醒请求次数无法直接换算为费用。

## 看一个例子

> 接着改昨天的绑定。通过审阅后再做动画预览。另找人只读检查贴图有没有遗漏。缺素材时告诉我，不要重复跑整批。

| 工作 | 谁来做 | 什么时候开始 |
| --- | --- | --- |
| 修改绑定 | 昨天的执行者 | 先核对工程版本和写入归属 |
| 独立审阅 | 未参与制作的只读审阅者 | 执行者提交指定版本后 |
| 制作预览 | 动画执行者 | 绑定审阅通过后 |
| 清点贴图 | 只读子代理 | 可以与修改绑定并行 |

如果绑定被退回，原作者按问题位置修复，审阅者再检查变化。协调者收到通过结论后才派发预览。下班时仍未解决的问题会保留负责人、证据位置和下一步。

## 在 Codex 中使用

需要 Python 3.10 或更高版本。仓库根目录就是技能目录。下载并解压仓库，把含有 `SKILL.md` 的文件夹命名为 `task-coordinator`，放在 `$CODEX_HOME/skills/` 下。未设置 `CODEX_HOME` 时使用 `~/.codex/skills/`。已有同名技能时先比较本地修改，避免覆盖个人配置。

重新打开一个对话，先试试只读模式。

> $task-coordinator 先只分类，不派工。今天有三件事要处理，请列出能并行的部分、依赖和需要我决定的问题。

需要实际分派时，可以这样明确授权。

> $task-coordinator 接手今天的工作。允许为我交办的大任务新开对话，将小任务分派给子代理，把修订转给原负责人。允许这些执行对话向当前主对话回报卡点、解除和审阅结论。成果交独立审阅者检查。只等即时任务。

接下来直接说“哪些事在等我”“这个改动只限移动端”或“收工，明天继续”即可。需要接替上一位协调者时，在新主对话中明确要求接手未结工单。

## 只看自己的待办

| 对协调者说 | 结果 |
| --- | --- |
| 只看我的待办 | 默认列出最多三件需要本人操作或决定的事。同一决定只问一次，后台任务仅统计数量 |
| 我们先讨论这个方案 | 开启当前对话的免打扰，暂存执行回报，继续讨论当前问题 |
| 讨论结束，看看有什么需要我定的 | 恢复提醒，按工单合并收件，先核对已经解决或失效的问题 |
| 展开任务板 | 再查看执行中、暂停、依赖和审阅详情 |

在技能目录执行 `python -I scripts/daily.py todo` 可以直接刷新简表。只有明确标为“待用户”的下一步进入清单。同一项目相同的下一步自动合并。未核实的回报留给协调者，不直接列为用户待办。

Codex 的 `relay.py` 将普通里程碑留在本地。其他回报只生成简短通知，两分钟内尚未处理的同级或更高优先级提醒可以合并。卡点、失败和待裁决可以优先提醒。讨论期间执行方继续工作，所有经过此通道的新回报暂存。退出后不会逐条补发。可按需运行 `python -I scripts/relay.py focus on`、`focus off` 或 `digest`。状态只影响当前主对话。已入队消息、宿主审批和绕过此通道的直接消息无法拦截。

DeepSeek Harness 由可选适配器提供 `coord_focus`。其暂存状态仅在当前插件运行期间有效。插件更新后需重新加载才能使用新工具。

## 个人配置与升级

通用技能、个人设置和工作记录分开保存。两种宿主可共用同一套个人设置与记忆。没有个人配置时，协调者仍可直接使用。

| 层 | 默认位置 | 用途 |
| --- | --- | --- |
| 通用技能 | 当前 Git 仓库 | 角色、分派、审阅和归档脚本 |
| 个人配置 | `~/.task-coordinator/profile.md` | 长期偏好、项目根目录、专用指南的索引 |
| 工作记忆 | `~/.task-coordinator/memory/` | 每日记录、版本、未结任务和回报状态 |

在技能目录运行 `python -I scripts/daily.py init`。它只在首次创建时写入[个人配置模板](templates/profile.example.md)。按返回的 `profile_path` 编辑本地文件，例如写入“先汇报必须由我决定的事项，同一问题只问一次”。项目指南可以放在旁边，用相对链接引用。不要把凭据或完整聊天记录写进配置。

`daily.py start` 和 `memory.py open` 仅返回配置位置，协调者按任务读取内容。自动归档的 `sync` 跳过个人配置。需要另选位置时，设置 `TASK_COORDINATOR_PROFILE` 为技能目录外的绝对文件路径。配置可以提供授权来源的定位线索，实际操作仍要核对用户原话与宿主权限。

**Git 安装和更新**。首次安装时确保目标目录不存在，下面的命令使用默认 Codex 路径。若已有自行修改过的旧版，先备份，将个人约定移入外部配置并确认记忆位置，再换用干净的仓库副本。

```sh
git clone https://github.com/EasyHah/task-coordinator.git "$HOME/.codex/skills/task-coordinator"
git -C "$HOME/.codex/skills/task-coordinator" pull --ff-only
```

以后仅执行第二条命令。ZIP 安装可在备份后替换技能目录。升级不需要重建个人配置、清空数据库或重复建立定时任务。新对话会加载新版本，已有对话可以明确要求重新读技能与个人设置。

## 数据与自动归档

| 内容 | 默认位置 |
| --- | --- |
| 我的待办和后台数量 | `~/.task-coordinator/memory/daily/todo.md` |
| 当前交接索引、未决事项、近期经验 | `~/.task-coordinator/memory/daily/index.md` |
| 有记录的工作日 | `~/.task-coordinator/memory/daily/YYYY-MM-DD.md` |
| 项目版本、决策和交接文档 | `~/.task-coordinator/memory/<项目标识>/` |
| 本地回报登记与收件状态 | `~/.task-coordinator/memory/relay.sqlite3` |

在仓库根目录运行以下命令。部分系统需将 `python` 换成 `python3`。

```sh
python -I scripts/daily.py start
python -I scripts/daily.py sync
```

`start` 补齐日报并返回未结任务、未处理回报和近期经验。`sync` 刷新索引及有变化的日记录。按 UTC+8 划分工作日，无记录的日期不生成空日报。重复同步不会创建重复条目。

安装技能不会自动建立系统定时任务。需要每天自动归档时，可以在支持本地定时任务的宿主中提出以下要求。

> 每天 UTC+8 的 00:05 运行本技能目录里的 scripts/daily.py sync。只汇总已登记的协调记录，检查退出码、JSON 的 ok 和索引文件。仅在失败时提醒我。

通过 `TASK_COORDINATOR_MEMORY_DIR` 设置本地绝对路径，所有参与交接的进程需使用同一目录。该目录含会话标识、工作摘要和本地路径，请放在仓库外并限制访问。仓库不包含个人工作记录。修改决定时写入新版本，手改生成的 Markdown 会在同步时被覆盖。

## 能力边界

- **任务板**根据声明的项目相对路径检查重叠。它会拦截冲突认领，无法锁定业务文件。另一个工作树、链接别名和未登记的写入需要额外核实。
- **回报**由执行对话调用宿主消息工具发送。`relay.py` 记录事件并返回投递参数，没有后台服务。执行方离线、工具不可用或未获授权时，已登记但未处理的事件可在下次接手时核对。仅支持同一设备上共享本地记忆的 Codex 对话。
- **审阅**需要独立的代理或会话。没有可用审阅者时会保留待审阅状态。通过审阅不授予发布、付费或外发权限。
- **DeepSeek Harness** 的团队工具取决于预设和会话模式。可选适配器使用 Node.js，见 [Harness 配置](references/deepseek-harness.md)。只需要 Codex 时可跳过它。

## 导航与自测

[技能入口](SKILL.md) · [项目记忆与任务板](references/memory.md) · [Codex 回报协议](references/codex.md) · [独立审阅](references/reviewer.md) · [Harness 适配](references/deepseek-harness.md)

在仓库根目录分别运行。测试使用独立临时目录和模拟身份，不访问实际对话或发送消息。

```sh
python -B tests/test_board.py
python -B tests/test_daily.py
python -B tests/test_relay.py
python -B tests/test_profile.py
python -B tests/test_economy.py
node tests/test_harness.mjs .
```

Python 测试覆盖并发认领、依赖、跨日交接、回报去重、免打扰、个人待办、审阅状态和配置隔离。最后一项使用模拟宿主测试 Harness 适配器的记忆读写与通知暂存。
