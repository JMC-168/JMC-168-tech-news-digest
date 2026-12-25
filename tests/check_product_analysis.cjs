const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {parseHTML}=require('linkedom');
const market=require('../data/amazon_us_listings.json');

async function main(){
  const {document,Event}=parseHTML(fs.readFileSync(process.argv[2]||'index.html','utf8'));
  const store=new Map(),copied=[];
  const window={document,location:{hash:''},isSecureContext:true,scrollTo(){},requestAnimationFrame(fn){fn()}};
  const context=vm.createContext({window,document,Event,Date,Blob,console,
    navigator:{clipboard:{async writeText(value){copied.push(value)}}},
    setTimeout(fn){fn();return 1},clearTimeout(){},
    localStorage:{getItem:k=>store.get(k)||null,setItem:(k,v)=>store.set(k,v)},
    URL:{createObjectURL(){return 'blob:test'},revokeObjectURL(){}}});
  for(const script of document.querySelectorAll('script:not([src])'))vm.runInContext(script.textContent,context,{timeout:15000});
  const $=s=>document.querySelector(s),click=s=>{assert.ok($(s),s);$(s).dispatchEvent(new Event('click',{bubbles:true,cancelable:true}))};
  const cards=()=>[...document.querySelectorAll('.pa-card')].filter(c=>!c.hidden);
  const rows=[...document.querySelectorAll('#nm-tbody tr')];
  const match=()=>assert.deepEqual(cards().map(c=>c.dataset.paId).sort(),rows.filter(r=>!r.classList.contains('is-hidden')).map(r=>r.dataset.nmId).sort());
  assert.equal(window.__v15State().viewMode,'home','Home remains the initial view');
  assert.ok($('#newmodels-section').classList.contains('is-view-hidden'));
  click('#side-newmodels-btn');assert.equal(window.__productAnalysisState.view(),'cards');match();
  assert.equal(cards().length,rows.length);
  assert.deepEqual([...$('#pa-filter-dock').children].map(c=>c.className),['nm-filter-bar','nm-cat-bar','pa-viewbar']);
  assert.equal(document.querySelectorAll('.pa-evidence[open]').length,0);
  for(const p of window.__paModelData){
    const card=[...document.querySelectorAll('.pa-card')].find(c=>c.dataset.paId===p.id);
    if(!market.results[p.id]){
      assert.equal(card.querySelector('.pa-amazon-row').dataset.amazonState,'pending');
      assert.match(card.querySelector('.pa-amazon-status').textContent,/尚未查询/);
      assert.equal(card.querySelector('.pa-amazon-link'),null);
    }
  }
  click('[data-nm-stage="upcoming"]');click('[data-nm-ver="pending"]');click('[data-nm-cat="cat-phone"]');match();
  assert.equal($('#drawer-filter-badge').textContent,'3');
  click('#active-filter-reset');match();assert.equal(cards().length,rows.length);
  const favorites=store.get('tech_news_digest_favs_v2');
  const reviewId=rows[0].dataset.nmId;
  click('[data-pa-review="'+reviewId+'"]');
  $('#pa-review-only').checked=true;$('#pa-review-only').dispatchEvent(new Event('change',{bubbles:true}));
  assert.equal(cards().length,1);assert.equal(cards()[0].dataset.paId,reviewId);
  assert.match($('#active-filter-text').textContent,/仅看复核清单/);assert.equal($('#drawer-filter-badge').textContent,'1');
  click('[data-pa-view="table"]');assert.equal($('#pa-review-only').disabled,true);
  assert.equal($('#drawer-filter-badge').textContent,'0');assert.ok($('#pa-cards').hidden);
  click('[data-pa-view="cards"]');assert.equal($('#drawer-filter-badge').textContent,'1');
  click('#active-filter-reset');assert.equal($('#pa-review-only').checked,false);match();
  const status=cards().find(c=>c.dataset.paId===reviewId).querySelector('.pa-amazon-status').textContent;
  click('[data-pa-copy="'+reviewId+'"]');await Promise.resolve();await Promise.resolve();
  assert.ok(copied.at(-1).includes('美国亚马逊：'+status));
  assert.match(copied.at(-1),/模板建议，未实际询价/);
  assert.equal(store.get('tech_news_digest_favs_v2'),favorites,'Product reviews do not alter news favorites');
  assert.deepEqual(JSON.parse(store.get('jmc_product_analysis_review_v1')),[reviewId]);
  $('#nm-search-input').value='no-model-match-123456789';$('#nm-search-input').dispatchEvent(new Event('input',{bubbles:true}));
  assert.equal(cards().length,0);assert.ok(!$('#nm-empty').classList.contains('is-hidden'));
  click('#nm-back-home');assert.equal(window.__v15State().viewMode,'home');assert.ok(!document.body.classList.contains('pa-in-models'));
  console.log('[PASS] Product analysis: '+rows.length+' cards; native filters; view switching; pending models; isolated reviews; full reset; copied Amazon evidence; home preserved');
}
main().catch(e=>{console.error(e);process.exitCode=1});
