import {$,state as s,icon,html,tip,link,pill,tab,note,checked,disabled,stamp,status,source,modal,actions,touched} from './ui.js'

export function navigation(){
  $('#bar').innerHTML=`<div class="wrap nav-inner">
    ${s.user.active?`<nav><a href="#new" class="${s.page!=='works'?'active':''}">${icon('film')}视频创作</a>
      <a href="#works" class="${s.page==='works'?'active':''}">${icon('grid')}我的作品${s.works.length?`<span class="count">${s.works.length}</span>`:''}</a></nav>`:''}
    <div class="nav-tools">${link('help',icon('help')+'<span>使用帮助</span>','plain','','aria-label="使用帮助"')}
      ${s.user.active?link('feedback',icon('msg')+'<span>提建议</span>','plain','','aria-label="提建议"')+
      link('account',icon('person'),'avatar','','aria-label="我的空间" title="我的空间"'):''}</div></div>`
  $('#footer').innerHTML=`<div class="wrap footer-inner">${link('privacy','素材与隐私','plain')}${s.user.active?link('feedback','反馈问题','plain'):''}<span class="grow"></span><span>作品由你审核和发布</span></div>`
}

export function progress(phase=1){
  return `<ol class="progress" aria-label="创作进度">${['添加商品','编辑视频','预览下载'].map((text,i)=>`<li class="${phase>i+1?'done':phase===i+1?'active':''}" ${phase===i+1?'aria-current="step"':''}><b>${phase>i+1?icon('check'):i+1}</b>${text}</li>`).join('')}</ol>`
}

export function example(){
  return `<aside class="showcase" id="showcase">
    <div class="example-head"><span>${icon('play')}成片示例</span><span>9:16　·　15 秒</span></div>
    <div class="sample-video">
      <video id="showreel" poster="/showcase/cup.jpg" playsinline preload="none" controlslist="nodownload" src="/showcase/cup.mp4" aria-label="咖啡杯示例视频，15 秒"></video>
      ${link('play-example',icon('play'),'play-example','','aria-label="播放示例成片"')}
    </div>
    <div class="example-bottom"><span><b>随行咖啡杯</b><small>照片动效 · 字幕</small></span>
      ${s.user.active?link('example','用这个示例'+icon('arrow'),'outline small'):link('play-example','试看成片'+icon('play'),'outline small')}</div>
    </aside>`
}

export function login(){
  return `<div class="login layout"><section><div class="eyebrow">${icon('film')}邀请试用</div>
    <h1>商品图变视频，<br>从这一张开始。</h1>
    <p>上传同款照片，写下一条真实卖点。字幕、封面和竖屏视频，一次做好。</p>
    <form id="login"><label>你的邀请码<input type="text" name="code" id="code" maxlength="80" autocomplete="off" autofocus required placeholder="输入邀请人发给你的专属邀请码"></label>
    <p id="login-error" role="alert" hidden></p>
    <button class="primary full">进入工作台 ${icon('arrow')}</button>
    <p class="muted fine">邀请码请仅限本人使用。进入前请阅读${link('privacy','素材与隐私说明','notice-link')}。</p></form></section>${example()}</div>`
}

const photoArt = `<span class="photo-art" aria-hidden="true"><i></i><i></i><span>${icon('image')}</span><b>${icon('plus')}</b></span>`
export function gallery(){
  if(!s.photos.length) return link('pick',photoArt+'<strong><em>点击上传</em><span class="desktop"> 或拖入商品图</span><span class="phone">商品图</span></strong><small>1–3 张同款照片 · JPG、PNG、WebP · 每张最多 20 MB</small>','upload-area')
  return `<div class="photo-grid">${s.photos.map((item,i)=>`<article>
    <button type="button" data-action="primary" data-value="${i}" title="${i?'设为主图':'查看主图'}"><img src="${item.preview}" alt="第 ${i+1} 张商品图"><span>${['主图', '细节图', '收尾图'][i]}</span></button>
    ${tip('remove-photo','close','移除第 '+(i+1)+' 张',i)}</article>`).join('')}
    ${s.photos.length<3?link('pick',icon('plus')+'<span>继续添加</span>','more-photo'):''}</div>
    <div class="line split photo-hints"><span>${s.photos.length===1?'一张也能制作，可以再加细节图。':'点击其他图片可设为主图。'}</span>${link('pick-reset','重新选择','text-btn')}</div>`
}

const entryField = (key,title,limit,placeholder,required=false) => `<label class="field">${title}<input name="${key}" id="entry-${key}" value="${html(s.entry[key])}" maxlength="${limit}" placeholder="${placeholder}" ${required?'required':''}></label>`
export function uploadForm(){
  return `<form id="manual">
    <div id="drop">${gallery()}</div>
    <div class="line split sample-hint"><span>还没准备好照片？</span>${link('example','用示例体验'+icon('arrow'),'text-btn')}</div>
    <div class="fields">
    ${entryField('title','商品名称',24,'例如，随行咖啡杯',true)}
    ${entryField('variant','款式或规格 <small>选填</small>',30,'例如，日落橙')}
    </div>
    <label class="field detail-field"><span>一句话介绍商品 <small id="length">${s.entry.fact.length}/50</small></span>
      <textarea name="fact" id="entry-fact" rows="2" maxlength="50" required placeholder="写一条真实卖点，例如，这款杯子的容量是 380 毫升。">${html(s.entry.fact)}</textarea>
    </label>
    <details ${s.entry.product_id?'open':''} class="optional"><summary>关联商品编号 <small>选填</small>${icon('down')}</summary>
      <input name="product_id" maxlength="50" value="${html(s.entry.product_id)}" aria-label="商品编号" placeholder="仅作记录，不会自动挂车或拉取商品"></details>
    <label class="checkbox consent"><input type="checkbox" name="rights" ${checked(s.entry.rights)} required><span>我有权使用这些同款照片，已确认商品信息真实。</span></label>
    <div class="form-error" role="alert" hidden></div>
    <button class="primary full" id="begin">生成视频脚本 ${icon('arrow')}</button>
    <p class="secure">${icon('shield')}这一步不消耗 AI 运镜次数 · ${link('privacy','素材与隐私','notice-link')}</p>
    </form>`
}

export function inputPreview(){
  if(!s.photos.length) return example()
  return `<aside class="showcase" id="showcase"><div class="example-head"><span>${icon('mobile')}封面示意</span><span>9:16 竖屏</span></div>
    <div class="sample-video sample-live">
      <div><b id="cover-name">${html(s.entry.title || '你的商品名称')}</b></div>
      <img src="${s.photos[0].preview}" alt="商品主图">
      <span id="cover-variant">${html(s.entry.variant||'图示款')}</span>
    </div><div class="example-bottom"><span><b>已选 ${s.photos.length} 张照片</b><small>下一步可以选风格、改文案、调字幕</small></span></div>
    </aside>`
}

function catalogLabel(){
  const provider=s.health.douyin
  if(!provider)return s.health.catalog==='alliance'?'':pill('待开通')
  if(provider.auth==='unconfigured')return pill('待配置')
  if(provider.auth!=='configured')return pill('待授权','sand')
  return pill(provider.materials?'已配置':'仅查询','approved')
}

function productRow(p,i){
  const live=s.health.catalog==='alliance'
  const loading=s.fetching===p.product_id
  const choices=p.skus.map((v,j)=>{
    const label=v.variant || (v.sku_id?'款式 '+v.sku_id:'选择并填写款式')
    const hint=live&&v.sku_id&&v.variant?`<small>${html(v.sku_id)}</small>`:''
    return link('choose',`<span>${html(label)}${hint}</span>`,'outline small',i+','+j,disabled(live&&s.health.douyin?.materials===false))
  }).join('')
  return `<article class="match">
    ${live?'':'<img src="/api/examples/'+html(p.skus[0].thumb)+'" alt="">'}
    <div><strong>${html(p.title)}</strong><small>${html(p.shop_name||'')}${p.shop_name?' · ':''}${html(p.product_id)}</small>
    <div class="line flex-wrap">${p.inspect?link('inspect',(loading?'正在查看款式…':'查看款式')+icon('right'),'outline small',i):choices}</div>
    ${p.error?note(p.error,'error'):''}</div></article>`
}

function catalogSearch(live){
  const id=s.mode==='id'
  const placeholder=live?(id?'输入纯数字商品编号':'输入商品关键词'):(id?'输入商品编号':'试试「桌面」')
  return `${live?'':'<h3>本地商品库</h3>'}
   <div class="tabs">${tab('mode','search','按关键词',s.mode)}${tab('mode','id','按商品编号',s.mode)}</div>
   <form id="search" class="line"><input maxlength="120" aria-label="搜索商品" id="query" value="${html(s.search)}" placeholder="${placeholder}" ${id?'inputmode="numeric"':''} required>
   <button class="outline">${icon('search')}查找</button></form>
   ${live?`<p class="fine">${id?'只需填写商品编号，无需粘贴商品链接。':'每次最多展示 10 件商品。点击「查看款式」后再选择。'}</p>`:'<div class="line fine">试一试 '+link('example-query',id?'9812345678901234567':'桌面','text-btn')+'</div>'}
   ${s.searchError?note(s.searchError,'error'):''}
   <div class="results">${s.matches.map(productRow).join('')}</div>`
}

export function alliance(){
  const live=s.health.catalog==='alliance', provider=s.health.douyin
  const connected=live&&(!provider||provider.auth==='configured')
  let content=''
  if(!live){
    content=`<p class="hint">${s.health.mock?'可以上传自己的照片，也可以从本地商品库选择素材。':'当前站点暂未启用联盟查询，可以先用自己的照片制作视频。'}</p>
      ${link('tab','上传自己的商品图'+icon('arrow'),'solid','manual')}
      ${s.health.mock?catalogSearch(false):''}`
  }else if(!connected){
    content=`<p class="hint">${provider.auth==='unconfigured'?'站点还没配置联盟应用，你可以先用自己的照片制作视频。':provider.interactive?'到百应确认达人授权，返回这里就可以搜索商品。工作台不会代你发布或挂车。':'本空间还没有可用的联盟授权，请联系邀请人或管理员完成连接。'}</p>
      <div class="line flex-wrap">${provider.interactive?link('connect','连接精选联盟'+icon('arrow'),'primary'):''}${link('tab','先用自己的照片','outline','manual')}</div>`
  }else{
    content=`<p class="hint">请先选商品和具体款式。编号和关键词会提交到抖店开放平台。</p>
      ${provider&&!provider.materials?note('目前仅能查询。管理员确认联盟素材的处理许可后，才可以导入图片。','warn'):''}
      ${provider&&!provider.sku?note('本站未开启款式查询，请按商品页手填款式，并逐张核实图片。'):''}
      ${catalogSearch(true)}`
  }
  return `<section class="alliance">
   <div class="line split flex-wrap"><div class="line"><h2>抖音精选联盟</h2>${catalogLabel()}</div>${provider?.interactive&&connected?link('connect','重新授权','text-btn'):''}</div>
   ${content}
   ${provider?.stored?link('unlink','断开此空间的连接','plain small'):''}
   <details class="optional"><summary>更多素材 ${icon('down')}</summary><div class="line flex-wrap">${link('box','收纳盒示例','outline small')+link('upload-json','从文件导入样本','outline small')}</div>
    <p class="fine">从文件导入时，同时选择一份 JSON 和对应图片。样本输出始终带测试标识。</p></details></section>`
}

export function home(){
  return `<div class="page-head"><div><h1>创作商品视频</h1><p>用一张商品图，做一条带字幕和封面的竖屏短片。 <a href="/studio.html">商品选品与草稿箱 →</a></p></div>${progress()}</div>
    <div class="layout entry"><section class="sheet importer">
      <div class="import-tabs">${tab('tab','manual',icon('upload')+'上传商品图',s.tab)}${tab('tab','alliance',icon('bag')+'精选联盟'+catalogLabel(),s.tab)}</div>
      ${s.tab==='manual'?uploadForm():alliance()}</section>
      ${s.tab==='manual'?inputPreview():example()}</div>`
}

export function card(t){
  const locked=['running','unknown','waiting'].includes(t.state)
  return `<article class="work-card">
    <a href="#work/${t.id}" aria-label="打开${html(t.title)}">
      <div class="work-cover"><img loading="lazy" src="/api/tasks/${t.id}/media/${encodeURIComponent(t.thumb)}" alt="">${pill(status[t.state],t.state)}
        ${t.duration?`<small>${icon('play')}${Number(t.duration.toFixed(1))} 秒</small>`:''}</div>
      <h3>${html(t.headline || t.title)}</h3>
      <p>${source(t.source)} · V${t.version} · ${stamp(t.updated)}</p>
    </a>${locked?'':tip('delete','trash','删除作品',t.id)}
    </article>`
}

export function library(filter='all'){
  const items=s.works.filter(t=>filter==='all'||(filter==='manual'?t.source==='manual':t.state===filter))
  return `<div class="page-head"><div><h1>我的作品</h1><p>从上次停下的地方继续，或下载已经核对的作品。</p></div><a href="#new" class="solid primary">${icon('plus')}新建视频</a></div>
   ${s.works.length?`<div class="tabs library-tabs">${[['all','全部'],['manual','自有商品'],['draft','草稿'],['review','待核对'],['approved','可下载']].map(([mode,text])=>tab('filter',mode,text,filter)).join('')}</div>`:''}
   ${items.length?`<div class="works">${items.map(card).join('')}</div>`:`<div class="empty sheet">${photoArt}<h2>${filter==='all'?'第一条短片，从一张照片开始':'这里暂时还没有作品'}</h2>
    <a class="solid" href="#new">开始创作 ${icon('arrow')}</a></div>`}`
}

export function feedback(){
  modal('这次体验怎么样？',`<form id="feedback-form">
    <p class="hint">有哪一步让你犹豫，或者哪一点最有帮助？</p>
    <div class="rating">${[['useful','还想再用'],['unsure','再看看'],['hard','有点难用']].map(([key,text])=>`<label><input type="radio" name="score" value="${key}" required><span>${text}</span></label>`).join('')}</div>
    <textarea rows="4" maxlength="500" aria-label="反馈内容" name="body" placeholder="写下你的建议（选填），不要填写联系方式或密钥"></textarea>
    <p class="fine">只向工作台管理员提交评价和留言，不附带商品或视频。</p>
    ${actions('<button class="primary">提交反馈</button>')}</form>`)
}

export function account(){
  const quota=s.health.quota
  modal('我的空间',`<p>${s.user.invited?'邀请试用 · '+html(s.user.space):'本机个人空间'}</p>
    ${quota?`<div class="usage">${[['video','视频制作'],['h3','AI 运镜']].map(([k,v])=>`<div class="line split"><span>${v}</span><b>今日剩余 ${quota[k].remaining} / ${quota[k].total} 次</b></div>`).join('')}</div><p class="hint">每天北京时间零点重置。守护好你的邀请码，持有它的人可以打开该空间。</p>`:''}
    ${actions(link('privacy','查看隐私说明','plain'),s.user.invited?link('logout','退出空间','outline'):link('health','环境检查','outline'))}`)
}

export function info(type){
  if(type==='privacy') return modal('素材与隐私',`<div class="prose">
    <h3>只上传你有权使用的内容</h3><p>点击生成脚本后，同款商品图和文字会保存到工作台所在设备。录音、分镜和成片也存放在这里。请勿上传个人证件、订单截图或密钥。</p>
    <h3>哪些内容会发送给外部服务？</h3><p>照片动效和模板文案由工作台处理。启用精选联盟后，授权在百应进行，服务器保存本空间的授权令牌，用于向抖店开放平台发送关键词、商品编号并获取授权商品信息。可断开连接并到百应解除授权。只有你选择 AI 运镜并授权生成时，首镜图片和提示词才会发往欧拉 Max。外部处理和保留期限以服务方约定为准。</p>
    <h3>谁能看到作品？</h3><p>${s.user.invited?'每个邀请码对应独立空间，请勿共享。登录会话最多保留 14 天，共用设备用完请退出。':'本机个人模式没有账号，能打开该工作台的人都可访问。'}工作台管理员具备存储访问权限。你可以从「我的作品」删除工作台上的作品和素材。已下载、备份及外部服务的副本需要另行处理。</p>
    <p>工作台保存必要的试用次数、错误状态和你主动提交的反馈，用于改进流程。这些记录不会随作品删除。未接入第三方统计，不会自动发布或挂车。</p>
    ${s.user.invited?`<h3>保存与联系</h3><p>${html(s.user.notice?.retention||'作品保留至你删除或管理员清理。其他记录的保存期限请向邀请人确认。')}</p>
    ${s.user.notice?.operator?`<p>运营方　${html(s.user.notice.operator)}</p>`:''}
    <p>如需查阅、更正或删除数据，请联系${html(s.user.notice?.contact||'发给你邀请码的人')}。</p>`:''}</div>`)
  if(type==='health') return modal('环境检查',`<div class="prose">${Object.entries({media:'视频处理',font:'中文字体',voice:s.health.voice||'原声',disk:'作品存储',h3:'欧拉 Max 视频生成'}).map(([key,title])=>`<div class="line split"><strong>${html(title)}</strong>${pill(s.health.errors[key]?'需配置':'可用',s.health.errors[key]?'sand':'approved')}</div>${s.health.errors[key]?note(s.health.errors[key]):''}`).join('')}<p>${s.health.douyin?.auth==="configured"?"精选联盟已配置，授权状态以实际查找结果为准。":"尚未连接精选联盟，可上传自有商品。"}</p></div>`)
  modal('使用帮助',`<div class="prose">
    <h3>1　选一件商品</h3><p>照片要清楚、颜色和款式一致。第一张放商品全貌，另外两张可以拍细节和侧面。写一条有依据的信息，比如“杯子容量为 380 毫升”。</p>
    <h3>2　看脚本，调字幕</h3><p>系统根据卖点起草三句文案。直接修改文字就能同步字幕。照片动效不消耗 AI 运镜次数，AI 运镜只制作开头约 5 秒。</p>
    <h3>3　播放核对，再下载</h3><p>对照原图检查商品、声音和字幕。核对后可下载视频、封面或整包。发布前请按平台要求声明 AI 合成和广告内容。</p>
    <p>自己上传的商品可用照片动效生成自有素材作品。本地样品生成的作品请勿发布。</p></div>
    ${actions(link('privacy','素材与隐私','plain'),link('close','知道了','solid'))}`)
}
