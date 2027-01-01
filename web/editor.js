import {state as s,icon,html,tip,link,pill,tab,note,checked,disabled,status,source,modal,actions,at,current,taskPath,run,file,seconds} from './ui.js'
import {progress} from './start.js'

export const shotNames=['开场','讲卖点','收尾']
export const angles={guide:'选购指南',scene:'场景提问',direct:'直说重点',classic:'通用介绍'}
export const selectedImages = () => s.task.product.images.filter(i=>['main','detail','finish'].map(at).includes(i.id))
const imageName = id => s.task.product.images.find(i=>i.id===id)?.file
const field = (key,title,limit,extra='') => `<label class="field"><span>${title}</span><input data-bind="${key}" value="${html(at(key))}" maxlength="${limit}" ${extra}></label>`
const area = (key,label,limit=300) => `<label class="field"><span>${label}</span><textarea rows="2" data-bind="${key}" maxlength="${limit}">${html(at(key))}</textarea></label>`
const options = (values,chosen)=>values.map(([key,text,blocked])=>`<option value="${html(key)}" ${chosen===key?'selected':''} ${disabled(blocked)}>${html(text)}</option>`).join('')
const select = (key,title,values)=>`<label class="field"><span>${title}</span><select data-bind="${key}">${options(values,at(key))}</select></label>`
const toggle = (key,text) => `<label class="checkbox"><input type="checkbox" data-bind="${key}" ${checked(at(key))}><span>${text}</span></label>`
const details = (key,title,body) => `<details class="optional" data-panel="${key}" ${s.opened.has(key)?'open':''}><summary>${title}${icon('down')}</summary>${body}</details>`
export const versionList = () => s.task.versions.length ? `<select id="version" aria-label="切换作品版本"><option value="0">V${s.task.version} · 当前版本</option>${s.task.versions.slice().reverse().map(v=>`<option value="${v.version}" ${s.version===v.version?'selected':''}>V${v.version} · 历史预览</option>`).join('')}</select>` : ''
const phases={running:'视频制作中',waiting:'等待取回视频',unknown:'需要核对提交结果',length:'确认成片时长',failed:'视频制作暂停',review:'核对成片',approved:'下载作品'}
export function chosenFact(){
  return s.task.product.facts.find(f=>f.id===at('fact'))
}
export function workHead(){
  const t=s.task,phase=s.phase
  const title=s.version?'历史预览':phase===3?phases[t.state]:phase===2?'编辑视频':'确认商品'
  const back=s.version?'current':phase===2&&t.result?'review':phase===1&&t.draft.shots.length?'edit':phase===2&&!t.result?'materials':'works'
  return `<div class="page-head work-head"><div><div class="line">
    ${tip(back,'back',back==='works'?'我的作品':'返回')}<h1>${title}</h1>${pill('V'+current().version)}
    ${phase<3?'<small id="saved" aria-live="polite">'+(s.dirty?'保存中…':'已保存')+'</small>':''}</div>
    <p>${html(t.draft.short_name||t.product.title)}<i></i>${source(t.product.source)}<i></i>编号 ${t.id}</p>
    </div>${progress(phase)}</div>`
}
function materials(){
  const t=s.task,p=t.product,d=t.draft
  const imgs=p.images.map((item,i)=>[item.id,'照片 '+(i+1)])
  const sku=!!(p.sku_id&&p.variant)||!!t.runs.length
  const main=imageName(d.main)||p.images[0].file
  return `<div class="layout">
    <section id="materials" class="sheet editor-sheet">
    <div class="line split"><h2>商品资料</h2>${link('new','换一件商品'+icon('arrow'),'text-btn')}</div>
    <div class="product">${html(p.title)} · ${source(p.source)}
    <small>${p.product_id?'商品编号 '+html(p.product_id):'未关联商品编号'}${p.sku_id?'　款式编号 '+html(p.sku_id):''}</small>
    ${p.description&&p.description!==p.title?`<p class="hint">${html(p.description)}</p>`:''}</div>
    ${p.shared_gallery?note('以下是商品公共图片，请只选与该款式一致的图。如果无法核实，请换商品。','warn'):''}
    ${p.source==='alliance'&&!p.variant?note('请对照商品页核实款式，在下方填写实际颜色、容量或型号。'):''}
    ${p.source==='alliance'&&d.short_name.length>50?note('请将商品短名精简至 50 字以内，便于口播。'):''}
    <div class="fields">${field('short_name','商品短名',50)}${field('variant','款式或规格',50,sku?'readonly':'placeholder="请填写所选款式"')}</div>
    <div class="photo-strip">${p.images.map((img,i)=>link('zoom',`<img src="${file(img.file)}" alt="照片 ${i+1}"><small>照片 ${i+1}</small>`,img.id===d.main?'picked':'',img.file)).join('')}</div>
    ${p.images.length>1?`<div class="fields third">${select('main','主图',[['','选主图'],...imgs])}${select('detail','细节图',[['','复用主图'],...imgs.filter(a=>a[0]!==d.main)])}${select('finish','收尾图',[['','复用主图'],...imgs.filter(a=>a[0]!==d.main&&a[0]!==d.detail)])}</div>`:''}
    <div class="block">${toggle('licensed','已确认图片属于同款商品，且有权在工作台使用。')}</div>
    <div class="line split"><h3>选一条真实卖点</h3>${p.description?link('excerpt',p.source==='alliance'?'从原始标题摘录':'从描述摘录','text-btn'):''}</div>
    ${p.facts.length?p.facts.map(f=>`<div class="fact"><label class="checkbox"><input type="radio" data-bind="fact" name="fact" value="${f.id}" ${checked(d.fact===f.id)}><span>${html(f.text)}<small>${html(f.source)}</small></span></label>
      <label class="checkbox"><input type="checkbox" data-verify="${f.id}" ${checked(d.verified.includes(f.id))}>已核实</label></div>`).join(''):note('请从商品标题或说明逐字摘录一条规格信息，并核实后再继续。')}
    <p class="hint" id="material-issues">${html(t.material_issues[0]||'信息已确认，生成脚本不会调用 AI 运镜。')}</p>
    <div class="line flex-wrap">${d.shots.length?link('edit','继续编辑原稿','outline'):''}
    ${link('template',(d.shots.length?'重新起草文案':'生成视频脚本')+icon('arrow'),'primary grow',d.shots.length?d.angle||'classic':'guide','id="template"')}</div>
    </section>
    <aside class="showcase"><div class="example-head"><span>${icon('image')}商品原图</span><span>点击可放大</span></div>
     ${link('zoom',`<img src="${file(main)}" alt="选中的商品图">`,'asset-view',main)}
     <div class="example-bottom">${versionList() || '<small>请核对款式和数量</small>'}</div></aside>
    </div>`
}

function previewPanel(){
  const d=s.task.draft
  return `<aside class="showcase editor-preview" id="preview">
    <div class="example-head"><span>${icon('mobile')}排版预览</span><span>9:16　·　约 ${Math.round(d.shots.reduce((n,a)=>n+a.target_ms,0)/1000)} 秒</span></div>
    <div class="sample-video"><img id="still" alt="当前排版预览"><span id="still-tip" role="status">正在更新预览…</span></div>
    <div class="tabs shot-tabs">${['cover','S1','S2','S3'].map((id,i)=>tab('part',id,['封面',...shotNames][i],s.part)).join('')}</div>
    <p class="fine" id="preview-hint">静态预览 · 生成成片后可看完整动效</p>
    </aside>`
}
function shotCard(shot,i){
  const key='shots.'+i+'.'
  const d=s.task.draft, recording=d.voice==='recording'&&shot.mode!=='h3', sid=shot.shot_id
  const audio=s.task.recordings[sid]
  const imgs=selectedImages().map(img=>[img.id,img.id===d.main?'主图':img.id===d.detail?'细节图':'收尾图'])
  const facts=s.task.product.facts.filter(f=>d.verified.includes(f.id)).map(f=>[f.id,f.text])
  const evidence=`<label class="field"><span>本段依据</span><select data-evidence="${i}">${options([[ '',i===1?'请选择依据':'只提问或给建议'],...facts],shot.fact_ids[0]||'')}</select></label>`
  const advanced=`<div class="fields">${field(key+'overlay','画面大字',60)}${evidence}
     ${select(key+'image_id','使用照片',imgs)}
     <label class="field"><span>目标秒数</span><input type="number" min="0.1" max="${s.user.invited?60:120}" step=".01" data-seconds="${i}" value="${shot.target_ms/1000}"></label></div>
    ${area(key+'subtitle','字幕 · 可调整标点和断句，改口播会同步重置')}
    ${shot.mode==='h3'?area(key+'prompt','AI 运镜提示词 · 只发送首图和这段内容',12000):''}`
  return `<article class="shot" id="${sid}">
    <div class="shot-content">
    ${link('part',`<img src="${file(imageName(shot.image_id) || s.task.product.images[0].file)}" alt="查看${shotNames[i]}排版"><small>0${i+1}</small>`,'shot-thumb',sid)}
    <div class="shot-copy">
    <div class="line split"><h3>${shotNames[i]} <small>${seconds(shot.target_ms/1000)}</small></h3><div class="line audio-menu">
    ${recording?link('record',icon('upload')+(audio?'换录音':'传录音'),'text-btn',sid)+link('mic',icon('microphone')+'录制','text-btn',sid):''}
    ${recording?link('listen',icon('speaker')+'试听','text-btn listen',sid,disabled(!audio)):''}
    </div></div>
    <textarea rows="2" class="narration" data-bind="${key}narration" aria-label="${shotNames[i]}口播" placeholder="写下这一段的口播" maxlength="${s.user.invited?100:300}">${html(shot.narration)}</textarea>
    </div></div>
    <div class="issue" data-issues="${sid}" role="status"></div>
    ${details(sid,'字幕、画面与时长'+(shot.mode==='h3'?'、运镜提示词':''),advanced)}
   </article>`
}
function modeBox(){
  const d=s.task.draft
  const h3=d.shots[0].mode==='h3', quota=s.health.quota?.h3
  const allowed=s.task.product.ai_allowed && (s.task.product.source!=='alliance'||s.health.douyin?.ai===true)
  const hasAccess=s.health.h3 && allowed && (!quota || quota.total>0)
  const key=d.theme==='classic'||!d.theme?'image':'motion'
  const desc=hasAccess?(quota?'今天剩余 '+quota.remaining+' 次':'首镜约 5 秒'):(allowed?'暂未开启':'素材未授权')
  return `<div class="segment-label">画面方式</div><div class="modes">
    ${link('mode-shot',icon('image')+'<span><b>'+(key==='motion'?'照片动效':'原图试剪')+'</b><small>不消耗 AI 次数</small></span>','option '+(!h3?'active':''),key)}
    ${link('mode-shot',icon('sparkle')+'<span><b>AI 运镜</b><small>'+desc+'</small></span>','option '+(h3?'active':''),'h3',disabled(!hasAccess&&!s.task.reuse))}
    </div>
    ${h3?`<div class="permission">${toggle('ai_licensed','允许将开场照片和提示词发送至欧拉 Max 生成 5 秒视频，保留原声。')}</div>`:''}`
}
function editPanel(){
  const t=s.task,d=t.draft,fact=chosenFact()
  const themes=[['warm','暖调日常'],['fresh','清新简约'],['ink','深色质感']]
  if(!d.theme||d.theme==='classic') themes.push(['classic','原版'])
  return `<div class="layout editor-layout"><div class="editor-column">
    <section class="sheet editor-sheet" id="board">
    <div class="line split"><h2>视频风格</h2>${link('materials','商品资料'+icon('right'),'plain small')}</div>
    <div class="theme-list">${themes.map(([id,text])=>link('theme',`<i class="swatch ${id}"></i>${text}${(d.theme||'classic')===id?icon('check'):''}`,'theme '+((d.theme||'classic')===id?'active':''),id)).join('')}</div>
    <div class="tuning"><div>${modeBox()}</div>
    <label class="field voice"><span>照片镜头声音</span><select id="voice">${options([['original','静音'],['recording','自己的录音']],d.voice==='recording'?'recording':'original')}</select></label></div>
    ${t.product.source==='alliance'&&d.shots[0].mode!=='h3'?note('联盟商品使用照片生成的作品仅供测试。正式导出需获准使用 AI 运镜，并完成成片核对。','warn'):''}
    ${d.voice==='recording'?note('可为照片镜头录音，或上传 WAV、MP3。改口播后，该段需要重录。'):''}
    <div class="line split block-title"><h2>脚本与字幕</h2>${link('rewrite',icon('refresh')+'换个写法','outline small')}</div>
    <div class="fact-line">${icon('bookmark')}<span>卖点　${html(fact?.text||'待核实')}</span>${t.product.source==='manual'?tip('correct','pencil','更正商品卖点'):''}</div>
    ${field('title','封面标题',100)}
    <div class="line split row-title"><strong>三段口播</strong><small>修改口播会同步更新字幕</small></div>
    ${d.shots.map(shotCard).join('')}
    <div id="blockers" role="status"></div>
    <div class="action-bar">
      ${link('preview',icon('mobile')+'看排版','outline mobile-preview')}
      ${link('generate',icon('film')+(t.result?'返回成片':'生成视频'),'primary grow','','id="start"')}
    </div>
    <p class="secure" id="cost"></p>
    <div class="line split archive" ${versionList()?'':'hidden'}><small>回看旧版</small>${versionList()}</div>
    </section></div>
    ${previewPanel()}</div>`
}
function pending(){
  const t=s.task,state=t.state
  const first=t.draft.shots[0]
  const stages=first.mode==='h3'?['准备音轨','镜头生成','合成','校验']:['准备音轨','合成','校验']
  const names={'等待制作':'已排队','准备':'准备素材','提交 S1':'提交开场画面','取回文件':'取回开场视频','镜头生成':'制作开场动效','准备音轨':'准备音轨','合成':'合成画面和字幕','校验':'检查画面与声音'}
  const pos=stages.indexOf(['提交 S1','取回文件'].includes(t.stage)?'镜头生成':t.stage)
  let buttons=''
  if(state==='length') buttons=link('edit','返回改稿','outline')+link('continue','按实际时长继续','primary','resume')
  if(state==='waiting') buttons=link('continue','继续取回原视频','primary','resume')
  if(state==='failed') buttons=link('edit','返回修改','outline')+link('continue','重试这一步','primary','retry')
  if(state==='unknown'&&!s.user.invited) buttons=link('resolve','核对原任务','primary')
  const alert=state==='unknown'&&s.user.invited?'请联系邀请人，并提供作品编号和空间编号核实原任务。请勿重新提交。':t.message
  return `<section class="sheet progress-screen">
    <div class="progress-layout"><div class="progress-photo"><img src="${file(imageName(first.image_id))}" alt="正在处理的开场图"></div>
    <div><div class="line"><h2>${names[t.stage] || '准备素材'}</h2>${state==='running'?'<span class="spinner"></span><small id="elapsed"></small>':''}</div>
    ${state==='running'?`<div class="stage-lines">${stages.map((v,i)=>`<div class="${pos===i?'now':pos>i?'done':''}"><i></i><span>${names[v]}</span></div>`).join('')}</div>
      <p class="hint">可以离开这个页面，稍后从「我的作品」继续查看。${first.mode==='h3'?'AI 运镜可能需要几分钟。':''}</p>`:''}
    ${alert?note(alert,state==='running'?'':'warn'):''}
    <div class="line flex-wrap">${buttons || '<a href="#works" class="outline">我的作品</a>'}</div></div></div>
    </section>`
}
export function reviewPanel(){
  const t=s.task,v=current(),res=v.result,first=res.timeline[0]
  const type=s.view
  const approved=!s.version && t.state==='approved'
  const video=type==='video'
  const canExport=approved && t.approved?.version===t.version
  const src=type==='raw'?first.clip:video?res.video:res.cover
  const tabs=[['video','成片'],['cover','封面'],...(first.clip?[['raw','AI 原片']]:[]),['original','商品图']]
  const download=taskPath()+'/export?version='+t.version
  const test=t.package==='仅供测试'
  const label=t.product.source==='manual'?'自有素材 · 商品资料由你提供':'精选联盟 · 请核实商品编号'
  const controls=[['product','商品外观、数量和款式与原图一致'],['voice','已核对声音和文案'],['subtitle','字幕清晰，数字、单位和卖点无误'],['labels','已核对发布声明和素材授权']]
  return `<div class="layout review-layout" id="review">
    <aside class="showcase review-player">
    <div class="tabs review-tabs">${tabs.map(([id,title])=>tab('view',id,title,type)).join('')}</div>
    <div class="sample-video">
    ${type==='original'?link('zoom',`<img alt="商品原图" src="${file(imageName(first.image_id))}">`,'original',imageName(first.image_id)):
      type==='cover'?link('zoom',`<img alt="作品封面" src="${file(src)}">`,'original',src):
      `<video id="player" playsinline controls preload="metadata" ${video?'poster="'+file(res.cover)+'"':''} src="${file(src)}" aria-label="视频预览"></video>`}
    </div>
    <div class="line preview-meta">${type==='raw'?'AI 原片 · 请对照成片核对声音':type==='original'?'点击图片可以放大':'1080 × 1920　·　24 帧/秒　·　'+seconds(res.check.seconds)}</div>
    </aside>
    <section class="sheet editor-sheet review-info">
    <div class="line split flex-wrap"><h2>${approved?'作品已核对':'成片信息'}</h2>${versionList() || pill(status[t.state],t.state)}</div>
    <div class="product-row"><button data-action="zoom" data-value="${imageName(v.draft.main)}"><img src="${file(imageName(v.draft.main))}" alt="放大主图"></button><div><h3>${html(v.draft.title)}</h3><p>${html(v.draft.short_name)} · ${html(v.draft.variant)}</p>
    ${t.product.product_id?`<small>商品编号 ${html(t.product.product_id)}</small>`:''}
    ${t.product.source==='alliance'?`<small>款式编号 ${html(t.product.sku_id||'未提供，请按商品页核对')}</small>`:''}</div></div>
    <div class="review-lines">
    ${res.timeline.map((item,i)=>link('seek',`<small>${(item.start_frame/24).toFixed(1)}s</small><img src="${file(imageName(item.image_id))}" alt=""><span>${html(v.draft.shots[i].narration)}</span>${icon('play')}`,'cue',i)).join('')}
    </div>
    <div class="line split meta-row"><span>${first.clip?'AI 运镜':'商品照片'} · ${html([...new Set(res.timeline.map(t=>t.audio.source))].join(' / '))}</span>
    ${!s.version?link('edit','修改脚本'+icon('pencil'),'text-btn'):''}</div>
    ${s.version?note('历史版本只供回看。下载或修改请回到当前版本。')+link('current','回到当前版本','primary full'):
    canExport?`<div class="export-area">
      <h3>${icon('done')}可以下载了</h3>
      <p>${test?'这是测试作品，请勿发布。':'发布前请按平台要求声明 AI 合成和广告内容，手动关联正确的商品。'}</p>
      <a download class="primary full" id="video-download" href="${download}&kind=video">${icon('download')}保存视频 MP4</a>
      <div class="line export-list"><a class="outline" download href="${download}&kind=cover">保存封面</a>${link('copy','复制文案','outline')}<a class="outline" download id="export" href="${download}">${test?'测试包':'全部打包'} ZIP</a></div>
      <div class="line split"><small>这次做视频顺利吗？</small>${link('feedback','告诉我们'+icon('msg'),'text-btn')}</div></div>`:
    `<div class="approval"><h3>播放后，逐项核对</h3>
      ${controls.map(([key,text])=>`<label class="checkbox"><input type="checkbox" data-approval="${key}" ${checked(s.checks.has(key))}><span>${text}</span></label>`).join('')}
      <button type="button" data-action="approve" id="approve" class="primary full" ${disabled(s.checks.size<4)}>确认无误，准备下载 ${icon('arrow')}</button>
      <p class="fine">${test?'仅供测试，请勿发布。':label} · 不会自动发布</p></div>`}
    ${!s.version?details('more','重新制作与生成记录',`<p class="hint">本作品共提交 ${t.submissions} 次 AI 运镜。当前音源为 ${html(first.audio.source)}。重新制作会保留旧版，新版需再次核对。</p>
      <div class="line flex-wrap">${link('continue','重新合成','outline small','compose')}${first.clip?link('continue','重新生成开场','outline small','redo'):''}</div>`):''}
    </section></div>`
}
export function renderTask(){
  return workHead() + (s.version?reviewPanel():s.phase===1?materials():s.phase===2?editPanel():s.task.result?reviewPanel():pending())
}
export function willSubmit(action){
  if(at('shots.0.mode')!=='h3'||action==='compose'||action==='attach')return false
  if(action==='resume')return !run()?.remote&&!run()?.asset
  if(action==='redo'||(action==='retry'||action==='retry_checked')&&run()?.redo&&!run()?.asset)return true
  return !s.task.reuse
}
export function generateDialog(action){
  const t=s.task, draft=t.draft
  const ai=draft.shots[0].mode==='h3'
  const newCall=willSubmit(action)
  const quota=s.health.quota
  const notes = newCall?'将把开场照片和提示词发给欧拉 Max 生成约 5 秒画面，提交 1 次 AI 运镜。':ai?'将复用已有的开场画面或继续查询原任务，不会新提交 AI 运镜。':'使用商品照片和'+(draft.voice==='recording'?'你的录音':'字幕')+'，不向外部视频服务发送素材。'
  modal(action==='redo'?'重新生成开场？':'确认制作视频',`<div class="confirm-info">
    <div class="product-row"><img src="${file(imageName(draft.shots[0].image_id))}" alt="开场照片"><div><h3>${html(draft.title)}</h3>
    <small>${source(t.product.source)} · ${html(draft.variant)} · ${(ai?'首镜原声 · ':'')+(draft.voice==='recording'?'照片用我的录音':'照片静音')}</small></div></div>
    <div class="summary-list">${draft.shots.map((shot,i)=>`<p><b>${shotNames[i]}</b><span>${html(shot.narration)}</span></p>`).join('')}</div>
    ${newCall?`<details class="optional" open><summary>将发送的提示词 ${icon('down')}</summary><p class="hint">${html(draft.shots[0].prompt)}</p></details>`:''}
    ${note(notes+(quota && newCall?' 今日剩余 '+quota.h3.remaining+' 次。':''),newCall?'warn':'')}
    ${t.product.source==='alliance'&&!ai?note('这一版仅供测试，请勿发布。','warn'):''}
    ${quota && action!=='resume'?`<p class="fine">本次将使用 1 次视频制作机会，今日还剩 ${quota.video.remaining} 次。</p>`:''}
    <label class="checkbox"><input id="confirm" type="checkbox"><span>我已核对图片、卖点、口播、声音方式和所选动效。</span></label></div>
    ${actions(link('close','再看看','outline'),link('run',newCall?'确认并使用 1 次 AI 运镜':'确认生成','primary',action,'id="run" disabled'))}`)
}
export function rewriteDialog(){
  modal('换个写法',`<p class="hint">根据你核实的信息，先看一份新的开场和结尾。确认采用后才会替换当前脚本。</p>
    <div class="rewrite-options">${Object.entries(angles).map(([key,title],i)=>link('template',`<span><b>${title}</b><small>${['按规格给出选购建议','从使用时的疑问开始','直接点出要关注的信息','介绍一个卖点，提醒核对款式'][i]}</small></span>${icon('right')}`,'outline',key)).join('')}</div>`)
}
