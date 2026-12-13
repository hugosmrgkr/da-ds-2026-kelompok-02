import React, {useEffect, useState} from 'react';
import {Sidebar, Header, Footer, Notice, Loading, Empty, NAV} from './components/Common';
import FilterBar from './components/FilterBar';
import Dashboard from './pages/Dashboard';
import DataPartisipan from './pages/DataPartisipan';
import FaktorRisiko from './pages/AnalisisFaktorRisiko';
import Tren from './pages/TrenTekananDarah';
import Prediksi from './pages/PrediksiTekananDarah';
import Evaluasi from './pages/EvaluasiModel';
import Laporan from './pages/LaporanRingkasan';
import KelolaData from './pages/KelolaData';
import {api,getToken,queryString,setToken} from './lib/api';
import {reasonText} from './components/cp4/contracts';
import {PublicManagement,PublicPages} from './components/cp4/PublicPages';

const pages=NAV.map(item=>item[0]);
const getPage=()=>{try{const hash=decodeURIComponent(window.location.hash.slice(1));return pages.includes(hash)?hash:'Dashboard'}catch{return 'Dashboard'}};

export default function App(){
  const [page,setPage]=useState(getPage),[menu,setMenu]=useState(false);
  const [meta,setMeta]=useState(null),[data,setData]=useState(null),[filters,setFilters]=useState({});
  const [authRequired,setAuthRequired]=useState(false),[tokenInput,setTokenInput]=useState('');
  const [accessDenied,setAccessDenied]=useState(false);
  const [adminBusy,setAdminBusy]=useState(false),[adminError,setAdminError]=useState('');
  const [error,setError]=useState(''),[loading,setLoading]=useState(true),[revision,setRevision]=useState(0);
  const [model,setModel]=useState(null),[modelError,setModelError]=useState(''),[modelRevision,setModelRevision]=useState(0);
  const [modelLoading,setModelLoading]=useState(false);
  const [comparison,setComparison]=useState(null),[comparisonLoading,setComparisonLoading]=useState(false);
  const hybrid=meta?.access_mode==='public_demo';
  const isAdmin=meta?.access_role==='admin';
  const publicCp4=hybrid&&meta?.dashboard_mode==='public_cp4';
  const publicPage=publicCp4&&page!=='Kelola Data';
  const reviewPreview=publicCp4&&meta?.review_preview===true;
  const filterKey=JSON.stringify(filters);
  const invalidDates=filters.start_date&&filters.end_date&&filters.start_date>filters.end_date;
  const baselinePage=['Prediksi Tekanan Darah','Evaluasi Model'].includes(page);
  const independent=baselinePage||page==='Kelola Data';
  const reload=()=>setRevision(value=>value+1);
  const crossFilter=values=>setFilters(old=>({...old,...values,...('province' in values&&!('city' in values)?{city:''}:{})}));
  const go=name=>{setPage(name);window.location.hash=encodeURIComponent(name);window.scrollTo({top:0,behavior:'smooth'})};
  const context=JSON.stringify([meta?.source_kind,meta?.data_version,meta?.notebook_run_id,meta?.capabilities,meta?.warehouse_empty,meta?.access_restricted,publicCp4]);

  useEffect(()=>{
    const handler=()=>setPage(getPage());
    const unauthorized=()=>{
      setToken('');setAuthRequired(!hybrid);setMeta(null);setData(null);setModel(null);setComparison(null);
      if(hybrid)setRevision(value=>value+1);
    };
    window.addEventListener('hashchange',handler);window.addEventListener('toba-auth-required',unauthorized);
    return ()=>{window.removeEventListener('hashchange',handler);window.removeEventListener('toba-auth-required',unauthorized)};
  },[hybrid]);

  useEffect(()=>{
    const controller=new AbortController();let active=true;
    setLoading(true);setError('');setAccessDenied(false);setData(null);
    if(invalidDates){
      setError('Tanggal mulai harus sebelum atau sama dengan tanggal sampai. Perbaiki filter tanggal.');setLoading(false);
      return ()=>{active=false;controller.abort()};
    }
    setMeta(null);
    (async()=>{
      try{
        const storedToken=getToken();
        const options={signal:controller.signal};
        let next;
        try{
          next=await api('/meta',options,{notifyUnauthorized:false});
        }catch(err){
          if(err.status!==401||!storedToken||!active||getToken()!==storedToken)throw err;
          setToken('');
          next=await api('/meta',options,{notifyUnauthorized:false});
        }
        if(!active)return;
        setMeta(next);
        setAuthRequired(false);
        if(next.dashboard_mode==='public_cp4'||next.access_restricted||next.warehouse_empty||next.capabilities?.analytics===false)return;
        const extra=next.source_kind==='actual'&&next.capabilities?.respondent_detail===true?{include_respondents:true}:{};
        const requestedFilters=JSON.parse(filterKey);
        if(next.source_kind==='actual'&&next.capabilities?.respondent_detail!==true)delete requestedFilters.respondent_id;
        const result=await api('/analytics'+queryString(requestedFilters,extra),{signal:controller.signal});
        if(active)setData(result);
      }catch(err){
        if(active&&err.status===401){setAuthRequired(true);setToken('');setMeta(null)}
        else if(active&&err.name!=='AbortError'){setAccessDenied(err.status===403);setError(err.status===403?'Akses dibatasi. '+err.message:err.message)}
      }finally{if(active)setLoading(false)}
    })();
    return ()=>{active=false;controller.abort()};
  },[filterKey,invalidDates,revision]);

  useEffect(()=>{
    const controller=new AbortController();let active=true;
    setModel(null);setModelError('');setModelLoading(false);
    setComparison(null);setComparisonLoading(false);
    if(publicCp4||!meta||meta.warehouse_empty||meta.access_restricted||authRequired)return;
    if(meta.source_kind==='actual'){
      if(meta.capabilities?.evaluation_h7===false){
        const code=meta.reason_codes?.evaluation_h7||'MODEL_UNAVAILABLE';
        setComparison({available:false,source_kind:'actual',reason_codes:[code],message:reasonText(code)});
        return;
      }
      setComparisonLoading(true);
      api('/model/evaluation-h7',{signal:controller.signal}).then(result=>{if(active)setComparison(result)}).catch(err=>{
        if(active&&err.name!=='AbortError'){setModelError(err.message);setComparison({available:false,source_kind:'actual',message:err.message,reason_codes:err.reasonCodes})}
      }).finally(()=>{if(active)setComparisonLoading(false)});
    }else if(meta.source_kind==='synthetic'){
      setModelLoading(true);setComparisonLoading(true);
      api('/model/baseline',{signal:controller.signal}).then(result=>{if(active)setModel(result)}).catch(err=>{
        if(active&&err.name!=='AbortError')setModelError(err.message);
      }).finally(()=>{if(active)setModelLoading(false)});
      api('/model/comparison',{signal:controller.signal}).then(result=>{if(active)setComparison(result)}).catch(err=>{
        if(active&&err.name!=='AbortError')setComparison({available:false,message:'Perbandingan model belum dapat dimuat: '+err.message});
      }).finally(()=>{if(active)setComparisonLoading(false)});
    }
    return ()=>{active=false;controller.abort()};
  },[context,revision,modelRevision,authRequired,publicCp4]);

  async function loginAdmin(event){
    event.preventDefault();
    const candidate=tokenInput.trim();
    if(!candidate||adminBusy)return;
    setAdminBusy(true);setAdminError('');
    try{
      const session=await api('/admin/session',{cache:'no-store'},{token:candidate,notifyUnauthorized:false});
      if(session.access_role!=='admin')throw new Error('Server belum mengonfirmasi peran admin.');
      setToken(candidate);
      if(getToken()!==candidate)throw new Error('Penyimpanan sesi pada tab ini tidak tersedia.');
      setTokenInput('');setAuthRequired(false);
      if(invalidDates)setFilters({});
      reload();
    }catch(err){
      const messages={
        401:'Token admin tidak valid.',
        403:'Token ini tidak memiliki izin admin.',
        429:'Terlalu banyak percobaan. Tunggu sebelum mencoba lagi.',
      };
      setAdminError(messages[err.status]||err.message||'Login gagal.');
    }
    finally{setAdminBusy(false);}
  }

  function leaveAdmin(){
    setToken('');setTokenInput('');setAdminError('');setAuthRequired(false);
    setMeta(null);setData(null);setModel(null);setComparison(null);
    if(invalidDates)setFilters({});
    reload();
  }

  function current(){
    const props={data,meta,go,onFilter:crossFilter};
    switch(page){
      case 'Dashboard':return <Dashboard {...props}/>;
      case 'Data Partisipan':return <DataPartisipan {...props}/>;
      case 'Analisis Faktor Risiko':return <FaktorRisiko {...props}/>;
      case 'Tren Tekanan Darah':return <Tren {...props} filters={filters}/>;
      case 'Prediksi Tekanan Darah':return <Prediksi meta={meta} model={comparison} modelLoading={comparisonLoading} contextVersion={revision}/>;
      case 'Evaluasi Model':return <Evaluasi meta={meta} model={model} modelLoading={modelLoading} comparison={comparison} comparisonLoading={comparisonLoading}/>;
      case 'Laporan & Ringkasan':return <Laporan {...props}/>;
      case 'Kelola Data':return <KelolaData meta={meta} data={data} filters={filters} reload={reload}/>;
      default:return null;
    }
  }
  let content;
  if(authRequired)content=<Notice tone="warning"><form onSubmit={event=>{event.preventDefault();setToken(tokenInput.trim());setTokenInput('');setAuthRequired(false);setFilters({});reload()}}><strong>Masuk diperlukan.</strong> Tempel token akses dari pengelola. Token disimpan hanya pada tab ini.<label className="field"><span>Token akses</span><input type="password" autoComplete="off" aria-label="Token akses" value={tokenInput} onChange={event=>setTokenInput(event.target.value)}/></label><button className="button primary" type="submit" disabled={!tokenInput.trim()}>Masuk</button> <button type="button" className="button light" onClick={leaveAdmin}>Coba tanpa token</button></form></Notice>;
  else if(reviewPreview&&page==='Kelola Data')content=<Notice tone="warning">Pratinjau privat hanya memuat paket agregat. Kelola Data tersedia pada deployment hosting dengan token admin.</Notice>;
  else if(hybrid&&page==='Kelola Data'&&!isAdmin)content=<Notice tone="warning">
    <form onSubmit={loginAdmin}>
      <strong>Akses admin diperlukan.</strong>
      <label className="field">
        <span>Token admin</span>
        <input type="password" autoComplete="off" value={tokenInput} onChange={event=>setTokenInput(event.target.value)} disabled={adminBusy}/>
      </label>
      {adminError&&<p role="alert">{adminError}</p>}
      <button className="button primary" type="submit" disabled={adminBusy||!tokenInput.trim()}>{adminBusy?'Memeriksa...':'Masuk admin'}</button>
    </form>
  </Notice>;
  else if(publicPage)content=<PublicPages page={page} revision={revision} go={go}/>;
  else if(publicCp4&&page==='Kelola Data'&&isAdmin)content=<PublicManagement meta={meta} filters={filters} reload={reload}/>;
  else if(meta?.access_restricted)content=<Notice tone="warning">{meta.message||'Akses data dibatasi untuk akun ini.'}</Notice>;
  else if(meta?.warehouse_empty)content=<Empty message={meta.message}/>;
  else if(meta?.source_kind==='actual'&&meta?.capabilities?.analytics===false)content=<Notice tone="warning">{meta.message||'Provenance batch belum tersedia. Data belum dapat ditampilkan.'}</Notice>;
  else if(independent&&meta)content=current();
  else if(loading)content=<Loading/>;
  else if(data)content=current();
  else if(!error)content=<Empty message="Belum ada data yang dapat dibaca dari warehouse."/>;

  return <div className="app-shell">
    <Sidebar page={page} changePage={go} isOpen={menu} setOpen={setMenu}/>
    <main className="main-area" id="main-content">
      <Header page={page} meta={meta} setOpen={setMenu} publicView={publicPage}/>
      <div className="source-banner">
        <b>{publicPage?'CP4 PUBLIK':!meta?'MEMUAT SUMBER':meta.warehouse_empty?'BELUM ADA DATA':meta.source_kind==='synthetic'?'DATA SINTETIS / SIMULASI':meta.source_kind==='actual'&&!meta.access_restricted?'DATA AKTUAL':'DATA TERBATAS'}</b>
        {hybrid&&<b>{reviewPreview?'PRATINJAU PRIVAT':isAdmin?'MODE ADMIN':publicCp4?'AKSES PUBLIK':'DEMO PUBLIK'}</b>}
        {!publicPage&&<span>{meta?.message||'Menghubungkan dashboard ke warehouse.'}</span>}
        {hybrid&&!reviewPreview&&<button type="button" className="button light" onClick={isAdmin?leaveAdmin:()=>go('Kelola Data')}>{isAdmin?'Keluar admin':'Login admin'}</button>}
        <button className="button light" type="button" onClick={reload} disabled={loading} title={publicPage?'Membaca ulang rilis publik.':'Membaca ulang PostgreSQL; pemuatan data dilakukan lewat ETL manual.'}>Muat ulang data</button>
      </div>
      {meta&&!meta.warehouse_empty&&!meta.access_restricted&&!baselinePage&&(!publicCp4||page==='Kelola Data'&&isAdmin)&&<FilterBar meta={meta} filters={filters} setFilters={setFilters} loading={loading}/>}
      {baselinePage&&!publicPage&&<Notice>{meta?.source_kind==='actual'?'Prediksi H+7 menggunakan tiga hari histori untuk empat nilai pada satu tanggal D+7.':'Halaman baseline mempertahankan eksperimen ML sintetis yang tersedia.'} Metrik berasal dari artefak eksperimen; filter analitik tidak menghitung ulang model.</Notice>}
      {error&&<Notice tone="error">Gagal membaca data: {error} {accessDenied&&<button className="link-button" onClick={()=>{setToken('');setMeta(null);setData(null);setAuthRequired(true);setError('')}}>Ganti token akses</button>} <button className="link-button" type="button" onClick={reload}>Coba baca ulang</button></Notice>}
      {modelError&&baselinePage&&<Notice tone="warning">Hasil eksperimen belum dapat dimuat: {modelError}. <button className="link-button" onClick={()=>setModelRevision(value=>value+1)}>Coba lagi</button></Notice>}
      {content}
      <Footer meta={publicPage?{source:'Rilis CP4 publik'}:meta}/>
    </main>
  </div>;
}
