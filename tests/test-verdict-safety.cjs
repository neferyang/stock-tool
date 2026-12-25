// Offline tests for the actual verdict function in index.html. Never prints other source text.
const fs=require('node:fs'), path=require('node:path'), vm=require('node:vm'),assert=require('node:assert/strict');
const file=path.join(__dirname,'..','index.html');
const src=fs.readFileSync(file,'utf8');const start=src.indexOf('function mkVerdict('),end=src.indexOf('\nconst FINANCIAL_DB',start);
assert(start>=0&&end>start,'verdict function missing');
const ctx={f:x=>String(x??'N/A'),getIndustryParams:()=>({name:'test'})};vm.createContext(ctx);vm.runInContext(src.slice(start,end),ctx);
const cheap={b:'低估 ✓',score:90,t:'10x',m:'test P/E'},fair={b:'合理',score:50,t:'10.00',m:'test P/B'},expensive={b:'偏高 !',score:10,t:'12x',m:'test P/E'};
const techBull={rsi:20,kd:10},techBear={rsi:90,kd:95},techFlat={rsi:50,kd:50},techMissing={rsi:null,kd:null,macdHist:null};
const vd=(price,vals,tech,m={})=>ctx.mkVerdict(price,vals,tech,'test',{name:'fixture'},m);
const cases=[
 ['no valuation with bullish technicals',()=>assert.equal(vd(100,[],techBull).t,'insufficient')],
 ['no valuation with bearish technicals',()=>assert.equal(vd(100,[],techBear).t,'insufficient')],
 ['no valuation or technical data',()=>assert.equal(vd(100,null,null).t,'insufficient')],
 ['missing price',()=>assert.equal(vd(null,[cheap],techBull).t,'insufficient')],
 ['invalid/zero price',()=>{assert.equal(vd(0,[cheap],techBull).t,'insufficient');assert.equal(vd(NaN,[cheap],techBull).t,'insufficient')}],
 ['invalid valuation target',()=>assert.equal(vd(100,[{...cheap,t:'N/A'}],techBull).t,'insufficient')],
 ['malformed valuation target',()=>assert.equal(vd(100,[{...cheap,t:'12bad'}],techBull).t,'insufficient')],
 ['invalid valuation score',()=>assert.equal(vd(100,[{...cheap,score:NaN}],techBull).t,'insufficient')],
 ['RSI/KD null does not trigger bull',()=>assert.equal(vd(100,[fair],techMissing).t,'hold')],
 ['nonfinite MACD does not trigger bull',()=>assert.equal(vd(100,[cheap],{rsi:null,kd:null,macdHist:NaN,macdBull:true}).t,'hold')],
 ['negative RSI/KD not legitimate signal',()=>assert.equal(vd(100,[fair],{rsi:-10,kd:-10}).t,'hold')],
 ['technical bullish lacks valuation support',()=>assert.equal(vd(100,[fair],techBull).t,'insufficient')],
 ['technical bearish lacks valuation support',()=>assert.equal(vd(100,[fair],techBear).t,'insufficient')],
 ['valid buy and truthful reason',()=>{const d=vd(100,[cheap],techBull);assert.equal(d.t,'buy');assert.match(d.bo,/一項估值模型/);assert.match(d.bo,/技術面亦/)}],
 ['valid buy based on models alone',()=>{const d=vd(100,[cheap,cheap],techMissing);assert.equal(d.t,'buy');assert(!d.bo.includes('技術面亦'))}],
 ['valid sell and truthful reason',()=>{const d=vd(100,[expensive],techBear);assert.equal(d.t,'sell');assert.match(d.bo,/技術面亦/)}],
 ['valid sell based on models alone',()=>{const d=vd(100,[expensive,expensive],techMissing);assert.equal(d.t,'sell');assert(!d.bo.includes('技術面亦'))}],
 ['valid hold',()=>assert.equal(vd(100,[fair],techFlat).t,'hold')],
 ['numeric price string compatibility',()=>assert.equal(vd('100',[cheap],techBull).t,'buy')],
 ['announcement warning preserved',()=>assert.match(vd(100,[],techBull,{majorNewsCount:1,news:[{title:'test'}]}).bo,/重大訊息/)]
];
for(const [name,run] of cases){run();console.log('PASS',name)}
console.log('PASS',cases.length,'verdict cases');
