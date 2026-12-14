import {pathToFileURL} from 'node:url'
import {resolve} from 'node:path'
import {strict as assert} from 'node:assert'
const {apply} = await import(pathToFileURL(resolve(process.argv[2],'harness/sessions.mjs')))
import {mkdtempSync, realpathSync, rmSync, writeFileSync} from 'node:fs'
import {tmpdir} from 'node:os'
const sandbox = mkdtempSync(resolve(tmpdir(), 'coordinator-test-'))
process.env.TASK_COORDINATOR_MEMORY_DIR = resolve(sandbox, 'memory')
process.env.TASK_COORDINATOR_PROFILE = resolve(sandbox, 'profile.md')
const tools = {}
const notifications = []
let running = true
const dispose=[]
apply({effect: fn=>dispose.push(fn()),tools:{register:tool=>{tools[tool.name]=tool}},
  workspaceRegistry: {archivedSessionIds: []},
  sessionController: {
    list:async()=>({items:[{sessionId:'peer'}]}),
    state:async()=>({cursor:running?0:1,running,pendingInput:[]}),
    prompt:async args=>{notifications.push(args); return {accepted:true}}
  }})
const memory=tools.coord_memory
try {
const exec={signal:new AbortController().signal}
writeFileSync(process.env.TASK_COORDINATOR_PROFILE, 'Local preference for test only')
const message={project:'inbox',action:'record',key:'mock',revision:1,summary:'收到回执',owner:'mock',scope:'仅模拟',source:'测试',phase:'待验收',next:'检查工程'}
assert.equal((await memory.execute(message,exec)).ok,true)
const r=await memory.execute({project:'inbox',action:'open'},exec)
assert.equal(r.active[0].phase,message.phase)
assert.equal(r.active[0].next,message.next)
assert.equal(realpathSync(r.profile_path), realpathSync(process.env.TASK_COORDINATOR_PROFILE))
assert.ok(!JSON.stringify(r).includes('Local preference for test only'))
console.log('PASS isolated Harness adapter -> project memory and external profile location')
const lead={...exec,agent:{id:'lead'}}
const other={...exec,agent:{id:'other'}}
const focus=async (mode,who=lead)=>tools.coord_focus.execute({mode}, who)
assert.equal((await focus('on')).focus,true)
assert.equal((await focus('status',other)).focus,false)
await tools.coord_watch.execute({sessionId:'peer',decisionRevision:'job1', mode:'observe'},lead)
running=false
await new Promise(resolve=>setTimeout(resolve,2300))
assert.equal(notifications.length,0)
assert.equal((await focus('status')).count,1)
assert.equal((await focus('off')).notices[0].sessionId,'peer')
assert.equal((await focus('off')).count,0)
console.log('PASS Harness holds idle event for one coordinator and resumes with a digest')
} finally {
  dispose.forEach(f => f())
  rmSync(sandbox, {recursive: true, force: true})
}
