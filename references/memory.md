# 项目交接记忆

## 个人配置

`python -I scripts/daily.py init` 仅在缺少配置时从模板创建 `~/.task-coordinator/profile.md`，重复执行不会覆盖原文。仅在用户要求建立个人配置时运行。自定义环境变量 `TASK_COORDINATOR_PROFILE` 要指向技能目录外的绝对文件路径，和 `TASK_COORDINATOR_MEMORY_DIR` 相互独立。

`start` 与 `open` 只提供 `profile_path`，由协调者按需读取。配置路径无效时返回 `profile_error`。无人值守的 `sync` 不读个人文件。不要把个人配置作为任务摘要写入交接文档。

## 每日交接

跨阶段先用 `python -I scripts/daily.py brief` 查看短交接。可加 --project、--key 精确读取。长字段可能截断，详见[节省模式](economy.md)。只有完整接手、恢复归属和查历史时再看 start。

日常查询优先 `python -I scripts/daily.py todo`。它更新 `daily/todo.md`，只展示“待用户”的下一步。同一项目完全相同的下一步合并，执行、协调者跟进、暂停仅计数。用具体且可独立识别的动作描述 next，不要写笼统的“等确认”。用户回应后更新所有匹配的工单，不要让旧决定反复出现。完整接手和跨日核对时才使用 start 读取全部未结项。

在 Codex 中把 `$skillDir` 设为加载本技能的实际路径。以下用 Windows PowerShell 举例。若安装在自定义目录，请替换示例路径。

```powershell
$skillDir = Join-Path $HOME '.codex/skills/task-coordinator'
$daily = Join-Path $skillDir 'scripts/daily.py'
python -I $daily start
python -I $daily sync
```

`start` 和 `sync` 都按 UTC+8从同一份项目版本记录重建有变更的日期，今天可以多次刷新，跨日自动收尾。空白日不生成空报表。两者均返回索引绝对路径、补写日期、待跟进数和未标状态的历史条数。`start` 另返回按优先级排列的未结任务、近期经验和项目位置。按需查 `daily/index.md`、`daily/YYYY-MM-DD.md` 及项目原文。只核实与当前请求有关的旧记录。日报是派生文件，修正事实要用项目记录新版本。定时任务只做汇总，不在技能每次启动时重复安排。

## 共享任务板

涉及多项依赖或共同写入时，在同一个真实项目根目录使用 memory.py。任务板是原有版本记录的视图。多项并行用稳定的 key，先记上游，再记下游。任务范围用项目相对路径，每个可写文件或目录加一个 `--writes`，只读任务用 `--read-only`。多项前置各用一个 `--after`。这些字段后续版本省略时继承，传入新列表替换旧列表，明确解除依赖用 `--no-after`。每次修改仍要按原规则核实来源。

```powershell
$memory = Join-Path $skillDir 'scripts/memory.py'
python -I $memory record --project $projectDir --key 'hand-rig' --revision 1 --summary '交付已审定的手部绑定' --scope '手部工程' --owner '待分配' --source $source --phase 待派 --next '派给绑定执行者' --writes 'rig/hand'
python -I $memory record --project $projectDir --key 'hand-preview' --revision 1 --summary '基于已审定绑定制作预览' --scope '只写预览' --owner '待分配' --source $source --phase 待派 --next '使用通过审阅的绑定' --writes 'preview/hand' --after 'hand-rig'
python -I $memory board --project $projectDir
python -I $memory claim --project $projectDir --key 'hand-rig' --revision 1 --owner $coordinatorId --source $source
```

用实际项目、工单、来源和身份替换示例。$projectDir 是项目绝对路径，$source 是决定来源，$coordinatorId 是认领者 ID。board 仅返回各未结事项的关键信息。ready 表示待派、已声明范围、前置都完成且本项目已声明范围未冲突。blocked_by 列仍未完成的前置，conflicts 列占用相同路径或上下级目录的任务。取消、归档、待审阅均不视为通过。旧事项 scope_known 为 false 时仍需核实，别自动改成只读。不同项目、链接别名、外部作业及未登记写者仍需单独核对。

claim 的 revision 是**当前读取到的版本号**。它在事务内重查并认领，不会发送消息。仅当 ok 为 true 且 result 为 claimed，才以返回的新版本作为派发中记录。确认工具回执后再用 record 写下一版执行中、真实执行方和证据。收到过期、冲突或不明结果先重新看板，核对原对话队列和回执，不重复发送。不再写入的任务先确认实际停手，再调整范围。只读审阅不另占工程目录。

record 回执的 ready 列出当前全部可派项。仅推进与当前请求有关且仍获授权的事项。daily.py start 的 tasks 和交接索引也显示依赖与冲突。脚本只协调已登记的派发，不锁定业务文件。Harness 中使用该流程时走可用的 pwsh；coord_memory 保留原有的基础记录接口。

## 记录状态

审阅流程另有三个未结状态 `待审阅`、`返修中`、`待复审`，都带 `--next`。沿用原交付物的 key，owner 保留唯一写者。在 summary 和 source 记审阅者 ID、受审版本、结论、证据位置、未验范围和当前阻断项。独立长审阅另记审阅工单和回报地址，关联原任务。旧版通过不自动沿用到新版。确需用户裁决转待用户，同版审阅通过且覆盖全部所需范围后记完成。

日常 `record` 在原有必填参数上追加 `--phase`。未结项选 `待派`、`待核实`、`执行中`、`待用户`、`待验收`、`暂停`，并带 `--next` 写清下一步及恢复条件。投递结果不明用待核实。已核验交付选 `完成`，用户取消选 `取消`。长期有效的约束和已验证经验可单独用 `决定` 或 `经验`。用可选的 `--lesson` 写下本次减少返工的做法。下一版本保留仍有效的字段。来源含主对话或用户决定、执行方回执、可回查的文件与验证结果。只保留必要信息。

`open.active` 是未撤销的记录，其中可含完成项和长期决定。待办以 `start.tasks` 为准。无状态的旧数据只作历史线索。Harness 的 coord_memory 若支持 phase、next、lesson，使用同名字段。旧版工具在 summary 内写状态与下一步，接手时用 open 核实，切勿臆测结果。

## 项目命令

两端都从当前技能目录运行 `scripts/memory.py`，用可用的 Python 3.10+ 解释器。Windows PowerShell 示例中，先把 `$skillDir` 设为当前宿主加载的技能绝对目录，`$projectDir` 设为真实业务项目的绝对目录。未归属事项用字面值 `inbox`。路径不同的工作树如属于同一任务，使用已确认的业务项目根目录。

```powershell
$memory = Join-Path $skillDir 'scripts/memory.py'
python $memory open --project $projectDir
python $memory record --project $projectDir --key 'export-21/mobile-range' --revision 1 --summary '手机端导出最近七天' --scope '仅手机端导出' --owner 'Codex 聊天 <稳定 ID>' --source '需求聊天 <稳定 ID>，用户消息 <消息 ID 或时间>' --phase 执行中 --next '等待导出样本并验证日期边界'
python $memory archive --project $projectDir --key 'export-21/mobile-range' --revision 2 --summary '新决定已取代原范围' --source '需求聊天 <稳定 ID>，决定 <编号>'
```

把示例值替换成已核实的事实。每条命令返回 UTF-8 JSON。收到退出码 0 和 `ok: true` 后才报告保存成功。把 `path` 返回的绝对路径用作项目交接 Markdown 链接。读取 `open.active` 接手活跃项，需要旧依据时查交接文档的历史版本。`revisions` 包含已归档 key 的最新修订号。

同一事项和卡点持续使用同一 key。新项从版本 1 开始，实质改变时提交上次已读修订号加一。写入同一 key 时，摘要写清实际阶段，保留仍有效的负责人、范围和来源。相同命令重试返回 `unchanged`；回执中的 `current_revision` 大于提交版本时，以最新决定为准。版本冲突先重新 open 和核对来源，只有确认仍有效的变化才更新。归档后可沿用同一 key 和下一修订重新激活。多个项目分别读写。

本机同一用户的默认存储位置为 `~/.task-coordinator/memory`，独立于技能安装目录。两端如指定环境变量 `TASK_COORDINATOR_MEMORY_DIR`，应指向同一个本地绝对目录。SQLite 保存各版本，存储器原子更新同目录下的可阅读交接文档。出现错误时保留原 key、版本和参数，恢复后按原命令重试。只录入项目必需事实及回查定位。
