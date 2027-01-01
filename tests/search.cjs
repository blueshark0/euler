const { chromium } = require('playwright')
const { spawn } = require('node:child_process')
const { strict: assert } = require('node:assert')
const { mkdir } = require('node:fs/promises')

async function main() {
  const url = 'http://127.0.0.1:18147'
  const dir = process.env.EULER_EVIDENCE || 'artifacts/alliance'
  await mkdir(dir, { recursive: true })
  const server = spawn('.venv/bin/python', ['tests/search_server.py', '--port', '18147'], {
    env: { ...process.env, PYTHONPATH: '.', H3_API_KEY: '' },
    stdio: 'inherit',
  })
  let browser
  try {
    for (let i = 0; i < 100; i++) {
      if (server.exitCode !== null) throw Error('测试服务未启动')
      try {
        if ((await fetch(url + '/api/session')).ok) break
      } catch {}
      await new Promise((r) => setTimeout(r, 100))
    }
    browser = await chromium.launch({ channel: 'chrome', headless: true })
    const page = await browser.newPage({ viewport: { width: 1440, height: 960 } })
    const errors = [], calls = []
    page.on('pageerror', (e) => errors.push(e.message))
    page.on('request', (r) => calls.push(new URL(r.url())))
    page.setDefaultTimeout(8000)
    await page.goto(url + '/studio.html')
    const search = async (q) => {
      await page.fill('#q', q)
      await page.click('.search button')
    }
    const shot = async (name) => {
      await page.screenshot({ path: dir + '/' + name + '.png', fullPage: true })
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    }
    const details = () => calls.filter(u => u.pathname === '/api/products').length
    await page.locator('#matches .pick').nth(9).waitFor()
    assert.equal(await page.inputValue('#q'), '咖啡')
    for (let i = 0; i < 10; i++) {
      const row = page.locator('.pick').nth(i)
      const title = await row.locator('h3').innerText()
      await row.click()
      await page.locator('#sku').waitFor()
      assert.equal(await page.innerText('.selected h2'), title)
      await page.selectOption('#sku','1')
      await page.getByText('SKU　' + (9812345678901234577n - BigInt(i)) + '02').waitFor()
    }
    const firstPage = details()
    assert.equal(firstPage,10)
    assert.match(await page.innerText('#matches'), /¥69.00.*达人佣金 12.50%/)
    await Promise.all([
      page.waitForResponse(r => r.url().includes('sort=sales')),
      page.selectOption('#order', 'sales'),
    ])
    await page.click('#nextPage')
    await page.locator('#pages small', {hasText:'第 2 页'}).waitFor()
    assert(await page.isDisabled('#nextPage'))
    await page.click('.pick')
    await page.selectOption('#sku','1')
    await page.getByText('SKU　981234567890123456702').waitFor()
    assert.equal(details(),firstPage + 1)
    assert.match(await page.innerText('.selected'),/库存 30/)
    await shot('search')
    await page.reload()
    await page.getByText('SKU　981234567890123456702').waitFor()
    assert.equal(await page.inputValue('#order'),'sales')
    await page.setViewportSize({width:360,height:800})
    await page.getByText('日落橙 · 380毫升 · ¥65.00 · 库存 30', {exact:true}).last().waitFor()
    await shot('search-mobile')
    await page.click('#prevPage')
    await page.locator('#matches .pick').nth(9).waitFor()
    const before = details()
    await search('9812345678901234567')
    await page.locator('#sku').waitFor()
    assert.equal(details(),before+1)
    assert(!await page.locator('[data-act=start]').count())
    await search('空')
    await page.getByText('本页没有可分销商品', {exact:false}).waitFor()
    await page.click('#showDemo')
    await page.locator('#matches .pick').nth(9).waitFor()
    assert(!calls.some(u => u.pathname === '/api/gallery' || u.hostname !== '127.0.0.1'))
    assert.deepEqual(errors,[])
    console.log('PASS search, sort, page 2, SKU, reload, mobile, previous page, single detail, empty, no gallery')
  } finally {
    await browser?.close()
    server.kill('SIGTERM')
  }
}
main().catch(e => { console.error(e); process.exitCode=1 })
