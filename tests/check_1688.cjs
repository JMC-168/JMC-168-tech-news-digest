const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {parseHTML}=require('linkedom');
const source=require('../data/1688_new_arrivals.json');
const meta=require('../data/1688_meta.json');

async function main(){
  const {document,Event}=parseHTML(fs.readFileSync(process.argv[2]||'1688.html','utf8'));
  for(const select of document.querySelectorAll('select'))Object.defineProperty(select,'value',{value:select.querySelector('option')?.getAttribute('value')||'',writable:true});
  const blobs=[],window={document,scrollTo(){}};
  const context=vm.createContext({window,document,console,Blob,setTimeout(fn){fn();return 1;},clearTimeout(){},URL:{createObjectURL(b){blobs.push(b);return 'blob:test';},revokeObjectURL(){}}});
  for(const script of document.querySelectorAll('script:not([src])'))vm.runInContext(script.textContent,context,{timeout:15000});
  const get=code=>vm.runInContext(code,context),$=s=>document.querySelector(s);
  const click=s=>{assert.ok($(s),s);$(s).dispatchEvent(new Event('click',{bubbles:true,cancelable:true}))};
  assert.equal(get('ITEMS.length'),source.total);assert.equal(get('SHOPS.length'),source.shops);
  assert.equal($('#menu-toggle-btn').getAttribute('aria-expanded'),'false');
  click('#menu-toggle-btn');assert.ok($('#sidebar-drawer').classList.contains('open'));
  click('#drawer-backdrop');assert.equal($('#menu-toggle-btn').getAttribute('aria-expanded'),'false');
  const headers=['图片','型号','商品标题','店铺名称','上新时间','价格(元)','链接'];
  assert.deepEqual([...document.querySelectorAll('.nm-table th')].map(x=>x.textContent.trim()),headers);
  assert.ok(document.querySelectorAll('.nm-table tbody tr').length>0);
  for(const row of document.querySelectorAll('.nm-table tbody tr')){
    assert.equal(row.children.length,7);assert.equal(row.children[1].querySelector('a'),null);assert.equal(row.children[2].querySelector('a'),null);
    assert.equal(row.children[6].querySelector('a').textContent,'打开 ↗');
  }
  click('[data-days="7_excl"]');
  assert.equal(get('filteredItems.every(it=>it[3]>=2&&it[3]<=8)'),true);
  assert.equal(get('filteredItems.length'),get('ITEMS.filter(it=>it[3]>=2&&it[3]<=8).length'));
  assert.equal($('#drawer-filter-badge').textContent,'1');assert.match($('#active-filter-text').textContent,/近7天\(不含今昨\)/);
  click('#active-filter-reset');
  click('.shop-chip');assert.ok(get('state.shop.length')>0);assert.equal(get('filteredItems.every(it=>it[0]===state.shop)'),true);
  assert.equal($('#drawer-filter-badge').textContent,'1');
  $('#kw-input').value=get('filteredItems[0][5]');$('#kw-input').dispatchEvent(new Event('input',{bubbles:true}));
  assert.equal($('#drawer-filter-badge').textContent,'2');
  click('#active-filter-reset');assert.equal(get('filteredItems.length'),source.total);assert.equal($('#drawer-filter-badge').textContent,'0');
  click('#view-grid');assert.ok($('.p-card'));assert.equal($('.p-card-model').querySelector('a'),null);assert.equal($('.p-card-title').querySelector('a'),null);
  click('.p-card-shop');assert.equal(get('filteredItems.every(it=>it[0]===state.shop)'),true);click('#btn-reset');
  $('#kw-input').value='impossible-1688-zero-results';$('#kw-input').dispatchEvent(new Event('input',{bubbles:true}));assert.ok($('.empty-state'));
  click('#btn-export-all');const bytes=new Uint8Array(await blobs.at(-1).arrayBuffer());assert.deepEqual([...bytes.slice(0,3)],[239,187,191]);
  const csv=await blobs.at(-1).text();assert.ok(csv.includes('商品链接'));assert.ok(csv.split('\r\n').length>=source.total+1);
  assert.ok(document.body.textContent.includes('1688 数据拉取时间：'+meta.pulled_at+'（北京时间）'));
  console.log(`[PASS] 1688 DOM: ${source.total} products/${source.shops} shops; seven columns/plain model/title; daysAgo 2–8; shop search/reset; drawer/badge; grid; BOM/full CSV; independent timestamp`);
}
main().catch(e=>{console.error(e);process.exitCode=1});
