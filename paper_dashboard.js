"use strict";
(() => {
const data=JSON.parse(document.getElementById("records").textContent);
const app=document.getElementById("app"), days=data.days, rules=data.rules;
const symbol={
  grid:"M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  users:"M15 21v-2a5 5 0 0 0-5-5H7a5 5 0 0 0-5 5v2M12.5 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0M16 3a4 4 0 0 1 0 8m1 3a5 5 0 0 1 5 5v2",
  chart:"M3 3v17h18M7 14l4-4 3 2 6-7m-5 0h5v5",
  gauge:"M3 18a10 10 0 1 1 18 0H3ZM12 14l5-6M12 14h.01",
  coin:"M3 6a9 3.5 0 1 0 18 0A9 3.5 0 1 0 3 6M3 6v12a9 3.5 0 0 0 18 0V6M3 12a9 3.5 0 0 0 18 0",
  clock:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
  left:"m15 6-6 6 6 6",right:"m9 6 6 6-6 6",down:"m6 9 6 6 6-6",
  date:"M4 5h16v16H4z M4 10h16M8 3v4m8-4v4",
  refresh:"M20 10a8 8 0 0 0-14-4L3 9m0-5v5h5M4 14a8 8 0 0 0 14 4l3-3m0 5v-5h-5",
  wallet:"M20 8V5H6a3 3 0 0 0 0 6h15v10H6a3 3 0 0 1-3-3V8m18 6h-6v4h6",
  pulse:"M2 12h5l3-8 4 16 3-8h5",
  up:"M3 18 10 11l4 4 7-9m-7 0h7v7",fall:"m3 6 7 7 4-4 7 9m-7 0h7v-7",
  shield:"m12 2 8 3v7c0 4-3 7-8 10-5-3-8-6-8-10V5z M8 12l3 3 5-6",
  chat:"M21 11a9 8 0 0 1-9 8H8l-5 3 1-6a9 8 0 1 1 17-5ZM8 10h8M8 14h5",
  reply:"M8 4 2 10l6 6v-4h4c4 0 7 2 9 6 0-8-3-12-13-12Z",
  alert:"M12 3 2 21h20L12 3Zm0 7v4m0 3v.1",info:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 16v-5m0-3v-.3",
  check:"m4 13 5 5L20 6",paper:"M5 3h10l4 4v14H5zM9 11h6m-6 4h6M14 3v5h5",
  pause:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9v6m6-6v6",
  play:"m6 4 13 8-13 8Z",box:"M3 7h18v13H3zM8 7V4h8v3M3 12h18m-11 0v2h4v-2"
};
function icon(key){return '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="'+symbol[key]+'"/></svg>'}
const esc=x=>String(x??"—").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const clean=s=>String(s).normalize("NFKC");
const fmt=n=>Number(n).toLocaleString("ja-JP",{maximumFractionDigits:2});
const yen=n=>(n<0?"−":"")+"¥"+fmt(Math.abs(n));
const delta=n=>(n>0?"+":"")+yen(n);
const signed=n=>n===0?"":n>0?"pos":"neg";
const date=d=>d?d.slice(0,10).replaceAll("-","/"):"—";
const md=d=>date(d).slice(5);
const stamp=s=>s?date(s)+" "+s.slice(11,16):"—";
const sum=(list,key)=>list.reduce((s,r)=>s+(r[key]??0),0);
const label=(s,t="")=>'<span class="badge '+t+'">'+esc(s)+'</span>';
const nav=[["grid","ダッシュボード"],["users","AIチームの議論"],["chart","資産・取引履歴"],["gauge","AI利用状況"],["pulse","成績比較"],["shield","10万円枠の確認"]];
const roles={analysis:"分析AI（単独）",challenge:"反証AI",single:"単独AI",trend:"トレンド",breakout:"高値突破",fundamental:"業績・財務",news:"ニュース・開示",rebound:"逆張り",bull:"強気役",bear:"弱気役",reply:"強気役の再応答",risk:"リスク担当",lead:"統括AI"};
let experimentOpen=false, page=location.hash==="#prepare"?5:0, index=days.length-1, tab=0, ticker=null;
const now=()=>days[index];
const cap=()=>now()?.cap??rules.calls;
const pending=()=>index===days.length-1?data.pending:null;
const account=()=>pending()?.[1]??now()?.account??{cash:rules.capital,equity:rules.capital};
const orders=o=>o?esc(clean(o.name))+"　"+rules.shares+"株":"なし";
const empty=s=>'<div class="blank">'+icon("info")+esc(s)+'</div>';
function head(title,sub=""){return '<div class="sectionHead"><h2>'+title+'</h2>'+sub+'</div>'}
function button(key,title,disabled=false){return '<button class="square" data-act="'+key+'" title="'+title+'" aria-label="'+title+'" '+(disabled?'disabled':'')+'>'+icon(key)+'</button>'}
function linked(k){return k&&k!=="留保"?clean(now().firms[k]?.name||"不明"):"見送り"}
function usage(){
 const u=data.usage;
 const w=u?.windows.find(v=>v.minutes===10080)||u?.windows[0];
 const expired=w?.reset&&Date.now()>=Date.parse(w.reset);
 const old=u?.cached||Date.now()-Date.parse(u?.at)>12*3600000;
 const name=w?.minutes===10080?"週間利用枠":w?fmt(w.minutes/60)+"時間枠":"利用枠";
 return {u,w,expired,old,name,left:!w||expired?null:Math.round((100-w.used)*100)/100};
}
function shell(){
 const last=days.at(-1);
 const options=days.map((d,i)=>'<option value="'+i+'" '+(i===index?'selected':'')+'>'+date(d.date)+'</option>').reverse().join("");
 return `<aside><div class="logo"><svg viewBox="0 0 36 34" aria-hidden="true"><path fill="#5ee8cb" d="M1 29 16 3h6L7 29zm11 0 12-20 4 7-8 13zM23 29l6-10 6 10Z"/></svg>AUTOVEST</div>
 <div class="navLabel">ワークスペース</div><nav>${nav.map(([ic,n],i)=>`<button class="${page===i?"active":""}" data-nav="${i}" aria-current="${page===i?'page':'false'}">${icon(ic)}<span>${n}</span></button>`).join("")}</nav>
 <div class="sidefoot"><div class="schedule"><div>${icon('clock')} 自動更新予定</div><p>日足の照合 <b>17:10</b></p><p>翌日の判定 <b>20:45</b></p><small>未処理分　01:10・07:40</small></div>
 <a href="latest.html">${icon('paper')} 簡易レポート ${icon('right')}</a></div></aside>
 <main><header><div><div class="over">日本株AI投資チーム <span>${page===5?"判定のみ":"模擬運用"}</span></div><h1>${nav[page][1]}</h1></div>
 <div class="tools"><div class="calendar" ${page===5?'style="display:none"':""}>${button("left","前の記録",index<1)}<label>${icon("date")}<select aria-label="資料日" id="day" ${last?'':'disabled'}>${options||'<option>記録なし</option>'}</select>${icon("down")}</label>${button("right","次の記録",index>=days.length-1)}</div>${button("refresh","保存済みの画面を再読み込み")}</div></header>
 <div class="fresh"><span>${icon("clock")} 最終更新　${stamp(data.generated)} JST</span><span>実口座未接続 ・ 自動発注なし</span></div>
 <div id="screen"></div><footer>研究用の模擬記録　／　表示時刻は日本時間　／　${now()?.stopped&&page!==5?"全市場基準では停止中。10万円枠は別判定　／　":""}${esc(data.status)}</footer></main>`;
}
function kpi(i,name,value,note,action=""){
 return `<button class="tile box" data-nav="${action||2}"><span class="tileHead">${icon(i)}${name}${icon("right")}</span><strong>${value}</strong><span class="note">${note}</span></button>`;
}
function metrics(){
 const a=account(), change=a.equity-rules.capital, r=now(), n=r?.calls??0;
 const {left,name,old,u,expired}=usage();
 return `<div class="metrics">
 ${kpi("wallet","模擬資産総額",yen(a.equity),'元手比　<b class="'+signed(change)+'">'+delta(change)+'（'+(change/rules.capital*100).toFixed(2)+'%）</b>')}
 ${kpi("coin","現金残高",yen(a.cash),'保有銘柄　<b>'+(a.active?orders(a.active):"0 銘柄")+'</b>')}
 ${kpi("pulse","当日のAI依頼",n+'<em> / '+cap()+' 回</em>', '<span class="parts">'+Array.from({length:cap()},(_,i)=>'<i class="'+(i<n?'on':'')+'"></i>').join('')+'</span>',3)}
 ${kpi("gauge","Codex "+name+"の残り",left===null?'—':left+'<em> %</em>',(old?'前回値　':'')+(expired?'再取得待ち':'追加クレジット　<b>'+esc(u?.balance??"未取得")+'</b>'),3)}
 </div>`;
}
function alertBox(){
 const warn=index===days.length-1&&/要確認|未着/.test(data.status);
 const text=warn?data.status:pending()?pending()[0]+" の日足で仮計算中。銘柄別の議論は直近の確定分です。":now()?.mismatch?"帳簿と回答が一致しません。議論の表示を停止しました。":"";
 return text?'<div class="warn">'+icon("alert")+esc(text)+'</div>':"";
}
function decision(){
 const r=now(),cmp=r.review;
 const ordersNow=r.order;
 const skip=r.reason==="統括が見送り",headline=ordersNow?"模擬買い候補　"+orders(ordersNow):skip?"新規購入は見送り":r.reason;
 let why="",focus=cmp?.single;
 if(skip&&r.alternatives){
    why=focus&&focus!=="留保"?"単独AIは"+linked(focus)+"を候補に選びました。反証と統括の根拠は議論で確認できます。":"3役の審査で優先候補はありませんでした。";
 }else if(skip&&focus&&focus!=="留保"){
    const f=r.firms[focus];
    why="単独AIは"+linked(focus)+"を優先。リスク担当は「"+(f.observations[f.focus]??f.focus)+"」を確認点に挙げました。";
 }else if(ordersNow){
    why="仮指値 "+yen(ordersNow.limit)+"　初期損切り "+yen(ordersNow.stop)+"　追随幅 "+yen(ordersNow.width);
 }else if(skip&&!cmp){why="照合済みの回答がないため、判断の内訳は表示できません。";}
 else if(skip){why="単独AIと統括AIはともに優先候補を選びませんでした。"}
 else{why="条件を満たす場合だけ、翌営業日に限り仮指値を設定します。";}
 return `<section class="decision"><div class="decisionIcon">${icon(ordersNow?"check":"pause")}</div><div><div class="dateLabel">${date(r.next)} の判定</div><h2>${esc(headline)}</h2><p>${esc(why)}</p></div>
 <button data-nav="1">議論を見る ${icon("right")}</button></section>`;
}
function focusFor(row){
 const picks=[row.review?.lead,row.review?.single,...Object.keys(row.firms)];
 return picks.find(k=>k&&Object.hasOwn(row.firms,k));
}
const arms=[["rule","AIなし"],["single","単独AI"],["lead","3役チーム"]];
function liveStats(){
 const live=days.slice(0,index+1).filter(d=>d.alternatives);
 if(!live.length)return null;
 return Object.fromEntries(arms.map(([k])=>{
  const list=live.map(d=>k==="lead"?d:d.alternatives[k]);
  const closed=list.filter(x=>x.account.pnl!=null);
  let high=rules.capital,dd=0;
  for(const x of list){high=Math.max(high,x.account.equity);dd=Math.max(dd,1-x.account.equity/high)}
  const last=list.at(-1);
  return [k,{net:last.account.equity-rules.capital,trades:closed.length,wins:closed.filter(x=>x.account.pnl>0).length,
    drawdown:dd*100,latest:last.order?orders(last.order):esc(last.reason),held:orders(last.account.active)}];
 }));
}
function matchCards(results){
 return '<div class="matchCards">'+arms.map(([k,n])=>{
  const s=results[k];
  return `<div><b>${n}</b><strong class="${signed(s.net)}">${delta(s.net)}</strong>
  <small>決済 ${s.trades}件　うち勝ち ${s.wins}件</small>
  <small>最大下落率 ${fmt(s.drawdown)}%</small>
  ${s.latest?'<p>保有　'+s.held+'<br>次回　'+s.latest+'</p>':""}</div>`;
 }).join("")+'</div>';
}
function dailyChart(t){
 const colors=["#16726a","#c47514","#5264cc"];
 const plots=arms.map(([k])=>t.results[k].days.map(x=>x.equity));
 const values=plots.flat();
 const start=t.rules.capital,low=Math.floor(Math.min(start,...values)/5000)*5000;
 const high=Math.max(low+5000,Math.ceil(Math.max(start,...values)/5000)*5000);
 const y=v=>12+175*(high-v)/(high-low),x=i=>1000*i/(t.sessions-1);
 const lines=plots.map((p,j)=>'<polyline fill="none" stroke="'+colors[j]+'" stroke-width="2.1" vector-effect="non-scaling-stroke" points="'+p.map((v,i)=>x(i).toFixed(1)+','+y(v).toFixed(1)).join(" ")+'"/>').join("");
 return `<div class="dailyChart"><div class="keyList">${arms.map((a,i)=>'<b style="color:'+colors[i]+'">● '+a[1]+'</b>').join("")}</div>
 <div class="graph"><div><small>${yen(high)}</small><small>${yen(low)}</small></div>
 <svg id="equities" viewBox="0 0 1000 200" preserveAspectRatio="none" role="img" aria-label="3口座の日々の模擬資産。下のスライダーで日付を選択">
 <path d="M0 12h1000M0 99h1000M0 187h1000" stroke="#e0e5ee"/>
 <path d="M0 ${y(start)}h1000" stroke="#8a9ca8" stroke-dasharray="6 6"/>${lines}
 <path id="cursor" d="M999 0v200" stroke="#8295ae" vector-effect="non-scaling-stroke"/></svg></div>
 <input aria-label="営業日の選択" id="scrub" type="range" min="0" max="${t.sessions-1}" value="${t.sessions-1}">
 <div class="spans"><small>${date(t.first)}</small><small>破線は元手30万円</small><small>${date(t.last)}</small></div>
 <div id="quoteDay">${dailyState(t,t.sessions-1)}</div></div>`;
}
function dailyState(t,i){
 const r=t.results;
 return '<b>'+date(r.rule.days[i].day)+'</b><div class="dayStates">'+arms.map(([k,title])=>{
  const d=r[k].days[i];
  return `<div><small>${title}</small><b>${yen(d.equity)}</b>
   <small>${esc(d.event)} ${d.name?esc(clean(d.name)):""} ${d.pnl==null?"":delta(d.pnl)}</small>
   <small>翌営業日　${d.next?esc(clean(d.next)):esc(d.reason)}</small></div>`;
 }).join("")+'</div>';
}
function moveDay(i){
 const t=data.allSessions;
 document.querySelector("#cursor").setAttribute("d","M"+(1000*i/(t.sessions-1))+" 0v200");
 document.querySelector("#quoteDay").innerHTML=dailyState(t,i);
 document.querySelector("#scrub").value=i;
}
app.addEventListener("input",e=>{if(e.target.id==="scrub")moveDay(+e.target.value)});
app.addEventListener("pointerdown",e=>{
 const chart=e.target.closest("#equities");
 if(!chart)return;
 const rect=chart.getBoundingClientRect();
 moveDay(Math.round(Math.max(0,Math.min(1,(e.clientX-rect.left)/rect.width))*(data.allSessions.sessions-1)));
});
function allSessions(t){
 if(!t)return "";
 if(t.error)return empty("毎営業日の検証記録を照合できません。");
 const res=t.results;
 const leading=res.lead.net-res.single.net;
 const gaps=Object.keys(res.rule.months).map(m=>res.lead.months[m].change-res.single.months[m].change);
 const accountRows=[["期末資産","ending"],["確定損益","realized"],["保有分損益","unrealized"],["売買費用（控除済み）","fees"],["未約定・失効","unfilled"]];
 const accounts=grid(accountRows.map(([title,key])=>[title,...arms.map(([k])=>key==="unfilled"?res[k][key]+"件":yen(res[k][key]))])).replace("資料日","口座内訳");
 const comparison="単独AIに対する3役の損益差は "+delta(leading)+"。月間損益は3役が上回った月が"+gaps.filter(v=>v>0).length+"、同額が"+gaps.filter(v=>v===0).length+"、下回った月が"+gaps.filter(v=>v<0).length+"です。";
 const months=Object.keys(res.rule.months).map(m=>[m.replace("-","/"),...arms.map(([k])=>{
  const x=res[k].months[m];
  return '<b class="'+signed(x.change)+'">'+delta(x.change)+'</b><small>決済 '+x.trades+'件</small>';
 })]);
 const scenarios=[["通常",""],["片道費用0.10%","higher_cost"],["高値が先","high_first"],["指値に触れただけなら未約定","strict_fill"]];
 const stress=grid(scenarios.map(([title,key])=>[title,...arms.map(([k])=>{
  const x=key?res[k].sensitivity[key]:res[k];
  return '<b class="'+signed(x.net)+'">'+delta(x.net)+'</b>';
 })])).replace("資料日","仮定");
 const fills=arms.map(([k,n])=>{
  const rows=res[k].orders.map(o=>'<tr><td>'+date(o.signal)+'</td><td>'+esc(clean(o.name))+'<small>'+esc(o.code.slice(0,4))+'</small></td><td>'+yen(o.limit)+'</td><td>'+(o.fill?md(o.fill)+"　"+yen(o.buy):"—")+'</td><td>'+esc(o.state)+(o.sold?'<small>'+md(o.sold)+'　'+yen(o.sell)+'</small>':"")+'</td><td>'+(o.pnl==null?"—":delta(o.pnl))+'</td></tr>');
  return '<details><summary>'+n+'　仮注文 '+rows.length+'件</summary><div class="monthTable"><table><thead><tr><th>資料日</th><th>銘柄</th><th>指値</th><th>買付</th><th>結果</th><th>損益</th></tr></thead><tbody>'+rows.join("")+'</tbody></table></div></details>';
 }).join("");
 return `<section class="box pad">${head("毎営業日の比較",label(t.sessions+" 営業日・過去検証","blue"))}
 <p class="matchPeriod">${date(t.first)} 〜 ${date(t.last)}　現金・保有株を毎日繰り越し、終値で評価</p>
 ${matchCards(res)}<p class="matchPeriod">${comparison}</p>${dailyChart(t)}
 <details><summary>期末資産・確定損益・未約定</summary>${accounts}</details>
 <small>購入は翌営業日限定の指値、1社100株。追従損切り、原則5営業日で決済。日中は安値が先と仮定、費用は片道0.05%。最終日に決めた翌日の注文は損益に含みません。</small>
 <details><summary>月ごとの増減・決済数</summary>${grid(months).replace("資料日","年月")}</details>
 ${fills}</section>
 <section class="box pad">${head("約定の仮定を変えた場合")}${stress}
 <small>各条件で口座を初日から計算。指値の検査は始値が指値より高く、安値が指値と同額のときだけ未約定に変更。税・配当・契約費は対象外です。</small>
 <details><summary>検証範囲と限界</summary><p class="matchPeriod">一次候補延べ${fmt(t.price_count)}社。決算予定が不明な銘柄を除き、購入条件を通過した延べ${fmt(t.screened)}社のうち各日上位5社まで、延べ${fmt(t.selected)}社を審査。日付・社名・将来の価格を伏せ、完全に同じ観測をまとめた${fmt(t.unique)}例に指定モデル ${esc(t.model)} で${t.calls}回依頼。実行モデル名は未確認。決算は当日20時15分、予定は前日公表まで。後日取得した資料を使うため、訂正・受信遅延や日中の約定順は完全には再現できません。</p></details>
 </section>`;
}
function trioSummary(full=false){
 const live=liveStats(), test=data.backtest;
 const hasTest=test&&!test.error;
 const daily=data.allSessions&&!data.allSessions.error?data.allSessions:null;
 const dataSet=live||daily?.results||(hasTest?test.results:null);
 if(!dataSet&&!full)return "";
 const title=live?"3方式の模擬成績":daily?"毎営業日の過去比較":"3方式の過去試算";
 const go='<button class="more" data-nav="4">比較を見る '+icon("right")+'</button>';
 if(!full)return `<section class="box pad">${head(title,go)}${matchCards(dataSet)}
 <small>${live?"選択日までの確定記録。含み損益を含みます。":daily?date(daily.first)+" 〜 "+date(daily.last)+"　"+daily.sessions+"営業日。各30万円で開始、保有株の評価損益を含みます。":"2025年4月〜2026年12月の月初21回。日次の比較は次の確定記録から始まります。"}</small></section>`;
 const records=days.slice(0,index+1).filter(x=>x.alternatives);
 let body='<section class="box pad">'+head("毎日の模擬運用",label(records.length+" 営業日"))+
 (live?matchCards(live):empty("この日までに新方式の確定記録はありません。旧方式の成績は含みません。"))+
 '<small>共通の順位で、AIなしは先頭、単独は分析が候補とした先頭、3役は反証後に統括が候補とした先頭を選びます。保有枠と余力は独立に管理し、評価額に含み損益を含めます。</small></section>';
 if(live){
  body+='<section class="box pad">'+head("判定日ごとの評価額と翌日の仮注文")+grid(records.slice().reverse().map(d=>[date(d.date),...arms.map(([k])=>{
   const a=k==="lead"?d:d.alternatives[k];
   return yen(a.account.equity)+"<small>"+(a.order?orders(a.order):esc(a.reason))+"</small>";
  })]))+'</section>';
 }
 body=allSessions(data.allSessions)+body;
 if(!hasTest)return data.allSessions?body:body+empty("照合済みの過去試算がありません。");
 const res=test.results, months=res.rule.months;
 const line=months.map((row,i)=>[date(row.day),...arms.map(([k])=>{
  const x=res[k].months[i];
  return (x.name?esc(clean(x.name)):"—")+'<small>'+esc(x.event)+(x.name?"　"+delta(x.pnl):"")+"</small>";
 })]);
 const a=res.rule,b=res.single,c=res.lead;
 return body+`<details class="box pad"><summary>過去の月初試算（旧条件）</summary>
 <p class="matchPeriod">${date(months[0].day)} 〜 ${date(months.at(-1).day)}　月初${test.months}回・条件通過延べ${test.eligible}社</p>
 ${matchCards(res)}
 <p class="matchPeriod">元手30万円・1枠100株。翌日限定の指値で、追従する損切りに達した水準で売却し、原則5営業日で決済。日中は安値が先と仮定。片道費用0.05%を含み、税・配当・契約費は含みません。</p>
 <div class="stress"><b>損切り日に終値で売った場合</b>
 <p>AIなし ${delta(a.close_exit)}　単独AI ${delta(b.close_exit)}　3役 ${delta(c.close_exit)}</p></div>
 <details><summary>月ごとの銘柄・損益を確認する</summary>${grid(line)}</details>
 <small>旧方式の保存候補に当時の公表日で決算予定を復元した試算です。将来の価格と社名を伏せてまとめて分類しました。指定モデル ${esc(test.model)}・全期間で${test.calls}回。日次の将来成績は未検証です。</small></details>`;
}
function grid(rows){
 return '<div class="monthTable"><table><thead><tr><th>資料日</th>'+arms.map(x=>'<th>'+x[1]+'</th>').join("")+'</tr></thead><tbody>'+
 rows.map(row=>'<tr>'+row.map(text=>'<td>'+text+'</td>').join("")+'</tr>').join("")+'</tbody></table></div>';
}
function experimentLink(r){
 const e=r.experiment;
 if(r.experiment_error)return empty("決算日比較の記録を照合できません。");
 if(!e)return "";
 const basic=e.items.filter(x=>x.strict).length, extended=e.items.filter(x=>x.order).length;
 return `<button class="box trialLink" data-experiment="1">${icon("date")}<b>決算日比較</b>
 <span>従来 ${basic}社　→　補完後 ${extended}社</span>${label("＋"+(extended-basic)+"社","green")}${icon("right")}</button>`;
}
function experiment(){
 const r=now(), e=r?.experiment;
 if(!e)return empty(r?.experiment_error?"比較の記録に不一致があります。":"この日は比較の事前登録がありません。");
 const rows=e.items, extra=rows.filter(x=>x.order&&!x.strict);
 const marks=e.mark?.results??{};
 function group(title,include){
  const samples=days.slice(0,index+1).flatMap(d=>{
   const trial=d.experiment;
   return trial?trial.items.filter(include).map(x=>trial.mark?.results[x.code]??{}):[];
  });
  const settled=samples.filter(x=>x.pnl!=null);
  const avg=settled.length?delta(sum(settled,"pnl")/settled.length):"—";
  return `<div class="studyStat"><b>${title}</b>
   <span>登録 ${samples.length}件　約定 ${samples.filter(x=>x.bought).length}件　決済 ${settled.length}件</span>
   <strong>${avg}</strong><small>決済1件あたり平均損益</small>
   <small>未約定終了 ${samples.filter(x=>x.closed&&!x.bought).length}件　評価保留 ${samples.filter(x=>x.held).length}件</small></div>`;
 }
 function source(s){
  const jpx=s.url.startsWith("https://www.jpx.co.jp/");
  const name=jpx?"JPX一覧":"企業IR";
  const url=/^https:\/\/[a-z0-9.-]+\//i.test(s.url)?'<a target="_blank" rel="noopener noreferrer" href="'+esc(s.url)+'">'+name+' ↗</a>':name;
  return '<small>'+url+'　'+esc(s.status)+'　'+stamp(s.received)+'</small>';
 }
 function item(x){
  const c=x.calendar,f=c.forecast,m=marks[x.code];
  const title=x.strict?"共通":x.order?"追加対象":"除外";
  const result=m?esc(m.event)+(m.change!=null?"　"+delta(m.change):""):x.order?"翌営業日の日足待ち":"";
  const estimate=f?'過去'+f.samples+'年の予定から推定　'+date(f.start)+' ～ '+date(f.end)+'（予定日未確認）':"";
  return `<div class="trialRow">
   <div><strong>${esc(clean(x.name))}</strong><small>${esc(x.code.slice(0,4))}</small>
    ${label(title,x.strict?"blue":x.order?"green":"slate")}</div>
   <div>${label(c.kind,c.kind==="条件付き"?"orange":"slate")} ${esc(c.reason)}
    ${estimate?'<p>'+estimate+'</p>':""}
    ${x.sources.map(source).join("")}
    ${x.sources.length&&!x.sources.some(s=>!s.url.startsWith("https://www.jpx.co.jp/"))?"<small>企業IRの取得先は未登録</small>":""}</div>
   <div>${x.order?'<b>'+result+'</b><small>仮指値 '+yen(x.order.limit)+'　初期損切り '+yen(x.order.stop)+'</small>':esc(x.problem||"決算条件で保留")}</div>
  </div>`;
 }
 const changed=extra.map(x=>esc(clean(x.name))).join("、");
 const summary=rows.filter(x=>x.strict).length;
 return `<section class="box pad trialTop">${head("決算日を補うと対象はどう変わる？",label("模擬比較専用","blue"))}
 <div class="pool"><div>従来の条件<b>${summary} 社</b></div>${icon("right")}<div>補完後<b>${summary+extra.length} 社</b></div>
 <p>${changed?"追加　"+changed:"追加対象なし"}</p></div>
 <small>${stamp(e.recorded)} 事前登録　／　${date(r.next)} のみ仮指値有効　／　5営業日目 ${date(e.through)}</small>
 <p>一次候補を1社ずつ100株で独立に検証します。実際のAI審査と模擬口座残高には反映しません。両方に入る銘柄は同じ結果を使います。</p>
 </section>
 <section class="box pad trialData">${head("銘柄別の判定と追跡",label(e.mark?date(e.mark.date)+" まで":"評価待ち"))}
 <div class="rulesText">公式の発表日がなくても、直近60日以内の決算実績と予定が一致し、過去2年以上の同じ決算区分の予定があり、次の期末が5営業日目の3暦日後より先なら条件付きで検証。予定の延期・未定や日付の衝突は保留します。</div>
 ${[...extra,...rows.filter(x=>!x.order&&x.sources.length),...rows.filter(x=>x.strict),...rows.filter(x=>!x.order&&!x.sources.length)].map(item).join("")||empty("一次候補なし")}
 </section>
 <section class="box pad">${head("登録分の累計成績")}
 <div class="studyStats">${group("従来の条件",x=>x.strict)}${group("補完後",x=>x.order)}${group("追加対象のみ",x=>x.order&&!x.strict)}</div>
 <small>選択日までに登録した銘柄を最新の取得日足まで追跡。費用は売買ごとに0.05%を仮控除します。日足での推定で、保有中の評価損益や欠測は平均に含めません。決済前の平均は「—」です。</small></section>`;
}
function rankPanel(r){
 const s=r.selection;
 if(r.selection_error)return empty("選考資料と帳簿が一致しないため順位を表示できません。");
 if(!s)return "";
 const chosen=s.items.filter(x=>x.label), eligible=s.items.filter(x=>x.rank);
 const historical=s.comparison;
 function row(x){
  const title=x.views.map(v=>v==="trend"?"上昇トレンド":"60日高値突破").join("・");
  const grade=x.rank?'<b>'+x.rank+'位　'+x.score+'点</b>':"";
  const state=x.label?label(historical?"新方式なら対象":"選出","green"):label(x.rank?"枠外":"除外","slate");
  const why=x.reason||"購入の事前条件を通過";
  const terms=x.terms?.map(t=>'<span class="'+signed(t.points)+'">'+(t.points>0?"+":"")+t.points+" "+esc(t.text)+'</span>').join("")||"";
  return `<div class="rankRow">
   <div><b>${esc(clean(x.name))}</b><small>${esc(x.code.slice(0,4))}　${title}</small></div>
   <div>${state} ${grade}</div>
   <div>${esc(why)}${x.rank?'　<span>100株の想定損失 '+yen(x.loss)+'（費用前）</span>':""}
   <small>${esc(x.calendar)}</small>${terms?'<div class="points">'+terms+'</div>':""}</div></div>`;
 }
 return `<details class="box ranking" ${!Object.keys(r.firms).length?"open":""}>
 <summary><span>${icon("chart")} 選出・除外の理由 ${historical?label("新方式で再集計","blue"):""}</span>
 <span class="funnel">一次候補 ${s.items.length}社　→　条件通過 ${eligible.length}社　→　${historical?"新方式なら":"審査対象 "}${chosen.length}社</span>${icon("down")}</summary>
 <div class="inside">
 ${historical?'<p class="warn">当日の資料で新方式を試算しました。実際に議論したのは旧方式で抽出した'+Object.keys(r.firms).length+'社です。AIの再審査は行っていません。</p>':""}
 <p>${fmt(s.universe)}社の日足から、上昇トレンドか高値突破の条件に新たに該当した銘柄を抽出。決算予定・損失上限・余力・保有枠を確認し、通過した上位${s.cap}社までを審査対象とします。</p>
 <div class="rulesText">次の決算まで${rules.earnings_days}暦日以内、または日付が確認できない場合は除外します。決算予定は照合時点の取得資料に基づきます。</div>
 ${s.items.map(row).join("")||empty("該当する一次候補なし")}
 <small>研究用の仮採点です。営業増減益と通期営業利益予想の修正は各±2点、売上・営業CF・75日線の傾き・引けの位置・25日線の回復状況は各±1点。出来高を伴う60日高値更新は＋1点。横ばい・未取得は0点。同点なら100株の想定損失が小さい順、さらに同じならコード順。点数は利益の確率を示しません。</small>
 </div></details>`;
}
function listPanel(){
 const r=now(), firms=Object.entries(r.firms);
 return `<section class="box names">${head(r.selection?.comparison?"当日審査した銘柄":"審査対象銘柄",'<span class="count">'+firms.length+' 社</span>')}
 <div class="subHead"><span>銘柄名・コード</span><span>統括の評価</span></div>
 ${firms.map(([k,v])=>{
  const pass=v.screen.status==="passed",active=k===ticker;
  const tag=r.mismatch?"照合不可":v.assessment??"未評価";
  return `<button class="stock ${active?'picked':''}" data-stock="${k}" aria-pressed="${active}">
    <span><strong>${esc(clean(v.name))}</strong><small>${esc(v.code.slice(0,4))}<i></i><span class="${pass?'pos':''}">${esc(data.screens[v.screen.status])}</span></small></span>
    ${label(tag,({"候補":"green","追跡":"green","慎重":"orange","判断保留":"slate"})[tag]||"")}${icon("right")}</button>`;
 }).join("")||empty("候補はありません")}
 <div class="hint">${icon("info")}<span>${r.alternatives?"分析は単独AIと共通です。重大な反証がある銘柄を統括は選べません。":"旧方式の記録です。「追跡」は観察を続ける評価です。"}</span></div></section>`;
}

function detail(){
 const r=now(), v=r.firms[ticker], review=r.review;
 if(!v)return empty("この日に審査した銘柄はありません。");
 const result=review?.rows[ticker];
 const selected=r.selection?.items.find(x=>x.code===v.code);
 const rankInfo=selected&&!r.selection.comparison?selected.rank+"位 ・ "+selected.score+"点　":"";
 const reason=selected?'<div class="pickReason">'+esc(rankInfo)+
  selected.views.map(x=>x==="trend"?"上昇トレンド":"60日高値突破").join("・")+
  (r.selection.comparison?"　当日は旧方式で抽出":"　事前条件を通過")+
  '<small>'+esc(selected.calendar)+'</small></div>':"";
 const title='<div class="caseName"><span>'+esc(clean(v.name))+'</span><small>'+esc(v.code.slice(0,4))+'</small></div>';
 const menu=r.alternatives?["議論の流れ","判断材料"]:["議論の流れ","専門5役","判断材料"];
 const tabs=menu.map((n,i)=>`<button data-tab="${i}" aria-pressed="${i===tab}">${n}</button>`).join("");
 const obs=v.observations??{};
 const evidence=k=>!k||k==="留保"?"留保":k==="仮条件"?esc(data.screens[v.screen.status]):esc(obs[k]||k);
 function line(role,ic,color,tag,body){
  const time=review.logs.find(x=>x.name===role)?.finished;
  return `<div class="step ${color}"><span class="face">${icon(ic)}</span>
    <div><div class="by"><b>${roles[role]}</b>${label(tag,color)}<time>${time?esc(time.slice(11,19)):""}</time></div><p>${body}</p></div></div>`;
 }
 let body="";
 if(tab===menu.length-1){
  body='<div class="facts"><p>決算予定　'+esc(date(v.schedule))+'　'+label(data.screens[v.screen.status])+'</p>'+
   Object.entries(obs).map(([k,t])=>'<div><b>'+esc(k)+'</b>'+esc(t)+'</div>').join("")+'</div>';
 }else if(!result){
  body=empty(r.mismatch?"回答と帳簿を照合できないため、議論の表示を停止しました。":"確定した回答はありません。"+r.reason);
 }else if(r.alternatives){
  for(const [k,n,i] of [["analysis","分析","up"],["challenge","反証","shield"],["lead","統括","users"]]){
   const a=result[n];
   body+=line(k,i,a.評価==="候補"?"green":a.評価==="重大"?"red":a.評価==="懸念"?"orange":"slate",
    a.評価,a.根拠==="留保"?"個別の根拠の選択なし":evidence(a.根拠));
  }
 }else if(tab===1){
  for(const k of ["trend","breakout","rebound","fundamental","news"]){
   const a=result["専門"][k];
   body+=line(k,"paper",a?.見方==="支持材料"?"green":a?.見方==="懸念材料"?"orange":"slate",a?.見方??"対象外",
    a?evidence(a.根拠):esc(review.gaps[ticker][k]||"個別回答なし"));
  }
 }else{
  const bear=result.弱気, reply=result.再応答, risk=result.リスク, lead=result.統括;
  body+=line("bull","up","green",result.強気==="留保"?"留保":"支持材料",evidence(result.強気));
  if(bear) body+=line("bear","fall","red",bear.主な反証==="留保"?"留保":"主な反証",bear.主な反証==="留保"?"日足・決算とも反証の選択なし":evidence(bear.主な反証));
  if(reply) body+=line("reply","reply","blue",reply.応答,"反証への応答　"+evidence(reply.応答対象)+"<br>追加根拠　"+(reply.追加根拠==="留保"?"なし":evidence(reply.追加根拠)));
  if(!bear||!reply) body+=empty(bear?"この銘柄は再応答なし。":"この銘柄は反証・再応答なし。");
  body+=line("risk","shield","orange",risk.確認,evidence(risk.注目));
  body+=line("lead","users","violet",lead.評価,evidence(lead.根拠));
 }
 if(result){
  body+=(r.alternatives?'':'<div class="solo">比較用の単独AI　'+label(result.単独.評価)+'<p>'+evidence(result.単独.根拠)+'</p></div>')+
   '<details><summary>銘柄別の回答記録を開く</summary><pre>'+esc(JSON.stringify(result,null,2))+'</pre></details>';
 }
 return `<section class="box discussion">${head("AIチームの議論",title)}
 ${reason}<div class="tabs">${tabs}</div><div class="stream">${body}</div>
 <div class="hint">${icon("info")} 選択式の回答と該当する根拠を表示しています。時刻は役ごとの回答完了時刻です。</div></section>`;
}
function team(){
 const r=now(), v=r.review;
 return (page===1&&v?`<section class="box compare">
 <div>単独AIの優先候補<b>${esc(linked(v.single))}</b></div><div>統括AIの優先候補<b>${esc(linked(v.lead))}</b></div>
 <div>資料の締切<b>${stamp(v.cutoff)}</b></div><div>記録確定<b>${stamp(r.recorded)}</b></div></section>`:"")+
 rankPanel(r)+(Object.keys(r.firms).length?'<div class="team">'+listPanel()+detail()+'</div>':empty('審査対象なし　'+r.reason));
}
function trend(records){
 if(!records.length)return empty("確定した日次記録がありません。");
 const values=records.map(d=>d.account.equity);
 const top=Math.max(...values), base=Math.min(...values);
 const points=values.map((v,i)=>[values.length===1?400:10+780*i/(values.length-1),top===base?66:120-105*(v-base)/(top-base)]);
 const [x,y]=points.at(-1);
 return `<div class="plot"><div>${yen(top)}${top!==base?" 〜 "+yen(base):""}</div>
 <svg viewBox="0 0 800 136" role="img" aria-label="確定した模擬資産の推移">
 <path d="M0 14h800M0 66h800M0 120h800" stroke="#dce5ed" stroke-dasharray="4 6"/>
 ${points.length>1?'<polyline points="'+points.join(' ')+'" fill="none" stroke="#07867d" stroke-width="3"/>':''}
 <circle cx="${x}" cy="${y}" r="7" fill="#07867d"/></svg>
 <div>${date(records[0].date)} ${records.length===1?"　初日分のみ。2日目から推移を表示します。":" 〜 "+date(records.at(-1).date)}</div></div>`;
}
function assets(){
 const records=days.slice(0,index+1), a=account();
 const settled=records.filter(r=>r.account.pnl!=null).map(r=>r.account);
 let peak=rules.capital, draw=0;
 for(const {account:{equity}} of records){peak=Math.max(peak,equity);draw=Math.max(draw,1-equity/peak)}
 function event(a){
  let s=esc(a.event);
  if(a.buy!=null)s+="　"+esc(clean(a.name))+"　"+rules.shares+"株　買値 "+yen(a.buy)+"　買付費 "+yen(a.buy_fee);
  if(a.active)s+="　終値 "+yen(a.close)+"　評価損益 "+delta(a.equity-a.active.capital);
  if(a.sell!=null)s+="　売値 "+yen(a.sell)+"　売却費 "+yen(a.sell_fee)+"　損益 "+delta(a.pnl);
  return s;
 }
 return `<section class="box compare">
 <div>模擬資産<b>${yen(a.equity)}</b></div><div>現金<b>${yen(a.cash)}</b></div>
 <div>保有評価額<b>${yen(a.equity-a.cash)}</b></div><div>確定損益（${settled.length}件）<b>${delta(sum(settled,"pnl"))}</b></div></section>
 <section class="box pad">${head("模擬資産の推移",label("最大下落率 "+(draw*100).toFixed(2)+"%"))}
 ${trend(records)}<p>${pending()?"仮計算　":""}${event(a)}</p>
 <small>資産推移・確定損益・最大下落率は選択日までの確定分です。初期資金 ${yen(rules.capital)}、1社${rules.shares}株。売買ごとに${rules.fee_bps/100}%を仮控除。税・配当・契約費は含みません。</small></section>
 <section class="box pad">${head("日別の取引と翌営業日の判定",label(records.length+" 日"))}
 ${records.reverse().map((r,i)=>`<button class="history" data-history="${index-i}"><b>${date(r.date)}</b><span>${event(r.account)}
 <small>${md(r.next)}　${esc(r.reason)} ${r.order?orders(r.order)+"　指値 "+yen(r.order.limit):""}</small></span><b>${yen(r.account.equity)}</b>${icon("right")}</button>`).join("")}</section>`;
}
function cost(){
 const {u,old}=usage(), r=now(), logs=r?.review?.logs??[];
 return `<section class="box pad">${head("Codex アカウント全体",label(u?(old?"前回値":"取得時点")+"　"+stamp(u.at):"未取得",old?"orange":"slate"))}
 <div class="quota">${u?.windows.map(w=>{
 const expired=w.reset&&Date.now()>=Date.parse(w.reset);
 return `<div>${w.minutes===10080?"週間":fmt(w.minutes/60)+"時間"}利用枠<b>${expired?"再取得待ち":"残り "+fmt(100-w.used)+"%"}</b>
 <progress value="${expired?0:Number(w.used)}" max="100"></progress><small>${expired?"リセット時刻経過":fmt(w.used)+"% 使用済み"}　次回更新予定 ${stamp(w.reset)}</small></div>`;
 }).join("")||empty("利用枠は未取得です。")}<div>追加クレジット<b>${esc(u?.balance??"未取得")}</b><small>取得時点の残高</small></div></div>
 <small>開発や他の作業も含む共通枠です。日付を切り替えても最新の取得分を表示します。画面の再読み込みでは残量を再取得しません。</small></section>
 <section class="box pad">${head("模擬運用でのAI利用",label(date(r?.date)))}
 <div class="compare"><div>依頼回数<b>${r?.calls??0} / ${cap()} 回</b></div>
 ${[["入力","input_tokens"],["うちキャッシュ","cached_input_tokens"],["出力","output_tokens"]].map(([k,f])=>'<div>'+k+'トークン<b>'+(logs.length?fmt(sum(logs,f)):"—")+'</b></div>').join("")}</div>
 ${logs.length?`<div class="log"><div><b>担当</b><b>開始</b><b>所要秒</b><b>入力</b><b>出力</b></div>
 ${logs.map(l=>`<div><span>${esc(roles[l.name])}</span><span>${esc(l.started.slice(11,19))}</span><span>${fmt(l.ms/1000)}</span><span>${fmt(l.input_tokens)}</span><span>${fmt(l.output_tokens)}</span></div>`).join("")}</div>`:empty("照合済みの利用記録はありません。")}
 <small>指定モデル　${esc(rules.model)}（実行モデル名は未確認）。1回の依頼で複数社をまとめて扱います。トークン数から消費クレジットは推定していません。</small></section>`;
}
function checkWindow(v){
 const now=Date.now(), today=new Date(now+9*3600000).toISOString().slice(0,10);
 const end=Date.parse(v.target+"T09:00:00+09:00");
 if(now>=end)return "確認時間終了・次の更新待ち";
 if(!Number.isFinite(end)||data.generated.slice(0,10)!==today||!(now>=Date.parse(data.generated)))return "再読み込みして更新日を確認";
 return "";
}
function currentCard(){
 const v=data.readiness;
 return v?.state==="fees"&&!data.manual?.blocked&&!checkWindow(v)?v.candidate:null;
}
function readinessTitle(){
 const v=data.readiness;
 if(data.manual?.unprotected)return "保有中・売り条件を直ちに照合";
 if(data.manual?.blocked)return "新規保留・注文と保有を照合";
 if(!v?.target)return v?.state==="waiting"?"確定記録待ち":"新規保留・資料を再確認";
 return date(v.target)+"　"+(checkWindow(v)||({stopped:"新規見送り・対象内の日足不足",skip:"新規見送り・該当なし",
   account:"新規保留・当日の記録あり",reference:"新規見送り・旧方式の資料のみ",unreviewed:"新規保留・3役の回答不足",
   expired:"確認時間終了",fees:"1社を照合中・費用と余力は未確認"}[v.state]||"新規保留"));
}
function candidateCard(){
 const x=currentCard();
 if(!x)return "";
 const day=data.readiness.target;
 return `<div class="nightCard">
 <h3>照合候補　${esc(x.code)}　${esc(x.name)}</h3>
 <p>審査順位 ${x.rank}位　決算予定 ${date(x.schedule)}　現物100株・楽天の受付状況は未取得</p>
 <div class="matchCards">
 <div><b>買い指値の試算</b><strong>${yen(x.limit)}</strong><small>${date(day)} のみ</small></div>
 <div><b>初期の損切り条件</b><strong>${yen(x.stop)} 以下</strong><small>成行での売りを想定</small></div>
 <div><b>トレイリング開始</b><strong>${yen(x.trailStart)}</strong><small>高値から ${yen(x.width)} 下落</small></div>
 </div>
 <p>手数料を含める前の買付額 ${yen(x.gross)}　想定損失 ${yen(x.loss)}。価格指定の試算です。下の欄で余力と手数料を照合してください。</p>
 <p>模擬運用の5営業日目は ${date(x.paperEnd)}。楽天の売り期限は別に確認します。期限が来ても自動で決済されません。</p>
 ${x.schedule<=x.paperEnd?'<p class="warn">模擬保有期間中に決算予定があります。日付を再確認してください。</p>':""}
 </div>`;
}
function nightlyNote(){
 const m=data.manual;
 if(m.unprotected)return "売り条件の有効性を確認できません。楽天で約定・保有と売り注文を確認してください。";
 if(m.status==="pending")return "手続き中の記録があります。楽天の注文照会で買いと後続の売りを確認し、再登録しないでください。";
 if(m.blocked)return "新規登録は保留。楽天の注文・約定・保有の照合を優先してください。";
 if(!currentCard())return "新規の登録候補はありません。すでに登録した注文は楽天で確認してください。";
 return "本人が楽天で買いと売りの条件を合わせて照合します。ここから注文は送信されません。";
}
function dailyFlow(){
 const v=data.readiness, m=v?.market, r=days.at(-1), s=r?.selection, c=v?.counts;
 const pct=(a,b)=>b?(100*a/b).toFixed(1)+"%":"—";
 const actual=r&&!r.mismatch?'<p>'+date(r.date)+' の模擬判断　<b>'+esc(r.order?"仮注文あり・転記不可":r.reason)+'</b></p>':"";
 const summary=s?'<p>'+(s.comparison?"同じ日の別試算（当時の審査とは別）":"当日の選考")+'　一次候補 '+s.items.length+'社 → 審査対象 '+s.items.filter(x=>x.label).length+'社</p>':"";
 return `<section class="box pad prep">
 ${head('<span id="manualTitle">'+readinessTitle()+'</span>',label("本人が登録・口座未接続","orange"))}
 <div class="nightBrief"><b>21時ごろ　楽天証券のリンク注文を確認</b>
 <p id="nightStatus">${nightlyNote()}</p>
 <small>営業日20:45に判定開始予定。更新日時と対象日を確認してください。登録済みの有効な条件は、PCを閉じても楽天側で監視されます。</small></div>
 <div id="manualCard">${candidateCard()}</div>
 ${m?`<p><b>10万円枠の日足　${m.qualified?"基準を充足":"不足のため停止"}</b>　${fmt(m.continuous)} / ${fmt(m.liquid)}社（${pct(m.continuous,m.liquid)}）</p>
 <p>当日の売買代金1億円以上の銘柄のうち、直近${m.sessions}営業日すべてに価格がある会社を審査します。対象の90%未満なら停止します。</p>
 <details><summary>全市場の状況と除外の内訳</summary>
 <p>比較用ETFを含む全体は ${fmt(m.usable)} / ${fmt(m.expected)} 件（${pct(m.usable,m.expected)}）。${m.short?"全市場の基準90%まであと"+fmt(m.short)+"件。":"全市場の基準を充足。"}</p>
 <p>売買なしの日あり ${m.empty}社、上場一覧にない日あり ${m.absent}社、両方 ${m.both}社。上場中の日足行の欠落は監査で0件。</p></details>`:
 '<p class="warn">日足と確定記録を照合できるまで新規は保留です。</p>'}
 ${actual}
 ${summary}
 ${c?'<p>費用前の参考件数　統括候補 '+c.lead+'社 → 売買代金1億円以上 '+c.liquid+'社 → 予算内 '+c.budget+'社 → 想定損失内 '+c.risk+'社</p>':""}
 <details><summary>購入候補が決まるまで</summary>
 <ol><li><b>株価で抽出</b>　20日平均の売買代金5,000万円以上などが条件。上昇トレンド入りか、出来高を伴う60日高値突破を探します。</li>
 <li><b>上位5社まで選ぶ</b>　決算まで3暦日以内・予定日不明・予算外などを除き、業績と値動きで順位を付けます。</li>
 <li><b>AIが審査</b>　分析が根拠を示し、反証が弱点を確認。統括が候補・保留・見送りを判定。重大な反証がある会社は候補にできません。</li>
 <li><b>10万円枠で最大1社</b>　統括候補から日足・売買代金・予算・想定損失を満たす最上位を表示。30万円の模擬口座は独立して継続します。</li>
 <li><b>費用と口座を照合</b>　楽天の手数料・余力・保有状況と売り条件は未取得です。今は判定までで、注文は送信しません。</li></ol>
 <small>現行の3役方式の説明です。過去の判断は当時の方式のまま保存しています。</small></details>
 </section>`;
}
function prepLink(){
 const m=data.manual;
 if(!m)return "";
 return '<section class="box prepLink">'+icon("shield")+'<div><b>夜のリンク注文確認　'+yen(m.cap)+' 枠</b>'+
 '<small><span id="manualTitle">'+readinessTitle()+'</span>　／　'+esc(m.state)+'　／　口座連携なし</small></div>'+
 '<button class="more" data-nav="5">確認する '+icon("right")+'</button></section>';
}
function preparePage(){
 const m=data.manual;
 if(!m||m.error)return empty("照合メモを読み込めません。楽天の注文照会と保有状況を確認し、新規手続きを見合わせてください。");
 const fields=[["limit","買い指値（円／株）"],["stop","初期損切り（円／株）"],["available","楽天で確認した買付余力（円）"],
  ["buyFee","買いの手数料見込（円）"],["sellFee","売りの手数料見込（円）"]];
 const checks=[
  "楽天で手数料コースと買付余力を確認した",
  "この枠の保有・注文中・取消待ちがなく、照合メモも一致した",
  "現物100株・特定または一般口座・銘柄・翌営業日のみの買い指値を確認した",
  "売りの価格指定・初期条件・追従開始価格・追従幅と楽天の有効期限を確認した",
  "急落、通信障害、失効時に注文照会と対応ができる"
 ];
 const records=m.recent.map(x=>'<tr><td>'+date(x.day)+'</td><td>'+esc(x.code)+'</td><td>'+esc(x.label)+
  (x.until?"　"+date(x.until)+"まで":"")+'</td><td>'+(x.price?yen(x.price):"—")+'</td><td>'+
  (x.fee==null?"—":yen(x.fee))+'</td><td>'+(x.pnl==null?"—":delta(x.pnl))+'</td></tr>').join("");
 const status=m.freeze?"予算超過・損失警告。新規は保留":m.blocked?"注文・保有の照合を優先":"発注なし・未接続";
 return `${dailyFlow()}<section class="box pad prep">${head("本人の確認スペース",label(status,"orange"))}
 <div class="matchCards"><div><b>実運用の予算上限</b><strong>${yen(m.cap)}</strong><small>入金額・銀行残高は未取得</small></div>
 <div><b>照合メモの状態</b><strong>${esc(m.state)}</strong><small>${esc(m.code||"手入力のみ")}　${m.count}件の記録</small></div>
 <div><b>手入力の確定損益</b><strong>${m.count?delta(m.realized):"未記録"}</strong><small>手数料込み・税引き前</small></div></div>
 <div class="warn">模擬注文を自動転記せず、この画面から注文・取消・送金はできません。</div>
 ${m.unprotected?'<p class="warn">保有中。売り条件が有効か楽天で直ちに確認してください。状態が不明なまま再送しないでください。</p>':""}
 ${m.blocked?'<p class="warn">新規は保留。楽天で注文、保有、売り条件の状態を照合してください。'+(m.until?' 記録した期限 '+date(m.until)+'。期限当日は必ず再確認。':'')+'</p>':""}
 </section>
 <section class="box pad prep">${head("1社100株の費用・損失試算",label("現物・1社","blue"))}
 <div id="linkExpiry">${currentCard()?'<label class="nightExpiry">楽天画面の売り有効期限<input type="date" id="pre-until" min="'+data.readiness.target+'"></label>':""}</div>
 <p>楽天の手数料コースは未確認です。PCサイトの「マイメニュー」→「国内株式」→「手数料コースの確認・変更」で現在のコースを確認してください。手数料が無料と確認できたときだけ 0 を入力します。</p>
 <div class="prepFields">${fields.map(([k,t])=>'<label>'+t+'<input id="pre-'+k+'" inputmode="decimal" autocomplete="off" maxlength="12" placeholder="未入力"></label>').join("")}</div>
 <div id="calc" aria-live="polite"></div>
 <small>1回の想定損失は往復の手数料を含め ${yen(m.one)} 以内。従来の安全策として、累計確定損益が −${yen(m.total)} 以下で新規判定を止めます。損切り価格で売れた場合を計算します。急落・注文失効などで実際の損失が上回ることがあります。楽天側で売買を制限する機能はありません。</small>
 <h3>楽天の画面で照合する項目</h3>
 ${checks.map(t=>'<label class="prepTick"><input type="checkbox">'+t+'</label>').join("")}
 <div id="steps"></div>
 <small>入力はこの画面限り。日付や表示を切り替えると消去されます。口座番号・ログイン情報・暗証番号は不要です。</small></section>
 <section class="box pad prep">${head("楽天証券での確認手順",label("本人が操作"))}
 <p><b>夜の確認</b>　マーケットスピード II の「リンク注文」→「現物買い→現物売り（IFD）」で照合します。東証の翌営業日分を確認し、夜間PTSやNISAは使いません。登録の確定は実際の注文操作です。</p>
 <p><b>買いと売り</b>　現物買いと、損切り・追従条件を含む売りを組み合わせます。売りは買いが全株約定してから発注されます。一部約定や売りの失効は放置せず、楽天の注文照会で確認します。</p>
 <p><b>登録後</b>　買いの受付と後続の売り条件・期限を楽天で確認。成否不明なら再送せず、注文・約定・保有を照合します。売りの成立や損失額は保証されません。</p>
 <p><b>勤務中</b>　楽天の監視に自宅PCの常時接続は不要です。AUTOVESTの日次更新にはPCの稼働が必要です。障害や失効時に対応できなければ新規は見合わせます。</p>
 </section><section class="box pad prep">${head("本人の照合メモ",label("最新12件"))}
 <p>Windowsのスタートメニュー「AUTOVEST 照合メモ」で「買い手続き中」を記録し、楽天の確認結果を順に追記します。反映後にこの画面を再読み込みしてください。実際と違う場合は楽天の表示を優先します。</p>
 ${records?'<div class="monthTable"><table><thead><tr><th>確認日</th><th>コード</th><th>内容</th><th>単価</th><th>手数料</th><th>確定損益</th></tr></thead><tbody>'+records+'</tbody></table></div>':empty("手入力の記録はありません。実口座の保有や注文の有無は未確認です。")}
 </section>`;
}
function prepCalc(){
 const output=document.getElementById("calc");
 if(!output)return;
 const m=data.manual;
 const read=(key)=>{
  const t=document.getElementById("pre-"+key).value.trim();
  return /^[0-9]{1,9}(?:\.[0-9]{1,2})?$/.test(t)?Math.round(Number(t)*100):NaN;
 };
 const [p,s,a,b,f]=["limit","stop","available","buyFee","sellFee"].map(read);
 const problems=[];
 const card=currentCard();
 if(data.readiness?.candidate&&!card)problems.push("候補の表示期限外。再読み込みして確認");
 if(card&&(p!==Math.round(card.limit*100)||s!==Math.round(card.stop*100)))problems.push("候補の単価と照合してください");
 if(m.blocked)problems.push("注文・保有・損失の照合が必要");
 const today=new Date(Date.now()+9*3600000).toISOString().slice(0,10);
 if(m.last===today)problems.push("本日分の記録あり。重複に注意");
 if(data.generated.slice(0,10)!==today)problems.push("当日の台帳を再確認");
 if(![p,s,a,b,f].every(Number.isFinite))problems.push("余力・単価・往復の手数料を入力");
 else if(s<=0||s>=p)problems.push("損切り価格は0円を超え、買い指値未満");
 else{
  const cost=p*m.shares+b, loss=(p-s)*m.shares+b+f;
  const realized=Math.round(m.realized*100);
  if(cost>Math.min(m.cap*100,m.cap*100+realized))problems.push("費用込みで予算枠超過");
  if(cost>a)problems.push("楽天での余力不足");
  if(loss>m.one*100)problems.push("1回の損失枠超過");
  if(realized-loss < -m.total*100)problems.push("累計の損失枠超過");
  output.innerHTML='<b>買付費用込み　'+yen(cost/100)+'　／　想定損失　'+yen(loss/100)+'</b>';
 }
 if(!Number.isFinite(p+s+a+b+f)||s<=0||s>=p)output.textContent="試算待ち";
 output.className=problems.length?"warn":"blank";
 output.innerHTML+='<p>'+esc(problems.length?problems.join(" ・ "):"金額のみ基準内。口座状況は未照合で、注文は送信しません。")+'</p>';
 const n=document.querySelectorAll(".prepTick input:not(:checked)").length;
 const expiry=document.getElementById("pre-until")?.value;
 const issue=!card?"新規登録の対象なし。金額の試算のみです。":
  problems.length?"費用・余力を照合してください。":
  !expiry||expiry<data.readiness.target?"楽天の売り期限を対象日と照合してください。":
  expiry<card.paperEnd?"売り期限は模擬の5営業日目より前です。失効後の保有に注意してください。":
  expiry>card.paperEnd?"売り期限は模擬の5営業日目より後です。保有日数を別に確認してください。":"";
 document.getElementById("steps").textContent=(n?"未確認 "+n+"項目。":card&&!issue?"自己確認済み。注文は行っていません。":"")+issue;
}
app.addEventListener("input",e=>{if(e.target.closest(".prep"))prepCalc()});
function render(){
 const r=now();
 if(!r?.firms[ticker])ticker=r?focusFor(r):null;
 app.innerHTML=shell();
 const noRecords=empty("確定した日次記録がありません。");
 if(page===5){
  document.querySelector("#screen").innerHTML=preparePage();
  const x=currentCard();
  if(x)for(const key of ["limit","stop"]){
   const input=document.getElementById("pre-"+key);
   input.value=String(x[key]);input.readOnly=true;
  }
  prepCalc();
  return;
 }
 document.querySelector("#screen").innerHTML=alertBox()+(page===4?(experimentOpen?'<button class="more" data-nav="4">‹ 3方式の比較に戻る</button>'+experiment():trioSummary(true)+(r?experimentLink(r):"")):page===3?cost():!r&&!pending()?noRecords:page===2?assets():
  (page===0?metrics()+(r?decision():"")+prepLink()+trioSummary()+(r?rankPanel(r)+experimentLink(r):noRecords):r?team():noRecords));
}
app.addEventListener("click",e=>{
 const el=e.target.closest("button");
 if(!el)return;
 const d=el.dataset;
 if(d.act==="refresh")return location.reload();
 if(d.experiment){page=4;experimentOpen=true;tab=0;window.scrollTo(0,0)}
 else if(d.nav!=null){page=+d.nav;experimentOpen=false;tab=0}
 else if(d.stock){ticker=d.stock}
 else if(d.tab!=null){tab=+d.tab}
 else{
  if(d.history!=null){index=+d.history;page=0}
  else index+=d.act==="left"?-1:1;
  tab=0;ticker=null;
 }
 render();
 if(d.nav!=null||d.history!=null)window.scrollTo(0,0);
 if(d.stock&&matchMedia("(max-width:760px)").matches)document.querySelector(".discussion")?.scrollIntoView();
 if(d.tab!=null||d.stock)document.querySelector(d.stock?'[data-stock][aria-pressed=true]':'[data-tab][aria-pressed=true]')?.focus({preventScroll:true});
});
app.addEventListener("change",e=>{
 if(e.target.id==="day"){index=+e.target.value;ticker=null;tab=0;render()}
});
window.addEventListener("hashchange",()=>{if(location.hash==="#prepare"){page=5;render();window.scrollTo(0,0)}});
function refreshManualTitle(){
 const title=document.getElementById("manualTitle");
 if(title)title.textContent=readinessTitle();
 if(page===5){
  const note=document.getElementById("nightStatus");
  if(note)note.textContent=nightlyNote();
  const box=document.getElementById("manualCard");
  if(box&&box.innerHTML&&!currentCard()){
   box.replaceChildren();
   document.getElementById("linkExpiry")?.replaceChildren();
   document.querySelectorAll(".prepFields input").forEach(e=>{e.value="";e.readOnly=false});
   document.querySelectorAll(".prepTick input").forEach(e=>e.checked=false);
  }
  prepCalc();
 }
}
window.addEventListener("focus",refreshManualTitle);
setInterval(refreshManualTitle,15000);
render();
})();
