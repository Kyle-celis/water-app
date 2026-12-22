from flask import Flask, request, jsonify, session, send_from_directory
from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3
import hashlib
import os
from datetime import timedelta, datetime
import json


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(BASE_DIR)


def load_env_file(path):
    """Read simple KEY=VALUE lines from a .env file. Real env vars win."""
    if not os.path.isfile(path):
        return
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


load_env_file(os.path.join(PROJECT_DIR, '.env'))

IS_PRODUCTION = os.environ.get('ENVIRONMENT', 'development') == 'production'
SECRET_KEY = os.environ.get('SECRET_KEY')
if not SECRET_KEY:
    if IS_PRODUCTION:
        raise RuntimeError('SECRET_KEY must be set when ENVIRONMENT=production')
    SECRET_KEY = 'dev-only-secret-key-change-me'

# Serve the frontend from Flask too, so the app works without nginx or Docker.
FRONTEND_DIR = os.path.join(PROJECT_DIR, 'frontend')
app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path='')
app.secret_key = SECRET_KEY
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SECURE'] = IS_PRODUCTION
app.permanent_session_lifetime = timedelta(hours=8)

# Trust one reverse proxy (nginx, with Cloudflare Tunnel before it).
# This makes Flask see the real client IP and the real https scheme.
# It is needed for per-user rate limits and Secure session cookies.
if IS_PRODUCTION:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

# ===== CORS =====
ALLOWED_ORIGINS = [
    o.strip() for o in os.environ.get(
        'ALLOWED_ORIGINS',
        'http://localhost:8080,http://127.0.0.1:8080'
    ).split(',') if o.strip()
]
CORS(app, supports_credentials=True, origins=ALLOWED_ORIGINS)

# ===== RATE LIMITING =====          # ← ADD THIS SECTION
limiter = Limiter(
    app=app,
    key_func=get_remote_address,
    default_limits=["200 per day", "50 per hour"],
    storage_uri="memory://",
)

# ===== RATE LIMIT ERROR HANDLER =====     # ← ADD THIS
@app.errorhandler(429)
def ratelimit_handler(e):
    return jsonify({"error": "Too many requests. Please try again later."}), 429


DB_PATH = os.environ.get('DB_PATH') or os.path.join(BASE_DIR, 'data', 'water.db')

# Table definitions for a new database. Existing databases are not changed.
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'other'
);
CREATE TABLE IF NOT EXISTS containers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shape TEXT NOT NULL,
    price REAL NOT NULL DEFAULT 0,
    total_quantity INTEGER NOT NULL DEFAULT 0,
    available_quantity INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    contact TEXT,
    address TEXT,
    container TEXT,
    ownership TEXT DEFAULT 'Owned'
);
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER,
    container_id INTEGER,
    type TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    date TEXT DEFAULT CURRENT_TIMESTAMP,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS daily_sales (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT UNIQUE NOT NULL,
    sales REAL DEFAULT 0,
    total_containers INTEGER DEFAULT 0,
    expenses REAL DEFAULT 0,
    actual_sales REAL DEFAULT 0,
    tds_reading REAL DEFAULT 0,
    start_km REAL DEFAULT 0,
    end_km REAL DEFAULT 0,
    total_km REAL DEFAULT 0,
    driver TEXT,
    driver_asst TEXT,
    washer TEXT,
    shop_in_charge TEXT
);
CREATE TABLE IF NOT EXISTS expense_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sales_id INTEGER NOT NULL,
    category TEXT NOT NULL,
    amount REAL DEFAULT 0,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS daily_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_id INTEGER NOT NULL,
    order_date TEXT NOT NULL,
    quantity INTEGER DEFAULT 0,
    notes TEXT
);
"""


def ensure_db():
    """Create the database file and tables on first run."""
    folder = os.path.dirname(os.path.abspath(DB_PATH))
    os.makedirs(folder, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.executescript(SCHEMA)
    user_count = conn.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    if user_count == 0:
        conn.execute(
            'INSERT INTO users (username, password, role) VALUES (?, ?, ?)',
            ('admin', generate_password_hash('admin123'), 'owner'))
        print('Created default user: admin / admin123 (change it with manage_users.py)')
    conn.commit()
    conn.close()


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


ensure_db()

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def is_admin():
    return session.get('role') == 'owner'

def is_manager():
    return session.get('role') in ['owner', 'manager']

# ===== LOGIN =====
@app.route('/api/login', methods=['POST'])
@limiter.limit("5 per 15 minutes")
def login():
    data = request.json or {}
    username = data.get('username')
    password = data.get('password')
    if not username or not password:
        return jsonify({'error': 'Username and password required'}), 400
    conn = get_db()
    user = conn.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
    if not user:
        conn.close()
        return jsonify({'error': 'Invalid credentials'}), 401
    stored = user['password'] or ''
    if stored.startswith(('pbkdf2:', 'scrypt:')):
        password_ok = check_password_hash(stored, password)
    else:
        # Old format: unsalted SHA-256. Check once, then upgrade on login.
        password_ok = stored == hash_password(password)
        if password_ok:
            conn.execute('UPDATE users SET password = ? WHERE id = ?',
                         (generate_password_hash(password), user['id']))
            conn.commit()
    conn.close()
    if not password_ok:
        return jsonify({'error': 'Invalid credentials'}), 401
    if user:
        session['user_id'] = user['id']
        session['username'] = user['username']
        session['role'] = user['role']
        session.modified = True
        session.permanent = True
        return jsonify({'success': True, 'username': user['username'], 'role': user['role']})
    return jsonify({'error': 'Invalid credentials'}), 401

@app.route('/')
def index():
    return send_from_directory(FRONTEND_DIR, 'login.html')


@app.errorhandler(404)
def not_found(e):
    if request.path.startswith('/api/'):
        return jsonify({'error': 'Not found'}), 404
    return send_from_directory(FRONTEND_DIR, 'login.html')


@app.route('/api/logout', methods=['POST'])
def logout():
    session.clear()
    return jsonify({'success': True})

@app.route('/api/check-auth', methods=['GET'])
def check_auth():
    if 'user_id' in session:
        return jsonify({'authenticated': True, 'username': session['username'], 'role': session['role']})
    return jsonify({'authenticated': False}), 401

# ===== DASHBOARD =====
@app.route('/api/dashboard/stats', methods=['GET'])
def dashboard_stats():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    conn = get_db()
    total = conn.execute('SELECT SUM(total_quantity) as total FROM containers').fetchone()
    available = conn.execute('SELECT SUM(available_quantity) as available FROM containers').fetchone()
    customers = conn.execute('SELECT COUNT(*) as count FROM customers').fetchone()
    today = conn.execute('''
        SELECT COUNT(*) as count,
        SUM(CASE WHEN type = 'return' THEN quantity ELSE 0 END) as returns,
        SUM(CASE WHEN type = 'refill' THEN quantity ELSE 0 END) as refills,
        SUM(CASE WHEN type = 'rent' THEN quantity ELSE 0 END) as rents
        FROM transactions WHERE date(COALESCE(date, created_at)) = date('now', 'localtime')
    ''').fetchone()
    conn.close()
    return jsonify({
        'total_containers': total['total'] or 0,
        'available_containers': available['available'] or 0,
        'total_customers': customers['count'] or 0,
        'today_returns': today['returns'] or 0,
        'today_refills': today['refills'] or 0,
        'today_rents': today['rents'] or 0,
        'today_transactions': today['count'] or 0
    })

@app.route('/api/dashboard/recent', methods=['GET'])
def dashboard_recent():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    conn = get_db()
    recent = conn.execute('''
        SELECT t.*, c.name as customer_name, co.shape
        FROM transactions t JOIN customers c ON t.customer_id = c.id
        JOIN containers co ON t.container_id = co.id
        ORDER BY t.date DESC LIMIT 10
    ''').fetchall()
    conn.close()
    return jsonify([dict(row) for row in recent])

# ===== INVENTORY =====
@app.route('/api/inventory', methods=['GET'])
def get_inventory():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    conn = get_db()
    inventory = conn.execute('SELECT * FROM containers ORDER BY id').fetchall()
    conn.close()
    return jsonify([dict(row) for row in inventory])

@app.route('/api/inventory/<int:id>', methods=['PUT'])
def update_inventory(id):
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    if not is_manager():
        return jsonify({'error': 'Manager or Admin required'}), 403
    data = request.json
    total_quantity = data.get('total_quantity')
    available_quantity = data.get('available_quantity')
    price = data.get('price')
    conn = get_db()
    cursor = conn.cursor()
    if total_quantity is not None:
        cursor.execute('UPDATE containers SET total_quantity = ? WHERE id = ?', (total_quantity, id))
    if available_quantity is not None:
        cursor.execute('UPDATE containers SET available_quantity = ? WHERE id = ?', (available_quantity, id))
    if price is not None:
        cursor.execute('UPDATE containers SET price = ? WHERE id = ?', (price, id))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': 'Inventory updated!'})

@app.route('/api/inventory/<int:id>', methods=['DELETE'])
def delete_container(id):
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    if not is_manager():
        return jsonify({'error': 'Admin only'}), 403
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM containers WHERE id = ?', (id,))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': 'Container deleted!'})

@app.route('/api/inventory', methods=['POST'])
@limiter.limit("10 per hour")  
def add_container():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    if not is_manager():
        return jsonify({'error': 'Manager or Admin required'}), 403
    data = request.json
    shape = data.get('shape')
    price = data.get('price')
    total_quantity = data.get('total_quantity', 0)
    available_quantity = data.get('available_quantity', total_quantity)
    if not shape or price is None:
        return jsonify({'error': 'Shape and price are required'}), 400
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('INSERT INTO containers (shape, price, total_quantity, available_quantity) VALUES (?, ?, ?, ?)',
                   (shape, price, total_quantity, available_quantity))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': 'Product added!'})

# ===== CUSTOMERS =====
@app.route('/api/customers', methods=['GET'])
def get_customers():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    conn = get_db()
    customers = conn.execute('SELECT * FROM customers ORDER BY name').fetchall()
    conn.close()
    return jsonify([dict(row) for row in customers])

@app.route('/api/customers', methods=['POST'])
@limiter.limit("10 per hour")
def add_customer():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    if not is_manager():
        return jsonify({'error': 'Manager or Admin required'}), 403
    data = request.json
    name = data.get('name')
    contact = data.get('contact')
    address = data.get('address')
    container = data.get('container', '')
    ownership = data.get('ownership', 'Owned')
    if not name:
        return jsonify({'error': 'Name is required'}), 400
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('INSERT INTO customers (name, contact, address, container, ownership) VALUES (?, ?, ?, ?, ?)',
                   (name, contact, address, container, ownership))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': 'Customer added!'})

@app.route('/api/customers/<int:id>', methods=['PUT'])
def update_customer(id):
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    if not is_manager():
        return jsonify({'error': 'Manager or Admin required'}), 403
    data = request.json
    name = data.get('name')
    contact = data.get('contact')
    address = data.get('address')
    container = data.get('container', '')
    ownership = data.get('ownership', 'Owned')
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('UPDATE customers SET name=?, contact=?, address=?, container=?, ownership=? WHERE id=?',
                   (name, contact, address, container, ownership, id))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': 'Customer updated!'})

@app.route('/api/customers/<int:id>', methods=['DELETE'])
def delete_customer(id):
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    if not is_admin():
        return jsonify({'error': 'Admin only'}), 403
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute('DELETE FROM customers WHERE id=?', (id,))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': 'Customer deleted!'})

# ===== TRANSACTIONS =====
@app.route('/api/transactions', methods=['GET'])
def get_transactions():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    date_filter = request.args.get('date')
    
    conn = get_db()
    query = '''
        SELECT t.*, c.name as customer_name, c.id as customer_id, co.shape, co.price as price
        FROM transactions t 
        JOIN customers c ON t.customer_id = c.id
        JOIN containers co ON t.container_id = co.id
    '''
    params = []
    
    if date_filter:
        query += ' WHERE date(t.date) = date(?)'
        params.append(date_filter)
    
    query += ' ORDER BY t.date DESC'
    
    if not date_filter:
        query += ' LIMIT 100'
    
    transactions = conn.execute(query, params).fetchall()
    conn.close()
    return jsonify([dict(row) for row in transactions])

@app.route('/api/transactions', methods=['POST'])
@limiter.limit("10 per minute") 
def add_transaction():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    if not is_manager():
        return jsonify({'error': 'Manager or Admin required'}), 403
    data = request.json
    customer_id = data.get('customer_id')
    container_id = data.get('container_id')
    type = data.get('type')
    quantity = data.get('quantity')
    notes = data.get('notes', '')
    if not customer_id or not container_id or not type or not quantity:
        return jsonify({'error': 'Missing required fields'}), 400
    if type not in ['return', 'refill', 'rent']:
        return jsonify({'error': 'Invalid transaction type'}), 400
    conn = get_db()
    cursor = conn.cursor()
    container = cursor.execute('SELECT * FROM containers WHERE id = ?', (container_id,)).fetchone()
    if not container:
        conn.close()
        return jsonify({'error': 'Container not found'}), 404
    if type == 'return':
        new_available = container['available_quantity'] + quantity
        cursor.execute('UPDATE containers SET available_quantity = ? WHERE id = ?', (new_available, container_id))
    elif type == 'rent':
        if container['available_quantity'] < quantity:
            conn.close()
            return jsonify({'error': 'Not enough containers available'}), 400
        new_available = container['available_quantity'] - quantity
        cursor.execute('UPDATE containers SET available_quantity = ? WHERE id = ?', (new_available, container_id))
    cursor.execute('INSERT INTO transactions (customer_id, container_id, type, quantity, notes) VALUES (?, ?, ?, ?, ?)',
                   (customer_id, container_id, type, quantity, notes))
    conn.commit()
    conn.close()
    return jsonify({'success': True, 'message': 'Transaction recorded!'})

# ===== SALES =====
@app.route('/api/sales', methods=['GET'])
def get_all_sales():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    conn = get_db()
    sales = conn.execute('''
        SELECT ds.*
        FROM daily_sales ds
        ORDER BY ds.date DESC
        LIMIT 100
    ''').fetchall()
    conn.close()
    
    return jsonify([dict(row) for row in sales])

@app.route('/api/sales/daily', methods=['GET'])
def get_daily_sales():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    date = request.args.get('date')
    if not date:
        return jsonify({'error': 'Date parameter required'}), 400
    
    print(f"📊 GET /api/sales/daily?date={date}")
    
    conn = get_db()
    sale = conn.execute('SELECT * FROM daily_sales WHERE date = ?', (date,)).fetchone()
    
    result = {
        'date': date,
        'orders': [],
        'expenses': {},
        'km': {}
    }
    
    if sale:
        sale_dict = dict(sale)
        expense_items = conn.execute('SELECT * FROM expense_items WHERE sales_id = ?', (sale_dict['id'],)).fetchall()
        
        result['expenses'] = {
            'shop_in_charge': '',
            'washer': '',
            'driver': '',
            'driver_asst': '',
            'ulam': 0,
            'gas': 0,
            'other': 0
        }
        
        for item in expense_items:
            item_dict = dict(item)
            category = item_dict['category']
            amount = item_dict['amount']
            
            if category == 'ulam':
                result['expenses']['ulam'] = amount
            elif category == 'gas':
                result['expenses']['gas'] = amount
            elif category == 'other':
                result['expenses']['other'] = amount
            elif category == 'shop_in_charge':
                result['expenses']['shop_in_charge'] = item_dict.get('notes', '')
            elif category == 'washer':
                result['expenses']['washer'] = item_dict.get('notes', '')
            elif category == 'driver':
                result['expenses']['driver'] = item_dict.get('notes', '')
            elif category == 'driver_asst':
                result['expenses']['driver_asst'] = item_dict.get('notes', '')
        
        result['km'] = {
            'tds': sale_dict.get('tds_reading', 0),
            'start_km': sale_dict.get('start_km', 0),
            'end_km': sale_dict.get('end_km', 0)
        }
    
    conn.close()
    return jsonify(result)

@app.route('/api/sales/daily', methods=['POST'])
@limiter.limit("5 per minute") 
def save_daily_sales():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    if not is_manager():
        return jsonify({'error': 'Manager or Admin required'}), 403
    
    print("=== 📝 SAVE DAILY SALES POST CALLED ===")
    
    data = request.get_json()
    if not data:
        return jsonify({'error': 'Invalid JSON'}), 400
    
    date = data.get('date')
    if not date:
        return jsonify({'error': 'Date required'}), 400
    
    orders = data.get('orders', [])
    expenses = data.get('expenses', {})
    km = data.get('km', {})
    
    conn = get_db()
    cursor = conn.cursor()
    
    # Use each container's price from the database.
    container_prices = {
        row['id']: float(row['price'] or 0)
        for row in cursor.execute('SELECT id, price FROM containers').fetchall()
    }
    
    # Calculate totals
    total_containers = 0
    total_sales = 0.0
    for order in orders:
        quantity = order.get('quantity', 1)
        if quantity is None:
            quantity = 1
        container_id = order.get('container_id')
        try:
            container_id = int(container_id)
        except (TypeError, ValueError):
            pass
        price = container_prices.get(container_id)
        if price is None:
            # Unknown container: use the price sent by the page, else 0.
            try:
                price = float(order.get('price') or 0)
            except (TypeError, ValueError):
                price = 0.0
        total_containers += quantity
        total_sales += quantity * price
    
    total_expenses = (
        float(expenses.get('ulam', 0)) +
        float(expenses.get('gas', 0)) +
        float(expenses.get('other', 0))
    )
    
    actual_sales = total_sales - total_expenses
    
    print(f"📊 Total Containers: {total_containers}")
    print(f"💰 Total Sales: {total_sales}")
    print(f"💸 Total Expenses: {total_expenses}")
    
    # Check if daily sales record exists
    existing = cursor.execute('SELECT id FROM daily_sales WHERE date = ?', (date,)).fetchone()
    
    if existing:
        sales_id = existing['id']
        cursor.execute('''
            UPDATE daily_sales 
            SET sales = ?, total_containers = ?, expenses = ?, actual_sales = ?,
                tds_reading = ?, start_km = ?, end_km = ?, total_km = ?,
                driver = ?, driver_asst = ?, washer = ?, shop_in_charge = ?
            WHERE date = ?
        ''', (
            total_sales,
            total_containers,
            total_expenses,
            actual_sales,
            km.get('tds', 0),
            km.get('start_km', 0),
            km.get('end_km', 0),
            float(km.get('end_km', 0)) - float(km.get('start_km', 0)),
            expenses.get('driver', ''),
            expenses.get('driver_asst', ''),
            expenses.get('washer', ''),
            expenses.get('shop_in_charge', ''),
            date
        ))
        cursor.execute('DELETE FROM expense_items WHERE sales_id = ?', (sales_id,))
    else:
        cursor.execute('''
            INSERT INTO daily_sales 
            (date, sales, total_containers, expenses, actual_sales, 
             tds_reading, start_km, end_km, total_km,
             driver, driver_asst, washer, shop_in_charge)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            date,
            total_sales,
            total_containers,
            total_expenses,
            actual_sales,
            km.get('tds', 0),
            km.get('start_km', 0),
            km.get('end_km', 0),
            float(km.get('end_km', 0)) - float(km.get('start_km', 0)),
            expenses.get('driver', ''),
            expenses.get('driver_asst', ''),
            expenses.get('washer', ''),
            expenses.get('shop_in_charge', '')
        ))
        sales_id = cursor.lastrowid
    
    # Insert expense items for staff
    staff_fields = {
        'shop_in_charge': expenses.get('shop_in_charge', ''),
        'washer': expenses.get('washer', ''),
        'driver': expenses.get('driver', ''),
        'driver_asst': expenses.get('driver_asst', '')
    }
    
    for staff_name, staff_value in staff_fields.items():
        if staff_value:
            cursor.execute('''
                INSERT INTO expense_items (sales_id, category, amount, notes)
                VALUES (?, ?, 0, ?)
            ''', (sales_id, staff_name, staff_value))
    
    # Insert expense items for amounts
    expense_categories = {
        'ulam': expenses.get('ulam', 0),
        'gas': expenses.get('gas', 0),
        'other': expenses.get('other', 0)
    }
    
    for category, amount in expense_categories.items():
        if amount and float(amount) > 0:
            cursor.execute('''
                INSERT INTO expense_items (sales_id, category, amount, notes)
                VALUES (?, ?, ?, ?)
            ''', (sales_id, category, float(amount), ''))
    
    # Insert orders as transactions
    for order in orders:
        customer_id = order.get('customer_id')
        container_id = order.get('container_id', 1)
        order_type = order.get('type', 'refill')
        quantity = order.get('quantity', 1)
        
        if customer_id:
            cursor.execute('''
                INSERT INTO transactions (customer_id, container_id, type, quantity, notes)
                VALUES (?, ?, ?, ?, ?)
            ''', (customer_id, container_id, order_type, quantity, f'Auto-created from daily sales: {date}'))
    
    conn.commit()
    conn.close()
    
    return jsonify({
        'success': True,
        'message': 'Daily sales saved successfully!',
        'total_sales': total_sales,
        'total_containers': total_containers,
        'total_expenses': total_expenses,
        'actual_sales': actual_sales
    })

# ===== DAILY ORDERS =====
@app.route('/api/daily-orders', methods=['GET'])
def get_daily_orders():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    week_start = request.args.get('week_start')
    
    if not week_start:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT date('now', 'weekday 0', '-6 days')")
        week_start = cursor.fetchone()[0]
        conn.close()
    
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT date(?, '+6 days')", (week_start,))
    week_end = cursor.fetchone()[0]
    
    customers = cursor.execute('SELECT id, name, container, address FROM customers ORDER BY name').fetchall()
    
    result = []
    for customer in customers:
        orders = cursor.execute('''
            SELECT 
                strftime('%w', order_date) as day_num,
                SUM(quantity) as total_quantity
            FROM daily_orders
            WHERE customer_id = ?
                AND order_date >= ?
                AND order_date <= ?
            GROUP BY strftime('%w', order_date)
        ''', (customer['id'], week_start, week_end)).fetchall()
        
        days = {'Monday': 0, 'Tuesday': 0, 'Wednesday': 0, 'Thursday': 0, 'Friday': 0, 'Saturday': 0}
        
        for row in orders:
            day_num = row['day_num']
            quantity = row['total_quantity']
            
            day_map = {
                '1': 'Monday',
                '2': 'Tuesday',
                '3': 'Wednesday',
                '4': 'Thursday',
                '5': 'Friday',
                '6': 'Saturday'
            }
            
            day_name = day_map.get(day_num)
            if day_name and day_name in days:
                days[day_name] = quantity
        
        total = sum(days.values())
        days['weekly_total'] = total
        days['customer_id'] = customer['id']
        days['customer_name'] = customer['name']
        days['container'] = customer['container'] or ''
        days['address'] = customer['address'] or ''
        days['week_start'] = week_start
        days['week_end'] = week_end
        result.append(days)
    
    conn.close()
    return jsonify(result)

@app.route('/api/daily-orders', methods=['POST'])
def save_daily_order():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    if not is_admin():
        return jsonify({'error': 'Admin only'}), 403
    
    data = request.json
    customer_id = data.get('customer_id')
    order_date = data.get('order_date')
    quantity = data.get('quantity', 0)
    notes = data.get('notes', '')
    
    if not customer_id or not order_date:
        return jsonify({'error': 'Customer and date required'}), 400
    if quantity < 0:
        return jsonify({'error': 'Quantity cannot be negative'}), 400
    
    conn = get_db()
    cursor = conn.cursor()
    
    # ============================================
    # 1. SAVE THE ORDER
    # ============================================
    existing = cursor.execute('''
        SELECT id FROM daily_orders 
        WHERE customer_id = ? AND order_date = ?
    ''', (customer_id, order_date)).fetchone()
    
    if existing:
        cursor.execute('''
            UPDATE daily_orders 
            SET quantity = ?, notes = ?
            WHERE customer_id = ? AND order_date = ?
        ''', (quantity, notes, customer_id, order_date))
        order_id = existing['id']
        is_new = False
    else:
        cursor.execute('''
            INSERT INTO daily_orders (customer_id, order_date, quantity, notes)
            VALUES (?, ?, ?, ?)
        ''', (customer_id, order_date, quantity, notes))
        order_id = cursor.lastrowid
        is_new = True
    
    # ============================================
    # 2. AUTO-CREATE TRANSACTION FROM ORDER
    # ============================================
    if quantity > 0:
        # Delete existing transaction for this order (to avoid duplicates)
        cursor.execute('''
            DELETE FROM transactions 
            WHERE notes LIKE ? AND date LIKE ?
        ''', (f'%Order #{order_id}%', f'{order_date}%'))
        
        # Get container ID (default to 1)
        cursor.execute('SELECT id FROM containers LIMIT 1')
        container = cursor.fetchone()
        container_id = container['id'] if container else 1
        
        # Count customer's orders to determine type
        cursor.execute('''
            SELECT COUNT(*) FROM daily_orders 
            WHERE customer_id = ?
        ''', (customer_id,))
        order_count = cursor.fetchone()[0]
        
        # Determine transaction type
        if order_count <= 1:
            trans_type = 'rent'
            tx_notes = f'RENT - First time: {quantity} containers - Order #{order_id}'
        else:
            trans_type = 'refill'
            tx_notes = f'REFILL - {quantity} gallons - Order #{order_id}'
        
        # Create transaction
        cursor.execute('''
            INSERT INTO transactions (customer_id, container_id, type, quantity, date, notes)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (customer_id, container_id, trans_type, quantity, order_date + ' 10:00:00', tx_notes))
        tx_created = True
    else:
        tx_created = False
    
    conn.commit()
    conn.close()
    
    return jsonify({
        'success': True,
        'message': 'Order saved!' + (' Transaction created!' if tx_created else ''),
        'order_id': order_id,
        'transaction_created': tx_created
    })
# ===== REPORTS =====
@app.route('/api/reports/summary', methods=['GET'])
def get_reports_summary():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    conn = get_db()
    cursor = conn.cursor()
    
    today = datetime.now().date()
    week_start = today - timedelta(days=today.weekday())
    week_start_str = week_start.strftime('%Y-%m-%d')
    month_start = today.replace(day=1)
    month_start_str = month_start.strftime('%Y-%m-%d')
    today_str = today.strftime('%Y-%m-%d')
    
    inventory = cursor.execute('''
        SELECT 
            SUM(total_quantity) as total,
            SUM(available_quantity) as available,
            SUM(total_quantity - available_quantity) as rented
        FROM containers
    ''').fetchone()
    
    today_tx = cursor.execute('''
        SELECT 
            COUNT(*) as count,
            SUM(CASE WHEN type = 'return' THEN 1 ELSE 0 END) as returns,
            SUM(CASE WHEN type = 'refill' THEN 1 ELSE 0 END) as refills,
            SUM(CASE WHEN type = 'rent' THEN 1 ELSE 0 END) as rents
        FROM transactions
        WHERE date(COALESCE(date, created_at)) = ?
    ''', (today_str,)).fetchone()
    
    week_tx = cursor.execute('''
        SELECT 
            COUNT(*) as count,
            SUM(CASE WHEN type = 'return' THEN 1 ELSE 0 END) as returns,
            SUM(CASE WHEN type = 'refill' THEN 1 ELSE 0 END) as refills,
            SUM(CASE WHEN type = 'rent' THEN 1 ELSE 0 END) as rents
        FROM transactions
        WHERE date(COALESCE(date, created_at)) >= ? AND date(COALESCE(date, created_at)) <= ?
    ''', (week_start_str, today_str)).fetchone()
    
    month_tx = cursor.execute('''
        SELECT 
            COUNT(*) as count,
            SUM(CASE WHEN type = 'return' THEN 1 ELSE 0 END) as returns,
            SUM(CASE WHEN type = 'refill' THEN 1 ELSE 0 END) as refills,
            SUM(CASE WHEN type = 'rent' THEN 1 ELSE 0 END) as rents
        FROM transactions
        WHERE date(COALESCE(date, created_at)) >= ? AND date(COALESCE(date, created_at)) <= ?
    ''', (month_start_str, today_str)).fetchone()
    
    daily_breakdown = cursor.execute('''
        SELECT 
            date(COALESCE(date, created_at)) as date,
            COUNT(*) as total,
            SUM(CASE WHEN type = 'return' THEN 1 ELSE 0 END) as returns,
            SUM(CASE WHEN type = 'refill' THEN 1 ELSE 0 END) as refills,
            SUM(CASE WHEN type = 'rent' THEN 1 ELSE 0 END) as rents
        FROM transactions
        WHERE date(COALESCE(date, created_at)) >= date('now', '-30 days')
        GROUP BY date(COALESCE(date, created_at))
        ORDER BY date(COALESCE(date, created_at)) DESC
    ''').fetchall()
    
    top_customers = cursor.execute('''
        SELECT 
            c.name,
            COUNT(t.id) as transaction_count,
            SUM(t.quantity) as total_quantity
        FROM transactions t
        JOIN customers c ON t.customer_id = c.id
        WHERE date(COALESCE(t.date, t.created_at)) >= date('now', '-30 days')
        GROUP BY t.customer_id
        ORDER BY transaction_count DESC
        LIMIT 10
    ''').fetchall()
    
    conn.close()
    
    return jsonify({
        'inventory': {
            'total': inventory['total'] or 0,
            'available': inventory['available'] or 0,
            'rented': inventory['rented'] or 0
        },
        'today': {
            'count': today_tx['count'] or 0,
            'returns': today_tx['returns'] or 0,
            'refills': today_tx['refills'] or 0,
            'rents': today_tx['rents'] or 0
        },
        'week': {
            'count': week_tx['count'] or 0,
            'returns': week_tx['returns'] or 0,
            'refills': week_tx['refills'] or 0,
            'rents': week_tx['rents'] or 0
        },
        'month': {
            'count': month_tx['count'] or 0,
            'returns': month_tx['returns'] or 0,
            'refills': month_tx['refills'] or 0,
            'rents': month_tx['rents'] or 0
        },
        'daily_breakdown': [{
            'date': row['date'],
            'total': row['total'] or 0,
            'returns': row['returns'] or 0,
            'refills': row['refills'] or 0,
            'rents': row['rents'] or 0
        } for row in daily_breakdown],
        'top_customers': [{
            'name': row['name'],
            'transaction_count': row['transaction_count'] or 0,
            'total_quantity': row['total_quantity'] or 0
        } for row in top_customers]
    })

@app.route('/api/reports/volume-summary', methods=['GET'])
def get_volume_summary():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    week_start = request.args.get('week_start')
    
    if not week_start:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT date('now', 'weekday 0', '-6 days')")
        week_start = cursor.fetchone()[0]
        conn.close()
    
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT date(?, '+6 days')", (week_start,))
    week_end = cursor.fetchone()[0]
    
    cursor.execute('''
        SELECT 
            date,
            total_containers,
            sales,
            expenses,
            actual_sales
        FROM daily_sales
        WHERE date >= ? AND date <= ?
        ORDER BY date
    ''', (week_start, week_end))
    
    sales_data = cursor.fetchall()
    conn.close()
    
    if not sales_data:
        return jsonify({
            'total_containers': 0,
            'avg_daily': 0,
            'peak_day_containers': 0,
            'peak_day': None,
            'total_expenses': 0,
            'total_sales': 0,
            'total_actual': 0,
            'week_start': week_start,
            'week_end': week_end
        })
    
    total_containers = sum(row['total_containers'] or 0 for row in sales_data)
    total_expenses = sum(row['expenses'] or 0 for row in sales_data)
    total_sales = sum(row['sales'] or 0 for row in sales_data)
    total_actual = sum(row['actual_sales'] or 0 for row in sales_data)
    
    peak_day = None
    peak_containers = 0
    for row in sales_data:
        containers = row['total_containers'] or 0
        if containers > peak_containers:
            peak_containers = containers
            peak_day = row['date']
    
    avg_daily = total_containers / len(sales_data) if sales_data else 0
    
    return jsonify({
        'total_containers': total_containers,
        'avg_daily': round(avg_daily, 1),
        'peak_day_containers': peak_containers,
        'peak_day': peak_day,
        'total_expenses': total_expenses,
        'total_sales': total_sales,
        'total_actual': total_actual,
        'week_start': week_start,
        'week_end': week_end
    })

@app.route('/api/reports/volume-trend', methods=['GET'])
def get_volume_trend():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    week_start = request.args.get('week_start')
    
    if not week_start:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT date('now', 'weekday 0', '-6 days')")
        week_start = cursor.fetchone()[0]
        conn.close()
    
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT date(?, '+6 days')", (week_start,))
    week_end = cursor.fetchone()[0]
    
    cursor.execute('''
        SELECT 
            date,
            total_containers,
            sales,
            expenses,
            actual_sales
        FROM daily_sales
        WHERE date >= ? AND date <= ?
        ORDER BY date
    ''', (week_start, week_end))
    
    sales_data = cursor.fetchall()
    conn.close()
    
    dates = []
    containers = []
    sales = []
    expenses = []
    actual = []
    
    for row in sales_data:
        dates.append(row['date'])
        containers.append(row['total_containers'] or 0)
        sales.append(row['sales'] or 0)
        expenses.append(row['expenses'] or 0)
        actual.append(row['actual_sales'] or 0)
    
    return jsonify({
        'dates': dates,
        'containers': containers,
        'sales': sales,
        'expenses': expenses,
        'actual': actual,
        'week_start': week_start,
        'week_end': week_end
    })

@app.route('/api/reports/staff-expenses', methods=['GET'])
def get_staff_expenses():
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    
    week_start = request.args.get('week_start')
    
    if not week_start:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT date('now', 'weekday 0', '-6 days')")
        week_start = cursor.fetchone()[0]
        conn.close()
    
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT date(?, '+6 days')", (week_start,))
    week_end = cursor.fetchone()[0]
    
    # Get staff data from expense_items table
    cursor.execute('''
        SELECT 
            ds.date,
            ei.category as role,
            ei.notes as name,
            ds.sales,
            ds.total_km
        FROM expense_items ei
        JOIN daily_sales ds ON ei.sales_id = ds.id
        WHERE ds.date >= ? AND ds.date <= ?
            AND ei.category IN ('shop_in_charge', 'washer', 'driver', 'driver_asst')
        ORDER BY ds.date DESC
    ''', (week_start, week_end))
    
    staff_rows = cursor.fetchall()
    
    # Get expenses breakdown
    cursor.execute('''
        SELECT 
            ei.category,
            SUM(ei.amount) as total
        FROM expense_items ei
        JOIN daily_sales ds ON ei.sales_id = ds.id
        WHERE ds.date >= ? AND ds.date <= ?
            AND ei.category IN ('ulam', 'gas', 'other')
        GROUP BY ei.category
    ''', (week_start, week_end))
    
    expense_rows = cursor.fetchall()
    conn.close()
    
    # Format staff data
    staff_list = []
    role_map = {
        'shop_in_charge': 'In-Charge',
        'washer': 'Washer',
        'driver': 'Driver',
        'driver_asst': 'Assistant'
    }
    
    for row in staff_rows:
        if row['name']:  # Only include if name exists
            staff_list.append({
                'date': row['date'],
                'name': row['name'],
                'role': role_map.get(row['role'], row['role']),
                'sales': row['sales'] or 0,
                'km': row['total_km'] or 0
            })
    
    # Format expenses
    expenses = {'ulam': 0, 'gas': 0, 'other': 0}
    for row in expense_rows:
        category = row['category']
        if category in expenses:
            expenses[category] = row['total'] or 0
    
    return jsonify({
        'staff_data': staff_list,
        'expenses': expenses,
        'week_start': week_start,
        'week_end': week_end
    })

# ===== DELETE DAILY SALES =====
@app.route('/api/sales/daily/<date>', methods=['DELETE'])
def delete_daily_sales(date):
    if 'user_id' not in session:
        return jsonify({'error': 'Not authenticated'}), 401
    if not is_manager():
        return jsonify({'error': 'Manager or Admin required'}), 403
    
    conn = get_db()
    cursor = conn.cursor()
    
    sale = cursor.execute('SELECT id FROM daily_sales WHERE date = ?', (date,)).fetchone()
    if not sale:
        conn.close()
        return jsonify({'error': 'No data found for this date'}), 404
    
    sales_id = sale['id']
    cursor.execute('DELETE FROM expense_items WHERE sales_id = ?', (sales_id,))
    cursor.execute('DELETE FROM daily_sales WHERE id = ?', (sales_id,))
    cursor.execute('DELETE FROM transactions WHERE date LIKE ?', (date + '%',))
    
    conn.commit()
    conn.close()
    
    return jsonify({'success': True, 'message': 'Data cleared for ' + date})

# ===== SECURITY HEADERS =====
@app.after_request
def add_security_headers(response):
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['X-XSS-Protection'] = '1; mode=block'
    response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
    response.headers['Permissions-Policy'] = 'geolocation=(), microphone=(), camera=()'
    return response

# ===== MAIN =====
if __name__ == '__main__':
    port = int(os.environ.get('PORT', '5000'))
    print(' Starting Flask server...')
    print(' Open http://localhost:' + str(port) + ' in your browser')
    print(' Database: ' + DB_PATH)
    app.run(host='0.0.0.0', port=port, debug=False)