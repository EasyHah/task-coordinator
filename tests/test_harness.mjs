import {pathToFileURL} from 'node:url'
import {resolve} from 'node:path'
import {strict as assert} from 'node:assert'
const {apply} = await import(pathToFileURL(resolve(process.argv[2],'harness/sessions.mjs')))
import {mkdtempSync, rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
const sandbox = mkdtempSync(resolve(tmpdir(), 'coordinator-test-'))
process.env.TASK_COORDINATOR_MEMORY_DIR = sandbox
let memory
const dispose=[]
apply({effect: fn=>dispose.push(fn()),tools:{register:tool=>{if(tool.name==='coord_memory') memory=tool}}})
try {
const exec={signal:new AbortController().signal}
const message={project:'inbox',action:'record',key:'mock',revision:1,summary:'收到回执',owner:'mock',scope:'仅模拟',source:'测试',phase:'待验收',next:'检查工程'}
assert.equal((await memory.execute(message,exec)).ok,true)
const r=await memory.execute({project:'inbox',action:'open'},exec)
assert.equal(r.active[0].phase,message.phase)
assert.equal(r.active[0].next,message.next)
console.log('PASS isolated Harness adapter -> project memory')
} finally {
  dispose.forEach(f => f())
  rmSync(sandbox, {recursive: true, force: true})
}
