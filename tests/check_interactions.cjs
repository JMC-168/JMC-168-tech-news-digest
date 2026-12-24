// DOM behavior checks, not a substitute for visual browser testing.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {parseHTML} = require('linkedom');
const stageLabels = require('../data/analysis_config.json').stage_labels;

async function main() {
  const html = fs.readFileSync(process.argv[2], 'utf8');
  const {document, Event} = parseHTML(html);
  const blobs = [], store = new Map();
  const old = {url:'https://history.example/old',titleZh:'旧收藏',date:'2026-01-01',source:'Notebookcheck',lifecycle:'old',region:'美国',savedAt:Date.now()};
  const historyRecords = {[old.url]:old};
  for (const stage of ['upcoming','just_released','existing']) {
    const url = 'https://history.example/' + stage;
    historyRecords[url] = {...old,url,titleZh:stageLabels[stage],analysis:{product_stage:stage,event_type:'other',evidence_source:'rss_summary',evidence:[],reason_zh:'阶段快照',provisional:true}};
  }
  Object.assign(historyRecords['https://history.example/just_released'].analysis, {
    release_date:'2026-12-21', release_date_kind:'launch', release_date_source:'rss_summary',
    release_date_evidence:'Samsung Galaxy S26 was unveiled on December 21, 2026.'
  });
  for (const [suffix,raw] of [['missing',''],['invalid','2026-02-30']]) {
    const url='https://history.example/just-released-'+suffix;
    historyRecords[url]={...historyRecords['https://history.example/just_released'],url,
      analysis:{...historyRecords['https://history.example/just_released'].analysis,release_date:raw}};
  }
  const partialUrl='https://history.example/just-released-partial';
  historyRecords[partialUrl]={...historyRecords['https://history.example/just_released'],url:partialUrl,
    analysis:{...historyRecords['https://history.example/just_released'].analysis,release_date:'',release_date_precision:'month_day',release_month_day:'12-21',release_date_evidence:'Samsung Galaxy S26 was unveiled on December 21.'}};
  store.set('tech_news_digest_favs_v2', JSON.stringify({...historyRecords,'https://history.example/expired':{...old,savedAt:Date.now()-61*86400000}}));
  const window = {document, scrollTo(){}, requestAnimationFrame(fn){fn();}};
  const context = vm.createContext({window,document,Date,Blob,console,
    localStorage:{getItem(key){return store.get(key)||null;},setItem(key,value){store.set(key,value);}},
    URL:{createObjectURL(blob){blobs.push(blob);return 'blob:test';},revokeObjectURL(){}}});
  for (const script of document.querySelectorAll('script:not([src])')) {
    vm.runInContext(script.textContent, context, {timeout:15000});
  }
  assert.equal(typeof window.__v15State, 'function', 'App initialization was interrupted');
  const click = (el) => {assert.ok(el,'Missing clickable control');el.dispatchEvent(new Event('click',{bubbles:true,cancelable:true}));};
  const articles = [...document.querySelectorAll('section.cat-section:not(#history-favs-section) [data-lifecycle]')];
  assert.ok(articles.length);
  for (const article of articles) {
    const data = JSON.parse(article.getAttribute('data-analysis'));
    assert.equal(article.querySelector('.ev-summary .ev-stage-label').textContent,stageLabels[data.product_stage]);
  }
  assert.equal(document.querySelectorAll('#overview > .fold-panel').length,5);
  assert.ok(document.getElementById('fold-evidence'));
  assert.ok(document.getElementById('fold-product-stage'));
  const stageButton=stage=>document.querySelector('.stage-btn[data-stage-filter="'+stage+'"]');
  const visibleArticles=()=>articles.filter(article=>!article.classList.contains('is-hidden'));
  for (const stage of Object.keys(stageLabels)) {
    click(stageButton(stage));
    assert.equal(window.__v15State().currentStage,stage);
    assert.equal(visibleArticles().length,articles.filter(article=>JSON.parse(article.getAttribute('data-analysis')).product_stage===stage).length);
    assert.ok(visibleArticles().every(article=>article.getAttribute('data-product-stage')===stage));
    assert.equal(stageButton(stage).getAttribute('aria-pressed'),'true');
    assert.ok(!document.getElementById('mobile-filter-badge').classList.contains('is-hidden'));
  }
  click(document.querySelector('.lc-btn[data-filter="new"]'));
  click(document.querySelector('.geo-btn[data-source-filter="Notebookcheck"]'));
  assert.equal(visibleArticles().length,articles.filter(article=>article.getAttribute('data-product-stage')==='unknown' && article.getAttribute('data-lifecycle')==='new' && article.getAttribute('data-source')==='Notebookcheck').length);
  click(document.getElementById('side-reset-btn'));
  assert.equal(window.__v15State().currentStage,'all');
  assert.equal(visibleArticles().length,articles.length);
  click(document.getElementById('side-fav-filter'));
  assert.equal(document.querySelectorAll('.hist-fav-item').length,Object.keys(historyRecords).length,'Expired favorite must be pruned');
  assert.ok(document.querySelector('.hist-fav-item .ev-src-legacy_rule'),'Old snapshot must show legacy evidence');
  for (const label of Object.values(stageLabels)) {
    assert.ok([...document.querySelectorAll('.hist-fav-item .ev-summary .ev-stage-label')].some(badge=>badge.textContent===label),'Historical favorites must show '+label);
  }
  assert.equal(document.querySelectorAll('.hist-fav-item .ev-release-date').length,2);
  assert.equal(document.querySelector('.hist-fav-item time.ev-release-date').getAttribute('datetime'),'2026-12-21');
  const partialBadge=document.querySelector('.hist-fav-item .ev-release-date[data-month-day]');
  assert.equal(partialBadge.getAttribute('data-month-day'),'12-21');
  assert.equal(partialBadge.hasAttribute('datetime'),false);
  assert.ok(partialBadge.textContent.includes('12月21日'));
  click(stageButton('just_released'));
  assert.equal(window.__v15State().viewMode,'fav');
  assert.equal(document.querySelectorAll('.hist-fav-item').length,4);
  assert.equal(document.querySelectorAll('.hist-fav-item .ev-release-date').length,2);
  click(stageButton('unknown'));
  assert.equal(document.querySelectorAll('.hist-fav-item').length,1);
  assert.equal(document.querySelectorAll('.hist-fav-item .ev-release-date').length,0);
  click(stageButton('all'));
  assert.equal(document.querySelectorAll('.ev-prov').length,0);
  click(document.getElementById('side-hot-btn'));
  assert.equal(window.__v15State().viewMode,'hot');
  const hotRows = [...document.querySelectorAll('.hot-row-item')];
  assert.ok(hotRows.length);
  assert.equal(document.querySelectorAll('.hot-row-item .ev-fold').length, hotRows.length);
  assert.equal(document.querySelectorAll('.hot-row-item .ev-summary .ev-stage').length,hotRows.length);
  const hotLabel=hotRows[0].querySelector('.ev-stage-label').textContent;
  const hotStage=Object.keys(stageLabels).find(key=>stageLabels[key]===hotLabel);
  click(stageButton(hotStage));
  assert.equal(window.__v15State().viewMode,'hot');
  assert.ok([...document.querySelectorAll('.hot-row-item .ev-stage-label')].every(badge=>badge.textContent===hotLabel));
  click(stageButton('all'));
  const bulk = document.querySelector('.hot-cluster-fav-btn');
  click(bulk);
  let saved = JSON.parse(store.get('tech_news_digest_favs_v2'));
  const newFavorites = Object.entries(saved).filter(([key]) => !historyRecords[key]);
  assert.ok(newFavorites.length >= 2,'Hot cluster must save all articles');
  for (const [key,value] of newFavorites) {
    assert.ok(value.analysis && value.analysis.evidence_source,'Favorite must carry analysis snapshot');
    assert.equal(key, key.trim().toLowerCase().replace(/\/+$/,''),'New favorites must use existing norm_url convention');
  }
  const en = document.querySelector('.row-en,.feat-en');
  click(en);
  assert.ok(en.classList.contains('is-expanded'));
  click(document.getElementById('mobile-filter-btn'));
  assert.equal(document.getElementById('mobile-filter-btn').getAttribute('aria-expanded'),'true');
  click(document.querySelector('.hq-lc-btn[data-home-lc="new"]'));
  assert.ok(!document.getElementById('mobile-filter-badge').classList.contains('is-hidden'));
  const search = document.getElementById('home-search-input');
  search.value='impossible-token-for-zero-results-123456789';
  search.dispatchEvent(new Event('input',{bubbles:true}));
  click(stageButton('just_released'));
  assert.ok(!document.getElementById('empty-reset-stage-btn').classList.contains('is-hidden'));
  click(document.getElementById('empty-reset-stage-btn'));
  assert.equal(window.__v15State().currentStage,'all');
  assert.equal(window.__v15State().currentQuery,search.value);
  click(stageButton('just_released'));
  click(document.getElementById('side-export-csv'));
  const csv = await blobs.at(-1).text();
  const rows = [], row = []; let cell='', quoted=false;
  for (let i=1;i<csv.length;i++) {
    const ch=csv[i];
    if(ch==='"') {if(quoted && csv[i+1]==='"'){cell+='"';i++;}else{quoted=!quoted;}}
    else if(ch===',' && !quoted){row.push(cell);cell='';}
    else if(ch==='\r' && csv[i+1]==='\n' && !quoted){row.push(cell);rows.push(row.splice(0));cell='';i++;}
    else cell+=ch;
  }
  row.push(cell);rows.push(row);
  assert.equal(rows.length, articles.length+Object.keys(historyRecords).length+1, 'CSV must contain full data set and historical favorites despite active filters');
  assert.ok(rows.every(row=>row.length===17),'CSV must have 17 columns');
  assert.deepEqual(rows[0].slice(-5),['产品阶段','事件类型','判断来源','判断依据','中文理由']);
  const legacyRow = rows.find(row=>row[10]===old.url);
  assert.equal(legacyRow[14],'旧规则');
  assert.equal(legacyRow[12],'尚待确认');
  click(document.getElementById('side-products-btn'));
  assert.equal(window.__v15State().viewMode,'products');
  assert.ok(!document.getElementById('products-section').classList.contains('is-view-hidden'));
  assert.ok(document.getElementById('overview').classList.contains('is-view-hidden'));
  assert.ok(document.getElementById('hot-section').classList.contains('is-view-hidden'));
  assert.ok([...document.querySelectorAll('section.cat-section')].every(section=>section.classList.contains('is-view-hidden') || section.classList.contains('is-hidden')));
  const productRows=[...document.querySelectorAll('.product-row')];
  const productData=productRows.map(row=>JSON.parse(row.getAttribute('data-product-meta')));
  assert.equal(new Set(productData.map(product=>product.id)).size,productData.length);
  if (productRows.length) {
    click(stageButton('upcoming'));
    assert.equal(window.__v15State().viewMode,'products');
    assert.equal(productRows.filter(row=>!row.classList.contains('is-hidden')).length,productData.filter(product=>product.stage==='upcoming').length);
    click(stageButton('all'));
    const productSearch=document.getElementById('search-input');
    productSearch.value=productData[0].name;
    productSearch.dispatchEvent(new Event('input',{bubbles:true}));
    assert.ok(!productRows[0].classList.contains('is-hidden'));
    productSearch.value='impossible-product-search-12345';
    productSearch.dispatchEvent(new Event('input',{bubbles:true}));
    assert.equal(productRows.filter(row=>!row.classList.contains('is-hidden')).length,0);
    assert.ok(!document.getElementById('product-empty').classList.contains('is-hidden'));
  }
  click(document.getElementById('products-back-home-btn'));
  assert.equal(window.__v15State().viewMode,'home');
  assert.equal(window.__v15State().currentQuery,'');
  assert.equal(articles.length,document.querySelectorAll('section.cat-section:not(#history-favs-section) [data-lifecycle]').length);
  console.log(`[PASS] DOM interactions: ${articles.length} articles; ${productRows.length} product rows, preserved categories, product filters/search, favorites, mobile controls, unfiltered 17-column CSV`);
}
main().catch(error=>{console.error(error);process.exitCode=1;});
