const PREFIX = '/api';

const TOKEN_KEY = 'toba_access_token';
export const getToken = () => { try { return window.sessionStorage.getItem(TOKEN_KEY) || ''; } catch (_) { return ''; } };
export const setToken = value => { try { value ? window.sessionStorage.setItem(TOKEN_KEY, value) : window.sessionStorage.removeItem(TOKEN_KEY); } catch (_) { /* storage diblokir */ } };
// P2-06: token hanya disimpan di sessionStorage (hilang saat tab ditutup), tidak pernah di URL atau localStorage.
const withAuth = (options = {}) => { const token = getToken(); return token ? { ...options, headers: { ...(options.headers || {}), Authorization: 'Bearer ' + token } } : options; };

export async function api(path, options = {}, {notifyUnauthorized = true} = {}) {
  const response = await fetch(PREFIX + path, withAuth(options));
  if (!response.ok) {
    let msg = `HTTP ${response.status}`;
    let body = {};
    try {
      body = await response.json();
      msg = typeof body.detail === 'string' ? body.detail : Array.isArray(body.detail) ? body.detail.map(item => item.msg || 'Parameter tidak valid').join('; ') : body.message || msg;
    } catch (_) { /* no JSON error */ }
    const failure = new Error(msg); failure.status = response.status;
    failure.errorCode = body.error_code; failure.reasonCodes = body.reason_codes || [];
    if (notifyUnauthorized && response.status === 401 && !options.signal?.aborted && typeof window !== 'undefined' && typeof window.dispatchEvent === 'function') window.dispatchEvent(new Event('toba-auth-required'));
    throw failure;
  }
  return response.json();
}

export function queryString(filters = {}, extra = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries({ ...filters, ...extra })) {
    if (value !== undefined && value !== null && value !== '' && value !== 'Semua' && value !== 'Semua Kecamatan') {
      params.set(key, String(value));
    }
  }
  return params.toString() ? `?${params}` : '';
}

export const finiteNumber = value => (typeof value === 'number' || (typeof value === 'string' && value.trim() !== '')) && Number.isFinite(Number(value));
export const fmt = (value, digits = 1) => !finiteNumber(value) ? '–' : Number(value).toLocaleString('id-ID', { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const whole = (value) => !finiteNumber(value) ? '–' : Number(value).toLocaleString('id-ID', { maximumFractionDigits: 0 });
export const dateID = date => typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date) && Number.isFinite(Date.parse(date + 'T00:00:00')) ? new Date(date + 'T00:00:00').toLocaleDateString('id-ID', { day: '2-digit', month: 'short', year: 'numeric' }) : '–';
export const timeWIB = value => value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString('id-ID', {timeZone:'Asia/Jakarta',dateStyle:'medium',timeStyle:'short'})+' WIB' : '–';
export const LABELS = ['Normal', 'Pra-hipertensi', 'Hipertensi Tahap 1', 'Hipertensi Tahap 2'];
export const COLORS = ['#22b36b', '#fbbf3a', '#ef5b5b', '#d6232f'];
export const REFERENCE_LABELS = ['Optimal','Normal','Normal tinggi','Hipertensi derajat 1','Hipertensi derajat 2','Hipertensi derajat 3'];
export const REFERENCE_COLORS = ['#22b36b','#3f9c81','#ddb238','#e58b3d','#d85050','#a82038'];
export const colorFor = status => {
  const index=REFERENCE_LABELS.indexOf(status);
  if(index>=0)return REFERENCE_COLORS[index];
  const legacy=LABELS.indexOf(status);return legacy>=0?COLORS[legacy]:'#778391';
};

export async function download(url, name) {
  const response = await fetch(url, withAuth());
  if (!response.ok) {
    if(response.status===401&&typeof window!=='undefined'&&typeof window.dispatchEvent==='function')window.dispatchEvent(new Event('toba-auth-required'));
    throw new Error(response.status === 403 ? 'Unduhan memerlukan peran admin.' : `Gagal mengunduh (${response.status})`);
  }
  const blob = await response.blob();
  const href = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = href; link.download = name;
  document.body.appendChild(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(href), 2000);
}
