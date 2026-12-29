// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest'
import {
  enableAutoUnmount,
  flushPromises,
  mount,
  type DOMWrapper,
  type VueWrapper,
} from '@vue/test-utils'
import ProfileList from './ProfileList.vue'
import { command } from '../api'
import { reasonLabel } from './team'

vi.mock('../api', () => ({ command: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => vi.resetAllMocks())

const profiles = [
  {
    id: 'abcdefghijklmnop',
    name: 'CLI 本机',
    model: 'qwen',
    mode: 'cli',
    provider: 'CODEX',
    effort: 'high',
  },
  { id: '1234567890abcdef', name: '人工配置', model: 'manual', mode: 'manual' },
]

it('checks profile statically and shows results', async () => {
  vi.mocked(command).mockResolvedValueOnce({
    ok: true,
    ready: true,
    reason: 'CONFIGURED',
  })
  const wrapper = mount(ProfileList, { props: { profiles } })
  expect(wrapper.text()).toContain('qwen · CODEX · CLI')
  expect(wrapper.text()).toContain('强度 high')
  const staticButtons = wrapper
    .findAll('button')
    .filter((item) => item.text().trim() === '静态检查')
  expect(staticButtons).toHaveLength(1)
  const staticButton = staticButtons[0]
  await staticButton.trigger('click')
  await flushPromises()
  expect(command).toHaveBeenLastCalledWith('team', 'check', {
    profile_id: 'abcdefghijklmnop',
  })
  expect(wrapper.text()).toContain(
    '静态检查通过：配置完整（仅检查配置，未实际连接）',
  )
  vi.mocked(command).mockResolvedValueOnce({
    ok: true,
    ready: false,
    reason: 'ENDPOINT_MISSING',
  })
  await staticButton.trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('静态检查未通过：缺少服务地址环境变量')
  vi.mocked(command).mockRejectedValueOnce(new Error('检查失败'))
  await staticButton.trigger('click')
  await flushPromises()
  expect(wrapper.find('[role="alert"]').text()).toContain('检查失败')
  expect(wrapper.findAll('button').filter((item) => item.text().trim() === '测试连接')).toHaveLength(1)
})

it('confirms paid trial before calling the model', async () => {
  const wrapper = mount(ProfileList, { props: { profiles } })
  const trialButtons = wrapper
    .findAll('button')
    .filter((item) => item.text().trim() === '试调')
  expect(trialButtons).toHaveLength(1)
  await trialButtons[0].trigger('click')
  await flushPromises()
  expect(command).not.toHaveBeenCalled()
  expect(wrapper.text()).toContain('可能产生费用')
  const confirm = () =>
    wrapper.findAll('button').find((item) => item.text().trim() === '确认试调')
  const cancel = () =>
    wrapper.findAll('button').find((item) => item.text().trim() === '取消')
  expect(confirm()).toBeDefined()
  expect(cancel()).toBeDefined()
  await cancel()!.trigger('click')
  await flushPromises()
  expect(confirm()).toBeUndefined()
  expect(command).not.toHaveBeenCalled()

  await trialButtons[0].trigger('click')
  let release: (value: Record<string, unknown>) => void = () => {}
  vi.mocked(command).mockImplementationOnce(
    () =>
      new Promise<Record<string, unknown>>((resolve) => {
        release = resolve
      }),
  )
  await confirm()!.trigger('click')
  await flushPromises()
  expect(command).toHaveBeenLastCalledWith('team', 'test', {
    profile_id: 'abcdefghijklmnop',
  })
  expect(wrapper.text()).toContain('试调中…')
  release({ ok: true, ready: true, reason: 'MODEL_AVAILABLE' })
  await flushPromises()
  expect(wrapper.text()).toContain('实际试调通过：连接成功，模型可用')
  expect(wrapper.text()).not.toContain('试调中…')

  await trialButtons[0].trigger('click')
  vi.mocked(command).mockResolvedValueOnce({
    ok: true,
    ready: false,
    reason: 'TIMEOUT',
  })
  await confirm()!.trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('实际试调未通过：连接超时')

  await trialButtons[0].trigger('click')
  vi.mocked(command).mockRejectedValueOnce(new Error('试调失败'))
  await confirm()!.trigger('click')
  await flushPromises()
  expect(wrapper.find('[role="alert"]').text()).toContain('试调失败')
})

it('shows Chinese labels for stable check and trial codes', async () => {
  const wrapper = mount(ProfileList, { props: { profiles: [profiles[0]] } })
  async function click(text: string) {
    const button = wrapper.findAll('button').find((item) => item.text().trim() === text)
    expect(button, `button ${text} should exist`).toBeDefined()
    await button!.trigger('click')
    await flushPromises()
  }
  vi.mocked(command).mockResolvedValueOnce({ ok: true, ready: true, reason: 'READY' })
  await click('静态检查')
  expect(wrapper.text()).toContain('静态检查通过：已就绪')
  vi.mocked(command).mockResolvedValueOnce({ ok: true, ready: false, reason: 'CHANNEL_REVISION_STALE' })
  await click('静态检查')
  expect(wrapper.text()).toContain('静态检查未通过：模型通道已更新，请刷新后重试')
  vi.mocked(command).mockResolvedValueOnce({ ok: true, ready: false, reason: 'PROBE_TIMEOUT' })
  await click('测试连接')
  expect(wrapper.text()).toContain('实际探测未通过：连接检查超时')
  vi.mocked(command).mockResolvedValueOnce({ ok: true, ready: true, reason: 'TEST_PASSED' })
  await click('试调')
  await click('确认试调')
  expect(wrapper.text()).toContain('实际试调通过：试调成功')
  vi.mocked(command).mockResolvedValueOnce({ ok: true, ready: false, reason: 'TEST_INTERRUPTED' })
  await click('试调')
  await click('确认试调')
  expect(wrapper.text()).toContain('实际试调未通过：试调被中断')
  const labels: Record<string, string> = {
    TEST_FAILED: '试调失败',
    AUTH_MISSING: '缺少登录凭据',
    CHANNEL_UNSAFE: '模型通道未通过安全校验',
    PROBE_FAILED: '连接检查失败',
  }
  for (const [code, label] of Object.entries(labels)) {
    expect(reasonLabel(code)).toBe(label)
  }
})

it('labels channel probe and check reasons in Chinese and keeps static and trial actions', async () => {
  const channelProfiles = [
    {
      id: 'cmd000000000001',
      name: '本机命令',
      mode: 'command',
      provider: 'MYLOCAL',
      model: 'qwen',
      effort: 'low',
    },
    {
      id: 'compat000000001',
      name: '目录兼容',
      mode: 'compatible',
      provider: 'LOCAL',
      model: 'qwen',
    },
  ]
  const wrapper = mount(ProfileList, { props: { profiles: channelProfiles } })
  const buttonCount = (text: string) =>
    wrapper.findAll('button').filter((item) => item.text().trim() === text).length
  expect(buttonCount('静态检查')).toBe(2)
  expect(buttonCount('测试连接')).toBe(2)
  expect(buttonCount('试调')).toBe(2)
  expect(buttonCount('调整')).toBe(2)
  vi.mocked(command).mockResolvedValueOnce({
    ok: true,
    ready: false,
    reason: 'PROBE_UNVERIFIED',
  })
  await wrapper
    .findAll('button')
    .filter((item) => item.text().trim() === '测试连接')[0]
    .trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('实际探测未验证：仅核对登记，需试调确认（PROBE_UNVERIFIED）')
  const labels: Record<string, string> = {
    CHANNEL_UNKNOWN: '未找到对应的模型通道',
    CHANNEL_NOT_INSTALLED: '模型通道未安装或不可执行',
    CHANNEL_MODEL_UNAVAILABLE: '模型不在通道模型清单中',
    CHANNEL_EFFORT_UNAVAILABLE: '强度不在模型支持列表中',
    CHANNEL_TIMEOUT: '模型通道调用超时',
    CHANNEL_OUTPUT_TOO_LARGE: '模型通道输出过大',
    CHANNEL_EXIT_FAILED: '模型通道进程异常退出',
    CHANNEL_OUTPUT_INVALID: '模型通道输出格式无效',
    CHANNEL_EMPTY_RESPONSE: '模型通道未返回内容',
    CHANNEL_PROMPT_INVALID: '发送给模型通道的内容无效',
    CHANNEL_RUN_FAILED: '模型通道启动失败',
  }
  for (const [code, label] of Object.entries(labels)) {
    expect(reasonLabel(code)).toBe(label)
  }
})

it('shows default-on notice and disabled model call reason', async () => {
  const wrapper = mount(ProfileList, { props: { profiles } })
  const text = wrapper.text()
  expect(text).toContain('按项目保存')
  expect(text).toContain('普通项目默认允许真实外部调用')
  expect(text).toContain('宿主可显式禁用')
  expect(text).toContain('内置演示始终关闭')
  expect(text).toContain('静态检查只检查配置，不会连接模型')
  expect(text).toContain('连接测试点击后即探测')
  expect(text).toContain('试调可能产生费用，确认后才会发起')
  expect(text).not.toContain('默认关闭')
  expect(text).not.toContain('FACTORLAB_ENABLE_MODEL_CALLS')
  const click = async (label: string) => {
    const button = wrapper.findAll('button').find((item) => item.text().trim() === label)
    expect(button, `button ${label} should exist`).toBeDefined()
    await button!.trigger('click')
    await flushPromises()
  }
  vi.mocked(command).mockResolvedValueOnce({
    ok: true,
    ready: false,
    reason: 'MODEL_CALLS_DISABLED',
  })
  await click('测试连接')
  expect(wrapper.text()).toContain(
    '实际探测未通过：真实模型调用已关闭（宿主显式禁用或处于演示模式）',
  )
  vi.mocked(command).mockResolvedValueOnce({
    ok: true,
    ready: false,
    reason: 'MODEL_CALLS_DISABLED',
  })
  await click('试调')
  expect(wrapper.text()).toContain('可能产生费用')
  expect(wrapper.text()).toContain('确认后才会发起调用')
  expect(wrapper.text()).toContain('内置演示模式')
  expect(wrapper.text()).not.toContain('FACTORLAB_ENABLE_MODEL_CALLS')
  await click('确认试调')
  expect(wrapper.text()).toContain(
    '实际试调未通过：真实模型调用已关闭（宿主显式禁用或处于演示模式）',
  )
})

it('names the trial target and clears confirmation without duplicate requests', async () => {
  let finish!: (value: object) => void
  const pending = new Promise((resolve) => {
    finish = () => resolve({ ok: true, ready: true, reason: 'TEST_PASSED' })
  })
  const wrapper = mount(ProfileList, {
    props: { profiles, confirmationEpoch: 0 },
  })
  const button = (scope: VueWrapper | DOMWrapper<Element>, text: string) =>
    scope.findAll('button').find((item) => item.text().trim() === text)!
  const trial = () => button(wrapper, '试调')

  await trial().trigger('click')
  let panel = wrapper.find('.trial-confirm')
  expect(panel.exists()).toBe(true)
  expect(panel.text()).toContain('CLI 本机')
  expect(panel.text()).toContain('模型 qwen')
  expect(panel.text()).toContain('强度 high')
  expect(panel.text()).toContain('通道 CODEX')
  expect(panel.text()).toContain('版本 abcdefghij')
  expect(command).not.toHaveBeenCalled()
  await button(panel, '取消').trigger('click')
  expect(wrapper.find('.trial-confirm').exists()).toBe(false)
  expect(command).not.toHaveBeenCalled()

  await trial().trigger('click')
  panel = wrapper.find('.trial-confirm')
  vi.mocked(command).mockImplementationOnce(() => pending as never)
  const confirm = () => button(panel, '确认试调')
  const first = confirm().trigger('click')
  const second = confirm().trigger('click')
  await Promise.all([first, second])
  expect(command).toHaveBeenCalledTimes(1)
  finish({ ok: true, ready: true, reason: 'TEST_PASSED' })
  await flushPromises()
  await flushPromises()
  expect(wrapper.text()).toContain('实际试调通过：试调成功')

  await trial().trigger('click')
  expect(wrapper.find('.trial-confirm').exists()).toBe(true)
  await button(wrapper, '调整').trigger('click')
  expect(wrapper.find('.trial-confirm').exists()).toBe(false)
  expect(wrapper.emitted('adjust')).toHaveLength(1)

  await trial().trigger('click')
  expect(wrapper.find('.trial-confirm').exists()).toBe(true)
  await wrapper.setProps({ profiles: [...profiles], confirmationEpoch: 1 } as never)
  expect(wrapper.find('.trial-confirm').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('实际试调通过')

  await trial().trigger('click')
  expect(wrapper.find('.trial-confirm').exists()).toBe(true)
  await wrapper.setProps({
    profiles: [{ ...profiles[0], effort: 'low' }],
    confirmationEpoch: 2,
  } as never)
  expect(wrapper.find('.trial-confirm').exists()).toBe(false)
  expect(command).toHaveBeenCalledTimes(1)
  wrapper.unmount()
})

it('keeps results per action and discards stale responses for changed targets', async () => {
  const wrapper = mount(ProfileList, {
    props: { profiles: [profiles[0]], confirmationEpoch: 0 },
  })
  const button = (text: string) =>
    wrapper.findAll('button').find((item) => item.text().trim() === text)!
  vi.mocked(command).mockRejectedValueOnce(new Error('检查失败'))
  await button('静态检查').trigger('click')
  await flushPromises()
  expect(wrapper.find('[role="alert"]').text()).toContain('检查失败')

  vi.mocked(command).mockResolvedValueOnce({
    ok: true,
    ready: true,
    reason: 'MODEL_AVAILABLE',
  })
  await button('测试连接').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('实际探测通过：连接成功，模型可用')
  expect(wrapper.text()).toContain('检查失败')
  expect(wrapper.find('[role="alert"]').text()).toContain('检查失败')

  let finish!: (value: object) => void
  vi.mocked(command).mockImplementationOnce(
    () => new Promise((resolve) => { finish = resolve }),
  )
  await button('测试连接').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('测试中…')
  await wrapper.setProps({
    profiles: [{ ...profiles[0], effort: 'low' }],
  } as never)
  finish({ ok: true, ready: true, reason: 'TEST_PASSED' })
  await flushPromises()
  await flushPromises()
  expect(wrapper.text()).not.toContain('实际探测通过')
  await wrapper.setProps({ profiles: [{ ...profiles[0] }] } as never)
  expect(wrapper.text()).not.toContain('实际探测通过')
  wrapper.unmount()
})

it('clears results and ignores late responses when profile loading fails', async () => {
  const wrapper = mount(ProfileList, {
    props: { profiles: [profiles[0]], confirmationEpoch: 0 },
  })
  const button = (text: string) =>
    wrapper.findAll('button').find((item) => item.text().trim() === text)!
  const confirmTrial = () =>
    wrapper
      .find('.trial-confirm')
      .findAll('button')
      .find((item) => item.text().trim() === '确认试调')!
  vi.mocked(command).mockResolvedValueOnce({
    ok: true,
    ready: true,
    reason: 'TEST_PASSED',
  })
  await button('试调').trigger('click')
  await confirmTrial().trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('实际试调通过：试调成功')

  await wrapper.setProps({ error: '配置读取失败' } as never)
  expect(wrapper.text()).not.toContain('实际试调通过')
  await wrapper.setProps({ error: '' } as never)
  expect(wrapper.text()).not.toContain('实际试调通过')

  let finish!: (value: object) => void
  vi.mocked(command).mockImplementationOnce(
    () => new Promise((resolve) => { finish = resolve }),
  )
  await button('试调').trigger('click')
  await confirmTrial().trigger('click')
  await flushPromises()
  await wrapper.setProps({ error: '配置读取失败' } as never)
  finish({ ok: true, ready: true, reason: 'TEST_PASSED' })
  await flushPromises()
  await flushPromises()
  await wrapper.setProps({ error: '' } as never)
  expect(wrapper.text()).not.toContain('实际试调通过')

  await button('试调').trigger('click')
  expect(wrapper.find('.trial-confirm').exists()).toBe(true)
  await wrapper.setProps({ error: '再次失败' } as never)
  expect(wrapper.find('.trial-confirm').exists()).toBe(false)
  wrapper.unmount()
})

it('retires earlier successes and late probes when the profile stops validating', async () => {
  const view = mount(ProfileList, {props:{profiles}})
  const click = async (text:string) => {
    await view.findAll('button').find(b => b.text().trim() === text)!.trigger('click')
    await flushPromises()
  }
  const api = vi.mocked(command)
  api.mockResolvedValueOnce({ready:true,reason:'TEST_PASSED'})
  await click('试调')
  await click('确认试调')
  expect(view.text()).toContain('实际试调通过')
  let release!: (value:unknown) => void
  api.mockImplementationOnce(() => new Promise(resolve => {release=resolve}))
  await click('测试连接')
  await click('试调')
  api.mockResolvedValueOnce({ready:false,reason:'CHANNEL_REVISION_STALE'})
  await click('静态检查')
  expect(view.text()).not.toContain('实际试调通过')
  expect(view.find('.trial-confirm').exists()).toBe(false)
  expect(view.text()).toContain('CHANNEL_REVISION_STALE')
  release({ready:true,reason:'READY'})
  await flushPromises()
  expect(view.text()).not.toContain('实际探测通过')
  expect(api).toHaveBeenCalledTimes(3)
  api.mockResolvedValueOnce({ready:false,reason:'CHANNEL_MODEL_UNAVAILABLE'})
  await click('静态检查')
  expect(view.text()).toContain('模型不在通道模型清单中（CHANNEL_MODEL_UNAVAILABLE）')
  api.mockResolvedValueOnce({ready:false,reason:'UNKNOWN_RESULT'})
  await click('静态检查')
  expect(view.text()).toContain('未识别的结果（UNKNOWN_RESULT）')
  api.mockResolvedValueOnce({ready:false,reason:'real command /private/do-not-display'})
  await click('测试连接')
  expect(view.text()).not.toContain('do-not-display')
})

it('does not revive old replies when a removed target reappears', async () => {
  const view = mount(ProfileList, {props:{profiles}})
  const check = () => view.findAll('button').find(b => b.text().trim() === '静态检查')!
  let fail!: (error:Error) => void
  vi.mocked(command).mockImplementationOnce(() => new Promise((_,reject) => {fail=reject}))
  await check().trigger('click')
  await view.setProps({profiles:[]})
  await view.setProps({profiles})
  fail(new Error('已过期结果'))
  await flushPromises()
  expect(view.text()).not.toContain('已过期结果')
  expect(check().attributes('disabled')).toBeUndefined()
})

it('separates unverified registration from a failed connection', async () => {
  const view = mount(ProfileList,{props:{profiles}})
  const probe = () => view.findAll('button').find(item => item.text().trim() === '测试连接')!
  vi.mocked(command).mockResolvedValueOnce({ready:false,reason:'PROBE_UNVERIFIED'})
    .mockResolvedValueOnce({ready:false,reason:'PROBE_FAILED'})
  await probe().trigger('click')
  await flushPromises()
  expect(view.get('.probe-result').text()).toContain('未验证')
  expect(view.get('.probe-result').classes()).not.toContain('negative')
  expect(view.get('.probe-result').text()).not.toContain('未通过')
  await probe().trigger('click')
  await flushPromises()
  expect(view.get('.probe-result').classes()).toContain('negative')
  expect(view.get('.probe-result').text()).toContain('实际探测未通过：连接检查失败（PROBE_FAILED）')
})

it('shows a single qualified notice instead of failing a cancelled or uncertain trial', async () => {
  const view = mount(ProfileList, {props:{profiles}})
  const click = async (label: string) => {
    await view.findAll('button').find(b => b.text().trim() === label)!.trigger('click')
    await flushPromises()
  }
  const invoke = vi.mocked(command)
  for (const message of ['结果尚未确认', '本次未提交']) {
    invoke.mockRejectedValueOnce(new Error(message))
    await click('试调')
    await click('确认试调')
    expect(view.get('[role=alert]').text()).toContain('实际试调')
    expect(view.get('[role=alert]').text()).toContain(message)
    expect(view.text()).not.toMatch(/实际试调未通过|未知结果/)
  }
  invoke.mockRejectedValueOnce(new Error('结果尚未确认'))
  await click('静态检查')
  expect(view.get('[role=alert]').text()).toContain('静态检查')
  invoke.mockRejectedValueOnce(new Error('本次未提交'))
  await click('测试连接')
  expect(view.text()).toContain('实际探测 · 本次未提交')
  expect(view.text()).not.toMatch(/未通过|未知结果/)
  invoke.mockResolvedValueOnce({ready:false,reason:'TEST_FAILED'})
  await click('试调')
  await click('确认试调')
  expect(view.text()).toContain('实际试调未通过')
  expect(invoke).toHaveBeenCalledTimes(5)
})
