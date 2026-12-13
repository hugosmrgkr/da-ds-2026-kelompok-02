import React,{useState} from 'react';
import {Card,MiniTable,PlotlyChart} from '../Common';
import {Explainer} from '../page-shared/Analysis';
import {fmt,whole} from '../../lib/api';
import {labelOf} from './contracts';

const measures=['daily_sbp','daily_dbp'];
const colors=['#287bc4','#163c64'];
const labels={daily_sbp:'SBP',daily_dbp:'DBP'};
const short={ 'Tidak perokok':'Tidak pernah lapor Ya', 'Merokok hari ini':'Hari merokok', 'Tidak merokok hari ini':'Hari tidak merokok', 'Tanpa laporan penggunaan obat':'Tanpa riwayat obat', 'Riwayat penggunaan, Ya hari ini':'Riwayat · minum hari ini','Riwayat penggunaan, Tidak hari ini':'Riwayat · tidak minum', 'Tidak pernah melaporkan minum obat':'Tidak pernah lapor Ya','Minum obat hari ini (Ya)':'Hari minum obat','Pernah Ya, hari ini Tidak':'Hari tidak minum obat'};
export const sortId=(a,b)=>a.localeCompare(b,'id',{numeric:true,sensitivity:'base'});
export function RiskHeading({title,description}) {return <div className="risk-section-heading"><h2>{title}</h2><p>{description}</p></div>}
function Details({rows,columns,label='Lihat angka dan ukuran sampel'}){return <details className="risk-details"><summary>{label}</summary><MiniTable rows={rows} columns={columns} pageSize={10}/></details>}
export function RiskBars({title,rows=[],note,weight='mean_per_responden',showWeight=true,detailRows,unitLabel,action}){
 const mapped=rows.map(row=>({...row,display:short[row.kategori]||row.kategori}));
 const tableRows=(detailRows||rows).map(row=>({category:row.kategori,n:whole(row.n_catatan),people:whole(row.n_responden),sbpN:whole(row.n_catatan_per_outcome?.daily_sbp),dbpN:whole(row.n_catatan_per_outcome?.daily_dbp),sbp:fmt(row[weight]?.daily_sbp,2),dbp:fmt(row[weight]?.daily_dbp,2)}));
 return <Card title={title} className="risk-card" action={action}><p className="sample-note">{showWeight?(weight==='mean_per_responden'?'Rerata tiap responden, lalu rerata kelompok':'Rerata berbobot catatan'):'Rerata tiap responden, lalu rerata kelompok'}{unitLabel?' · '+unitLabel:''}</p><div className="risk-plot"><PlotlyChart height={300} data={measures.map((field,i)=>({type:'bar',orientation:'h',name:labels[field],y:mapped.map(row=>row.display),x:mapped.map(row=>row.available!==false?row[weight]?.[field]??null:null),marker:{color:colors[i]},customdata:mapped.map(row=>[row.kategori,row.n_responden_per_outcome?.[field]??row.n_responden,row.n_catatan_per_outcome?.[field]??null]),hovertemplate:'%{customdata[0]}<br>'+labels[field]+': %{x:.2f} mmHg<br>Responden dengan BP valid: %{customdata[1]}<br>Catatan BP lengkap: %{customdata[2]}<extra></extra>'}))} layout={{barmode:'group',bargap:.28,margin:{l:126,r:18,t:40,b:47},xaxis:{title:'Tekanan darah (mmHg)',rangemode:'tozero'},yaxis:{autorange:'reversed',tickfont:{size:11},categoryorder:'array',categoryarray:mapped.map(row=>row.display)},legend:{orientation:'h',y:1.13,x:0,xanchor:'left'}}}/></div><div className="risk-note"><Explainer>{note||'Rerata ini deskriptif; ukuran kelompok dan kelengkapan setiap target dapat berbeda.'}</Explainer></div><Details rows={tableRows} columns={[["category","Kelompok"],["people","Responden"],["n","Catatan"],["sbpN","SBP valid"],["dbpN","DBP valid"],["sbp","SBP (mmHg)"],["dbp","DBP (mmHg)"]]}/></Card>;
}
export function AgeBars({groups=[]}){
 const rows=groups.map(row=>({...row,kategori:row.kelompok_umur,mean_per_responden:{daily_sbp:row.mean_daily_sbp,daily_dbp:row.mean_daily_dbp}}));
 return <RiskBars title="Kelompok usia" rows={rows} note="Usia dikelompokkan per 10 tahun sesuai EDA. Setiap responden mempunyai bobot setara; kelompok dengan sedikit orang harus dibaca hati-hati."/>;
}
export function WithinChart({rows=[],onlySmoking=false}){
 const factors=onlySmoking?['kategori_merokok']:['salty_food','fruit','vegetable','smoked_eda','medication','jenis_hari'];
 const factorLabels={salty_food:'Makanan asin',fruit:'Buah',vegetable:'Sayur',smoked_eda:'Merokok',medication:'Minum obat',jenis_hari:'Akhir pekan',kategori_merokok:'Merokok vs tidak'};
 const relevant=rows.filter(row=>factors.includes(row.variabel)&&measures.includes(row.outcome));
 const label=onlySmoking?'Hari merokok vs hari tidak merokok — orang yang sama':'Perbedaan dalam responden yang sama';
 const find=(factor,field)=>relevant.find(row=>row.variabel===factor&&row.outcome===field);
 return <Card title={label} className="risk-card"><p className="sample-note">Selisih rerata (pembanding − referensi), mmHg</p><div className="risk-plot"><PlotlyChart height={300} data={measures.map((field,i)=>({type:'bar',orientation:'h',name:labels[field],y:factors.map(f=>factorLabels[f]),x:factors.map(f=>find(f,field)?.mean_selisih_dalam_responden??null),customdata:factors.map(f=>{const r=find(f,field);return [r?.compare,r?.reference,r?.n_responden_kedua_kategori]}),marker:{color:colors[i]},hovertemplate:'%{customdata[0]} − %{customdata[1]}<br>'+labels[field]+': %{x:.2f} mmHg<br>Responden dengan kedua kondisi: %{customdata[2]}<extra></extra>'}))} layout={{barmode:'group',margin:{l:126,r:24,t:40,b:49},xaxis:{title:'Selisih tekanan darah (mmHg)',zeroline:true,zerolinecolor:'#344e68',zerolinewidth:2},yaxis:{autorange:'reversed'},legend:{orientation:'h',y:1.14,x:0,xanchor:'left'}}}/></div><Explainer>Hanya orang yang memiliki kedua kondisi dihitung. Nilai positif berarti lebih tinggi pada kondisi pembanding; bukan bukti sebab-akibat. Nilai kosong berarti pasangan tidak tersedia.</Explainer><Details rows={relevant.map(row=>({...row,factor:factorLabels[row.variabel],outcome:labels[row.outcome],delta:fmt(row.mean_selisih_dalam_responden,2)}))} columns={[["factor","Faktor"],["outcome","Target"],["compare","Pembanding"],["reference","Referensi"],["n_responden_kedua_kategori","Responden berpasangan"],["delta","Selisih (mmHg)"]]}/></Card>;
}
export function ActivityIntensity({rows=[]}){
 const [intensity,setIntensity]=useState('light_minutes');
 return <RiskBars title="Aktivitas menurut intensitas" action={<select className="risk-intensity-select" aria-label="Intensitas aktivitas" value={intensity} onChange={e=>setIntensity(e.target.value)}>{['light_minutes','moderate_minutes','heavy_minutes'].map(field=><option key={field} value={field}>{labelOf(field)}</option>)}</select>} rows={rows.filter(row=>row.variabel===intensity)} unitLabel="menit" note="Durasi dilaporkan sendiri: 0, >0–30, >30–60, dan >60 menit. Masing-masing intensitas dianalisis terpisah."/>;
}
export function CorrelationHeatmap({rows=[]}){
 const [kind,setKind]=useState('pearson_dalam_responden');
 const fields=[...new Set(rows.map(row=>row.variabel))];
 const targets=['morning_sbp_avg','morning_dbp_avg','evening_sbp_avg','evening_dbp_avg',...measures];
 const find=(f,t)=>rows.find(row=>row.variabel===f&&row.outcome===t);
 return <Card title="Peta korelasi faktor numerik" className="risk-heatmap"><label className="field risk-select"><span>Metode korelasi</span><select value={kind} aria-label="Metode korelasi" onChange={e=>setKind(e.target.value)}><option value="pearson_dalam_responden">Pearson dalam responden</option><option value="pearson_antar_responden">Pearson antar-responden</option><option value="pearson_pooled">Pearson seluruh catatan</option><option value="spearman_pooled">Spearman seluruh catatan</option></select></label><PlotlyChart height={Math.max(315,fields.length*34+125)} data={[{type:'heatmap',x:targets.map(labelOf),y:fields.map(labelOf),z:fields.map(f=>targets.map(t=>find(f,t)?.[kind]??null)),customdata:fields.map(f=>targets.map(t=>[find(f,t)?.n_catatan_pasangan,find(f,t)?.n_responden])),zmin:-1,zmax:1,zmid:0,colorscale:[[0,'#1f5792'],[.5,'#f4f6f8'],[1,'#c15336']],hoverongaps:false,colorbar:{title:'r'},hovertemplate:'%{y} × %{x}<br>r=%{z:.3f}<br>Pasangan: %{customdata[0]}<br>Responden: %{customdata[1]}<extra></extra>'}]} layout={{margin:{l:155,r:45,t:12,b:65},xaxis:{tickangle:-20},yaxis:{autorange:'reversed'}}}/><Explainer>Koefisien berkisar −1 sampai +1. Sel kosong berarti variasi atau jumlah pasangan tidak cukup. Perbandingan dalam orang yang sama mengurangi perbedaan antarindividu, tetapi tidak membuktikan kausalitas.</Explainer><Details rows={rows.map(row=>({...row,variabel:labelOf(row.variabel),outcome:labelOf(row.outcome),coefficient:fmt(row[kind],3)}))} columns={[["variabel","Faktor"],["outcome","Target"],["n_catatan_pasangan","Pasangan"],["n_responden","Responden"],["coefficient","Koefisien"]]}/></Card>;
}

export function ContextChart({rows=[]}){
 const sessions=[...new Set(rows.map(row=>row.sesi))];
 const [sessionChoice,setSessionChoice]=useState('Pagi');
 const session=sessions.includes(sessionChoice)?sessionChoice:sessions[0];
 const options=[...new Set(rows.filter(row=>row.sesi===session).map(row=>row.kegiatan_30_menit))];
 const [activityChoice,setActivityChoice]=useState('Merokok');
 const activity=options.includes(activityChoice)?activityChoice:options[0];
 const prefix=session==='Malam'?'evening':'morning';
 const convert=(obj={})=>({daily_sbp:obj?.[prefix+'_sbp_avg'],daily_dbp:obj?.[prefix+'_dbp_avg']});
 const scoped=rows.filter(row=>row.sesi===session&&row.kegiatan_30_menit===activity).map(row=>({...row,mean_per_responden:convert(row.mean_per_responden),n_catatan_per_outcome:convert(row.n_catatan_per_outcome),n_responden_per_outcome:convert(row.n_responden_per_outcome)}));
 return <RiskBars title="Kegiatan 30 menit sebelum pengukuran" rows={scoped} unitLabel={session} action={<div className="context-controls"><select aria-label="Sesi konteks" value={session||''} onChange={e=>setSessionChoice(e.target.value)}>{sessions.map(item=><option key={item} value={item}>{item}</option>)}</select><select aria-label="Kegiatan sebelum pengukuran" value={activity||''} onChange={e=>setActivityChoice(e.target.value)}>{options.map(item=><option key={item} value={item}>{item.startsWith('Minum kopi')?'Minuman berkafein':item}</option>)}</select></div>} note="Bandingkan dilaporkan/tidak dilaporkan pada sesi terpilih. Nilai merupakan rerata sesi tersebut, bukan rerata harian. Jawaban yang kosong dikeluarkan."/>;
}
