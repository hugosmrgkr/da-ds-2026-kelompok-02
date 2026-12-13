
"""Security backend Toba Health Insight.

Autentikasi token, otorisasi peran, rate limiting,
header keamanan, dan perlindungan akses data aktual CP4.

Peran:
- Viewer: akses layanan sintetis sesuai izin.
- Admin: akses administratif dan data aktual jika
  seluruh prasyarat keamanan terpenuhi.
"""

import hashlib
import hmac
import os
import re
import time

from collections import defaultdict, deque
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse


PUBLIC_PATHS = {
    '/health',
    '/api/health'
}

# Explicit GET-only allowlist for the hosted synthetic demo.
# New API endpoints remain protected until reviewed.
PUBLIC_DEMO_READ_PATHS = frozenset({
    '/api/meta',
    '/api/analytics',
    '/api/model/baseline',
    '/api/model/comparison',
    '/api/model/predict-baseline',
    '/api/model/predict',
})
PUBLIC_CP4_READ_PATHS = frozenset({
    '/api/public/v1/meta',
    '/api/public/v1/eda',
    '/api/public/v1/evaluation-h7',
    '/api/public/v1/demo-h7',
})

ADMIN_PREFIXES = (
    '/api/admin/session',
    '/api/data/export/',
    '/api/quality',
    '/api/data-readiness'
)

DEFAULT_ORIGINS = [
    'http://localhost:5173',
    'http://127.0.0.1:5173',
    'http://localhost:8080'
]

SECURE_ENVS = {'production', 'staging'}
HEX64 = re.compile(r'^[0-9a-f]{64}$')

_hits = defaultdict(deque)
_fails = defaultdict(deque)


# ============================================================
# KONFIGURASI KEAMANAN
# ============================================================

def app_env():
    return os.getenv('APP_ENV', 'development').lower()


def auth_mode():
    return os.getenv('AUTH_MODE', 'off').lower()


def public_demo_enabled():
    return (
        app_env() in SECURE_ENVS
        and auth_mode() == 'token'
        and os.getenv('PUBLIC_DEMO_ACCESS', 'false').strip().lower() == 'true'
    )


def public_cp4_enabled():
    return public_demo_enabled() and os.getenv('PUBLIC_CP4_ENABLED', '').lower() == 'true'


def actual_view_allowed():
    """Memeriksa prasyarat konfigurasi akses data aktual.

    Fungsi ini bukan pengganti pemeriksaan otorisasi request.
    """

    viewer = os.getenv('VIEWER_TOKEN_SHA256', '')
    admin = os.getenv('ADMIN_TOKEN_SHA256', '')

    return (
        os.getenv(
            'ALLOW_ACTUAL_DATA_VIEW', 'false'
        ).strip().lower() == 'true'
        and auth_mode() == 'token'
        and not public_demo_enabled()
        and bool(HEX64.fullmatch(viewer))
        and bool(HEX64.fullmatch(admin))
        and not hmac.compare_digest(viewer, admin)
    )


def cors_origins():
    raw = os.getenv('CORS_ORIGINS')

    return (
        [origin.strip() for origin in raw.split(',')
         if origin.strip()]
        if raw else list(DEFAULT_ORIGINS)
    )


def sha256_hex(token):
    return hashlib.sha256(
        token.encode('utf-8')
    ).hexdigest()


def validate_runtime_config():
    """Menolak konfigurasi staging/production yang tidak aman."""

    if app_env() not in SECURE_ENVS:
        return

    problems = []

    if auth_mode() != 'token':
        problems.append('AUTH_MODE harus "token"')

    viewer = os.getenv('VIEWER_TOKEN_SHA256', '')
    admin = os.getenv('ADMIN_TOKEN_SHA256', '')

    if not HEX64.fullmatch(viewer) or not HEX64.fullmatch(admin):
        problems.append(
            'VIEWER_TOKEN_SHA256 dan ADMIN_TOKEN_SHA256 '
            'harus hash SHA-256 heksadesimal 64 karakter'
        )

    elif hmac.compare_digest(viewer, admin):
        problems.append(
            'Token viewer dan admin tidak boleh sama'
        )

    if public_demo_enabled() and os.getenv('ALLOW_ACTUAL_DATA_VIEW', 'false').strip().lower() != 'false':
        problems.append('PUBLIC_DEMO_ACCESS mewajibkan ALLOW_ACTUAL_DATA_VIEW=false')

    database_url = os.getenv('DATABASE_URL', '')

    if not database_url or 'change-me' in database_url:
        problems.append(
            'DATABASE_URL harus diisi dan tidak boleh '
            'memakai password default'
        )

    origins = os.getenv('CORS_ORIGINS', '')

    if (
        not origins
        or '*' in origins
        or 'localhost' in origins
        or '127.0.0.1' in origins
    ):
        problems.append(
            'CORS_ORIGINS harus eksplisit tanpa wildcard/localhost'
        )

    if os.getenv('ENABLE_IMPORT', 'false').lower() == 'true':
        problems.append('ENABLE_IMPORT harus false')

    if problems:
        raise RuntimeError(
            'Konfigurasi tidak aman untuk '
            + app_env()
            + ': '
            + '; '.join(problems)
        )


# ============================================================
# RESPONS ERROR DAN OTORISASI DATA AKTUAL CP4
# ============================================================

class AccessError(HTTPException):
    """HTTP exception dengan kode error yang konsisten."""

    def __init__(
        self,
        status_code,
        error_code,
        detail,
        headers=None
    ):
        super().__init__(
            status_code=status_code,
            detail=detail,
            headers=headers
        )

        self.error_code = error_code


def auth_required():
    return AccessError(
        status_code=401,
        error_code='AUTH_REQUIRED',
        detail='Autentikasi diperlukan.',
        headers={'WWW-Authenticate': 'Bearer'}
    )


def access_denied():
    return AccessError(
        status_code=403,
        error_code='ACCESS_DENIED',
        detail='Akses ke sumber ini tidak diizinkan.'
    )


def access_error_response(exc):
    return JSONResponse(
        content={
            'detail': exc.detail,
            'error_code': exc.error_code
        },
        status_code=exc.status_code,
        headers=exc.headers
    )


def require_actual_access(request: Request):
    """Akses aktual membutuhkan token valid dan peran admin."""

    role = getattr(request.state, 'role', None)

    if auth_mode() != 'token' or role not in ('viewer', 'admin'):
        raise auth_required()

    if not actual_view_allowed() or role != 'admin':
        raise access_denied()


# ============================================================
# RATE LIMITING
# ============================================================

def _client(request):
    forwarded = request.headers.get('x-forwarded-for')

    if (
        forwarded
        and os.getenv('TRUST_PROXY', 'false') == 'true'
    ):
        return forwarded.split(',')[0].strip()

    return request.client.host if request.client else 'unknown'


def _limited(store, key, limit, window=60):
    now = time.monotonic()
    bucket = store[key]

    while bucket and now - bucket[0] > window:
        bucket.popleft()

    if len(bucket) >= limit:
        return True

    bucket.append(now)

    return False


# ============================================================
# AUTENTIKASI TOKEN
# ============================================================

def role_for(request):
    header = request.headers.get('authorization', '')

    if not header.lower().startswith('bearer '):
        return None

    token = header[7:].strip()

    if not token:
        return None

    digest = sha256_hex(token)

    for role, env in (
        ('admin', 'ADMIN_TOKEN_SHA256'),
        ('viewer', 'VIEWER_TOKEN_SHA256')
    ):
        expected = os.getenv(env, '')

        if (
            HEX64.fullmatch(expected)
            and hmac.compare_digest(digest, expected)
        ):
            return role

    return None


def reset_state():
    _hits.clear()
    _fails.clear()


# ============================================================
# SECURITY MIDDLEWARE
# ============================================================

async def security_middleware(request: Request, call_next):
    path = request.url.path
    client = _client(request)
    public_paths = PUBLIC_CP4_READ_PATHS | {'/api/meta'} if public_cp4_enabled() else PUBLIC_DEMO_READ_PATHS
    public_read = request.method == 'GET' and path in public_paths

    # Membatasi jumlah permintaan API.
    if path.startswith('/api') or path in PUBLIC_PATHS:

        if _limited(
            _hits,
            client,
            int(os.getenv('RATE_LIMIT_PER_MINUTE', '240'))
        ):
            return _finish(
                JSONResponse(
                    content={
                        'detail': (
                            'Terlalu banyak permintaan. '
                            'Coba lagi sebentar.'
                        )
                    },
                    status_code=429,
                    headers={'Retry-After': '60'}
                )
            )

    # Anonymous access is limited to known, read-only synthetic endpoints.
    # A supplied invalid token is not treated as anonymous access.
    if (
        public_demo_enabled()
        and public_read
        and 'authorization' not in request.headers
    ):
        request.state.role = 'public'
        return _finish(await call_next(request))

    # Memeriksa autentikasi pada endpoint yang dilindungi.
    if (
        auth_mode() == 'token'
        and path not in PUBLIC_PATHS
        and path.startswith('/api')
        and request.method != 'OPTIONS'
    ):
        role = role_for(request)

        if role is None:
            limit = int(os.getenv('AUTH_FAIL_LIMIT_PER_MINUTE', '10'))
            if 'authorization' in request.headers and _limited(_fails, client, limit):
                return _finish(
                    JSONResponse(
                        content={'detail': 'Terlalu banyak percobaan autentikasi gagal.'},
                        status_code=429,
                        headers={'Retry-After': '60'}
                    )
                )

            return _finish(
                access_error_response(auth_required())
            )

        # Endpoint administratif hanya dapat diakses admin.
        admin_required = path.startswith(ADMIN_PREFIXES) or (
            public_demo_enabled()
            and not public_read
        )
        if admin_required and role != 'admin':
            return _finish(
                access_error_response(
                    AccessError(
                        status_code=403,
                        error_code='ACCESS_DENIED',
                        detail='Peran admin diperlukan untuk sumber ini.'
                    )
                )
            )

        request.state.role = role

    return _finish(await call_next(request))


# ============================================================
# SECURITY HEADERS
# ============================================================

def _finish(response):

    response.headers.setdefault(
        'X-Content-Type-Options', 'nosniff'
    )

    response.headers.setdefault(
        'X-Frame-Options', 'DENY'
    )

    response.headers.setdefault(
        'Referrer-Policy', 'no-referrer'
    )

    response.headers.setdefault(
        'Cache-Control', 'no-store'
    )

    if app_env() in SECURE_ENVS:
        response.headers.setdefault(
            'Strict-Transport-Security',
            'max-age=31536000; includeSubDomains'
        )

    return response
