import React,{useEffect,useRef,useState} from 'react';
import {BookOpen,Target} from 'lucide-react';
import {Card,Notice,Loading,MiniTable} from '../Common';
import {Explainer} from '../page-shared/Analysis';
import {H7PredictionCharts} from '../prediction/PredictionCharts';
import {api,fmt,whole,dateID,timeWIB,colorFor} from '../../lib/api';
import {TARGETS,labelOf,reasonText,validateH7} from './contracts';
import {sortId} from './RiskCharts';

function H7Values({result,illustration=false}){
 return <Card title={(illustration?'Keluaran ilustrasi · ':'Hasil prediksi · ')+dateID(result.target_date)}>
  <div aria-live="polite" className="prediction-result h7-result">
   <span>{illustration?'Empat nilai ilustrasi pada ':'Empat nilai prediksi pada '}{dateID(result.target_date)}</span>
   <div className="h7-values">{TARGETS.map(field=><div key={field}><span>{labelOf(field)}</span><strong className="prediction-number">{fmt(result.prediction[field],2)} <small>mmHg</small></strong></div>)}</div>
   {!illustration&&<>
    <div className="h7-categories">{['Pagi','Malam'].map(session=>{const category=result.category?.[session];return <div key={session}><b>{session}</b><span className="h7-category" style={{borderColor:colorFor(category?.label),color:colorFor(category?.label)}}>{category?.label||'Kategori belum tersedia'}</span>{category?.isolated_systolic===true&&<small>Penanda sistolik terisolasi</small>}{category?.low_value===true&&<small>Penanda nilai rendah</small>}</div>})}</div>
    <small>Kategori mengikuti referensi backend sebelum pembulatan. Usia di bawah 18 tahun atau usia belum tersedia tidak diberi kategori dewasa.</small>
   </>}
  </div>
 </Card>;
}

export function H7PublicDemo({demo}){
 const [show,setShow]=useState(false);
 return <>
  <Notice tone="warning"><strong>Ilustrasi sintetis dengan keluaran yang sudah disiapkan.</strong> Contoh ini tidak menjalankan model penelitian dan tidak memakai riwayat responden. Hasil tidak digunakan untuk diagnosis.</Notice>
  <Card title="Riwayat kasus fiktif" icon={Target}>
   <MiniTable rows={demo.history_daily.map(row=>({...row,date:dateID(row.date)}))} columns={[['date','Tanggal'],...TARGETS.map(field=>[field,labelOf(field)+' (mmHg)'])]}/>
   <p>D−2, D−1 dan D menghasilkan satu titik ilustrasi pada {dateID(demo.target_date)} (D+7).</p>
   <button type="button" className="button primary" onClick={()=>setShow(value=>!value)}>{show?'Sembunyikan ilustrasi H+7':'Lihat ilustrasi H+7'}</button>
  </Card>
  {show&&<><H7Values result={demo} illustration/><H7PredictionCharts result={demo} illustration/></>}
 </>;
}

export default function H7Prediction({meta,model,modelLoading,contextVersion}){
 const [rid,setRid]=useState(''),[origin,setOrigin]=useState(''),[result,setResult]=useState(null),[error,setError]=useState(null),[loading,setLoading]=useState(false);
 const request=useRef(null),sequence=useRef(0),previousContext=useRef(null);
 const choices=meta?.capabilities?.respondent_detail===true?[...(meta?.respondent_ids||[])].sort(sortId):[];
 const ids=JSON.stringify(choices);
 const eligibility=meta?.capabilities?.respondent_detail===true?meta?.prediction_eligibility:null;
 const eligibleIds=Array.isArray(eligibility?.eligible_ids)?eligibility.eligible_ids.filter(id=>choices.includes(id)):[];
 const eligibleKey=JSON.stringify(eligibleIds);
 const latestOrigin=!origin||origin===eligibility?.origin_date;
 const checks=Array.isArray(eligibility?.respondent_checks)?eligibility.respondent_checks:[];
 const selectedCheck=checks.find(check=>check.respondent_id===rid);
 const selectedEligible=eligibility&&rid&&latestOrigin?eligibleIds.includes(rid):null;
 const context=JSON.stringify([meta?.source_kind,meta?.data_version,meta?.notebook_run_id,meta?.capabilities,model?.run_id,model?.available,contextVersion,eligibility?.origin_date,eligibility?.cutoff,eligibility?.target_date,eligibleKey]);
 function clear(){sequence.current++;request.current?.abort();setResult(null);setError(null);setLoading(false)}
 useEffect(()=>{
  const options=JSON.parse(ids),eligible=JSON.parse(eligibleKey);
  const contextChanged=previousContext.current!==context;previousContext.current=context;
  const preferred=eligible.find(id=>options.includes(id))||options[0]||'';
  // Default only for a new source/model context or an unset/removed selection.
  // A manual ineligible choice stays selected so the API can explain its reason.
  setRid(current=>contextChanged||!current||!options.includes(current)?preferred:current);
  setOrigin('');clear();
 },[ids,context,eligibleKey]);
 useEffect(()=>()=>{sequence.current++;request.current?.abort()},[]);
 async function submit(event){
  event.preventDefault();if(!rid)return;
  request.current?.abort();const controller=new AbortController(),serial=++sequence.current;request.current=controller;
  setError(null);setResult(null);setLoading(true);
  try{
   const response=await api('/model/predict-h7?respondent_id='+encodeURIComponent(rid)+(origin?'&origin_date='+encodeURIComponent(origin):''),{signal:controller.signal});
   if(serial!==sequence.current)return;
   setResult(validateH7(response,{rid,origin,meta,model}));
  }catch(err){if(serial===sequence.current&&err.name!=='AbortError')setError(err)}
  finally{if(serial===sequence.current)setLoading(false)}
 }
 const enabled=meta?.capabilities?.respondent_detail===true&&meta?.capabilities?.prediction_h7===true&&model?.available===true;
 const unavailable=meta?.reason_codes?.prediction_h7||model?.reason_codes?.[0];
 return <>
  <Notice><strong>H+7 berarti tekanan darah pada hari ketujuh setelah tanggal pengamatan terakhir (D).</strong> Model membaca histori tiga hari berturut-turut (D−2, D−1, D), lalu memperkirakan empat nilai: sistolik dan diastolik pagi serta malam di D+7. Ini bukan prediksi untuk setiap hari H+1 hingga H+7 dan bukan diagnosis.</Notice>
  {modelLoading?<Loading/>:!enabled&&<Notice tone="warning">{model?.message||reasonText(unavailable||'MODEL_UNAVAILABLE')}</Notice>}
  <div className="page-grid two h7-guide-grid">
   <Card title="Pilih riwayat pengamatan" icon={Target}>
    {eligibility&&<Notice><strong>Kelayakan origin terbaru: {whole(eligibility.eligible_count)} / {whole(eligibility.total_respondents)} responden.</strong><p>Pengamatan terakhir (D): {dateID(eligibility.origin_date)} · Hari ke-7: {dateID(eligibility.target_date)}.</p><p>{eligibleIds.length?'ID yang layak dipilih otomatis saat membuka konteks baru. Anda tetap dapat memilih ID lain untuk melihat alasan pemeriksaannya.':'Belum ada ID layak pada origin ini. Pilih ID untuk memeriksa alasan kelayakannya.'}</p>{Number(eligibility.reason_counts?.TIMESTAMP_CONFLICT)>0&&<p>{whole(eligibility.reason_counts.TIMESTAMP_CONFLICT)} responden memiliki konflik timestamp pada histori yang perlu ditinjau sebelum prediksi.</p>}</Notice>}
    <form className="predict-form" onSubmit={submit}>
     <label className="field"><span>ID responden terotorisasi</span><select aria-label="ID prediksi model" value={rid} disabled={!meta?.capabilities?.respondent_detail} onChange={event=>{clear();setRid(event.target.value);setOrigin('')}}>{!rid&&<option value="">Belum tersedia</option>}{choices.map(id=><option key={id} value={id}>{id}{eligibility?(eligibleIds.includes(id)?' · Layak H+7':' · Belum layak H+7'):''}</option>)}</select></label>
     <label className="field"><span>Tanggal acuan D (opsional)</span><input type="date" aria-label="Tanggal origin prediksi" min={meta?.min_date} max={meta?.max_date} value={origin} onChange={event=>{clear();setOrigin(event.target.value)}}/></label>
     <p className="muted">Kosongkan tanggal untuk memakai acuan yang didukung model saat ini. Batas ketersediaan data adalah D+1 pukul 00.00 WIB. Filter analitik tidak mengubah input prediksi.</p>
     {selectedEligible!==null&&<div className={'h7-status '+(selectedEligible?'ready':'review')} role="status"><strong>{rid} · {selectedEligible?'Layak H+7 — siap diprediksi':'Belum layak H+7 — perlu pemeriksaan'}</strong>{selectedEligible?<p>Histori tiga hari, kelengkapan tekanan darah, waktu pengiriman dan kecocokan model memenuhi syarat.</p>:<><p>Catatan tetap dapat digunakan untuk analisis deskriptif; belum memenuhi syarat input model.</p>{selectedCheck?.reason_codes?.length>0&&<ul>{selectedCheck.reason_codes.map(code=><li key={code}>{reasonText(code)}</li>)}</ul>}{selectedCheck?.history_issues?.length>0&&<ul>{selectedCheck.history_issues.map(issue=><li key={issue.date}><b>{dateID(issue.date)}</b>: {issue.reason_codes.map(reasonText).join(' ')}{issue.submitted_at&&<div>Form dikirim {timeWIB(issue.submitted_at)} · sesi pagi {issue.morning_time||'–'} · sesi malam {issue.evening_time||'–'} WIB. Cocokkan dengan bukti sumber sebelum memperbaiki.</div>}</li>)}</ul>}</>}</div>}
     {origin&&eligibility&&!latestOrigin&&<Notice tone="warning">Status kelayakan di daftar hanya untuk {dateID(eligibility.origin_date)}. Model saat ini mendukung tanggal acuan tersebut; tanggal lain belum diverifikasi.</Notice>}
     <button type="submit" className="button primary" disabled={!enabled||!rid||loading||modelLoading}>{loading?'Menghitung...':'Hitung prediksi H+7'}</button>
    </form>
    {error&&<Notice tone="error"><strong>Prediksi belum dapat ditampilkan.</strong> {error.message}{error.reasonCodes?.length>0&&<ul>{error.reasonCodes.map(code=><li key={code}>{reasonText(code)}</li>)}</ul>}</Notice>}
   </Card>
   <Card title="Cara membaca hasil H+7" icon={BookOpen}>
    <div className="guide-steps"><div><b>1</b><span>Layak H+7 berarti tiga tanggal histori berturut-turut, empat rerata BP lengkap dan valid, waktu pengiriman masuk akal serta tersedia sebelum batas data.</span></div><div><b>2</b><span>Belum layak bukan berarti semua datanya salah. Analisis EDA tetap dapat menggunakan pengukuran yang relevan; model membutuhkan syarat tambahan dan batch yang cocok.</span></div><div><b>3</b><span>Tanggal target = D + 7 hari kalender. Grafik memisahkan pengamatan dari satu titik prediksi, tidak mengarang nilai H+1 sampai H+6.</span></div></div>
    <dl className="model-meta"><dt>Model operasional</dt><dd>{result?.model_name||model?.best_overall_validation||'Belum tersedia'}</dd><dt>Versi model</dt><dd>{result?.model_run_id||model?.run_id||'Belum tersedia'}</dd><dt>Batch sumber</dt><dd>{result?.source_run_id||meta?.notebook_run_id||'Belum tersedia'}</dd><dt>Origin D</dt><dd>{dateID(result?.origin_date||eligibility?.origin_date)}</dd><dt>Cutoff data</dt><dd>{timeWIB(result?.cutoff||eligibility?.cutoff)}</dd><dt>Target D+7</dt><dd>{dateID(result?.target_date||eligibility?.target_date)}</dd><dt>Cutoff refit forecast</dt><dd>{timeWIB(model?.forecast_cutoff)}</dd></dl>
    <Explainer>Evaluasi retrospektif dan model operasional hasil refit menggunakan cutoff yang berbeda. Prediksi tidak selalu tersedia untuk semua responden, dan tidak memiliki interval ketidakpastian bila artefak tidak menyediakannya.</Explainer>
   </Card>
  </div>
  {checks.length>0&&<Card title="Pemeriksaan seluruh responden (tanggal acuan terbaru)" className="h7-checks"><p className="sample-note">Semua responden dapat diperiksa di sini. Daftar ini bukan hasil prediksi.</p><details className="risk-details"><summary>Lihat status dan tanggal bermasalah untuk seluruh responden ({whole(checks.length)})</summary><MiniTable rows={[...checks].sort((a,b)=>sortId(a.respondent_id,b.respondent_id)).map(check=>({id:check.respondent_id,status:check.eligible?'Layak H+7':'Belum layak H+7',reason:check.eligible?'Memenuhi syarat':check.reason_codes?.map(reasonText).join(' '),dates:check.history_issues?.map(item=>dateID(item.date)).join(', ')||'–'}))} columns={[["id","Responden"],["status","Status"],["reason","Alasan"],["dates","Tanggal perlu ditinjau"]]} pageSize={20}/></details><Explainer>Perbaiki waktu pada sumber hanya setelah konfirmasi dengan catatan asli. Setelah itu, jalankan preprocessing dan modeling ulang lalu impor batch baru. Jangan sekadar menghapus flag.</Explainer></Card>}
  {result&&<H7Values result={result}/>}
  {result&&<>
   <H7PredictionCharts result={result}/>
   <Card title="Perubahan yang diprediksi dan pengamatan target">
    <MiniTable rows={TARGETS.map(field=>({target:labelOf(field),origin:fmt(result.last_observed?.[field],2),forecast:fmt(result.prediction[field],2),change:fmt(result.predicted_change_from_origin?.[field],2),observed:fmt(result.actual_at_target?.[field],2),error:result.actual_at_target?fmt(result.actual_error?.[field],2):'–'}))} columns={[["target","Target"],["origin","Pengamatan D (mmHg)"],["forecast","Prediksi D+7 (mmHg)"],["change","Perubahan prediksi − D (mmHg)"],["observed","Pengamatan D+7 (mmHg)"],["error","Error prediksi − pengamatan D+7 (mmHg)"]]}/>
    <Explainer>{result.actual_at_target?'Pengamatan D+7 tersedia. Kolom error hanya menggunakan target yang benar-benar terukur.':result.actual_at_target_status==='invalid_or_unavailable'?'Pengamatan D+7 belum lolos kelengkapan atau validasi. Error aktual belum dapat dihitung.':'Pengamatan aktual D+7 belum tersedia. Selisih terhadap D adalah perubahan yang diprediksi, bukan error aktual.'}</Explainer>
   </Card>
  </>}
 </>;
}
