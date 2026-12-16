import {test,expect} from '@playwright/test';
import {mkdir} from 'node:fs/promises';
const captureDir=process.env.CP4_FIXTURE_SCREENSHOTS;
async function capture(page,name){if(captureDir){await mkdir(captureDir,{recursive:true});await page.screenshot({path:captureDir+'/'+name+'.png',fullPage:true})}}
import {cp4Meta,cp4EligibleMeta,cp4Analytics,cp4Prediction,cp4Evaluation,cp4Readiness} from '../fixtures/cp4.mjs';
const pages=['Dashboard','Data Partisipan','Analisis Faktor Risiko','Tren Tekanan Darah','Prediksi Tekanan Darah','Evaluasi Model','Laporan & Ringkasan','Kelola Data'];
async function fixtures(page,{meta=cp4Meta,analytics=cp4Analytics,prediction=cp4Prediction,evaluation=cp4Evaluation,status=200}={}){
 const calls=[];
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url());calls.push(url.pathname+url.search);
  if(status!==200)return route.fulfill({status,json:{detail:status===401?'Autentikasi diperlukan.':'Peran ini tidak diizinkan membaca data aktual.',error_code:status===401?'AUTH_REQUIRED':'ACCESS_DENIED'}});
  const data=url.pathname==='/api/meta'?meta:url.pathname==='/api/analytics'?analytics:url.pathname==='/api/model/evaluation-h7'?evaluation:url.pathname==='/api/model/predict-h7'?prediction:url.pathname==='/api/data-readiness'?cp4Readiness:{detail:'Unexpected API route'};
  return route.fulfill({json:data});
 });
 return calls;
}
async function ready(page){await expect(page.getByRole('button',{name:'Muat ulang data',exact:true})).toBeEnabled()}
async function go(page,name,mobile=false){if(mobile)await page.getByRole('button',{name:'Buka navigasi',exact:true}).click();await page.getByRole('navigation').getByRole('button',{name,exact:true}).click();await expect(page.getByRole('heading',{level:1})).toHaveText(name)}

test('CP4 eight actual-contract pages render on desktop and mobile with synthetic fixture responses',async({page})=>{
 const errors=[];page.on('pageerror',error=>errors.push(error.message));const calls=await fixtures(page,{meta:{...cp4Meta,source:'DATA UJI / TIMESTAMP ASUMSI',message:'Batch pengujian lokal dengan 60 timestamp asumsi; bukan hasil penelitian aktual terverifikasi atau diagnosis medis.'}});
 await page.goto('/');await ready(page);
 await expect(page.locator('.kpi-value').first()).toHaveText('2');
 for(const mobile of [false,true]){
  if(mobile)await page.setViewportSize({width:390,height:844});
  for(const name of pages){
   await go(page,name,mobile);
   await expect(page.locator('.source-banner')).toHaveText('Muat ulang data');
   await expect(page.locator('.source-banner .batch-provenance')).toHaveCount(0);
   await expect(page.locator('footer')).toContainText('60 timestamp asumsi');
   if(name==='Kelola Data')await expect(page.locator('.batch-provenance-detail')).toContainText('60 timestamp asumsi');
   expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)).toBeTruthy();
   if(name==='Dashboard')await capture(page,mobile?'cp4-dashboard-mobile':'cp4-dashboard-desktop');
  }
 }
 expect(errors).toEqual([]);
 expect(calls.some(path=>path.startsWith('/api/analytics?include_respondents=true'))).toBeTruthy();
 expect(calls.some(path=>path==='/api/model/baseline'||path==='/api/model/comparison')).toBeFalsy();
});

test('CP4 four H7 outputs and history traces contain one forecast date only',async({page})=>{
 const calls=await fixtures(page);await page.goto('/#'+encodeURIComponent('Prediksi Tekanan Darah'));await ready(page);
 await page.getByRole('button',{name:'Hitung prediksi H+7',exact:true}).click();
 await expect(page.locator('.prediction-number')).toHaveCount(4);
 await expect(page.locator('.h7-categories')).toContainText('Normal tinggi');
 await expect(page.getByText('Pengamatan aktual D+7 belum tersedia.',{exact:false})).toBeVisible();
 await expect(page.locator('.js-plotly-plot')).toHaveCount(2);
 await capture(page,'cp4-prediction-desktop');
 const traces=await page.locator('.js-plotly-plot').evaluateAll(nodes=>nodes.flatMap(node=>node.data.map(({name,x,mode})=>({name,x,mode}))));
 expect(traces.filter(trace=>trace.name.includes('prediksi H+7'))).toHaveLength(4);
 for(const trace of traces.filter(trace=>trace.name.includes('prediksi H+7'))){expect(trace.x).toEqual(['2026-01-17']);expect(trace.mode).toBe('markers')}
 for(const trace of traces.filter(trace=>trace.name.includes('pengamatan')))expect(trace.x.every(date=>date<='2026-01-10')).toBeTruthy();
 expect(calls).toContain('/api/model/predict-h7?respondent_id=DEMO-001');
 await page.getByLabel('Tanggal origin prediksi',{exact:true}).fill('2026-01-09');
 await expect(page.locator('.prediction-number')).toHaveCount(0);await expect(page.locator('.js-plotly-plot')).toHaveCount(0);
});

test('CP4 metadata capability prevents unavailable model requests and preserves unknown readiness',async({page})=>{
 const calls=await fixtures(page,{meta:{...cp4Meta,capabilities:{...cp4Meta.capabilities,prediction_h7:false,evaluation_h7:false},reason_codes:{prediction_h7:'MODEL_UNAVAILABLE',evaluation_h7:'MODEL_UNAVAILABLE'}}});
 await page.goto('/#'+encodeURIComponent('Prediksi Tekanan Darah'));await ready(page);
 await expect(page.getByRole('button',{name:'Hitung prediksi H+7',exact:true})).toBeDisabled();
 await expect(page.getByText('Release model H+7 belum tersedia.',{exact:false})).toBeVisible();
 await expect(page.locator('.prediction-number')).toHaveCount(0);
 await go(page,'Evaluasi Model');await expect(page.getByText('Tidak ada metrik contoh',{exact:false})).toBeVisible();
 expect(calls.some(path=>path.includes('/model/'))).toBeFalsy();
});

test('CP4 validation and test show different candidate counts with no recomputed filtered evaluation',async({page})=>{
 const calls=await fixtures(page);await page.goto('/#'+encodeURIComponent('Evaluasi Model'));await ready(page);
 await expect(page.getByRole('heading',{name:'Peringkat kandidat dan baseline — validation',exact:true})).toBeVisible();
 await expect(page.getByRole('heading',{name:'Evaluasi metode yang diuji — test',exact:true})).toBeVisible();
 await expect(page.locator('.metrics-overview')).toContainText('20 metode');await expect(page.locator('.metrics-overview')).toContainText('5 metode');
 await expect(page.getByLabel('ID responden',{exact:true})).toHaveCount(0);
 expect(calls.filter(path=>path.startsWith('/api/model/evaluation-h7')).every(path=>!path.includes('?'))).toBeTruthy();
});

test('CP4 unauthorized, restricted, provenance and empty states expose no individual values',async({page})=>{
 for(const status of [401,403]){
  await page.unroute('**/api/**');await fixtures(page,{status});await page.goto('/');await ready(page);
  await expect(page.getByText(status===401?'Masuk diperlukan.':'Akses dibatasi.',{exact:false})).toBeVisible();
  await expect(page.locator('.js-plotly-plot')).toHaveCount(0);await expect(page.locator('.kpi-value')).toHaveCount(0);
  expect(await page.content()).not.toContain('DEMO-001');
 }
 await page.unroute('**/api/**');await fixtures(page,{meta:{...cp4Meta,available:false,capabilities:{analytics:false},message:'Identitas dan provenance batch belum tersedia.'}});await page.goto('/');await ready(page);await expect(page.locator('.kpi-value')).toHaveCount(0);
 await page.unroute('**/api/**');await fixtures(page,{analytics:{...cp4Analytics,summary:{n_catatan:0}}});await page.goto('/');await ready(page);await expect(page.getByText('Tidak ada catatan pada filter aktif.',{exact:true})).toBeVisible();
});

test('CP4 422 eligibility reason and stale responses never display prediction values',async({page})=>{
 await fixtures(page);
 await page.route('**/api/model/predict-h7*',route=>route.fulfill({status:422,json:{detail:'Histori tiga hari berturut-turut belum lengkap.',error_code:'HISTORY_GAP',reason_codes:['HISTORY_GAP']}}));
 await page.goto('/#'+encodeURIComponent('Prediksi Tekanan Darah'));await ready(page);await page.getByRole('button',{name:'Hitung prediksi H+7',exact:true}).click();
 await expect(page.getByRole('alert')).toContainText('Histori tiga hari');await expect(page.locator('.prediction-number')).toHaveCount(0);
 await page.unroute('**/api/model/predict-h7*');
 await page.route('**/api/model/predict-h7*',route=>route.fulfill({json:{...cp4Prediction,data_version:'stale-version'}}));
 await page.getByRole('button',{name:'Hitung prediksi H+7',exact:true}).click();await expect(page.getByRole('alert')).toContainText('Konteks ID, data atau model berubah');await expect(page.locator('.prediction-number')).toHaveCount(0);
});


test('CP4 defaults to an eligible ID and preserves an explicit ineligible selection for review',async({page})=>{
 const calls=await fixtures(page,{meta:cp4EligibleMeta,prediction:{...cp4Prediction,respondent_id:'DEMO-002'}});
 await page.goto('/#'+encodeURIComponent('Prediksi Tekanan Darah'));await ready(page);
 const select=page.getByLabel('ID prediksi model',{exact:true});
 await expect(select).toHaveValue('DEMO-002');
 await expect(page.getByText('Kelayakan origin terbaru: 1 / 2 responden.',{exact:true})).toBeVisible();
 await expect(page.getByText('1 responden memiliki konflik timestamp pada histori yang perlu ditinjau sebelum prediksi.',{exact:true})).toBeVisible();
 await page.getByRole('button',{name:'Hitung prediksi H+7',exact:true}).click();
 await expect(page.locator('.prediction-number')).toHaveCount(4);
 expect(calls).toContain('/api/model/predict-h7?respondent_id=DEMO-002');
 await page.route('**/api/model/predict-h7?respondent_id=DEMO-001',route=>route.fulfill({status:422,json:{detail:'Terdapat konflik waktu pada histori pengamatan.',error_code:'TIMESTAMP_CONFLICT',reason_codes:['TIMESTAMP_CONFLICT']}}));
 await select.selectOption('DEMO-001');
 await expect(page.locator('.prediction-number')).toHaveCount(0);
 await page.getByRole('button',{name:'Hitung prediksi H+7',exact:true}).click();
 await expect(page.getByRole('alert')).toContainText('Terdapat konflik waktu');
 await expect(select).toHaveValue('DEMO-001');
 await expect(page.locator('.prediction-number')).toHaveCount(0);
});
