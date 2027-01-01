import { html as h, icon as ic, $, $$, checked, disabled, stamp, seconds } from './ui.js'

const main = $('main'),
  dialog = $('dialog')
const base = '/api/drafts'
let session,
  health,
  d,
  v,
  epoch = 0,
  timer,
  noticeTimer,
  filter = '全部',
  page = 1
const active = ['取数中', '策划中', '生成中', '合成中']
const img = (src, alt = '商品图片') =>
  src ? `<img src="${h(src)}" alt="${h(alt)}">` : `<span class="dummy">${ic('image')}</span>`
const media = (file, id = d.id) => (file ? base + '/' + id + '/media/' + encodeURIComponent(file) : '')
const btn = (label, act, cls = '', attrs = '') =>
  `<button type="button" class="${cls}" data-act="${h(act)}" ${attrs}>${label}</button>`
const link = (label, url, cls = '') => `<a class="btn ${cls}" href="${h(url)}">${label}</a>`
const badge = (s) =>
  `<span class="badge ${['待补充', '待审核'].includes(s) ? 'warn' : ['已通过', '已完成'].includes(s) ? 'ok' : /失败|结果待确认/.test(s) ? 'bad' : ''}">${h(s)}</span>`
const progress = (i, n) =>
  `${i} / ${n} 镜<progress class="${i === n ? 'complete' : ''}" value="${i}" max="${n}"></progress>`
const listUrl = () => `#list/${filter}/${page}`
const back = (url) => link(ic('back'), url, 'back')
const spaceKey = (k) => 'yingxuan.' + session.space + '.' + k
const path = () => base + '/' + d.id
const detail = () => `#work/${d.id}`
const time = (frame) =>
  [Math.floor(frame / 1440), Math.floor(frame / 24) % 60].map((x) => String(x).padStart(2, '0')).join(':')
function notice(msg) {
  const alert = $('[role=alert]')
  if (dialog.open) {
    $('.issue', dialog).textContent = msg
    return
  }
  alert.hidden = false
  alert.textContent = msg
  clearTimeout(noticeTimer)
  noticeTimer = setTimeout(() => (alert.hidden = true), 6500)
}
function modal(title, body) {
  dialog.innerHTML = `<div class="stack"><div class="split"><h2>${h(title)}</h2>${btn(ic('close'), 'cancel', 'flat')}</div>${body}<p class="issue warntext"></p></div>`
  dialog.showModal()
}
async function request(url, body, method, raw = false) {
  const headers = { 'X-Euler-Space': session?.space || '' }
  if (body && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(body)
  }
  const r = await fetch(url, { method: method || (body ? 'POST' : 'GET'), headers, body })
  if (!r.ok) {
    const err = await r.json().catch(() => ({}))
    throw new Error(err.error || '访问失败，请刷新后重试')
  }
  return raw ? r : r.json()
}
function go(url) {
  if (decodeURI(location.hash) === url) route()
  else location.hash = url
}
async function modify(action, extra = {}) {
  const token = epoch
  const updated = await request(path(), { action, rev: d.rev, ...extra })
  if (token !== epoch) return
  dialog.close()
  go('#work/' + updated.id)
}
let picks = [],
  choice,
  product,
  found = [],
  searchId = 0,
  operation
const empty = (title, action = '') => `<div class="empty">${ic('layers')}${h(title)}${action}</div>`
const yuan = (fen) => '¥' + (fen / 100).toFixed(2)
function productInfo(x) {
  const values = [
    x.shop_name,
    x.price != null && yuan(x.price),
    x.coupon_price != null && '券后 ' + yuan(x.coupon_price),
    x.sales != null && '已售 ' + x.sales,
    x.in_stock === false && '暂无库存',
    x.kol_cos_ratio != null ? '达人佣金 ' + x.kol_cos_ratio + '%' : x.cos_ratio != null && '普通佣金 ' + x.cos_ratio + '%',
  ].filter(Boolean)
  return values.length ? '<small>' + h(values.join(' · ')) + '</small>' : ''
}
function skuInfo(x) {
  return [x.variant || x.sku_id || '未提供 SKU', x.effective_price != null && yuan(x.effective_price),
    x.stock_num != null && '库存 ' + x.stock_num].filter(Boolean).join(' · ')
}
function demoSource(item) {
  const ref = item.reference
  if (!ref) return '<details class="demo-source"><summary>商品来源</summary><p>本地音箱样品，图片、价格和规格均为示例。</p></details>'
  return `<details class="demo-source"><summary>蝉选参考 · 30 日销量 ${h(ref.sales30)} · 高佣 ${h(ref.rate)}%</summary>
    <p>${h(ref.label)}</p><small>${h(ref.shop)} · ${h(ref.date)} 列表快照</small>
    <p>销量与佣金来自蝉选，未核验联盟分销资格。价格、编号、图片和卖点为本地示例。</p>
    <a href="${h(ref.url)}" target="_blank" rel="noopener noreferrer">查看参考商品（可能需要登录） ↗</a></details>`
}
async function pick() {
  const token = epoch
  const key = spaceKey(health.live_models ? 'demo-catalog' : 'pick')
  let state = JSON.parse(sessionStorage.getItem(key) || '{}')
  const online = !!health.douyin
  const readOnly = online && !health.douyin.materials
  const demo = health.demo_keyword
  const live = health.live_models
  if (demo && new URLSearchParams(location.search).has('demo')) {
    state = {}
    history.replaceState(null, '', location.pathname + location.hash)
  }
  const res = await request(base + '?limit=30')
  if (token !== epoch) return
  if (!location.hash.startsWith('#pick') && location.hash) return
  const recent = Array.from(
    new Map(
      res.items
        .filter((x) => x.thumb)
        .reverse()
        .map((x) => [x.product_id, x]),
    ).values(),
  )
    .reverse()
    .slice(0, 4)
  main.innerHTML = `<div class="split"><h1>商品选品</h1>${live && res.items.length ? link(ic('layers') + '查看最近作品与提示词', '#work/' + res.items[0].id, 'soft') : ''}</div>
  <p>${live ? '选择商品和款式，核对图片与卖点后生成视频。' : readOnly ? '按关键词查找可分销商品，或输入完整商品 ID 查看价格和款式。' : '从精选联盟选择一件商品，自动生成带货视频。'}</p>
  <div class="grid ${live ? 'demo-catalog' : ''}"><section class="card stack">
  <form class="line search"><input id="q" placeholder="${live ? '搜索商品、店铺或商品 ID' : '输入商品名称或商品 ID'}" maxlength="120" ${live ? '' : 'required'} value="${h(state.q)}">${ic('search')}<button class="dark">搜索</button></form>
  ${online ? `<label>关键词排序<select id="order"><option value="default">综合排序</option><option value="sales">销量优先</option><option value="price_asc">价格从低到高</option><option value="price_desc">价格从高到低</option><option value="commission">佣金金额优先</option><option value="rate">佣金比例优先</option></select></label>` : ''}
  ${live ? `<div class="demo-categories">${[demo,'数码','食品','日用','美妆','文具'].map(c => `<button type="button" data-category="${h(c)}">${h(c)}</button>`).join('')}</div>` : ''}
  <div class="split"><h3 id="matchTitle">最近查看</h3><small>${live ? '本地商品库 · 券后参考价' : health.mock || demo ? '本地商品库' : '精选联盟'}</small></div>
  ${demo && !live ? `<div class="split info"><span>${readOnly ? '可查看价格和款式' : '选「日落橙」开始制作'}</span><button id="showDemo" class="soft">查看商品</button></div>` : ''}
  <div class="stack" id="matches"></div><div id="pages" class="split" hidden></div><a href="${health.mock ? '/#new' : '/#alliance'}" class="muted">${health.mock ? '使用自己的照片' : '联盟授权与连接管理'} ›</a>
  </section><section class="card stack selected"></section></div>`
  const results = (rows) => {
    found = rows
    $('#matches').innerHTML =
      rows
        .map(
          (
            x,
            i,
          ) => `<button class="pick ${x.product_id === choice?.product_id ? 'active' : ''}" data-index="${i}">
      ${readOnly ? '' : img(x.thumb ? media(x.thumb, x.id) : x.skus?.[0]?.thumb ? '/api/examples/' + x.skus[0].thumb : x.preview)}
      <span class="grow"><h3>${h(x.title)}</h3>${live && x.category ? `<small>${h(x.category)} · ${x.skus.length} 款</small><strong>${yuan(x.coupon_price)}</strong>` : productInfo(x) + '<small>ID　' + h(x.product_id) + '</small>'}</span>${ic(x.product_id === choice?.product_id ? 'done' : 'right')}</button>`,
        )
        .join('') || empty('暂无最近查看的商品，请输入名称或商品 ID')
    $$('.pick').forEach((el, i) => (el.onclick = () => {
      inspect(rows[i].product_id)
      if (online || live && innerWidth <= 760) $('.selected').scrollIntoView({ block: 'start' })
    }))
  }
  choice = product = null
  results(recent)
  $('.selected').innerHTML = empty('选中商品后，在这里核对款式与素材')
  async function inspect(pid, skuId, loaded) {
    const seq = ++searchId,
      token = epoch
    choice = product = null
    $('.selected').innerHTML = empty('正在核对商品与款式…')
    try {
      const item = loaded || (await request('/api/products?mode=id&q=' + encodeURIComponent(pid)))[0]
      if (seq !== searchId || token !== epoch) return
      if (!item || item.product_id !== pid) throw Error('商品编号不一致')
      picks = item.skus
      const index = picks.length === 1 ? 0 : picks.findIndex((x) => x.sku_id === skuId)
      const sku = picks[index]
      choice = {
        product_id: pid,
        sku_id: sku?.sku_id ?? null,
        variant: sku?.variant || '',
        planning: false,
        video: false,
      }
      state = { ...state, pid, skuId: choice.sku_id }
      sessionStorage.setItem(key, JSON.stringify(state))
      operation = crypto.randomUUID()
      product = null
      results(found)
      const render = () => {
        $('.selected').innerHTML = `<div class="split"><h3>已选商品</h3>${live ? '<small>ID　' + h(pid) + '</small>' : ''}</div>
        <div class="gallery" ${readOnly ? 'hidden' : ''}>${
          (product?.images || [])
            .filter((x) => x.thumb)
            .map((x) => img(x.thumb, x.id))
            .join('') || (live ? picks.map(x => img(x.preview,x.variant)).join('') : '<span class="dummy">' + ic('image') + '</span>')
        }</div>
        <h2>${h(item.title)}</h2>
        ${live ? '<small>参考价　' + yuan(item.price) + ' · 券后 ' + yuan(item.coupon_price) + '</small>' + demoSource(item) : productInfo(item)}
        <label>商品款式<select id="sku"><option value="" disabled ${index < 0 ? 'selected' : ''}>请选择款式</option>${picks.map((x, i) => `<option value="${i}" ${index === i ? 'selected' : ''}>${h(skuInfo(x))}</option>`).join('')}</select></label>
        ${online && sku?.sku_id ? `<small>SKU　${h(sku.sku_id)}</small><small>${h(skuInfo(sku))}</small>` : ''}
        ${readOnly ? '<div class="info">当前仅查询商品和规格。获得素材处理许可后可读取商品图并制作视频。</div>' : `
        ${sku && !sku.variant ? `<input id="variant" placeholder="核实并填写图示款式" maxlength="50" value="${h(choice.variant)}">` : ''}
        ${product ? `<details ${product.images.some((x) => x.shared) || !product.facts.length ? 'open' : ''}><summary>商品素材　　 ${product.images.filter((x) => x.thumb).length} 张候选图 · ${product.facts.length} 条商品卖点</summary>${materials(product, choice)}</details>` : sku ? btn('核实款式并读取素材', 'gallery', 'soft') : ''}
        <div id="pickError" class="warntext"></div>
        <div class="stack bottom">${rights()}
        ${live ? '<small>生成会消耗模型额度。选择先审分镜后，确认时才调用 H3。</small>' : ''}
        <label><input type="checkbox" id="pre">先审分镜 <small id="preTip">默认自动生成全部镜头</small></label>
        ${btn(ic('sparkle') + '生成视频', 'start', 'primary', disabled(!product))}<small class="center">生成后可离开，随时到草稿箱查看进度</small></div>`}`
        $('#sku').onchange = (e) => inspect(pid, picks[+e.target.value].sku_id, item)
        if (readOnly) return
        $('#pre').onchange = (e) => {
          $('[data-act=start]').innerHTML = ic('sparkle') + (e.target.checked ? '生成分镜' : '生成视频')
          $('#preTip').textContent = e.target.checked ? '确认后才会生成视频' : '默认自动生成全部镜头'
        }
      }
      render()
      if (!readOnly && sku && choice.variant) {
        const data = await request('/api/gallery', { ...choice, planning: true, video: true })
        if (seq !== searchId || token !== epoch) return
        product = data
        const row = found.find((x) => x.product_id === pid)
        if (row) row.preview = sku.preview || product.images[0]?.thumb
        results(found)
        render()
      }
    } catch (e) {
      if (seq !== searchId || token !== epoch) return
      const slot = $('#pickError')
      if (slot) slot.textContent = e.message
      else $('.selected').innerHTML = empty(e.message)
    }
  }
  async function search(saved, current = 1) {
    const q = $('#q').value.trim() || (live ? demo : ''),
      seq = ++searchId,
      token = epoch
    const id = /^\d+$/.test(q)
    if (live) {
      if (q === demo) $('#q').value = ''
      $$('.demo-categories button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.category === q)))
    }
    choice = product = null
    $('.selected').innerHTML = empty('请选择检索结果')
    $('#matches').innerHTML = empty('正在检索…')
    const sort = $('#order')?.value || 'default'
    const paged = online && !id
    state = { q, sort, page: current }
    sessionStorage.setItem(key, JSON.stringify(state))
    $('#pages').hidden = true
    $('#matchTitle').textContent = '检索结果'
    try {
      const data = await request(paged
        ? '/api/products/search?' + new URLSearchParams({q, page: current, sort})
        : '/api/products?mode=' + (id ? 'id' : 'search') + '&q=' + encodeURIComponent(q))
      if (token !== epoch || seq !== searchId) return
      const items = paged ? data.items : data
      $('#matchTitle').textContent = (live && q === demo ? '全部商品 · ' : '检索结果 · ') + (data.total ?? items.length) + ' 件'
      if (items.length) results(items)
      else $('#matches').innerHTML = empty('本页没有可分销商品，请更换关键词或页码')
      if (paged && (current > 1 || data.has_more)) {
        const pages = $('#pages')
        pages.hidden = false
        pages.innerHTML = `<button id="prevPage" ${disabled(current === 1)}>上一页</button><small>第 ${current} 页</small><button id="nextPage" ${disabled(!data.has_more)}>下一页</button>`
        const turn = (offset) => {
          $('#q').value = q
          search(null, current + offset)
          $('.search').scrollIntoView({block:'center'})
        }
        $('#prevPage').onclick = () => turn(-1)
        $('#nextPage').onclick = () => turn(1)
      }
      if (id) await inspect(q, saved?.skuId, items[0])
      else if (saved?.pid && items.some(x => x.product_id === saved.pid)) await inspect(saved.pid, saved.skuId)
      else if (live && items.length) await inspect(items[0].product_id, null, items[0])
    } catch (e) {
      if (token === epoch && seq === searchId) $('#matches').innerHTML = empty(e.message)
    }
  }
  $('.search').onsubmit = (e) => {
    e.preventDefault()
    search()
  }
  if (online) {
    $('#order').value = state.sort || 'default'
    $('#order').onchange = () => {
      if ($('#q').value.trim() && !/^\d+$/.test($('#q').value.trim())) search()
    }
  }
  if (live) {
    $$('.demo-categories button').forEach(b => b.onclick = () => {
      $('#q').value = b.dataset.category
      search()
    })
    await search(state)
    return
  }
  if (demo) {
    $('#showDemo').onclick = () => {
      $('#q').value = demo
      if (online) $('#order').value = 'default'
      search()
    }
    if (!state.q && !state.pid) {
      $('#q').value = demo
      await search()
      return
    }
  }
  if (state.q) await search(state, state.page || 1)
  else if (state.pid) await inspect(state.pid, state.skuId)
}
function rights(x = {}) {
  return `<div class="line"><label><input type="checkbox" id="planning" ${checked(x.planning)}>允许${health.live_models ? ' DeepSeek ' : '图文'}策划</label><label><input type="checkbox" id="video" ${checked(x.video)}>允许 H3 视频处理</label></div>`
}
function materials(p, x) {
  return `<div class="stack"><p>${h(p.description)}</p>
    ${p.images.map((i) => `<label>${i.shared && i.sha ? `<input class="shared" type="checkbox" value="${i.sha}" ${checked(x.shared?.includes(i.sha))}>确认同款` : ''} ${i.id} · ${h(i.reason || '可用于策划和视频')}</label>`).join('')}
    <small>${p.facts.map((f) => h(f.text)).join(' · ')}</small><input id="excerpt" placeholder="可逐字摘录已核实的商品描述" maxlength="80" value="${h(x.excerpt)}"></div>`
}
function readChoice(x, root = document) {
  return {
    product_id: x.product_id,
    sku_id: x.sku_id,
    variant: $('#variant', root)?.value || x.variant,
    planning: $('#planning', root).checked,
    video: $('#video', root).checked,
    shared: $$('.shared:checked', root).map((e) => e.value),
    excerpt: $('#excerpt', root)?.value || '',
  }
}
const actionName = (s) =>
  ({
    已通过: '查看作品',
    待审核: '查看成片',
    待补充: '补充素材',
    部分失败: '处理失败',
    失败可重试: '处理失败',
    结果待确认: '核对结果',
    待确认分镜: '确认分镜',
    待比较: '对比版本',
  })[s] || '查看进度'
async function list(token) {
  const result = await request(base + '?status=' + encodeURIComponent(filter) + '&page=' + page)
  if (token !== epoch) return
  main.innerHTML = `<div class="tools"><h1 class="grow">草稿箱</h1>${link(ic('plus') + '新建视频', '#pick', 'primary')}</div>
  <div class="card table"><div class="filters line">${['全部', '进行中', '待处理', '待审核', '已通过'].map((x) => btn(x, 'filter:' + x, 'flat ' + (filter === x ? 'active' : ''))).join('')}<span class="grow"></span><small class="line">${ic('clock')}最近更新优先</small></div>
  <div class="row head"><span>商品与款式</span><span>状态</span><span>分镜进度</span><span>更新时间</span><span>操作</span></div>
  ${
    result.items
      .map(
        (
          x,
        ) => `<article class="row"><div class="line">${img(media(x.thumb, x.id))}<div><strong>${h(x.title)}</strong><small>${h(x.variant)}</small></div></div>
  <div>${badge(x.state)}<small>${h(x.error)}</small></div><div>${x.total ? progress(x.done, x.total) : x.state === '策划中' ? '正在选图' : '尚未开始'}</div>
  <time>${stamp(x.updated)}</time>${link(actionName(x.state), '#work/' + x.id, x.state === '待审核' ? 'soft' : '')}</article>`,
      )
      .join('') ||
    empty(
      filter === '全部' ? '暂无草稿' : '当前筛选没有作品',
      link(filter === '全部' ? '去选品' : '查看全部', filter === '全部' ? '#pick' : '#list', 'soft'),
    )
  }
  <div class="split">${link('历史作品', '/#works', 'flat muted')}${page > 1 ? link('上一页', '#list/' + filter + '/' + (page - 1)) : ''}${result.count > page * 20 ? link('下一页', '#list/' + filter + '/' + (page + 1)) : ''}</div></div>`
  if (result.items.some((x) => active.includes(x.state))) timer = setTimeout(() => route(true), 1400)
}

const player = (file, attr = '') =>
  `<video controls playsinline preload="metadata" src="${h(media(file))}" ${attr}></video>`
const rowImage = (s, version = v) => version.product.images.find((x) => x.id === s.image_id)
const num = (i) => String(i + 1).padStart(2, '0')
const recovery = (s) => {
  if (s.status === '取回失败') {
    const a = d.attempts.find((a) => a.id === s.attempt)
    return (
      btn('重新获取结果', 'retrieve:' + s.shot_id, 'soft') +
      (a?.remote ? '' : btn('确认重试', 'retry:' + s.shot_id))
    )
  }
  if (s.status === '结果待确认')
    return session.invited
      ? '请联系邀请人核对'
      : btn('核对原任务', 'attach:' + s.shot_id) + btn('确认重试', 'retry:' + s.shot_id)
  return s.status === '生成失败' ? btn('仅重试本镜', 'retry:' + s.shot_id) : ''
}
function work() {
  const p = v.product,
    r = v.result,
    old = v.version !== d.current.version
  const editable =
    !old &&
    (['已通过', '待审核', '待确认分镜'].includes(d.state) || (d.state === '待补充' && d.resume === '合成中'))
  const flag = !old ? d.state : '历史版本'
  const title = v.title || d.selection.product_id
  const n = v.shots.length,
    done = v.shots.filter((x) => x.asset).length
  const length = r?.check.seconds || v.shots.reduce((a, b) => a + b.target_ms / 1000, 0)
  const thumb = p?.images.find((x) => x.file)?.file
  const actions = {
    待确认分镜: btn(ic('sparkle') + '确认并生成视频', 'confirm', 'primary'),
    待审核: link(ic('shield') + (v.version > 1 ? '审核新版本' : '审核与导出'), '#review/' + d.id, 'primary'),
    已通过: link('查看作品包', '#package/' + d.id, 'primary'),
    待比较: link('对比版本', '#compare/' + d.id, 'primary'),
  }
  main.innerHTML = `<div class="tools">${back(old ? detail() : listUrl())}<h1>${h(title)}</h1>${r && editable ? btn(ic('pencil'), 'title', 'flat', 'aria-label="修改标题"') : ''}
  ${badge(flag)}<span class="grow"></span>${link(ic('clock') + '历史版本', '#history/' + d.id)}
  ${old ? link('返回当前版本', detail(), 'primary') : actions[flag] || link('返回草稿箱', listUrl(), 'primary')}</div>
  <div class="columns">${
    r
      ? player(r.video, 'id="movie"')
      : `<section class="card stack">
    ${img(media(thumb))}<h2>${h(p?.title || d.selection.product_id)}</h2><small>${h(p?.variant || d.selection.variant)}</small>
    <h3>${flag === '待确认分镜' ? '分镜已经准备好' : h(flag)}</h3>
    ${n ? progress(done, n) : ''}
    ${active.includes(flag) ? '<p>可以先离开，视频会在后台继续制作。</p>' : ''}
    ${flag === '待确认分镜' ? '<p>确认前不会提交视频生成任务。</p>' : ''}
    ${d.error && !old ? `<div class="error">${h(d.error)}</div>` : ''}
    ${p ? link('检查商品素材', '#snapshot/' + d.id + '/' + v.version) : ''}
    ${!old && d.playable ? link('查看上次成片 V' + d.playable, detail() + '/' + d.playable) : ''}
    ${['失败可重试', '待补充'].includes(flag) && !v.shots.some(recovery) ? btn('继续当前步骤', 'resume', 'primary') : ''}
    ${['待补充', '失败可重试', '待确认分镜'].includes(flag) ? btn('补充素材与重新取数', 'refresh') + link('恢复联盟授权', '/#alliance') + link('重新选择商品', '#pick') : ''}
    ${flag === '待确认分镜' ? btn('重新策划', 'replan') : ''}
    ${!old && v.compare ? btn('保留原版', 'keep') : ''}
  </section>`
  }
  <div class="stack">
  ${
    r
      ? `<section class="card line product">${img(media(thumb))}<div class="grow"><h3>${h(p.title)}</h3><small>${h(p.variant)}　 ·　成片 V${v.version}　 ·　1080 × 1920</small></div>
  ${link(ic('image') + '商品素材', '#snapshot/' + d.id + '/' + v.version, 'flat')}</section>`
      : ''
  }
  ${v.planning?.real ? `<section class="card live-plan">
    <div class="split"><h3>DeepSeek 分镜策划</h3>${btn('查看选图与提示词', 'inspect-plan', 'soft')}</div>
    <small>${h(v.planning.model)} · 已分析 ${Object.keys(v.planning.observations).length} 张图 · ${n} 个分镜</small>
    <small>欧拉 Max H3 · 已取回 ${v.shots.filter(s => s.asset?.real).length} / ${n} 镜</small>
  </section>` : ''}
  <section class="card board"><div class="split"><div class="line"><h2>分镜脚本</h2><small>${n ? n + ' 个镜头 / ' + (r ? '' : '预计 ') + seconds(length) : ''}</small></div><small>${r ? '点击分镜定位画面' : ''}</small></div>
  ${
    v.shots
      .map((s, i) => {
        const t = r?.timeline[i]
        const range = t
          ? time(t.start_frame) + ' – ' + time(t.start_frame + t.frames)
          : seconds(s.target_ms / 1000)
        return `<article class="scene line" tabindex="0" data-i="${i}"><strong>${num(i)}</strong>${img(media(rowImage(s).file))}
    ${s.asset ? ic('arrow') + `<video muted playsinline preload="metadata" src="${media(s.asset.file)}#t=0.1" data-clip="${i}" title="播放原片"></video>` : ''}
    <div class="grow"><div class="line"><b>${h(s.goal)}</b><small>${range}</small></div>
    <small>${h(s.narration)}</small>
    ${t ? '<small>' + h(t.audio.source) + '</small>' : ''}
    ${s.error ? `<small class="warntext">${h(s.error)}</small>` : ''}
    <details><summary>分镜依据与画面提示词</summary>${h(s.reason)} · ${h(s.image_id)}<p>${h(s.prompt)}</p>
    ${s.sound_prompt ? '<p>声音提示词 · ' + h(s.sound_prompt) + '</p>' : ''}
    <p>字幕 · ${h(s.subtitle)} ${s.sync ? '' : '（独立）'}</p>
    <p>${h(
      p.facts
        .filter((f) => s.fact_ids.includes(f.id))
        .map((f) => f.id + ' ' + f.text + ' · ' + f.source)
        .join(' / '),
    )}</p>
    ${t ? `${h(t.audio.source)} · 补 ${t.padded} 帧<audio controls preload="none" src="${media(t.audio.file)}"></audio>` : ''}</details></div>
    ${(!old && !active.includes(flag) && recovery(s)) || (!r && flag !== '待确认分镜' ? badge(s.status) : '')}
    ${editable ? link(ic('pencil') + (r ? '调整' : '修改口播'), '#edit/' + d.id + '/' + i) : ''}</article>`
      })
      .join('') || empty(flag === '策划中' ? '正在检查同款图片和商品描述' : '分镜就绪后将在这里显示')
  }
  </section>
  <details class="card"><summary>运行记录 · ${d.submissions} 次生成请求 · V${v.version}</summary>
  <p>${v.planning?.real ? h(v.planning.model) + ' · 在线图文策划' : v.planning ? '受控策划' : '尚未策划'}　${h(v.planning?.batches?.map((x) => x.join('、')).join(' / '))}</p>
  ${d.attempts.map((a) => `<p>V${a.version} · ${h(a.shot_id)} / ${h(a.image_id)} · 第 ${a.number} 次 · ${h(a.model)} · ${h(a.status)} · ${a.elapsed ?? '—'} 秒 · ${h(a.remote || '无远端号')} ${h(a.error)} ${v.shots.some((s) => s.asset?.attempt === a.id) ? ' · 本版采用' : ''}</p>`).join('')}
  ${!old && !active.includes(flag) ? btn('删除草稿', 'delete', 'flat') : ''}</details>
  </div></div>`
  const movie = $('#movie')
  if (movie) {
    const highlight = () =>
      $$('.scene').forEach((el, i) => {
        const t = r.timeline[i]
        el.classList.toggle(
          'active',
          movie.currentTime * 24 >= t.start_frame &&
            (movie.currentTime * 24 < t.start_frame + t.frames || i === n - 1),
        )
      })
    movie.ontimeupdate = movie.onseeked = highlight
    highlight()
  }
  $$('.scene').forEach((el, i) => {
    el.onclick = (e) => {
      if (e.target.closest('details,a,button')) return
      if (e.target.matches('[data-clip]') || (!movie && v.shots[i].asset)) {
        movie?.pause()
        modal(v.shots[i].goal, player(v.shots[i].asset.file, 'autoplay style="max-height:65vh;margin:auto"'))
      } else if (movie) movie.currentTime = r.timeline[i].start_frame / 24
    }
    el.onkeydown = (e) => {
      if (e.key === 'Enter' && e.target === el) el.click()
    }
  })
}
function snapshot() {
  const p = v.product
  main.innerHTML = `<div class="tools">${back(detail())}<h1>商品素材</h1></div>
    <section class="card stack"><h2>${h(p.title)}</h2><small>${h(p.variant)} · ${h(p.source)} · ID ${h(p.product_id)} · SKU ${h(p.sku_id || '未提供')} · ${stamp(p.fetched)}</small>
    <div class="grid"><div class="gallery">${p.images
      .map((x) => {
        const used = v.shots.filter((s) => s.image_id === x.id)
        return `<div>${x.file ? img(media(x.file)) : ''}<b>${h(x.id)}　${h(x.original)}</b><p>${h(x.reason || '策划与视频授权')} · ${h(used.map((s) => s.shot_id + ' ' + s.reason).join(' / ') || '未采用')}</p>
      <small>${h(v.planning?.observations?.[x.id])}</small></div>`
      })
      .join('')}</div>
    <div class="stack"><h3>商品描述与卖点</h3><p>${h(p.description)}</p>
    ${p.facts.map((f) => `<div class="split">${h(f.id + '  ' + f.text)}<small>${h(f.source)}</small>${v === d.current && v.result ? btn('撤回依据', 'remove:' + f.id, 'flat') : ''}</div>`).join('')}
    <h3>选图记录</h3><p>共 ${p.images.length} 张候选图，已采用 ${new Set(v.shots.map((s) => s.image_id)).size} 张。</p></div></div></section>`
}
function historyPage() {
  main.innerHTML = `<div class="tools">${back(detail())}<h1>历史版本</h1></div><section class="card panel stack">
  ${[d.current, ...d.history.slice().reverse()]
    .map(
      (x) => `<div class="line product">${img(media(x.result?.cover))}
  <div class="grow"><h3>${h(x.title)} · V${x.version}</h3><small>${x.shots.length} 个镜头　${x.result ? seconds(x.result.check.seconds) : '未成片'}　${stamp(x.created)}</small></div>
  ${link(x === d.current ? '返回当前版本' : '查看原版', detail() + '/' + x.version, x === d.current ? 'primary' : '')}</div>`,
    )
    .join('')}</section>`
}

let editing, editMode
function editor(i) {
  editing = i
  const s = v.shots[i]
  editMode = v.result ? 'visual' : 'text'
  main.innerHTML = `<div class="tools">${back(detail())}<h1>调整镜头 ${num(i)}</h1><span class="grow muted">${h(s.goal)}</span>${link('取消', detail())}</div>
    <div class="columns">${v.result ? player(v.result.video, 'id="movie"') : img(media(rowImage(s).file))}
    <section class="card stack big">
    <div class="tabs">${v.result ? btn('画面', 'visual-tab', 'flat active') : ''}${btn('口播与字幕', 'text-tab', 'flat ' + (!v.result ? 'active' : ''))}<span class="grow"></span><small>镜头时长　${seconds(s.target_ms / 1000)}</small></div>
    <div id="visual" class="stack" ${v.result ? '' : 'hidden'}><h3>选择原图　<small>仅显示当前款式的可用素材</small></h3>
    <div class="split">${v.product.images
      .filter((x) => x.plan && x.video)
      .map((x) => btn(img(media(x.file)), 'image:' + x.id, 'choice ' + (x.id === s.image_id ? 'active' : '')))
      .join('')}
    <div class="grow"><b>选图依据</b><p id="reason">${h(s.reason)}</p></div></div>
    <label><input id="shared" type="checkbox">同步替换其他使用这张图的镜头</label>
    <div class="split"><h3>画面提示词</h3>${btn('试试近景', 'closeup', 'soft')}</div><textarea id="prompt">${h(s.prompt)}</textarea>
    <small>重做时由 H3 同步生成原声，台词为「${h(s.narration)}」</small>
    <small>事实来源　${h(
      v.product.facts
        .filter((f) => s.fact_ids.includes(f.id))
        .map((x) => x.text)
        .join(' · '),
    )}</small>
    </div>
    <div id="text" class="stack" ${v.result ? 'hidden' : ''}>
    <div class="split"><h3>口播文案</h3>${btn('精简口播', 'shorten', 'soft')}</div>
    <textarea id="narration">${h(s.narration)}</textarea>
    <div class="split">${v.product.facts.map((f) => `<label><input type="checkbox" class="fact" value="${h(f.id)}" ${checked(s.fact_ids.includes(f.id))}>${h(f.text)}</label>`).join('')}</div>
    <small>H3 原声 · 由视频模型直接生成普通话人声，实际内容请以原片为准。</small>
    <div class="split"><h3>屏幕字幕</h3>${btn(s.sync ? '单独修改' : '恢复同步', 'sync', 'soft')}</div>
    <textarea id="subtitle" ${disabled(s.sync)}>${h(s.subtitle)}</textarea>
    <small id="syncTip">${s.sync ? '字幕与口播同步' : '仅修改字幕，原口播保留'}</small></div>
    <span class="grow"></span><div class="info" id="impact"></div>
    <div class="split"><span id="cost"></span>${btn('重做这一镜', 'save', 'primary')}</div></section></div>`
  if ($('#movie')) $('#movie').currentTime = v.result.timeline[i].start_frame / 24
  $('#narration').oninput = () => {
    if ($('#subtitle').disabled) $('#subtitle').value = $('#narration').value
  }
  main.oninput = () => updateImpact()
  updateImpact()
}
function changes() {
  if (editMode === 'visual') {
    const image_id = $('.choice.active').dataset.act.split(':')[1],
      prompt = $('#prompt').value.trim()
    const s = v.shots[editing]
    return {
      image_id,
      prompt,
      shared: $('#shared').checked,
      force: s.image_id === image_id && s.prompt === prompt,
    }
  }
  return {
    narration: $('#narration').value,
    subtitle: $('#subtitle').value,
    sync: $('#subtitle').disabled,
    voice: 'original',
    fact_ids: $$('.fact:checked').map((x) => x.value),
  }
}
let calc = 0
async function updateImpact() {
  const n = ++calc,
    save = $('[data-act=save]')
  if (!save) return
  const visual = editMode === 'visual'
  $('#visual').hidden = !visual
  $('#text').hidden = visual
  $$('.tabs button').forEach((b) => b.classList.toggle('active', b.dataset.act === editMode + '-tab'))
  save.textContent = visual ? '重做这一镜' : d.state === '待确认分镜' ? '保存分镜' : '保存并合成'
  if (!visual) {
    $('#impact').textContent =
      d.state === '待确认分镜'
        ? '确认制作后，H3 会按这句台词生成画面和声音。'
        : '保存会更新文案和同步字幕，保留原片声音。要让 H3 说新台词，请保存后到「画面」重做这一镜。'
    $('#cost').textContent = '不消耗视频生成次数'
    save.disabled = false
    return
  }
  save.disabled = true
  try {
    const result = await request(path() + '/estimate', {
      action: 'visual',
      shot_id: v.shots[editing].shot_id,
      rev: d.rev,
      changes: changes(),
    })
    if (n !== calc || !save.isConnected) return
    $('#impact').textContent =
      '影响镜头 ' + result.affected.join('、') + '，其他镜头保留。采用前可对比原版，保存后需重新审核。'
    $('#cost').textContent = '预计新增 ' + result.calls + ' 次视频生成'
    save.disabled = !result.affected.length
  } catch (e) {
    if (n === calc && save.isConnected) $('#impact').textContent = e.message
  }
}
function compare() {
  const old = d.history.find((x) => x.version === v.compare)
  main.innerHTML = `<div class="tools">${back(detail())}<h1>对比镜头 ${h(v.affected.join('、'))}</h1><small>选定版本后自动合成，其他镜头保持不变。</small></div>
  <section class="card stack">${v.affected
    .map(
      (id) =>
        `<div class="compare">${[old, v]
          .map((x, i) => {
            const s = x.shots.find((s) => s.shot_id === id)
            return `<div class="line">${player(s.asset.file)}<div class="stack grow"><h2>${i ? '新版本' : '原版本'}</h2><p>${h(id)} · ${seconds(s.asset.seconds)}</p>${img(media(rowImage(s, x).file))}<small>${h(s.prompt)}</small></div></div>`
          })
          .join('')}</div>`,
    )
    .join('')}
  <div class="compare">${btn('保留原版', 'keep')}${btn('采用新版并合成', 'adopt', 'primary')}</div></section>`
}

function review() {
  const p = v.product
  if (d.state !== '待审核') return work()
  main.innerHTML = `<div class="tools">${back(detail())}<h1>审核与导出</h1>${badge(d.state)}<span class="grow"></span>${link('历史版本', '#history/' + d.id)}</div>
  <div class="columns">${player(v.result.video)}<section class="card stack big">
  <h2>${h(v.title)}</h2><small>成片 V${v.version}　 ·　${v.shots.length} 个镜头　 ·　${seconds(v.result.check.seconds)}　 ·　1080 × 1920</small>
  <div class="info">审核通过后方可下载作品包，下载不会自动发布到抖音。</div>
  <h3>封面与关联商品</h3><div class="line"><img width="126" src="${media(v.result.cover)}"><div class="grow"><h3>${h(p.title)}</h3>
  <p>${h(p.variant)}</p><p>商品 ID　${h(p.product_id)}</p><p>SKU　${h(p.sku_id || '未提供')}</p></div></div>
  <span class="grow"></span><h3>审核确认</h3>
  <label><input type="checkbox" id="verified">我已完整播放并核对商品颜色、结构、数量、卖点、原声和字幕。</label>
  <div class="split">${link(ic('pencil') + '继续修改', detail())}${btn(ic('check') + '确认审核通过', 'approve', 'primary', 'disabled')}</div></section></div>`
  $('#verified').onchange = (e) => ($('[data-act=approve]').disabled = !e.target.checked)
}
function packagePage() {
  if (d.state !== '已通过') return work()
  main.innerHTML = `<div class="tools">${link('← 返回草稿箱', listUrl(), 'flat')}</div><section class="card stack panel">
  <h1 id="outcome">审核已通过</h1><h3>${h(v.title)}　/　V${v.version}</h3>
  <p>${v.approved.official ? '精选联盟' : '仅供测试'}-${d.id}-v${v.version}.zip　 ·　3 个文件</p>
  <div class="info">video.mp4　　　审核通过的成片</div><div class="info">cover.jpg　　　 竖版商品封面</div>
  <div class="info">publish.txt　　　标题、商品 ID 与发布提示</div>
  <p>再次下载将复用同一份文件，不会重新生成视频或自动发布。</p>
  <div class="split">${link('返回作品', detail())}${btn(ic('download') + '下载作品包', 'download', 'primary')}</div></section>`
}
async function route(poll = false) {
  const token = ++epoch
  clearTimeout(timer)
  const [part, id, idx] = decodeURI(location.hash.slice(1)).split('/')
  const pickPage = !part || part === 'pick'
  if (!poll) {
    dialog.close()
    main.oninput = null
    main.innerHTML = empty('正在读取…')
    window.scrollTo(0, 0)
  }
  try {
    if (!session || !session.active) {
      session = await request('/api/session')
      if (!session.active) {
        location.replace('/#new')
        return
      }
    }
    if (!health) health = await request('/api/health')
    if (token !== epoch) return
    $('nav').innerHTML =
      `<a href="#pick" class="${pickPage ? 'active' : ''}">${ic('bag')}商品选品</a><a href="#list" class="${!pickPage ? 'active' : ''}">${ic('layers')}草稿箱</a>`
    if (pickPage) {
      await pick()
      return
    }
    if (part === 'list') {
      filter = ['全部', '进行中', '待处理', '待审核', '已通过'].includes(id) ? id : '全部'
      page = Number(idx) || 1
      sessionStorage.setItem(spaceKey('list'), JSON.stringify([filter, page]))
      await list(token)
      return
    }
    if (!/^[a-f0-9]{16}$/.test(id)) throw Error('无效草稿')
    const next = await request(base + '/' + id)
    if (token !== epoch) return
    if (poll && next.id === d?.id && next.rev === d.rev) {
      timer = setTimeout(() => route(true), 1300)
      return
    }
    d = next
    ;[filter, page] = JSON.parse(sessionStorage.getItem(spaceKey('list')) || '["全部",1]')
    v =
      ['work', 'snapshot'].includes(part) && idx
        ? d.history.find((x) => x.version === +idx) || d.current
        : d.current
    if (part === 'history') historyPage()
    else if (part === 'snapshot' && v.product) snapshot()
    else if (part === 'edit' && v.shots[+idx] && !active.includes(d.state)) editor(+idx)
    else if (part === 'compare' && d.state === '待比较') compare()
    else if (part === 'review') review()
    else if (part === 'package') packagePage()
    else work()
    if (part === 'work' && v === d.current && active.includes(d.state))
      timer = setTimeout(() => route(true), 1200)
  } catch (e) {
    if (token !== epoch) return
    if (poll) {
      notice('连接中断，正在重连…')
      timer = setTimeout(() => route(true), 2400)
    } else main.innerHTML = empty(e.message, btn('重新加载', 'reload') + link('返回首页', '/'))
  }
}
async function handle(action, el) {
  const [name, value] = action.split(':')
  const currentEpoch = epoch
  if (name === 'cancel') dialog.close()
  if (name === 'inspect-plan' && v.planning?.real) {
    const plan = v.planning
    modal('DeepSeek 选图与分镜', `
      <small>${h(plan.model)} · V${v.version} · ${plan.calls?.length || plan.batches.length + 1} 次图文请求</small>
      ${v.shots.map((s,i) => `<section class="plan-shot">
        <h3>${num(i)}　${h(s.goal)}</h3>
        <div class="line">${img(media(rowImage(s).file))}<div class="grow"><strong>${h(s.image_id)} · 画面观察</strong><p>${h(plan.observations[s.image_id])}</p></div></div>
        <p><b>选图理由　</b>${h(s.reason)}</p>
        <p><b>H3 画面提示词　</b>${h(s.prompt)}</p>
        ${s.sound_prompt ? '<p><b>H3 声音提示词　</b>' + h(s.sound_prompt) + '</p>' : ''}
        <p><b>口播　</b>${h(s.narration)}</p>
      </section>`).join('')}`)
    dialog.scrollTop = 0
  }
  if (name === 'reload') route()
  if (name === 'filter') go('#list/' + value)
  if (name === 'gallery') {
    choice.variant = $('#variant')?.value || choice.variant
    const token = epoch,
      id = searchId
    const loaded = await request('/api/gallery', { ...choice, planning: true, video: true })
    if (token !== epoch || id !== searchId) return
    product = loaded
    el.outerHTML = `<div class="gallery">${product.images.map((x) => img(x.thumb)).join('')}</div>${materials(product, choice)}`
    $('[data-act=start]').disabled = false
  }
  if (name === 'start') {
    const token = epoch
    if (!product) return
    const data = readChoice(choice)
    if (!data.video || !data.planning) throw Error('请分别确认有权进行图文策划和 H3 视频处理')
    const created = await request(base, { ...data, operation, preview: $('#pre').checked })
    if (token === epoch) go('#list')
    else notice('已保存到草稿箱 ' + created.id)
  }
  if (name === 'restore' && confirm('将重新获取丢失的片段并重新合成，保存后需重新审核。不会提交新镜头。'))
    await modify('restore')
  if (name === 'replan') await modify('replan')
  if (name === 'refresh') {
    const token = epoch
    const data = await request('/api/gallery', readExisting())
    if (token !== epoch) return
    modal(
      '核实款式和素材',
      `<h3>${h(data.title)} · ${h(data.variant)}</h3><div class="gallery">${data.images.map((x) => img(x.thumb)).join('')}</div>${materials(data, d.selection)}${rights(d.selection)}${btn('保存并重新取数', 'supplement', 'primary')}`,
    )
  }
  if (name === 'supplement') await modify('refresh', { choice: readChoice(d.selection, dialog) })
  if (['confirm', 'resume', 'keep', 'adopt'].includes(name)) await modify(name)
  if (name === 'retrieve') await modify(name, { shot_id: value })
  if (name === 'retry' && confirm('已核对原任务？重新提交将增加一次生成请求，可能重复扣费。'))
    await modify(name, { shot_id: value, confirmed: true })
  if (name === 'attach') {
    const remote = prompt('请在欧拉 Max 核实原任务，填写已确认的任务编号。不会重新生成。')
    if (remote) await modify(name, { shot_id: value, remote, confirmed: true })
  }
  if (name === 'delete' && confirm('确定删除本草稿及其全部版本和文件？')) {
    await request(path() + '?rev=' + d.rev, null, 'DELETE')
    go(listUrl())
  }
  if (name === 'title')
    modal(
      '修改标题',
      `<input value="${h(v.title)}" maxlength="80" id="title"><p>更新封面与文案，原视频保持不变，保存后需重新审核。</p>${btn('保存标题', 'save-title', 'primary')}`,
    )
  if (name === 'save-title') await modify('title', { changes: { title: $('#title').value } })
  if (name === 'remove' && confirm('撤回后所有引用该事实的镜头都需要重新核实，继续吗？'))
    await modify(name, { changes: { id: value }, confirmed: true })
  if (name.endsWith('-tab')) {
    editMode = name.split('-')[0]
    updateImpact()
  }
  if (name === 'image') {
    $$('.choice').forEach((x) => x.classList.toggle('active', x === el))
    $('#reason').textContent = v.planning.observations[value]
    updateImpact()
  }
  if (name === 'closeup') {
    $('#prompt').value =
      el.textContent === '试试近景'
        ? v.shots[editing].prompt + ' 推近镜头，聚焦局部细节，保持原图外观。'
        : v.shots[editing].prompt
    el.textContent = el.textContent === '试试近景' ? '恢复提示词' : '试试近景'
    updateImpact()
  }
  if (name === 'shorten') {
    $('#narration').value =
      el.textContent === '精简口播'
        ? v.product.facts
            .filter((f) => changes().fact_ids.includes(f.id))
            .map((f) => f.text)
            .join('，') + '。'
        : v.shots[editing].narration
    el.textContent = el.textContent === '精简口播' ? '还原口播' : '精简口播'
    $('#narration').oninput()
  }
  if (name === 'sync') {
    const box = $('#subtitle')
    box.disabled = !box.disabled
    if (box.disabled) box.value = $('#narration').value
    el.textContent = box.disabled ? '单独修改' : '恢复同步'
    $('#syncTip').textContent = box.disabled ? '字幕已使用当前口播' : '仅修改字幕，原口播保留'
  }
  if (name === 'save') {
    const shot_id = v.shots[editing].shot_id
    const act = editMode === 'visual' ? 'visual' : d.state === '待确认分镜' ? 'edit' : 'text'
    const data = { shot_id, changes: changes(), confirmed: true }
    await modify(act, data)
  }
  if (name === 'approve' && $('#verified').checked) {
    const updated = await request(path(), { rev: d.rev, action: 'approve', confirmed: true })
    if (currentEpoch === epoch) go('#package/' + updated.id)
  }
  if (name === 'download') {
    const r = await request(path() + '/export?version=' + v.version, null, 'GET', true)
    const blob = await r.blob()
    if (!blob.size || blob.type !== 'application/zip') throw Error('未取得有效作品包')
    const a = document.createElement('a')
    a.download = decodeURIComponent(r.headers.get('content-disposition').split("''").pop())
    a.href = URL.createObjectURL(blob)
    a.click()
    setTimeout(() => URL.revokeObjectURL(a.href), 30000)
    if (currentEpoch !== epoch) return
    $('#outcome').textContent = '下载已开始'
    el.innerHTML = ic('download') + '再次下载'
  }
}
function readExisting() {
  const { source, ...x } = d.selection
  return x
}
document.addEventListener('click', async (e) => {
  const el = e.target.closest('[data-act]')
  if (!el || el.disabled) return
  el.disabled = true
  try {
    await handle(el.dataset.act, el)
  } catch (err) {
    notice(err.message)
  } finally {
    el.disabled = false
  }
})
dialog.onclose = () => dialog.replaceChildren()
main.addEventListener(
  'error',
  (e) => {
    if (!e.target.matches('video,audio,img')) return
    notice('素材暂不可用，请刷新并检查原结果')
    if (
      v?.result &&
      v === d?.current &&
      main.contains(e.target) &&
      location.hash.startsWith('#work') &&
      !$('[data-act=restore]')
    ) {
      const block = document.createElement('div')
      block.className = 'line error'
      block.innerHTML = '预览资源失效' + btn('重新加载', 'reload') + btn('恢复当前媒体', 'restore')
      main.prepend(block)
    }
  },
  true,
)
window.addEventListener('hashchange', () => route())
route()
