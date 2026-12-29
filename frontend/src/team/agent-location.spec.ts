// @vitest-environment jsdom
import {expect,it,afterEach,vi} from 'vitest'
import {flushPromises,mount,enableAutoUnmount} from '@vue/test-utils'
import {QueryClient,VueQueryPlugin} from '@tanstack/vue-query'
import {command,get} from '../api'
import AgentSettings from './AgentSettings.vue'

vi.mock('../api',()=>({command:vi.fn(),get:vi.fn()}))
enableAutoUnmount(afterEach)
afterEach(()=>{vi.resetAllMocks();vi.unstubAllGlobals()})

async function settings(preview:boolean){
  const agent={command:'codex',preview,source:'path',catalog:'builtin',supported:true,enabled:true,
    preferred:false,is_default:true,model:'',effort:'',stale:false,config_revision:'abc',calls_enabled:false}
  vi.mocked(get).mockResolvedValue([
    {name:'Codex',mode:'cli',provider:'CODEX',installed:true,agent,models:[{id:'small',efforts:[]}],revision:'a'},
    {name:'Claude',mode:'cli',provider:'CLAUDE',installed:false,agent:{...agent,source:'missing',command:'claude',is_default:false},models:[],revision:'b'},
  ])
  const view=mount(AgentSettings,{global:{plugins:[[VueQueryPlugin,{queryClient:new QueryClient()}]]}})
  await flushPromises()
  return view
}

it('distinguishes preview detection from executable configuration without sending a path',async()=>{
  const view=await settings(true)
  expect(view.text()).toContain('演示模式')
  expect(view.get('.agent-calls-note').text()).toContain('真实调用始终关闭')
  expect(view.get('.agent-calls-note').text()).not.toContain('FACTORLAB_ENABLE_MODEL_CALLS')
  expect(view.get('input[aria-label="启用 Codex"]').attributes('role')).toBe('switch')
  await view.get('button[aria-label="展开 Codex"]').trigger('click')
  const note=view.get('.command-help')
  expect(note.text()).toContain('FACTORLAB_AGENT_PATH')
  expect(note.text()).not.toContain('FACTORLAB_AGENT_EXECUTABLES')
  expect(note.find('input').exists()).toBe(false)
  await view.get('button[aria-label="切换未检测到的智能体"]').trigger('click')
  expect(view.get('.agent-undetected').text()).toContain('claude')
  expect(command).not.toHaveBeenCalled()
  expect(get).toHaveBeenCalledTimes(1)
})

it('prepares overrides for the selected agent only and never persists a local command',async()=>{
  const view=await settings(false)
  const writeText=vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator',{clipboard:{writeText}})
  await view.get('button[aria-label="展开 Codex"]').trigger('click')
  await view.get('button[aria-label="切换未检测到的智能体"]').trigger('click')
  const editor=view.find('.agent-undetected .command-help')
  expect(editor.exists()).toBe(true)
  const path=editor.get('input')
  const copy=editor.get('button')
  expect(copy.attributes('disabled')).toBeDefined()
  await path.setValue('relative/claude')
  expect(editor.text()).toContain('绝对路径')
  await path.setValue('/opt/CLI Tools/claude')
  await copy.trigger('click')
  expect(writeText).toHaveBeenCalledTimes(1)
  expect(JSON.parse(writeText.mock.calls[0][0])).toEqual({CLAUDE:'/opt/CLI Tools/claude'})
  expect(view.get('.agent-detected').text()).not.toContain('/opt/CLI Tools')
  writeText.mockRejectedValueOnce(new Error('PRIVATE'))
  await copy.trigger('click')
  await flushPromises()
  expect(editor.text()).toContain('手动复制')
  expect(editor.text()).not.toContain('PRIVATE')
  await editor.trigger('toggle')
  expect((path.element as HTMLInputElement).value).toBe('')
  expect(command).not.toHaveBeenCalled()
  expect(get).toHaveBeenCalledTimes(1)
})
