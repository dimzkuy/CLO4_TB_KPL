from flask import Flask, request, jsonify, send_from_directory, redirect
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash
import os
from datetime import datetime, timezone

try:
    import psycopg
    from psycopg import errors as pg_errors
except ImportError:  # pragma: no cover - handled cleanly at runtime if driver missing
    psycopg = None
    pg_errors = None

app = Flask(__name__, static_folder='..', static_url_path='')
app.config['SEND_FILE_MAX_AGE_DEFAULT'] = 0
CORS(app)

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
DATA_DIR = os.path.join(BASE_DIR, 'data')

_schema_initialized = False


class DatabaseConfigError(RuntimeError):
    """Raised when persistent database configuration or driver is unavailable."""


def get_database_url():
    """Resolve PostgreSQL/Supabase connection string from environment variables."""
    for env_key in (
        'DATABASE_URL',
        'POSTGRES_URL',
        'POSTGRES_URL_NON_POOLING',
        'SUPABASE_DB_URL',
    ):
        value = os.environ.get(env_key, '').strip()
        if value:
            if value.startswith('postgres://'):
                return 'postgresql://' + value[len('postgres://'):]
            return value
    return ''


def get_db_connection():
    """Create a PostgreSQL connection. Never falls back to local filesystem."""
    if psycopg is None:
        raise DatabaseConfigError('Driver PostgreSQL (psycopg) tidak tersedia.')

    db_url = get_database_url()
    if not db_url:
        raise DatabaseConfigError(
            'Variabel lingkungan DATABASE_URL (atau POSTGRES_URL / SUPABASE_DB_URL) belum dikonfigurasi.'
        )

    return psycopg.connect(db_url, prepare_threshold=None)


def ensure_users_table(conn):
    """Ensure the users table exists in PostgreSQL/Supabase."""
    global _schema_initialized
    if _schema_initialized:
        return

    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username VARCHAR(50) UNIQUE NOT NULL,
                email VARCHAR(255) NOT NULL DEFAULT '',
                password_hash TEXT NOT NULL,
                register_date DATE NOT NULL DEFAULT CURRENT_DATE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            );
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_users_email_lower
            ON users (LOWER(email))
            WHERE email <> '';
            """
        )
    conn.commit()
    _schema_initialized = True


# STATIC FILE ROUTES
@app.route('/')
def root():
    """Root route redirect ke landing_page"""
    return redirect('/sections/landing_page.html')


@app.route('/sections/<path:filename>')
def serve_sections(filename):
    """Serve HTML files dari sections directory"""
    sections_dir = os.path.join(BASE_DIR, 'sections')
    file_path = os.path.join(sections_dir, filename)

    if os.path.exists(file_path):
        return send_from_directory(sections_dir, filename)
    return f'File {filename} tidak ditemukan', 404


@app.route('/sections/landing_page.html')
def landing_page():
    """Handle landing page explicitly"""
    sections_dir = os.path.join(BASE_DIR, 'sections')
    file_path = os.path.join(sections_dir, 'landing_page.html')

    if os.path.exists(file_path):
        return send_from_directory(sections_dir, 'landing_page.html')
    return 'File landing_page.html tidak ditemukan', 404


@app.route('/sections/home.html')
def home_page():
    """Handle home page"""
    sections_dir = os.path.join(BASE_DIR, 'sections')
    file_path = os.path.join(sections_dir, 'home.html')

    if os.path.exists(file_path):
        return send_from_directory(sections_dir, 'home.html')
    return 'File home.html tidak ditemukan', 404


@app.route('/styles/<path:filename>')
def serve_styles(filename):
    """Serve CSS files"""
    styles_dir = os.path.join(BASE_DIR, 'styles')
    return send_from_directory(styles_dir, filename)


@app.route('/scripts/<path:filename>')
def serve_scripts(filename):
    """Serve JavaScript files"""
    scripts_dir = os.path.join(BASE_DIR, 'scripts')
    return send_from_directory(scripts_dir, filename)


@app.route('/img/<path:filename>')
def serve_images(filename):
    """Serve image files"""
    img_dir = os.path.join(BASE_DIR, 'img')
    return send_from_directory(img_dir, filename)


@app.route('/data/<path:filename>')
def serve_data(filename):
    """Serve public data files (block sensitive user data files)"""
    if os.path.basename(filename).lower() == 'usersdata.json':
        return jsonify({'success': False, 'message': 'Not found'}), 404
    return send_from_directory(DATA_DIR, filename)


# API ROUTES
@app.route('/api/register', methods=['POST'])
def register():
    """API register menggunakan PostgreSQL/Supabase dan password hashing"""
    try:
        data = request.get_json(silent=True)

        if not isinstance(data, dict):
            return jsonify({
                'success': False,
                'message': 'Invalid request data'
            }), 400

        raw_username = data.get('username', '')
        raw_password = data.get('password', '')
        raw_email = data.get('email', '')

        if not isinstance(raw_username, str) or not isinstance(raw_password, str) or not isinstance(raw_email, str):
            return jsonify({
                'success': False,
                'message': 'Invalid request data'
            }), 400

        username = raw_username.strip()
        password = raw_password
        email = raw_email.strip()

        print(f'Registration request received for username={username}')

        if not username or not password:
            return jsonify({
                'success': False,
                'message': 'Username dan password wajib diisi'
            }), 400

        password_hash = generate_password_hash(password)
        register_date = datetime.now(timezone.utc).date()

        with get_db_connection() as conn:
            ensure_users_table(conn)
            with conn.cursor() as cur:
                cur.execute(
                    'SELECT id FROM users WHERE username = %s LIMIT 1',
                    (username,)
                )
                if cur.fetchone():
                    return jsonify({
                        'success': False,
                        'message': 'Username sudah terdaftar'
                    }), 400

                if email:
                    cur.execute(
                        "SELECT id FROM users WHERE email <> '' AND LOWER(email) = LOWER(%s) LIMIT 1",
                        (email,)
                    )
                    if cur.fetchone():
                        return jsonify({
                            'success': False,
                            'message': 'Email sudah terdaftar'
                        }), 400

                cur.execute(
                    """
                    INSERT INTO users (username, email, password_hash, register_date)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (username, email, password_hash, register_date)
                )
            conn.commit()

        print(f'User registered successfully: username={username}')

        return jsonify({
            'success': True,
            'message': 'Pendaftaran berhasil'
        }), 200

    except DatabaseConfigError as error:
        print(f'Registration database configuration error: {error}')
        return jsonify({
            'success': False,
            'message': 'Layanan database belum dikonfigurasi'
        }), 503
    except Exception as error:
        if pg_errors is not None and isinstance(error, pg_errors.UniqueViolation):
            return jsonify({
                'success': False,
                'message': 'Username atau email sudah terdaftar'
            }), 400
        print(f'Registration error: {type(error).__name__}')
        return jsonify({
            'success': False,
            'message': 'Terjadi kesalahan pada server. Silakan coba lagi.'
        }), 500


@app.route('/api/login', methods=['POST'])
def login():
    """API login menggunakan PostgreSQL/Supabase dan verifikasi password hash"""
    try:
        data = request.get_json(silent=True)

        if not isinstance(data, dict):
            return jsonify({
                'success': False,
                'message': 'Invalid request data'
            }), 400

        raw_identifier = data.get('usernameOrEmail') or data.get('username') or ''
        raw_password = data.get('password', '')

        if not isinstance(raw_identifier, str) or not isinstance(raw_password, str):
            return jsonify({
                'success': False,
                'message': 'Invalid request data'
            }), 400

        username_or_email = raw_identifier.strip()
        password = raw_password

        if not username_or_email or not password:
            return jsonify({
                'success': False,
                'message': 'Username/Email dan password wajib diisi'
            }), 400

        with get_db_connection() as conn:
            ensure_users_table(conn)
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT username, email, password_hash
                    FROM users
                    WHERE username = %s
                       OR (email <> '' AND LOWER(email) = LOWER(%s))
                    LIMIT 1
                    """,
                    (username_or_email, username_or_email)
                )
                row = cur.fetchone()

        if row and check_password_hash(row[2], password):
            return jsonify({
                'success': True,
                'message': 'Login berhasil',
                'username': row[0],
                'email': row[1] or ''
            }), 200

        return jsonify({
            'success': False,
            'message': 'Username/Email atau password salah'
        }), 401

    except DatabaseConfigError as error:
        print(f'Login database configuration error: {error}')
        return jsonify({
            'success': False,
            'message': 'Layanan database belum dikonfigurasi'
        }), 503
    except Exception as error:
        print(f'Login error: {type(error).__name__}')
        return jsonify({
            'success': False,
            'message': 'Terjadi kesalahan pada server'
        }), 500


@app.before_request
def log_request():
    """Log request paths untuk debugging"""
    print(f'Request path: {request.path}')


@app.errorhandler(404)
def not_found(error):
    """404 handler"""
    return f'Cannot GET {request.path}', 404


@app.errorhandler(500)
def internal_error(error):
    """500 handler"""
    return jsonify({
        'success': False,
        'message': 'Internal server error'
    }), 500


@app.route('/api/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    return jsonify({
        'success': True,
        'message': 'Flask API is running',
        'database_configured': bool(get_database_url())
    }), 200


if __name__ == "__main__":
    print("🎬 Cinema Booking Flask API")
    print("=" * 50)
    print(f"📁 Static files served from: {BASE_DIR}")
    print(f"🗄️ Database configured: {bool(get_database_url())}")
    print("=" * 50)

    app.run(
        host='0.0.0.0',
        port=5000,
        debug=False
    )
