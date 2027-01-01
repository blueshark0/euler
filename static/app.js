const $ = (s, root=document) => root.querySelector(s)
const app = $('#app')
const dialog = $('#dialog')
const esc = x => String(x ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]))
const on = yes => yes ? 'checked' : ''
const lock = yes => yes ? 'disabled' : ''
const icon = name => {
  const shapes = {
    history:'<path d="M3 4v6h6M3 10a9 9 0 1 1 1 7M12 7v5l4 2"/>',
    plus:'<path d="M12 5v14M5 12h14"/>',
    search:'<circle cx="10" cy="10" r="7"/><path d="m16 16 5 5"/>',
    upload:'<path d="M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5"/>',
    box:'<path d="m12 2 9 5v10l-9 5-9-5V7l9-5Zm0 20V12l9-5M3 7l9 5M7.5 4.5l9 5"/>',
    image:'<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="9" cy="9" r="2"/><path d="m4 19 5-5 3 3 4-5 5 6"/>',
    script:'<rect x="4" y="3" width="16" height="18" rx="3"/><path d="M8 8h8m-8 4h8m-8 4h4"/>',
    video:'<rect x="2" y="5" width="14" height="14" rx="3"/><path d="m16 10 6-4v12l-6-4z"/>',
    play:'<path d="m7 4 13 8-13 8z"/>',
    download:'<path d="M12 3v13m-5-5 5 5 5-5M4 17v4h16v-4"/>',
    monitor:'<rect x="2" y="4" width="20" height="14" rx="2"/><path d="M8 22h8m-4-4v4"/>',
    arrow:'<path d="M4 12h16m-6-6 6 6-6 6"/>',
    right:'<path d="m9 5 7 7-7 7"/>',
    close:'<path d="M6 6l12 12M18 6 6 18"/>',
    check:'<path d="m4 12 5 5L20 6"/>',
    film:'<rect x="5" y="2" width="14" height="20" rx="3"/><path d="M10 18h4"/>',
    refresh:'<path d="M4 4v6h6M20 20v-6h-6M4 10a8 8 0 0 1 15-3M20 14a8 8 0 0 1-15 3"/>'
  }
  return '<svg aria-hidden="true" viewBox="0 0 24 24">'+shapes[name]+'</svg>'
}
const labelSource = s => s === 'mock' ? '本地商品' : '样本'
const tab = (action, value, name, selected) => `<button data-action="${action}" data-value="${value}" class="${selected === value ? 'selected' : ''}" aria-pressed="${selected === value}">${name}</button>`
const note = (text, type='') => `<div class="note ${type}">${esc(text)}</div>`
const fmt = seconds => Number(seconds).toFixed(2).replace(/\.00$/,'') + ' s'
const stateNames = {draft:'草稿', review:'待审核', running:'处理中', approved:'已通过', length:'待确认时长', waiting:'待取回', unknown:'待核对', failed:'可重试'}
const stamp = ts => new Date(ts*1000).toLocaleString('zh-CN',{hour12:false})
let task, health, recent=[], mode=localStorage.mode || 'id', tabName='video', selectedVersion=0
let matches=[], searchError='', proposed, pendingSave, pollTimer, toastTimer, busy=false, dirty=false, generation=0
let audition={}, opened=new Set(), reviewing=null, checks=new Set()
const uid = () => '/api/tasks/' + task.id
const file = path => uid() + '/media/' + path
const last = () => task?.runs.at(-1)
const frozen = () => ['running','unknown','waiting'].includes(task?.state)
const current = () => selectedVersion && task?.versions.find(v=>v.version===selectedVersion) || task
const valueAt = path => path.split('.').reduce((obj,key)=>obj[key],task.draft)

async function api(path, data, method) {
  const body = data instanceof FormData ? data : data !== undefined ? JSON.stringify(data) : undefined
  const response = await fetch(path,{method:method || (body ? 'POST':'GET'),headers:typeof body==='string'?{'Content-Type':'application/json'}:{},body})
  const content = await response.json().catch(()=>({}))
  if(!response.ok) throw new Error(content.error || '本机工作台请求失败，请检查服务后重试')
  return content
}

function notify(text, error=false) {
  const tip = $('#toast')
  clearTimeout(toastTimer)
  tip.hidden = false
  tip.textContent = text
  tip.className = error ? 'error':''
  toastTimer = setTimeout(()=>tip.hidden=true,error?6200:3100)
}
function modal(title, content) {
  $('#dialog-body').innerHTML = `<div class="row spread modal-title"><h2>${esc(title)}</h2><button class="plain" aria-label="关闭" data-action="close">${icon('close')}</button></div>${content}`
  if(!dialog.open) dialog.showModal()
}
function input(name, label, limit, attrs='') {
  return `<label class="field"><span class="label-line">${label}</span><input data-bind="${name}" value="${esc(valueAt(name))}" maxlength="${limit}" ${attrs}></label>`
}
function area(name, label, limit=300) {
  return `<label class="field"><span class="label-line">${label}</span><textarea data-bind="${name}" rows="2" maxlength="${limit}">${esc(valueAt(name))}</textarea></label>`
}
function select(name, label, options, attrs='') {
  const value = valueAt(name)
  return `<label class="field">${label?`<span class="label-line">${label}</span>`:''}<select data-bind="${name}" ${attrs}>${options.map(([key,txt,disabled])=>`<option value="${esc(key)}" ${key===value?'selected':''} ${lock(disabled)}>${esc(txt)}</option>`).join('')}</select></label>`
}
function checkbox(name,label,disabled=false) {
  return `<label class="check"><input type="checkbox" data-bind="${name}" ${on(valueAt(name))} ${lock(disabled)}>${label}</label>`
}
function head() {
  const phase = !task?0: task.material_issues.length?1: task.result?4: task.draft.shots.length && !task.issues.length?3:2
  return `<div class="head"><div>
    <h1>${task?esc(task.product.title):'新建商品视频'}${task?`<span class="tag ${task.state==='approved'?'':'neutral'}">${task.status}</span>`:''}</h1>
    <div class="meta">${task?`<span class="mono">${task.id} · V${task.version}</span><span>${labelSource(task.product.source)}</span><span id="saved">${dirty?'正在保存…':'已保存在本机'}</span><button class="link mobile-link" data-action="preview">查看预览</button>`:'选择一件商品，制作一条有声竖屏视频。'}</div></div>
    <div class="flow" aria-label="创作进度">${['导入','素材','分镜','生成','审核'].map((n,i)=>`<span class="${i===phase?'here':i<phase?'done':''}"><b>${i<phase?'✓':i+1}</b>${n}</span>`).join('<i></i>')}</div>
  </div>`
}
function importPanel(){
  const id = mode==='id'
  return `<section class="panel">
    <div class="panel-header"><h2>${icon('box')}导入商品</h2><span class="tag gold">精选联盟 · Mock</span></div>
    <div class="row spread wrap"><div class="tabs">${tab('mode','id','商品 ID',mode)}${tab('mode','search','关键词检索',mode)}</div>
    <button class="link" data-action="sample-files">${icon('upload')}导入样本</button></div>
    <div class="form-row"><input id="query" aria-label="${id?'商品 ID':'关键词'}" value="${esc(localStorage['query-'+mode])}" placeholder="${id?'输入完整商品 ID':'输入商品名称关键词'}" maxlength="120" autocomplete="off">
    <button data-action="search" ${lock(!health.mock)}>${icon('search')}${id?'拉取商品':'检索商品'}</button></div>
    <div class="row wrap hint">试试<button data-action="example-query" class="link mono">${id?'9812345678901234567':'桌面收纳盒'}</button>在本地商品库中查找</div>
    ${!health.mock?note(health.errors.alliance,'caution'):''}
    ${searchError?`<div class="spaced">${note(searchError,'error')}</div>`:''}
    ${matches.length?`<div class="results"><div class="sub">找到 ${matches.length} 件商品，请点选具体款式</div>${matches.map((p,i)=>`
      <div class="match"><img class="thumb" src="/api/examples/${esc(p.skus[0].thumb)}" alt=""><div><h3>${esc(p.title)}</h3><span class="mono muted">${esc(p.product_id)}</span></div>
      <div class="choices">${p.skus.map((s,j)=>`<button class="alt small" data-action="choose" data-value="${i},${j}">${esc(s.variant||'选择并填写款式')}</button>`).join('')}</div></div>`).join('')}</div>`:''}
    <div class="demo"><img src="/api/examples/box.jpg" alt="桌面收纳盒示意图"><div><h3>桌面收纳盒 <span class="tag neutral">内置样本</span></h3><p class="muted">自制商品图、规格表与三镜头模板</p></div>
    <button class="alt push" data-action="sample">载入示例 ${icon('arrow')}</button></div>
    ${recent.length?`<div class="spaced"><button class="link" data-action="history">${icon('history')}继续已有任务</button></div>`:''}
  </section>
  <div class="panel empty-steps">${[['image','确认素材','选择同款图片，核实一条有出处的商品事实。'],['script','编写分镜','编辑三段口播、字幕和首镜提示词。'],['video','生成与审核','先检查人声和时长，审核通过后下载视频、封面与发布信息。']].map(([i,h,p])=>`<div class="row"><div class="icon">${icon(i)}</div><div><h3>${h}</h3><p class="muted">${p}</p></div></div>`).join('')}</div>`
}

function materials() {
  const p=task.product,d=task.draft
  const options = p.images.map(img=>[img.id,img.id])
  const blocked=frozen()
  return `<section class="panel" id="materials"><div class="panel-header"><h2><span class="number">01</span>商品与素材</h2><button class="link" data-action="switch" ${lock(blocked)}>${icon('refresh')}换商品或款式</button></div>
    <fieldset ${lock(blocked)}>
    <div class="product"><img class="thumb" src="${file(p.images[0].file)}" alt="商品图"><div><h3>${esc(p.title)}</h3>
    <p>商品 ID　<span class="mono">${esc(p.product_id)}</span>　 SKU　<span class="mono">${esc(p.sku_id||'未提供')}</span></p>
    ${p.description?`<p>${esc(p.description)}</p>`:''}</div></div>
    <div class="fields">${input('short_name','商品短名',100)}${input('variant','款式 / 规格',50,p.sku_id?'readonly':'placeholder="手动填写并核对同款图片"')}</div>
    <div class="divider"></div><div class="row spread"><h3>选择商品图</h3><span class="muted">点击查看原图</span></div>
    <div class="gallery">${p.images.map(img=>`<button class="picture ${d.main===img.id?'main':d.detail===img.id?'detail':''}" data-action="zoom" data-value="${file(img.file)}"><img src="${file(img.file)}" alt="${img.id}"><span>${img.id}${d.main===img.id?' · 主图':d.detail===img.id?' · 细节':''}</span></button>`).join('')}</div>
    <div class="fields">${select('main','主图',[['','请选择主图'],...options])}${select('detail','细节图 · 可选',[['','复用主图'],...options.filter(x=>x[0]!==d.main)])}</div>
    <div class="spaced">${checkbox('licensed','已核对款式、短名和图片，允许在本机处理所选素材')}${checkbox('ai_licensed',p.ai_allowed?'允许将所选首帧与提示词发送至欧拉 Max H3':'该商品未获模型处理许可，仅可使用原图',!p.ai_allowed)}</div>
    <div class="divider"></div><div class="row spread"><h3>核心事实</h3>${p.description?'<button class="link" data-action="excerpt">＋ 摘录商品原文</button>':''}</div>
    ${p.facts.length?p.facts.map(f=>`<div class="fact ${d.fact===f.id?'selected':''}"><label class="check"><input type="radio" name="fact" data-bind="fact" value="${f.id}" ${on(d.fact===f.id)}><span>${esc(f.text)}<small class="muted">${f.id} · ${esc(f.source)}</small></span></label><label class="check"><input type="checkbox" data-verify="${f.id}" ${on(d.verified.includes(f.id))}>已核实</label></div>`).join(''):note('暂无可用事实，请从商品描述逐字摘录，缺少依据时请暂停。','caution')}
    <div class="foot"><span class="sub">${esc(task.material_issues[0] || '使用通用模板，生成分镜不调用 H3')}</span>
    <button data-action="template" ${lock(task.material_issues.length)}>${icon('script')}${d.shots.length?'重新生成分镜':'生成分镜'}</button></div>
    </fieldset></section>`
}
function shotCard(s,i) {
  const key='shots.'+i+'.',d=task.draft,p=task.product
  const notes=task.issues.filter(x=>x.startsWith(s.shot_id))
  const take=audition[s.shot_id] || (d.voice==='recording'?task.recordings[s.shot_id]:task.result?.timeline[i].audio)
  const choices=[['image','原图']]; if(!i) choices.unshift(['h3','H3 首帧'])
  const images=p.images.filter(img=>[d.main,d.detail].includes(img.id)).map(img=>[img.id,img.id+(d.main===img.id?' · 主图':' · 细节图')])
  const facts=p.facts.map(f=>[f.id,f.id+' · '+f.text+(d.verified.includes(f.id)?'':'（未核实）')])
  return `<article class="shot" id="${s.shot_id}">
    <div class="row shot-top"><span class="tag dark">${s.shot_id}</span><h3>${['引出问题','说明卖点','行动建议'][i]}</h3>
      ${select(key+'mode','',choices,'aria-label="画面类型"')}${select(key+'image_id','',[['','选择图片'],...images],'aria-label="图片来源"')}</div>
    ${area(key+'narration','口播')}
    <div class="audio"><button class="alt small" data-action="listen" data-value="${s.shot_id}">${icon('play')}试听</button>
      ${d.voice==='recording'?`<input type="file" accept=".mp3,.wav" data-record="${s.shot_id}" hidden><button class="alt small" data-action="record" data-value="${s.shot_id}">${icon('upload')}${take?'替换':'上传'}录音</button>`:''}
      ${take?`<audio controls preload="metadata" src="${file(take.file)}"></audio><span class="muted">${fmt(take.samples/48000)}</span>`:'<span class="muted">'+(d.voice==='local'?'本地生成 WAV':'WAV / MP3')+'</span>'}</div>
    <div class="fields">${input(key+'overlay','画面标注',60)}
      <label class="field"><span class="label-line">事实依据</span><select data-evidence="${i}"><option value="">${i===1?'选择核心事实':'仅提问或建议，无商品断言'}</option>${facts.map(([id,t])=>`<option value="${id}" ${s.fact_ids.includes(id)?'selected':''}>${esc(t)}</option>`).join('')}</select></label>
    </div>
    ${s.mode==='h3'?`<div class="spaced">${area(key+'prompt','H3 提示词 <span class="muted">首帧 · 9∶16 · 5 秒</span>',12000)}</div>`:''}
    <details data-panel="sub${i}" ${opened.has('sub'+i)?'open':''}><summary>字幕与时长　<span class="muted">${fmt(s.target_ms/1000)}</span></summary>
      <div class="fields">${area(key+'subtitle','字幕 · 修改口播后同步重置')}
      <label class="field"><span class="label-line">目标秒数 · 口播超时自动延长</span><input type="number" min="0.1" max="120" step="0.01" data-seconds="${i}" value="${s.target_ms/1000}"></label></div>
    </details>
    ${notes.length?note(notes.join(' · '),'caution'):''}
  </article>`
}
function storyboard() {
  if(!task.draft.shots.length) return ''
  return `<section id="board" class="panel">
   <div class="panel-header"><h2><span class="number">02</span>脚本与分镜</h2><span class="tag neutral">通用模板 · 3 镜</span></div>
   <fieldset ${lock(frozen())}>
   ${input('title','视频标题',100)}
   <div class="voice"><div><h3>口播音源</h3><p class="muted">只用分段人声，不保留 H3 原声</p></div>
   ${select('voice','',[['local',health.voice||'本地普通话 · 缺组件'],['recording','逐段上传录音']],'aria-label="口播音源"')}</div>
   <div class="steps">${task.draft.shots.map(shotCard).join('')}</div></fieldset></section>`
}
function runButton(action,text,style='') {
  return `<button class="${style}" data-action="run" data-value="${action}">${icon(action==='generate'?'play':'refresh')}${text}</button>`
}
function generationPanel(){
  if(!task.draft.shots.length) return ''
  const {state,stage,message,draft:d}=task
  const errors=Object.entries(health.errors).filter(([k])=>['font','media','disk'].includes(k)||k==='voice'&&d.voice==='local'||k==='h3'&&d.shots[0].mode==='h3'&&!last()?.asset)
  const invalid=[...new Set([...task.issues,...errors.map(x=>x[1])])]
  let body=''
  if(state==='running') {
    body=`<div class="row spread"><h3>${esc(stage)}　<span class="muted">${esc(message)}</span></h3><span id="elapsed" class="mono"></span></div><div class="busy"></div><p class="hint">正在处理 V${task.version}，刷新后会继续显示进度。</p>`
  } else if(state==='length') {
    body=note(message,'caution')+`<div class="foot"><button data-action="revise" class="alt">返回改稿</button>${runButton('resume','按实际时长继续')}</div>`
  } else if(state==='unknown') {
    body=note(message,'error')+`<div class="form-row"><input id="remote" placeholder="已受理的欧拉 Max 任务 ID">${runButton('attach','关联并续查')}</div><div class="spaced"><button class="link" data-action="retry-check">已人工排查，处理未受理的提交</button></div>`
  } else if(state==='waiting') {
    body=note(message,'caution')+`<div class="foot"><span class="mono">${esc(last().remote)}</span>${runButton('resume',last().phase==='download'?'重新获取结果':'继续查询')}</div>`
  } else if(task.result){
    const check=task.result.check
    body=`<div class="note">已完成合成与校验 · ${check.frames} 帧 · ${fmt(check.seconds)} · 音画尾差 ${(1000*check.end_diff).toFixed(2)} ms</div>
    <div class="foot"><div class="sub">改稿后生成新版本，已有画面按条件复用。</div><div class="row wrap">
    ${task.result.real_h3?'<button class="alt small" data-action="redo">重做 S1</button>':''}
    ${runButton('compose','重新合成','alt small')}</div></div>`
  } else {
    const ai=d.shots[0].mode==='h3'
    body=`${state==='failed'?note(stage+' · '+message,'error'):''}
      ${invalid.length?`<div class="note caution">${invalid.map(m=>'<p>'+esc(m)+'</p>').join('')}</div>`:''}
      <label class="check spaced"><input type="checkbox" id="confirm" ${lock(invalid.length)}>已核对标题、短名、事实依据、素材与三段口播，确认脚本及音源${d.voice==='recording'?'，录音与口播一致':''}</label>
      <div class="foot"><div class="sub">${ai?'仅 S1 使用 H3，同款同参数优先复用':'使用原图试剪，不提交 H3'}</div>
      <button data-action="run" data-value="${state==='failed'?'retry':'generate'}" disabled id="start">${icon('play')}${state==='failed'?'确认重试':'开始生成'}</button></div>`
  }
  return `<section class="panel" id="generate"><div class="panel-header"><h2><span class="number">03</span>生成成片</h2><span class="tag neutral">H3 已提交 ${task.submissions} 次</span></div>${body}</section>`
}
function reviewPanel() {
  if(!task.result) return ''
  const d=task.draft,p=task.product,approved=task.state==='approved'
  if(reviewing!==task.result.run_id){ checks.clear(); reviewing=task.result.run_id }
  if(selectedVersion) return `<section class="panel" id="review">${note('正在查看历史版本。请返回当前版本再审核或导出。','caution')}<button class="link spaced" data-action="preview">返回 V${task.version}</button></section>`
  return `<section class="panel" id="review"><div class="panel-header"><h2><span class="number">04</span>审核与导出</h2>
    <span class="tag gold">V${task.version} · 仅供测试</span></div>
    <div class="review-card"><img src="${file(task.result.cover)}" data-action="zoom" data-value="${file(task.result.cover)}" alt="当前封面">
    <div><h3>${esc(d.title)}</h3><p>${esc(p.title)}　·　${esc(d.variant)}</p><p class="mono muted">ID　${esc(p.product_id)}<br>SKU　${esc(p.sku_id||'未提供')}</p>
    <button class="link" data-action="preview">播放当前成片 ${icon('arrow')}</button></div></div>
    ${approved?`<div class="spaced">${note('已通过人工审核，下载复用本版视频。修改内容后需重新审核。')}</div>`:`<div class="divider"></div>
    ${['已对照原图核对商品颜色、结构、数量和标签','已逐句听完口播，语音清楚完整','字幕与口播一致，没有遮挡商品','已检查 AI 声明、原有标识和测试标识'].map((t,i)=>`<label class="check"><input type="checkbox" data-approval="${i}" ${on(checks.has(i))}>${t}</label>`).join('')}`}
    <div class="foot"><span class="sub">MP4、封面和发布信息 · 不会对外发布</span>
      ${approved?`<a class="btn" id="export" href="${uid()}/export?version=${task.version}" download>${icon('download')}下载测试包</a>`:`<button data-action="approve" id="approve" ${lock(checks.size!==4)}>${icon('check')}审核通过</button>`}</div></section>`
}
function runHistory(){
  if(!task?.runs.length) return ''
  return `<details data-panel="logs" ${opened.has('logs')?'open':''}><summary>运行记录　<span class="muted">H3 提交 ${task.submissions} 次</span></summary>${task.runs.slice().reverse().map(r=>`<div class="media-record">
    <strong>V${r.version} · 第 ${r.attempt} 次 · ${stateNames[r.status]}</strong><p class="muted">${stamp(r.started)}　${fmt(r.elapsed)}</p>
    <p>${labelSource(r.source)} · 模板 · ${esc(r.timeline?.[0].audio.source || (r.voice==='local'?'本机配音':'人工录音'))}</p>
    <p>${r.key?'S1 使用 H3':'S1 使用原图'} · 提交 ${r.submitted} 次 · 续查 ${r.resumes} 次</p>
    ${r.asset||r.remote?`<p class="mono">ID　${esc(r.remote||r.asset?.remote)}<br>${esc(r.asset?.id)}</p>`:''}
    <p class="muted">${Object.entries(r.timings).map(([n,t])=>esc(n)+' '+fmt(t)).join(' / ')}</p>
    ${r.error?note(r.error,'caution'):''}</div>`).join('')}</details>`
}
function preview() {
  const v=current(),r=v?.result,d=v?.draft,p=task?.product,first=r?.timeline[0]
  const source=p?.images.find(i=>i.id===d.main)
  const img=source?file(source.file):p?file(p.images[0].file):'/api/examples/box.jpg'
  if(!r && ['cover','clip'].includes(tabName) || tabName==='clip'&&!first?.clip) tabName='video'
  let screen
  if(tabName==='original'||tabName==='cover') {
    const url=tabName==='cover'?file(r.cover):img
    screen=`<img src="${url}" alt="商品图片" data-action="zoom" data-value="${url}">`
  } else if(!r) {
    screen=`<img src="${img}" alt="排版示意" data-action="zoom" data-value="${img}">
    <div class="screen-label"><span>${task?'构图预览':'示例构图'}</span><strong>${esc((d?.short_name||p?.title||'桌面收纳盒').slice(0,18))}</strong><small>${esc((d?.variant||'选购笔记').slice(0,20))}</small>
    <b>${esc((d?.shots[0]?.subtitle || (task?'等待生成':'准备买桌面收纳盒？')).slice(0,23))}</b></div>`
  } else {
    const clip=tabName==='clip'
    screen=`<video id="player" controls playsinline preload="metadata" ${clip?'muted':''} src="${file(clip?first.clip:r.video)}"></video>`
  }
  return `<aside class="panel preview" id="preview"><div class="media-head"><h2>${r?'成片预览':'画面预览'}</h2>
    ${task?.versions.length?`<select aria-label="版本" style="width:auto;padding:4px 7px;font-size:13px" id="version"><option value="0">V${task.version} · 当前</option>${task.versions.slice().reverse().map(x=>`<option value="${x.version}" ${x.version===selectedVersion?'selected':''}>V${x.version} · 只读</option>`).join('')}</select>`:'<span class="tag neutral">9∶16 竖屏</span>'}</div>
    ${task?`<div class="tabs">${tab('tab','video',r?'成片':'构图',tabName)}${tab('tab','original','原图',tabName)}${r?tab('tab','cover','封面',tabName):''}${first?.clip?tab('tab','clip','S1 源片',tabName):''}</div>`:''}
    <div class="screen">${screen}</div>
    <div class="media-meta">${icon('film')}${tabName==='clip'?'H3 原始结果 · 默认静音':tabName==='original'?'款式原图 · 点击放大':tabName==='cover'?'1080 × 1920 · JPEG':r?`1080 × 1920　·　24 fps　·　${fmt(r.check.seconds)}`:'1080 × 1920　·　24 fps　·　约 15 秒'}</div>
    ${r?`<div class="timeline">${r.timeline.map(t=>`<button data-action="seek" data-value="${t.start_frame}"><b>${t.shot_id} · ${t.mode==='h3'?'H3':'原图'}</b>${fmt(t.frames/24)}</button>`).join('')}</div>`:''}
    ${selectedVersion?`<p class="hint">仅查看旧版，编辑和导出针对 V${task.version}。</p>`:''}
    ${runHistory()}</aside>`
}
function render(keepFocus=false) {
  const focused = keepFocus && document.activeElement?.dataset.bind
  const pos = focused && [document.activeElement.selectionStart,document.activeElement.selectionEnd]
  const el = $('#player')
  const time = el?.currentTime
  const playing = el && !el.paused
  const src = el?.src
  $('#create').disabled = task?.state==='running' || !task
  $('#system').innerHTML=`<span class="dot ${Object.keys(health.errors).length?'warn':''}"></span>${Object.keys(health.errors).length?'查看缺项':'本机就绪'}`
  app.innerHTML=head()+`<div class="grid"><div class="column">${task?materials()+storyboard()+generationPanel()+reviewPanel():importPanel()}</div>${preview()}</div>`
  if(focused){
    const next=$('[data-bind="'+focused+'"]')
    next?.focus({preventScroll:true})
    if(next && pos[0]!==null && next.setSelectionRange) next.setSelectionRange(...pos)
  }
  if(src && $('#player')?.src===src && time) {
    $('#player').currentTime=time
    if(playing) $('#player').play().catch(()=>{})
  }
  clearTimeout(pollTimer)
  if(task?.state==='running') {
    elapsed()
    pollTimer=setTimeout(refresh,1500)
  }
}
function elapsed(){
  if($('#elapsed')&&last()) $('#elapsed').textContent=Math.max(0,Math.floor(Date.now()/1000-last().started))+' s'
}
setInterval(elapsed,1000)
async function refresh(){
  const id=task?.id
  if(!id) return
  try {
    const update=await api(uid())
    if(task?.id!==id || dirty) return
    if(task.rev!==update.rev) {
      task=update
      render()
      if(task.state!=='running'){
        notify(task.state==='review'?'合成完成，请播放并逐项审核':task.message,task.state==='failed')
        if(task.state==='review') jump('review')
      }
    } else pollTimer=setTimeout(refresh,1500)
  } catch(e) {
    notify('正在等待本机工作台恢复连接',true)
    pollTimer=setTimeout(refresh,3500)
  }
}
function jump(id){ document.getElementById(id)?.scrollIntoView({behavior:'smooth',block:'start'}) }
function show(data) {
  task=data
  localStorage.task=data?.id||''
  dirty=false
  selectedVersion=0
  tabName='video'
  audition={}
  opened.clear()
  matches=[]
  searchError=''
  dialog.close()
  render()
  window.scrollTo({top:0})
}
let delayed
async function save(){
  clearTimeout(delayed)
  if(pendingSave) return pendingSave
  if(!dirty) return
  const id=task.id
  pendingSave=(async()=>{
    while(dirty && task?.id===id){
      const count=generation
      const t=await api(uid()+'/draft',{rev:task.rev,draft:task.draft},'PUT')
      if(task?.id!==id) return
      if(generation!==count) { task.rev=t.rev; continue }
      task=t
      dirty=false
      selectedVersion=0
      render(true)
    }
  })().catch(e=>{
    if($('#saved')) $('#saved').textContent='保存失败'
    throw e
  }).finally(()=>pendingSave=null)
  return pendingSave
}
function changed(immediate=false){
  generation++
  dirty=true
  clearTimeout(delayed)
  if($('#saved')) $('#saved').textContent='正在保存…'
  if($('#review')) $('#review').hidden=true
  if($('#confirm')) $('#confirm').checked=false
  if($('#start')) $('#start').disabled=true
  if($('#generate') && task.result) $('#generate').hidden=true
  const attempt=()=>save().catch(e=>notify(e.message,true))
  if(composing) return
  if(immediate) attempt()
  else delayed=setTimeout(attempt,420)
}
function editField(el){
  const d=task.draft
  if(el.dataset.bind) {
    const path=el.dataset.bind.split('.')
    const key=path.pop()
    const target=path.reduce((v,k)=>v[k],d)
    const old=target[key]
    target[key]=el.type==='checkbox'?el.checked:el.value
    if(key==='narration'){
      target.subtitle=target.narration
      const sub=$('[data-bind="shots.'+path[1]+'.subtitle"]')
      if(sub) sub.value=target.narration
      delete audition[target.shot_id]
      if(!dirty) notify('本镜字幕已同步，请核对断句。录音模式需更新本段录音。')
    }
    if(key==='voice') audition={}
    if(['main','detail','variant'].includes(key)){
      d.licensed=false
      d.ai_licensed=false
      if(key==='variant') d.verified=[]
      if(key==='main'&&d.main===d.detail) d.detail=''
      if(old && key!=='variant') d.shots.forEach(s=>{ if(s.image_id===old) s.image_id=target[key]||d.main })
    }
    if(key==='mode'&&target.mode==='h3'&&!target.prompt) notify('首镜需要填写提示词')
  } else if(el.dataset.verify) {
    d.verified=el.checked?[...new Set([...d.verified,el.dataset.verify])]:d.verified.filter(x=>x!==el.dataset.verify)
  } else if(el.dataset.evidence!==undefined) {
    const s=d.shots[+el.dataset.evidence]
    s.fact_ids=el.value?[el.value]:[]
    s.advice=!el.value && s.shot_id!=='S2'
  } else if(el.dataset.seconds!==undefined){
    d.shots[+el.dataset.seconds].target_ms=Math.round(1000*Number(el.value))
  }
  changed(el.matches('select, [type=checkbox], [type=radio]'))
}
let composing=false
document.addEventListener('compositionstart',()=>{ composing=true; clearTimeout(delayed) })
document.addEventListener('compositionend',()=>{
  composing=false
  if(dirty) changed()
})
document.addEventListener('input',e=>{
  const el=e.target
  if(el.id==='query') localStorage['query-'+mode]=el.value
  if(el.matches('input[data-bind]:not([type=checkbox],[type=radio]),textarea[data-bind],[data-seconds]')) editField(el)
})
document.addEventListener('change',async e=>{
  const el=e.target
  if(el.matches('select[data-bind],[data-bind][type=checkbox],[data-bind][type=radio],[data-verify],[data-evidence]')) editField(el)
  if(el.id==='confirm' && $('#start')) $('#start').disabled=!el.checked
  if(el.dataset.approval!==undefined){
    const index=Number(el.dataset.approval)
    el.checked?checks.add(index):checks.delete(index)
    $('#approve').disabled=checks.size!==4
  }
  if(el.id==='version'){ selectedVersion=Number(el.value); tabName='video'; render() }
  if(el.type!=='file'||!el.files.length) return
  try {
    await save()
    const data=new FormData()
    if(el.id==='upload'){
      for(const f of el.files) data.append('files',f)
      show(await api('/api/samples',data))
    }else{
      data.append('file',el.files[0])
      task=await api(uid()+'/recordings/'+el.dataset.record+'?rev='+task.rev,data)
      delete audition[el.dataset.record]
      render()
      notify(el.dataset.record+' 录音已验证')
    }
  } catch(e) { notify(e.message,true) }
  finally { el.value='' }
})
document.addEventListener('toggle',e=>{
  const key=e.target.dataset.panel
  if(key && e.target.isConnected) e.target.open?opened.add(key):opened.delete(key)
},true)
document.addEventListener('keydown',e=>{
  if(e.target.id==='query'&&e.key==='Enter'&&!e.isComposing) $('[data-action="search"]').click()
})
window.addEventListener('pagehide',()=>{
  if(task && dirty && !pendingSave) fetch(uid()+'/draft',{method:'PUT',headers:{'Content-Type':'application/json'},keepalive:true,body:JSON.stringify({rev:task.rev,draft:task.draft})}).catch(()=>{})
})
async function search(){
  const q=$('#query').value.trim()
  matches=[]
  searchError=''
  try {
    if(!q) throw Error(mode==='id'?'请输入商品 ID':'请输入商品关键词')
    matches=await api('/api/products?'+new URLSearchParams({q,mode}))
  }catch(e){ searchError=e.message }
  render()
}
async function adopt(){
  dialog.close()
  Object.assign(task.draft,proposed)
  audition={}
  dirty=true
  generation++
  await save()
  jump('board')
}
async function run(action){
  const remote=$('#remote')?.value.trim()||''
  const confirmed=['generate','retry'].includes(action)?$('#confirm')?.checked:true
  dialog.close()
  task=await api(uid()+'/run',{action,rev:task.rev,confirmed,remote})
  selectedVersion=0
  tabName='video'
  audition={}
  render()
  jump('generate')
}
async function act(action,value){
  if(action==='close') return dialog.close()
  if(action==='zoom') return modal('查看图片',`<img src="${esc(value)}" alt="大图">`)
  if(action==='health'){
    health=await api('/api/health')
    const components={disk:'本机工作目录',media:'FFmpeg · H.264 + AAC',font:'中文字体',voice:health.voice||'离线配音',h3:'H3 配置',alliance:'精选本地商品'}
    return modal('本机自检',Object.entries(components).map(([k,label])=>`<div class="dialog-item"><div class="row spread"><b>${esc(label)}</b><span class="tag ${health.errors[k]?'gold':''}">${health.errors[k]?'需处理':'就绪'}</span></div>${health.errors[k]?`<p class="muted">${esc(health.errors[k])}</p>`:''}</div>`).join('')+note('自检仅检查本机配置，不会提交生成任务。'))
  }
  if(action==='history'){
    recent=await api('/api/tasks')
    return modal('历史任务',recent.length?recent.map(x=>`<button class="history" data-action="open" data-value="${x.id}"><span>${esc(x.title)} <span class="tag neutral">${labelSource(x.source)}</span><span class="mono">${x.id} · V${x.version}</span></span><span class="tag">${stateNames[x.state]}</span></button>`).join(''):note('还没有任务。'))
  }
  if(action==='open') return show(await api('/api/tasks/'+value))
  if(action==='new'||action==='switch'){
    recent=await api('/api/tasks')
    if(action==='switch'&&task.product.source==='mock'){
      mode='id'
      localStorage['query-id']=task.product.product_id
      show(null)
      return search()
    }
    return show(null)
  }
  if(action==='mode'){ localStorage.mode=mode=value; matches=[]; searchError=''; return render() }
  if(action==='example-query') $('#query').value=localStorage['query-'+mode]=mode==='id'?'9812345678901234567':'桌面收纳盒'
  if(['example-query','search'].includes(action)) return search()
  if(action==='sample-files') return $('#upload').click()
  if(action==='sample') return show(await api('/api/tasks',{source:'sample'}))
  if(action==='choose'){
    const [i,j]=value.split(','),p=matches[i]
    return show(await api('/api/tasks',{source:'mock',product_id:p.product_id,sku_id:p.skus[j].sku_id}))
  }
  if(action==='excerpt') return modal('从商品描述摘录',`<p>${esc(task.product.description)}</p><div class="spaced"><textarea maxlength="50" id="extract" placeholder="复制原文中的一条事实，保留单位和限制条件"></textarea></div><div class="foot"><span class="muted">添加后需重新核实</span><button data-action="add-excerpt">添加事实</button></div>`)
  if(action==='add-excerpt'){
    const text=$('#extract').value
    dialog.close()
    task=await api(uid()+'/facts',{rev:task.rev,text})
    return render()
  }
  if(action==='template'){
    proposed=await api(uid()+'/template')
    if(!task.draft.shots.length) return adopt()
    return modal('核对候选分镜',`<h3>${esc(proposed.title)}</h3>${proposed.shots.map(s=>`<div class="dialog-item"><b>${s.shot_id} · ${s.mode==='h3'?'H3':'原图'} · ${s.image_id}</b><p>${esc(s.narration)}</p><p class="muted">标注　${esc(s.overlay)}</p>${s.prompt?'<p class="muted">'+esc(s.prompt)+'</p>':''}</div>`).join('')}<div class="foot"><button class="alt" data-action="close">保留现稿</button><button data-action="adopt">采用候选</button></div>`)
  }
  if(action==='adopt') return adopt()
  if(action==='listen'){
    audition[value]=await api(uid()+'/listen/'+value)
    render()
    return $('#'+value+' audio').play().catch(()=>notify('音频已生成，可点击播放'))
  }
  if(action==='record') return $('[data-record="'+value+'"]').click()
  if(action==='run') return run(value)
  if(action==='revise') return jump('board')
  if(action==='redo') return modal('重做 S1',`<p>将使用当前首帧和提示词，再提交一次真实 H3。旧版本可回看，新版本需要重新审核。</p><div class="foot"><button class="alt" data-action="close">保留当前版本</button>${runButton('redo','确认重做一次')}</div>`)
  if(action==='retry-check') return modal('人工核对受理结果',`<p>请先在欧拉 Max 作品库核对，已受理的任务应回填原编号。再次提交可能重复占用算力。</p><div class="foot"><button class="alt" data-action="close">继续核对</button>${runButton('retry_checked','确认未受理，重新提交')}</div>`)
  if(action==='approve'){
    if(selectedVersion || task.result?.run_id!==reviewing || checks.size!==4) throw Error('请返回当前版本，逐项核对后再审核。')
    task=await api(uid()+'/approve',{rev:task.rev,product:checks.has(0),voice:checks.has(1),subtitle:checks.has(2),labels:checks.has(3)})
    render()
    return notify('当前版本已通过审核')
  }
  if(action==='tab'){ tabName=value; return render() }
  if(action==='preview'||action==='seek'){
    if(action==='preview') selectedVersion=0
    tabName='video'
    render()
    jump('preview')
    const v=$('#player')
    if(v){ v.currentTime=Number(value||0)/24; await v.play().catch(()=>{}) }
  }
}
document.addEventListener('click',async e=>{
  const el=e.target.closest('[data-action]')
  if(!el || el.disabled || busy) return
  e.preventDefault()
  busy=true
  try{
    await save()
    await act(el.dataset.action,el.dataset.value)
  }catch(err){
    if(dialog.open) dialog.close()
    notify(err.message,true)
  }finally{ busy=false }
})
async function init(){
  $('#history').innerHTML=icon('history')+'历史任务'
  $('#create').innerHTML=icon('plus')+'新建任务'
  $('#system').title='本机自检'
  $('#history').title='历史任务'
  health=await api('/api/health')
  if(health.errors.disk) { app.innerHTML='<div class="spaced">'+note(health.errors.disk,'error')+'</div>';return }
  recent=await api('/api/tasks')
  const latest=recent.find(v=>v.state==='running')||recent.find(v=>v.id===localStorage.task)||recent[0]
  task=latest?await api('/api/tasks/'+latest.id):null
  render()
}
init().catch(e=>{ app.innerHTML='<div class="spaced">'+note(e.message,'error')+'</div>' })
