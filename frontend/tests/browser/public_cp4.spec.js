import {test, expect} from '@playwright/test';
import {randomUUID} from 'node:crypto';

async function requirePublicCp4(request) {
  const response=await request.get('/api/meta');
  test.skip(!response.ok()||(await response.json()).dashboard_mode!=='public_cp4','Memerlukan container fixture CP4 publik');
}

async function open(page,name) {
  await page.getByRole('navigation').getByRole('button',{name,exact:true}).click();
  await expect(page.getByRole('heading',{name,level:1})).toBeVisible();
}

test('public CP4 displays approved-shape fixture, safe charts and the four synthetic H+7 values',async({page,request})=>{
  await requirePublicCp4(request);
  const calls=[];
  page.on('request',request=>calls.push(new URL(request.url()).pathname));
  await page.goto('/');
  await expect(page.getByText('Catatan hasil preprocessing',{exact:true})).toBeVisible({timeout:20000});
  await expect(page.getByText('Catatan harian valid',{exact:true})).toHaveCount(0);
  await expect(page.getByText('Fixture agregat sintetis · bukan hasil penelitian')).toBeVisible();
  await open(page,'Data Partisipan');
  await expect(page.getByRole('heading',{name:'Cakupan kohort'})).toBeVisible();
  await expect(page.getByLabel('ID responden')).toHaveCount(0);
  await expect(page.getByLabel('Kode histori responden')).toHaveCount(0);
  await open(page,'Analisis Faktor Risiko');
  await expect(page.getByRole('heading',{name:'Peta korelasi faktor numerik'})).toBeVisible();
  await open(page,'Tren Tekanan Darah');
  await page.getByLabel('Sesi yang ditampilkan').selectOption('Malam');
  await expect(page.getByRole('heading',{name:'Tren Tekanan Darah Pagi'})).toHaveCount(0);
  await expect(page.getByRole('heading',{name:'Tren Tekanan Darah Malam'})).toBeVisible();
  await open(page,'Prediksi Tekanan Darah');
  await expect(page.getByText('Ilustrasi sintetis dengan keluaran yang sudah disiapkan.')).toBeVisible();
  await page.getByRole('button',{name:'Lihat ilustrasi H+7'}).click();
  await expect(page.locator('.h7-values .prediction-number')).toHaveCount(4);
  await expect(page.locator('.h7-values')).toContainText('124');
  await open(page,'Evaluasi Model');
  await expect(page.getByText('Fixture evaluasi sintetis.')).toBeVisible();
  await expect(page.getByRole('cell',{name:'Mean3',exact:true}).last()).toBeVisible();
  await open(page,'Laporan & Ringkasan');
  await expect(page.getByRole('heading',{name:'Ringkasan tekanan darah pada cakupan rilis'})).toBeVisible();
  await open(page,'Kelola Data');
  await expect(page.getByLabel('Token admin',{exact:true})).toBeVisible();
  expect(calls).not.toContain('/api/analytics');
  expect(calls).not.toContain('/api/model/comparison');
  expect(calls).not.toContain('/api/model/predict-h7');
});

test('public CP4 preserves admin login and logout even while an aggregate release is unavailable',async({page,request})=>{
  await requirePublicCp4(request);
  const admin=process.env.TOBA_BROWSER_ADMIN_TOKEN,viewer=process.env.TOBA_BROWSER_VIEWER_TOKEN;
  expect(admin&&viewer,'Set fixture admin dan viewer token').toBeTruthy();
  await page.route('**/api/public/v1/eda',route=>route.fulfill({
    json:{contract_version:'cp4-public-v1',available:false,reason_code:'RELEASE_UNAVAILABLE'},
  }));
  await page.goto('/');
  await expect(page.getByText('Rilis agregat publik CP4 belum tersedia.')).toBeVisible();
  await expect(page.getByText('Catatan harian valid',{exact:true})).toHaveCount(0);
  await open(page,'Kelola Data');
  async function submit(token){
    await page.getByLabel('Token admin',{exact:true}).fill(token);
    const check=page.waitForResponse(response=>response.url().endsWith('/api/admin/session'));
    await page.getByRole('button',{name:'Masuk admin',exact:true}).click();
    return (await check).status();
  }
  expect(await submit(randomUUID())).toBe(401);
  await expect(page.getByRole('alert')).toHaveText('Token admin tidak valid.');
  expect(await submit(viewer)).toBe(403);
  await expect(page.getByRole('alert')).toHaveText('Token ini tidak memiliki izin admin.');
  expect(await page.evaluate(()=>Boolean(sessionStorage.getItem('toba_access_token')))).toBe(false);
  expect(await submit(admin)).toBe(200);
  await expect(page.getByRole('heading',{name:'Unduh hasil filter'})).toBeVisible();
  const download=page.waitForEvent('download');
  await page.getByRole('button',{name:'Sesi tensi',exact:true}).click();
  expect(await (await download).failure()).toBeNull();
  await page.getByRole('button',{name:'Keluar admin'}).click();
  await expect(page.getByLabel('Token admin',{exact:true})).toBeVisible();
  expect(await page.evaluate(()=>Boolean(sessionStorage.getItem('toba_access_token')))).toBe(false);
  await open(page,'Dashboard');
  await expect(page.getByText('Rilis agregat publik CP4 belum tersedia.')).toBeVisible();
});
