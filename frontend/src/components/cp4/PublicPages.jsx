import React,{useEffect,useState} from 'react';
import {Card,Loading,MiniTable,Notice,PlotlyChart} from '../Common';
import {api,dateID,fmt,queryString} from '../../lib/api';
import KelolaData from '../../pages/KelolaData';
import {NotebookDashboard,NotebookKPIs,NotebookTrend} from './NotebookPages';
import {CorrelationHeatmap} from './RiskCharts';
import {H7PublicDemo} from './H7Prediction';
import H7Evaluation from './H7Evaluation';
import {TARGETS,labelOf} from './contracts';

const CONTRACT='cp4-public-v1';
const releaseMessages={
  RELEASE_UNAVAILABLE:'Rilis agregat publik CP4 belum tersedia.',
  RELEASE_INVALID:'Paket publik CP4 gagal diverifikasi. Hubungi pengelola.',
  SECTION_UNAVAILABLE:'Bagian ini belum tersedia pada rilis publik CP4.',
};

function Overview({release,children}){
  const fixture=release.source_kind==='synthetic_fixture';
  const candidate=release.source_kind==='review_candidate';
  const label=candidate?'Kandidat agregat privat · menunggu persetujuan publikasi':fixture?'Fixture agregat sintetis · bukan hasil penelitian':'Agregat penelitian yang disetujui';
  return <>
    <Notice tone={fixture||candidate?'warning':'info'}>
      <strong>{label}</strong>
      <p>Rilis {release.release_id} · {dateID(release.period?.start)} – {dateID(release.period?.end)} · {release.denominator}.</p>
    </Notice>
    {children}
  </>;
}

function PublicTrends({data,distributions,paired}){
  const [session,setSession]=useState('');
  const rolling=['daily_sbp','daily_dbp'].filter(field=>data.daily_trend.some(row=>Number.isFinite(row[field+'_rolling7'])));
  return <>
    {data.daily_trend.length>0?<>
    <div className="filter-strip">
      <label className="field"><span>Sesi yang ditampilkan</span>
        <select value={session} onChange={event=>setSession(event.target.value)}>
          <option value="">Pagi dan malam</option><option>Pagi</option><option>Malam</option>
        </select>
      </label>
    </div>
    <NotebookTrend data={data} sessionView={session}/>
    </>:<Notice>Rangkaian tanggal tidak tersedia dalam rilis ini.</Notice>}
    {rolling.length>0&&<Card title="Moving average 7 hari">
      <PlotlyChart data={rolling.map(field=>({
        type:'scatter',mode:'lines+markers',name:labelOf(field),x:data.daily_trend.map(row=>row.date),
        y:data.daily_trend.map(row=>row[field+'_rolling7']),connectgaps:false,
      }))} layout={{xaxis:{title:'Tanggal',type:'date'},yaxis:{title:'Tekanan darah (mmHg)'}}}/>
    </Card>}
    {distributions.length>0&&<Card title="Distribusi tekanan darah kohort">
      <PlotlyChart data={[['q1','Kuartil 1'],['median','Median'],['q3','Kuartil 3']].map(([key,name])=>({
        type:'scatter',mode:'markers',name,x:distributions.map(row=>labelOf(row.variabel)),y:distributions.map(row=>row[key]),
      }))} layout={{yaxis:{title:'Tekanan darah (mmHg)'}}}/>
      <MiniTable rows={distributions.map(row=>({
        ...row,variabel:labelOf(row.variabel),std:fmt(row.std,2),mean:fmt(row.mean,2),
        q1:fmt(row.q1,2),median:fmt(row.median,2),q3:fmt(row.q3,2),
      }))} columns={[['variabel','Ukuran'],['n_responden','Responden'],['n_catatan','Catatan valid'],['mean','Rerata (mmHg)'],['std','SD (mmHg)'],['q1','Q1'],['median','Median'],['q3','Q3']]}/>
    </Card>}
    {paired.length>0&&<Card title="Perbandingan pagi dan malam berpasangan">
      <MiniTable rows={paired.map(row=>({...row,mean_pagi:fmt(row.mean_pagi,2),mean_malam:fmt(row.mean_malam,2),
        mean_selisih_harian:fmt(row.mean_selisih_harian,2),mean_selisih_bobot_setara_responden:fmt(row.mean_selisih_bobot_setara_responden,2),
      }))} columns={[['ukuran','Ukuran'],['n_responden','Responden'],['n_pasangan_hari','Pasangan harian'],['mean_pagi','Pagi (mmHg)'],['mean_malam','Malam (mmHg)'],['mean_selisih_harian','Malam − pagi (mmHg)'],['mean_selisih_bobot_setara_responden','Selisih bobot setara responden (mmHg)']]}/>
    </Card>}
  </>;
}

function PublicEDA({page,release,go}){
  const {summary,daily_trend,correlations,distributions=[],session_comparison=[]}=release.eda;
  const counts=Object.fromEntries([...TARGETS,'daily_sbp','daily_dbp'].map(field=>[field,summary.n_complete_bp_records]));
  const data={
    available:true,
    summary:{...summary,...Object.fromEntries([...TARGETS,'daily_sbp','daily_dbp'].map(field=>['mean_'+field,summary[field]])),n_catatan_per_variabel:counts},
    daily_trend:daily_trend.map(row=>({...row,n_catatan_per_variabel:Object.fromEntries(TARGETS.map(field=>[field,row.n_catatan]))})),
  };
  let content;
  switch(page){
    case 'Dashboard':
      content=<NotebookDashboard publicView data={data} go={go}/>;
      break;
    case 'Data Partisipan':
      content=<Card title="Cakupan kohort"><NotebookKPIs summary={data.summary} publicView/></Card>;
      break;
    case 'Analisis Faktor Risiko':
      content=correlations.length?<CorrelationHeatmap rows={correlations}/>:<Notice>Korelasi belum tersedia dalam rilis ini.</Notice>;
      break;
    case 'Tren Tekanan Darah':
      content=<PublicTrends data={data} distributions={distributions} paired={session_comparison}/>;
      break;
    case 'Laporan & Ringkasan':
      content=<>
        <NotebookKPIs summary={data.summary} publicView/>
        <Card title="Ringkasan tekanan darah pada cakupan rilis">
          <MiniTable rows={[...TARGETS,'daily_sbp','daily_dbp'].map(field=>({
            target:labelOf(field),mean:fmt(summary[field],2),n:counts[field],
          }))} columns={[['target','Ukuran'],['mean','Rata-rata (mmHg)'],['n','Catatan valid']]}/>
          <p>Pengukuran berulang menambah jumlah catatan dalam kohort. Ringkasan ini bersifat deskriptif.</p>
        </Card>
      </>;
      break;
  }
  return <Overview release={release}>{content}</Overview>;
}

export function PublicPages({page,revision,go}){
  const section=page==='Prediksi Tekanan Darah'?'demo-h7':page==='Evaluasi Model'?'evaluation-h7':'eda';
  const key=section+':'+revision;
  const [response,setResponse]=useState(null);
  useEffect(()=>{
    const controller=new AbortController();
    api('/public/v1/'+section,{signal:controller.signal},{token:'',notifyUnauthorized:false}).then(payload=>{
      if(payload.contract_version!==CONTRACT)throw new Error('Kontrak publik CP4 belum cocok.');
      if(!controller.signal.aborted)setResponse({key,payload});
    }).catch(error=>{
      if(!controller.signal.aborted)setResponse({key,error:error.message});
    });
    return ()=>controller.abort();
  },[key,section]);
  if(response?.key!==key)return <Loading/>;
  if(response.error)return <Notice tone="error">{response.error}</Notice>;
  const release=response.payload;
  if(!release.available)return <Notice tone="warning">{releaseMessages[release.reason_code]||'Rilis CP4 belum dapat ditampilkan.'}</Notice>;
  if(section==='demo-h7')return <H7PublicDemo demo={release}/>;
  if(section==='evaluation-h7'){
    const comparison={...release.evaluation,source_run_id:release.provenance,source_kind:release.source_kind,available:true};
    return <Overview release={release}><H7Evaluation comparison={comparison} publicView/></Overview>;
  }
  return <PublicEDA page={page} release={release} go={go}/>;
}

export function PublicManagement({meta,filters,reload}){
  const [data,setData]=useState(null);
  const [error,setError]=useState('');
  const query=queryString(filters);
  useEffect(()=>{
    const controller=new AbortController();
    setData(null);setError('');
    api('/analytics'+query,{signal:controller.signal}).then(result=>{
      if(!controller.signal.aborted)setData(result);
    }).catch(failure=>{
      if(!controller.signal.aborted)setError(failure.message);
    });
    return ()=>controller.abort();
  },[query,meta.data_version]);
  return <>
    <Notice>Kelola Data menggunakan fixture operasional sintetis di warehouse hosting. Paket agregat yang disetujui diterbitkan melalui proses rilis.</Notice>
    {error&&<Notice tone="error">{error}</Notice>}
    <KelolaData meta={meta} data={data} filters={filters} reload={reload}/>
  </>;
}
