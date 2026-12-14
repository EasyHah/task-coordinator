import { execFile } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { promisify } from 'node:util'
import { createHash } from 'node:crypto'
import { resolve } from 'node:path'

export const name = 'task-coordinator-sessions'
export const inject = ['tools', 'sessionController', 'workspaceRegistry']

const str = { type: 'string' }
const integer = { type: 'integer' }
const target = { sessionId: str }
const output = { schema: { type: 'object' }, render: (_, v) => [{ type: 'text', text: JSON.stringify(v) }] }

function messages(records) {
  return records.flatMap(({ event }) => {
    if (!['user/message', 'assistant/message'].includes(event.type)) return []
    const message = event.type === 'user/message' ? (event.data.message ?? event.data) : event.data.message
    const text = (message?.content ?? []).filter(p => p.type === 'text').map(p => p.text).join('\n')
    return text ? [{ seq: event.seq, role: message.role, text, requestId: message.source?.rpcId ?? event.data.source?.rpcId }] : []
  })
}

function stateView(state) {
  return { cursor: state.cursor, running: state.running, pendingInput: state.pendingInput,
    queuedRequestIds: state.queue?.map(item => item.rpcId ?? item.id) ?? null }
}

export function apply(ctx) {
  const run = promisify(execFile)
  const python = process.env.TASK_COORDINATOR_PYTHON || (process.platform === 'win32' ? 'python' : 'python3')
  const memoryScript = fileURLToPath(new URL('../scripts/memory.py', import.meta.url))
  ctx.tools.register({ name: 'coord_memory', description: 'Open, record, or archive a project handoff in the shared coordinator store.',
    parameters: { type: 'object', additionalProperties: false, required: ['action', 'project'], properties: {
      action: { type: 'string', enum: ['open', 'record', 'archive'] }, project: str, key: str, revision: integer,
      summary: str, scope: str, owner: str, source: str, phase: str, next: str, lesson: str } }, output,
    async execute(args, exec) {
      const fields = { open: [], record: ['key', 'revision', 'summary', 'scope', 'owner', 'source', 'phase', 'next', 'lesson'],
        archive: ['key', 'revision', 'summary', 'source'] }
      if (!Object.hasOwn(fields, args.action)) throw Error('Unknown memory operation.')
      const argv = ['-I', memoryScript, args.action, '--project=' + args.project]
      for (const field of fields[args.action]) {
        if (args[field] !== undefined) argv.push('--' + field + '=' + args[field])
      }
      try {
        const { stdout } = await run(python, argv,
          { windowsHide: true, signal: exec.signal, maxBuffer: 8 * 1024 * 1024 })
        return JSON.parse(stdout)
      } catch (error) {
        const diagnostic = error.stdout || error.stderr
        if (diagnostic) throw Error(String(diagnostic).trim())
        throw error
      }
    } })
  const api = ctx.sessionController
  const watches = new Map()
  const quiet = new Map()
  ctx.tools.register({ name: 'coord_focus',
    description: 'Hold peer notifications during discussion. Off returns a digest for this session only.',
    parameters: { type: 'object', additionalProperties: false, required: ['mode'],
      properties: { mode: { type: 'string', enum: ['on', 'status', 'off'] } } }, output,
    async execute({ mode }, exec) {
      const id = exec.agent?.id
      if (!id) throw Error('Requires a coordinating session.')
      if (mode === 'on' && !quiet.has(id)) quiet.set(id, new Map())
      const batch = quiet.get(id)
      if (mode === 'off') quiet.delete(id)
      return { focus: quiet.has(id), count: batch?.size ?? 0,
        ...(mode === 'off' ? { notices: [...(batch?.values() ?? [])] } : {}) }
    } })
  const lifetime = new AbortController()
  ctx.effect(() => () => { lifetime.abort(); watches.clear(); quiet.clear() })
  let polling = false

  const notify = async (w, kind, state) => {
    const held = quiet.get(w.owner)
    if (held) {
      held.set(w.id, { label: w.label, sessionId: w.peer, kind, cursor: state.cursor })
      return
    }
    const requestId = createHash('sha256').update(JSON.stringify([w.id, kind, state.cursor])).digest('hex')
    const text = `协调者通知 [${w.label}] 会话 ${w.peer} ${kind}。游标 ${state.cursor}。请先核实目标聊天及交付，再判断是否需要用户介入。`
    await api.prompt({ sessionId: w.owner, requestId, mode: 'queue', content: [{ type: 'text', text }] }, lifetime.signal)
  }
  async function inspect(w) {
    let state = await api.state({ sessionId: w.peer }, lifetime.signal)
    if (w.mode === 'dispatch' && !w.seenRequest) {
      if (state.queue?.some(item => item.rpcId === w.requestId)) w.seenRequest = true
      else {
        let beforeSeq
        do {
          const page = await api.page({ address: { kind: 'session', sessionId: w.peer }, maxMessages: 16, beforeSeq }, lifetime.signal)
          w.seenRequest = messages(page.records).some(m => m.requestId === w.requestId)
          beforeSeq = page.records[0]?.event.seq
          if (w.seenRequest || !page.hasMore || beforeSeq === undefined || beforeSeq <= w.cursor) break
        } while (!lifetime.signal.aborted)
      }
      if (!w.seenRequest) return
      state = await api.state({ sessionId: w.peer }, lifetime.signal)
    }
    const pending = state.pendingInput.join(',')
    if (state.running || state.cursor > w.cursor || state.queue?.length) w.started = true
    if (pending && pending !== w.pending) await notify(w, '需处理输入 ' + pending, state)
    w.pending = pending
    if (w.started && !state.running && !pending && !state.queue?.length) {
      await notify(w, '已空闲', state)
      w.status = 'finished'
    }
    delete w.error
  }
  const ticker = setInterval(async () => {
    if (polling || lifetime.signal.aborted) return
    polling = true
    try {
      for (const w of watches.values()) {
        if (w.status === 'watching') {
          try { await inspect(w) } catch (e) { w.error = String(e.message || e) }
        }
      }
    } finally { polling = false }
  }, 2000)
  ticker.unref()
  ctx.effect(() => () => clearInterval(ticker))
  async function roster(exec) {
    const { items } = await api.list({}, exec.signal)
    return items.filter(s => s.sessionId !== exec.agent.id && s.origin !== 'subagent'
      && !ctx.workspaceRegistry.archivedSessionIds.includes(s.sessionId))
  }
  function register(name, description, properties, required, run) {
    ctx.tools.register({ name, description, parameters: { type: 'object', properties, required, additionalProperties: false }, output,
      async execute(args, exec) {
        if (!exec.agent) throw Error('Requires a coordinating session.')
        const items = await roster(exec)
        if (args.sessionId && !items.some(s => s.sessionId === args.sessionId)) throw Error('Target is not an active-list peer chat.')
        return run(args, exec, items)
      } })
  }
  register('coord_list', 'List ordinary peer chats in the specified project directory.', { project: str }, ['project'],
    ({ project }, _, items) => ({ items: items.filter(s => s.cwd && resolve(s.cwd).toLowerCase() === resolve(project).toLowerCase())
      .map(s => ({ sessionId: s.sessionId, cwd: s.cwd, title: s.projections?.values?.title, running: s.running })) }))
  register('coord_read', 'Read recent visible messages and check pending inputs and queue IDs.', { ...target, beforeSeq: integer }, ['sessionId'],
    async ({ sessionId, beforeSeq }, { signal }) => {
      const page = await api.page({ address: { kind: 'session', sessionId }, beforeSeq, maxMessages: 8 }, signal)
      const state = await api.state({ sessionId }, signal)
      return { state: stateView(state), messages: messages(page.records), beforeSeq: page.records[0]?.event.seq, hasMore: page.hasMore }
    })
  register('coord_watch', 'Register or check a peer-chat watch before dispatch. The host queues input-required and idle notifications to this coordinator while mounted.',
    { ...target, decisionRevision: str, mode: { type: 'string', enum: ['dispatch', 'observe'] } }, ['sessionId', 'decisionRevision'],
    async ({ sessionId, decisionRevision, mode = 'dispatch' }, exec) => {
      if (!decisionRevision.trim()) throw Error('Source revision required.')
      const id = createHash('sha256').update(JSON.stringify([exec.agent.id, sessionId, decisionRevision, mode])).digest('hex')
      let w = watches.get(id)
      if (!w) {
        const state = await api.state({ sessionId }, exec.signal)
        w = watches.get(id) ?? { id, owner: exec.agent.id, peer: sessionId, label: decisionRevision, mode, status: mode === 'dispatch' ? 'awaiting-dispatch' : 'watching',
          cursor: state.cursor, started: state.running || Boolean(state.queue?.length), pending: '' }
        watches.set(id, w)
      }
      return { watchId: id, sessionId, status: w.status, afterSeq: w.cursor, error: w.error }
    })
  register('coord_send', 'Queue an authorized work order. Reuse the same source/revision key and exact text for retries.',
    { ...target, decisionRevision: str, text: str }, ['sessionId', 'decisionRevision', 'text'],
    async ({ sessionId, decisionRevision, text }, exec) => {
      if (!decisionRevision.trim() || !text.trim()) throw Error('Source revision and message are required.')
      const requestId = createHash('sha256').update(JSON.stringify([sessionId, decisionRevision])).digest('hex')
      const content = [{ type: 'text', text: '协调者转达 [' + decisionRevision + ']\n' + text }]
      const result = await api.prompt({ sessionId, requestId, mode: 'queue', content }, exec.signal)
      const watchId = createHash('sha256').update(JSON.stringify([exec.agent.id, sessionId, decisionRevision, 'dispatch'])).digest('hex')
      const w = watches.get(watchId)
      if (result.accepted && w?.status === 'awaiting-dispatch') {
        w.requestId = requestId
        w.started = true
        w.status = 'watching'
      }
      return { ...result, sessionId, requestId, watchStatus: w?.status }
    })
  register('coord_wait', 'Wait up to 30 seconds for a peer chat, returning assistant output after the specified cursor.',
    { ...target, afterSeq: integer }, ['sessionId', 'afterSeq'],
    async ({ sessionId, afterSeq }, { signal }) => {
      const r = await api.wait({ sessionId, afterSeq, timeoutMs: 30000, maxMessages: 6 }, signal)
      return { reason: r.reason, state: stateView(r.state), messages: messages(r.output.records), truncated: r.output.truncated }
    })
}
