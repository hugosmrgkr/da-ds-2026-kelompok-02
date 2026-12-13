// Presentation contract only. Eligibility, categories and statistics come from the API.
export const TARGETS=['morning_sbp_avg','morning_dbp_avg','evening_sbp_avg','evening_dbp_avg'];
export const TARGET_LABELS={morning_sbp_avg:'SBP pagi',morning_dbp_avg:'DBP pagi',evening_sbp_avg:'SBP malam',evening_dbp_avg:'DBP malam',daily_sbp:'SBP harian',daily_dbp:'DBP harian',delta_sbp:'Selisih SBP malam − pagi',delta_dbp:'Selisih DBP malam − pagi',sleep_minutes:'Tidur',light_minutes:'Aktivitas ringan',moderate_minutes:'Aktivitas sedang',heavy_minutes:'Aktivitas berat',activity_total_minutes:'Total aktivitas',caffeine_total_ml:'Volume minuman berkafein',smoke_count_eda:'Frekuensi merokok',salty_food:'Makanan asin',fruit:'Buah',vegetable:'Sayur',smoked_eda:'Merokok',medication:'Minum obat',age:'Usia'};
export const REASONS={MODEL_UNAVAILABLE:'Release model H+7 belum tersedia. Pengelola perlu memasang artefak modeling yang cocok dengan batch aktif.',PROVENANCE_UNAVAILABLE:'Identitas batch preprocessing belum tersedia. Jalankan impor hasil notebook yang tervalidasi.',INVALID_SNAPSHOT:'Snapshot data belum memenuhi kontrak hasil preprocessing.',BATCH_MISMATCH:'Batch data dan release model berbeda. Gunakan release dari batch yang sama.',HISTORY_GAP:'Tiga hari histori berturut-turut (D−2, D−1, D) belum lengkap.',TIMESTAMP_CONFLICT:'Waktu pengisian form dan pengukuran bertentangan. Periksa tanggal dan jam sumber sebelum memakai histori untuk model.',LATE_SUBMISSION:'Data histori dikirim setelah cutoff prediksi.',INVALID_HISTORY_BP:'Pembacaan BP pada histori belum memenuhi validasi.',UNKNOWN_TO_MODEL:'Responden belum termasuk cakupan model.',UNKNOWN_RESPONDENT:'Responden tidak ditemukan pada batch aktif.',ORIGIN_BEFORE_MODEL_CUTOFF:'Origin mendahului cutoff pelatihan model operasional.',ORIGIN_NOT_VERIFIED:'Origin belum didukung release model ini.',SOURCE_NOT_ACTUAL:'Prediksi H+7 ini memerlukan snapshot hasil preprocessing aktual.',INVALID_MODEL_OUTPUT:'Keluaran model gagal pemeriksaan validitas.',MODEL_PREDICTION_FAILED:'Model belum dapat menghasilkan prediksi.',INVALID_INPUT:'Parameter belum valid.',SERVICE_UNAVAILABLE:'Layanan belum tersedia.'};
export const reasonText=code=>REASONS[code]||'Data atau model belum tersedia untuk permintaan ini.';
export const isActual=data=>data?.source_kind==='actual'||data?.contract_version==='cp4-eda-v1';
export const edaOf=data=>data?.notebook_eda||data;
export const labelOf=field=>TARGET_LABELS[field]||field||'–';
export function historyH7(result){
 if(!result?.origin_date||!Array.isArray(result.history_daily))return [];
 const origin=Date.parse(result.origin_date+'T00:00:00Z');
 if(!Number.isFinite(origin))return [];
 const start=new Date(origin-2*86400000).toISOString().slice(0,10);
 const rows=result.history_daily.filter(row=>/^\d{4}-\d{2}-\d{2}$/.test(row.date||'')&&row.date>=start&&row.date<=result.origin_date);
 if(new Set(rows.map(row=>row.date)).size!==rows.length)return [];
 return [...rows].sort((a,b)=>a.date.localeCompare(b.date));
}
export function validateH7(response,{rid,origin,meta,model}){
 if(response?.available!==true||response?.eligible!==true)throw new Error(reasonText(response?.reason_codes?.[0]));
 if(response.contract_version!=='cp4-h7-v1'||response.source_kind!=='actual'||response.respondent_id!==rid||
  (origin&&response.origin_date!==origin)||(model?.run_id&&response.model_run_id!==model.run_id)||
  (meta?.data_version&&response.data_version!==meta.data_version)||(meta?.notebook_run_id&&response.source_run_id!==meta.notebook_run_id))throw new Error('Konteks ID, data atau model berubah. Muat ulang data sebelum mencoba lagi.');
 const d=Date.parse(response.origin_date+'T00:00:00Z'),target=Date.parse(response.target_date+'T00:00:00Z');
 if(!Number.isFinite(d)||target-d!==7*86400000||response.horizon_days!==7||response.history_days!==3||response.unit!=='mmHg'||Date.parse(response.cutoff)!==Date.parse(response.origin_date+'T00:00:00+07:00')+86400000)throw new Error('Tanggal atau kontrak prediksi H+7 tidak valid.');
 if(!TARGETS.every(field=>Number.isFinite(response.prediction?.[field])&&response.prediction[field]>0)||response.prediction.morning_sbp_avg<=response.prediction.morning_dbp_avg||response.prediction.evening_sbp_avg<=response.prediction.evening_dbp_avg)throw new Error('Respons prediksi tidak berisi empat nilai yang valid.');
 return response;
}
