const { chromium } = require('playwright')
const { spawn } = require('node:child_process')
const { strict: assert } = require('node:assert')
const { mkdir, writeFile, readFile } = require('node:fs/promises')
const { createHash } = require('node:crypto')
const dir = process.env.EULER_EVIDENCE || 'artifacts/v3/browser'
const sha = (b) => createHash('sha256').update(b).digest('hex')
async function run(mode) {
  const fail = mode === 'retry'
  const n = mode === 'five' ? 5 : mode === 'two' ? 2 : 3
  const port = 18140 + ['auto', 'retry', 'two', 'five', 'timeline'].indexOf(mode)
  const url = 'http://127.0.0.1:' + port
  const args = ['tests/server_v3.py', '--port', String(port), '--shots', String(n)]
  if (fail) args.push('--fail')
  if (mode === 'timeline') args.push('--timeline')
  const server = spawn('.venv/bin/python', args, {
    env: { ...process.env, PYTHONPATH: '.', H3_API_KEY: '' },
    stdio: 'inherit',
  })
  let browser, p
  const errors = [],
    result = { mode, checks: [], real: 0 }
  try {
    await mkdir(dir, { recursive: true })
    for (let i = 0; i < 80; i++) {
      if (server.exitCode !== null) throw Error('fixture did not start')
      try {
        if ((await fetch(url + '/api/session')).ok) break
      } catch {}
      await new Promise((r) => setTimeout(r, 150))
    }
    browser = await chromium.launch({ channel: 'chrome', headless: true })
    const c = await browser.newContext({ viewport: { width: 1440, height: 960 }, locale: 'zh-CN' })
    c.setDefaultTimeout(18000)
    const open = async (hash = '') => {
      p = await c.newPage()
      p.on('pageerror', (e) => errors.push(e.message))
      await p.goto(url + '/studio.html' + hash)
    }
    const click = (selector) => p.locator(selector).first().click()
    const act = (name) => click('[data-act="' + name + '"]')
    const snap = async (name) => {
      await p.waitForTimeout(300)
      await p.screenshot({ path: dir + '/' + mode + '-' + name + '.png', fullPage: true })
      assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'overflow ' + name)
    }
    const wait = (selector) => p.locator(selector).first().waitFor({ timeout: 120000 })
    const get = async (path) => (await c.request.get(url + '/api/drafts' + path)).json()
    const check = async (state, count) => {
      for (let i = 0; i < 440; i++) {
        const d = await get('/' + result.id)
        if (d.state === state) {
          assert.equal(d.submissions, count)
          result.checks.push([d.state, count, d.current.version])
          console.log(mode, result.id, d.state, count, d.current.version)
          return d
        }
        if (i === 439 || !['生成中', '合成中', '取数中', '策划中'].includes(d.state))
          throw Error(JSON.stringify([state, d.state, d.error]))
        await p.waitForTimeout(300)
      }
    }
    await open('#list')
    await wait('.empty a')
    await snap('empty')
    await click('a[href="#pick"]')
    await wait('#q')
    await p.fill('#q', fail ? '音箱' : '3680291754062810351')
    await click('.search button')
    if (fail) await click('.pick')
    await wait('#sku')
    assert(await p.isDisabled('[data-act=start]'))
    await p.selectOption('#sku', '1')
    await wait('.gallery img')
    await p.reload()
    await wait('.gallery img')
    assert.equal(await p.inputValue('#sku'), '1')
    for (const id of ['planning', 'video', ...(fail || mode === 'timeline' ? ['pre'] : [])])
      await p.check('#' + id)
    await snap('pick')
    await act('start')
    await wait('.row a')
    result.id = (await get('')).items[0].id
    await p.close()
    await open('#list')
    if (fail) {
      await check('待确认分镜', 0)
      await p.reload()
      await wait('.row a')
      await snap('draft')
      await click('.row a')
      await wait('[data-act=confirm]')
      await snap('plan')
      await click('.scene[data-i="1"] a')
      await p.fill('#narration', '请看顶部按键。')
      await click('a.btn:has-text("取消")')
      await click('.scene[data-i="1"] a')
      assert.equal(await p.inputValue('#narration'), '看看顶部按键。')
      await p.fill('#narration', '请看顶部按键。')
      await act('save')
      await act('confirm')
      await check('部分失败', 3)
      await wait('[data-act="retrieve:S2"]')
      await snap('partial')
      await act('retrieve:S2')
      await wait('main .badge:has-text("生成中"),main .badge:has-text("合成中"),main .badge:has-text("待审核")')
    }
    if (mode === 'timeline') {
      let draft = await check('待确认分镜', 0)
      const path = url + '/api/drafts/' + result.id
      assert(draft.current.shots.every(s => s.voice === 'original' && s.sound_prompt.includes(s.narration)))
      await p.reload()
      await click('.row a')
      await act('confirm')
      await wait('main .badge:has-text("生成中"),main .badge:has-text("合成中")')
      const done = await check('待审核', 3)
      assert.deepEqual(
        done.current.result.timeline.map((t) => t.frames),
        [120, 120, 96],
      )
      await wait('#movie')
      await click('.scene[data-i="2"] b')
      assert.equal(await p.locator('#movie').evaluate((v) => v.currentTime), 10)
      await p.locator('#movie').evaluate(async (v) => {
        v.currentTime = 0
        await v.play()
        await new Promise((r) => (v.onended = r))
      })
      await p.locator('#movie').evaluate(async (v) => {
        await v.play()
        v.pause()
      })
      await snap('replay')
      assert.deepEqual(errors, [])
      result.preview = done.current.result.check
      await writeFile(dir + '/timeline.json', JSON.stringify(result, null, 2))
      await writeFile(
        dir + '/timeline.mp4',
        await (await c.request.get(path + '/media/' + done.current.result.video)).body(),
      )
      return
    }
    const first = await check('待审核', n)
    assert.equal(first.selection.sku_id, '123456789012345678901')
    if (!fail) {
      await p.reload()
      await wait('.row a')
      await snap('draft')
      await click('.row a')
    }
    await wait('#movie')
    await p
      .locator('#movie')
      .evaluate((v) => (v.readyState >= 2 ? true : new Promise((r) => (v.onloadeddata = () => r(true)))))
    await snap('work')
    await click('.scene[data-i="1"] b')
    await wait('.scene.active[data-i="1"]')
    assert(
      Math.abs(
        (await p.locator('#movie').evaluate((x) => x.currentTime)) -
          first.current.result.timeline[1].start_frame / 24,
      ) < 0.1,
    )
    await p.locator('#movie').evaluate((v) => {
      v.muted = true
      v.currentTime = 0
      v.play()
    })
    await p.waitForTimeout(400)
    await p.locator('#movie').evaluate((v) => v.pause())
    await p.locator('#movie').evaluate((v) => {
      v.currentTime = v.duration - 0.3
      v.muted = false
      return v.requestFullscreen()
    })
    await wait('.scene.active[data-i="' + (n - 1) + '"]')
    await p.evaluate(() => document.exitFullscreen())
    await p.setViewportSize({ width: 360, height: 800 })
    await snap('mobile')
    await p.setViewportSize({ width: 1440, height: 960 })
    if (mode === 'five') {
      await act('title')
      await p.fill('#title', '随行蓝牙音箱，橙色编织网面与顶部按键。'.repeat(3))
      await act('save-title')
      await wait('h1:has-text("橙色编织网面")')
      await snap('long')
      await p.setViewportSize({ width: 360, height: 800 })
      await snap('long-mobile')
      await p.setViewportSize({ width: 1440, height: 960 })
    }
    if (mode === 'auto') {
      await click('a[href^="#snapshot"]')
      await wait('main .gallery')
      await snap('snapshot')
      await click('.back')
      await wait('#movie')
      await click('a[href^="#history"]')
      await snap('history')
      await click('.back')
      await wait('#movie')
      await p.locator('video[data-clip="1"]').click()
      await wait('dialog video')
      await act('cancel')
      await click('.back')
      await act('filter:待审核')
      await wait('.row a')
      await p.reload()
      await wait('.filters button.active:has-text("待审核")')
      await click('.row a')
      await wait('#movie')
    }
    if (fail) {
      await click('.scene[data-i="1"] a')
      await act('closeup')
      await snap('edit')
      await act('save')
      await wait('main .board')
      await check('待比较', 4)
      await click('a[href^="#compare"]')
      await snap('compare')
      await act('adopt')
      await wait('main .board')
      const edited = await check('待审核', 4)
      assert.deepEqual(
        first.current.result.timeline.map((t) => t.audio.sha256),
        edited.current.result.timeline.map((t) => t.audio.sha256),
      )
      await wait('#movie')
      await click('.scene[data-i="1"] a')
      await act('text-tab')
      await act('sync')
      await p.fill('#subtitle', '顶部按键。')
      await snap('text')
      await act('save')
      await wait('main .board')
      const sub = await check('待审核', 4)
      assert.deepEqual(
        sub.current.result.timeline.map((t) => t.audio.sha256),
        edited.current.result.timeline.map((t) => t.audio.sha256),
      )
    }
    await click('a[href^="#review"]')
    await wait('#verified')
    await snap('review')
    await p.locator('video').evaluate(async (v) => {
      v.currentTime = 0
      await v.play()
      await new Promise((r) => (v.onended = r))
    })
    await p.check('#verified')
    await act('approve')
    await wait('[data-act=download]')
    const done = await check('已通过', fail ? 4 : n)
    const download = async () => {
      const [file] = await Promise.all([p.waitForEvent('download'), act('download')])
      assert(file.suggestedFilename().includes('仅供测试-' + result.id))
      return readFile(await file.path())
    }
    const bytes = await download()
    assert.equal(sha(bytes), sha(await download()))
    await writeFile(dir + '/' + mode + '.zip', bytes)
    await snap('download')
    result.sha = sha(bytes)
    result.preview = done.current.result.check
    result.shots = done.current.shots.map((s) => [s.shot_id, s.image_id, s.asset.sha])
    if (mode === 'auto') {
      await p.goto(url + '/studio.html#list')
      await wait('.row a')
      const other = await c.request.post(url + '/api/drafts', {
        data: {
          operation: 'test-separated',
          product_id: first.selection.product_id,
          sku_id: '100',
          variant: '橘色',
          planning: true,
          video: true,
          preview: true,
        },
      })
      const second = (await other.json()).id
      await p.route('**/api/drafts/' + result.id, async (route) => {
        const resp = await route.fetch()
        await p.waitForTimeout(700)
        await route.fulfill({ response: resp }).catch(() => {})
      })
      await click('.row a')
      await p.evaluate((id) => (location.hash = '#work/' + id), second)
      await wait('[data-act=confirm]')
      await p.waitForTimeout(950)
      assert(!(await p.locator('#movie').count()))
      await p.evaluate(() => (location.hash = '#list'))
      await wait('.row a')
      await p.route('**/api/drafts?*', (route) => route.abort(), { times: 1 })
      await p.reload()
      await wait('[data-act=reload]')
      await act('reload')
      await wait('.row a')
      await snap('recovered')
      assert.equal((await get('/' + second)).submissions, 0)
    }
    assert.deepEqual(errors, [])
    await writeFile(dir + '/' + mode + '.json', JSON.stringify(result, null, 2))
  } catch (e) {
    console.log(errors)
    if (p && !p.isClosed()) {
      console.log((await p.locator('body').innerText()).slice(-580))
      await p.screenshot({ path: dir + '/' + mode + '-error.png' })
    }
    throw e
  } finally {
    await browser?.close()
    server.kill('SIGTERM')
  }
}
run(process.argv[2] || 'auto').catch((e) => {
  console.error(e)
  process.exitCode = 1
})
