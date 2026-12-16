# DeepSeek Harness

优先复用本地脚本和已有测试证据。适合文字处理且获准外发时，遵循[节省模式](economy.md)的材料范围和轮次约束。原生工具按宿主能力工作，Codex 的 relay 选项只控制经该脚本发出的回报。不要递归向同一模型委派。

在加载本技能的预设中调用 /task-coordinator。先查看当前预设的工具列表。可选适配器 [sessions.mjs](../harness/sessions.mjs) 需要在可信的协调者预设中单独挂载，安装技能本身不会增加工具。适配器提供 coord_memory 的 open、record、archive 和下述普通聊天工具。未挂载时使用可用的本地终端执行 [共享记忆脚本](memory.md)，不假设拥有跨会话权限。

## 可选适配器安装

`coord_memory` 的 open 操作会返回 `profile_path`。在文件访问权限内读此路径，与 Codex 共享一份本地偏好。若两个宿主在不同账号下运行，分别配置相同的绝对文件路径 `TASK_COORDINATOR_PROFILE` 和记忆目录 `TASK_COORDINATOR_MEMORY_DIR`，仅在可信环境中共享。

将整个技能目录放在 Harness 的技能搜索路径下，保留 scripts、references 与 harness 的相对位置。若希望与 Codex 共用，两个宿主可指向同一目录。进程需要能够访问相同的项目路径与本地记忆目录。

仅在需要普通聊天协作时，向专用协调者预设的 plugins 列表追加下面这一项。替换为本地文件的绝对 file URL，保留其他插件。宿主需提供 tools、sessionController 和 workspaceRegistry。仅在可信的个人工作区启用，挂载后该预设有能力读取及向其他可见会话发送消息。

```yaml
- id: coordinator-peer-chats
  name: 'file:///path/to/task-coordinator/harness/sessions.mjs'
```

使用支持 ES 模块的 Node.js，建议 22 或更高版本。适配器在 Windows 调用 python，在其他平台调用 python3。若解释器不在 PATH 中，在启动宿主前将 TASK_COORDINATOR_PYTHON 设为可执行文件的绝对路径，不要在值中附加参数。

用新测试会话确认工具列表包含 coord_memory、coord_list、coord_read、coord_watch、coord_send 与 coord_wait。先以 coord_memory 的 open 操作检查 inbox。现有预设和其他宿主版本可能有差异，若缺少接口请使用基础交接流程。卸载时仅移除相应插件条目，记忆目录可单独保留。

## 原生团队模式

参考版本 @deepseek-ai/dsh 0.2.2-rc.5 包含 Agent Team。工具是否可用按当前根会话的选择及预设实际暴露情况判断。仅当有 team_task_create、team_task_list、team_task_get、team_task_update 且任务适合在同一子代理树内执行时使用原生板。保持用户的团队开关和权限设置。Auto review 用于工具调用权限判定，不能代替交付审阅。

- 先查现有任务，按需创建。subject 用可检索的工单号，description 写验收条件，用 blocked_by 串联独立前置任务，write_scopes 填工作区相对路径。只读审阅不占用写入范围。
- 认领前获取最新 revision、ready、owner 和 writeScopeWarnings。发生冲突时先厘清共享文件归属。根可向可达成员分配，其他成员自行认领。过期修订重新读取，避免重复认领。使用现有工具 schema 中的实际字段完成更新。
- 更新任务板不会叫醒代理。需要队友行动时用 send_message，树内工作遵循宿主对完成和等待的要求。需独立跨轮运行的长任务走普通聊天。不要把其他聊天或 Codex 对话当作本树成员。
- 原生板处理本树细节。跨天只将任务 ID、负责人、最新结论、阻碍及证据位置记入项目记忆。缺少 Team 工具时，若可用 pwsh 则使用共享记忆脚本，无法使用时保留 coord_memory 和已有通知流程。

## 普通聊天

适配器提供 `coord_focus` 时，讨论开始用 mode=on，结束用 off 获取每个关注项最后一条待核实通知，status 可查看当前数量。范围仅为本协调会话和当前适配器生命周期。宿主重启后从项目记录恢复，重新核对状态。原生审批、子代理消息和已经入队的事件不受适配器控制。若无此工具，在回复层保持当前议题，不插播其他工作的通知。

1. coord_list 的 project 填负责人所在的实际绝对工作目录。使用返回的 sessionId 标记宿主和目标。coord_read 可用 beforeSeq 向前翻页，回查用户原意与最近答复。附带的 state 含运行状态、待本人操作类型及当前可见的队列 ID。
2. 链接需持续跟进的聊天或首派、续派需跟踪时，先用 coord_watch(sessionId, decisionRevision, mode) 登记。仅跟踪已在办事项时使用 observe，回执为 watching。跟踪新工单使用 dispatch，核对目标、watchId、awaiting-dispatch 状态和 afterSeq，然后用相同 decisionRevision 发送。收到宿主入队回执后，关注项才跟踪该 requestId 并判断空闲。登记失败先排查。重复登记使用同一来源修订。获准转达才调用 coord_send，填写 sessionId、decisionRevision（来源、业务事项及修订号）和 text。工具添加“协调者转达”前缀。相同指令沿用相同标识与内容，内容修订另起版本。accepted 表示宿主收到，不能据此报交付。
3. 仅即时任务可用 coord_wait(sessionId, afterSeq) 短等。长任务完成上述登记和入队核对后结束本轮，不循环查状态。普通执行会话可能没有 coord_send，预设存活期间由现有宿主适配器代发需输入和转空闲通知。收到通知后核对 coord_read、执行回执和实际交付。idle 只说明空闲。宿主重启或预设卸载后，用交接记录重新登记并补查中断期间的变化。
4. 在其他预设缺少 coord_* 时保留已知目标和待派提示词，回到协调者预设接手；重复创建写者会造成冲突。归档聊天不列入可投递目标。

## 子代理

实质交付由独立只读 subagent 按[审阅说明](reviewer.md)核查，明确给出实际技能路径、原始要求、版本和证据。长任务优先由执行会话内的审阅子代理处理，执行方在结果中保留审阅结论。无可用子代理时，获准后可交已有独立审阅会话，使用 coord_watch 接回通知。协调者只核对版本与结论。没有可用独立审阅者就保留待审阅。Harness 沿用宿主通知与共享记忆，不调用 Codex 的 relay.py。

已授权且无现任负责人时，用 subagent 填写 description、prompt，可指定 name 与 cwd。子代理的执行预设由宿主配置决定。在 prompt 中明确本次可写范围和验收依据。以 list_agents 报出的稳定身份定位，通过 send_message 续派，wait_agent 等待收件箱并检查结果，按当前工具 schema 填参。协调者在线时宿主投递完成通知。收到通知后核实交付物并登记验收结论；掉线后回查原树。子代理控制工具面向当前树，普通聊天用上述 coord_*。授权仅查看时，只读核实并在本聊天返回。本人审批留给目标聊天内的用户。

适配器工具和字段参考 @deepseek-ai/dsh 0.2.2-rc.5。普通聊天适配调用宿主 sessionController 的 list、page、state、prompt、wait，排除协调者自身、归档会话和子代理，prompt 以 queue 方式入队。交接记忆与消息回执各自保存。
