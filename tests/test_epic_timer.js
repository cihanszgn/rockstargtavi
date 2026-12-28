/* Run with Node; exercises actual browser timer function in a minimal DOM fixture, no network. */
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const source = fs.readFileSync(path.join(__dirname, '..', 'site.js'), 'utf8');
const start = source.indexOf('  // Epic: only a freshly verified');
const end = source.indexOf('  epicGuncelle();', start);
assert(start >= 0 && end > start);
function el(attrs) {
  return { attrs: {...attrs}, hidden: false, textContent: '', getAttribute: function(k) { return this.attrs[k]; } };
}
const old = el({'data-bas':'2026-12-26T16:00:00Z','data-bit':'2026-12-27T16:00:00Z','data-durum':'simdi'});
const teaser = el({'data-bas':'2026-12-27T16:00:00Z','data-bit':'2026-12-28T16:00:00Z','data-durum':'yakinda'});
const fresh = el({'data-bas':'2026-12-27T16:00:00Z','data-bit':'2026-12-28T16:00:00Z','data-durum':'simdi'});
let lis=[old,teaser], blank=el({}), count=el({'data-diger':'2'});
let now = Date.parse('2026-12-27T15:59:59Z');
const context = { DIL:'tr', Intl, Date: class extends Date {static now(){return now;}},
  $$: q=>q==='[data-epic]'?lis:q==='[data-epic-bos]'?[blank]:q==='[data-epic-sayi]'?[count]:[] };
vm.createContext(context); vm.runInContext(source.slice(start,end), context);
context.epicGuncelle();
assert(!old.hidden && !teaser.hidden && blank.hidden); assert.equal(count.textContent,'3');
now += 1000; context.epicGuncelle();
assert(old.hidden && teaser.hidden && !blank.hidden); assert.equal(teaser.attrs['data-durum'],'yakinda'); assert.equal(count.textContent,'2');
lis=[fresh]; context.epicGuncelle();
assert(!fresh.hidden && blank.hidden); assert.equal(count.textContent,'3');
now = Date.parse('2026-12-28T16:00:00Z'); context.epicGuncelle();
assert(fresh.hidden && !blank.hidden); assert.equal(count.textContent,'2');
console.log('Epic timer exact boundary + reload fixtures PASS');
const zeroStart=source.indexOf('    function epicSifir(f)');
const zeroEnd=source.indexOf('    var bosIlk',zeroStart);
assert(zeroStart>=0 && zeroEnd>zeroStart);
const c2={mag:{'25':{ad:'Epic Games Store'},'1':{ad:'Steam'}},epicAd:Object.assign(Object.create(null),{'unbeatable':1}),
  epicEskiDeal:Object.assign(Object.create(null),{'expired-old-id':1}),norm:x=>String(x).toLowerCase()};
vm.createContext(c2);vm.runInContext(source.slice(zeroStart,zeroEnd),c2);
const known={storeID:'25',salePrice:0,title:'UNBEATABLE',gameID:'9'};
const steam={...known,storeID:'1'}, permanent={...known,title:'Always Free',gameID:'8'};
assert(c2.epicSifir(known));
assert(!c2.epicSifir(steam));
assert(!c2.epicSifir(permanent));
assert(!c2.epicSifir({...known,salePrice:3}));
assert(c2.epicSifir({...permanent,dealID:'expired-old-id'})); // stale exact ID survives expiry of title window
assert(!c2.epicSifir({...permanent,storeID:'1',dealID:'expired-old-id'}));
const liveStart=source.indexOf('        var ham = o.v.map(sade).filter(function (f) {');
const liveEnd=source.indexOf('        var bitti =',liveStart);
assert(liveStart>=0 && liveEnd>liveStart);
Object.assign(c2,{o:{v:[known,steam,permanent]},sade:x=>x,gorulen:{}});
vm.runInContext(source.slice(liveStart,liveEnd),c2);
assert.equal(c2.ham.length,2);assert.equal(c2.ham[0].storeID,'1');assert.equal(c2.ham[1].title,'Always Free');
console.log('Known dated Epic duplicate only + raw alternative before dedup PASS');
