import os
import io
import csv
import sqlite3
import hmac
import hashlib
import json
import base64
import uuid
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, render_template_string, Response, session, redirect, url_for

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "licensing_server.db")
LICENSE_HMAC_SECRET = b"ProMailerSecureActivationSecretKey2026!#"

# Deterministic fallback secret key so multi-worker WSGI processes share session cookies seamlessly
app.secret_key = (
    os.environ.get("PROMAILER_SECRET_KEY")
    or hashlib.sha256(LICENSE_HMAC_SECRET + b":admin-session-v1").hexdigest()
)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.permanent_session_lifetime = timedelta(hours=12)

ADMIN_USERNAME = os.environ.get("PROMAILER_ADMIN_USER", "admin!@#45")
ADMIN_PASSWORD = os.environ.get("PROMAILER_ADMIN_PASS", "admin@1234")

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS licenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            license_key TEXT UNIQUE NOT NULL,
            customer_name TEXT,
            duration_days INTEGER NOT NULL,
            activated_at TEXT,
            expires_at TEXT,
            machine_id TEXT DEFAULT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS unsubscribed_contacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            license_key TEXT NOT NULL,
            email TEXT NOT NULL,
            unsubscribed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(license_key, email)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS email_blasts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            license_key TEXT NOT NULL,
            customer_name TEXT DEFAULT '',
            task_id TEXT DEFAULT '',
            sent_count INTEGER DEFAULT 0,
            failed_count INTEGER DEFAULT 0,
            total_count INTEGER DEFAULT 0,
            provider TEXT DEFAULT '',
            blast_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cursor.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_email_blasts_lic_task
        ON email_blasts (license_key, task_id)
        WHERE task_id != ''
    """)
    conn.commit()
    conn.close()

# Auto-initialize database tables on module load (required for Gunicorn/WSGI)
try:
    init_db()
except Exception as e:
    print(f"Warning: init_db failed: {e}")

def sign_license_payload(payload: dict) -> str:
    # Sort keys to ensure deterministic JSON representation
    payload_bytes = json.dumps(payload, sort_keys=True).encode('utf-8')
    signature = hmac.new(LICENSE_HMAC_SECRET, payload_bytes, hashlib.sha256).digest()
    
    token_data = {
        "payload": payload,
        "signature": base64.b64encode(signature).decode('utf-8')
    }
    return base64.b64encode(json.dumps(token_data).encode('utf-8')).decode('utf-8')

# HTML Template for Web Admin Dashboard (Sleek dark theme)
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>ProMailer Pro | Licensing System Command Center</title>
    <style>
        :root {
            --bg-color: #12131a;
            --card-color: #1a1b27;
            --border-color: #252637;
            --text-color: #e8eaf0;
            --primary: #5865f2;
            --primary-hover: #4752c4;
            --success: #43b581;
            --danger: #ed4245;
            --warning: #f0a500;
        }
        body {
            background-color: var(--bg-color);
            color: var(--text-color);
            font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
            margin: 0;
            padding: 40px 20px;
        }
        .container {
            max-width: 1280px;
            margin: 0 auto;
            padding-bottom: 140px;
        }
        header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 2px solid var(--primary);
            padding-bottom: 20px;
            margin-bottom: 40px;
        }
        h1 {
            margin: 0;
            color: var(--primary);
            font-size: 28px;
            font-weight: 700;
        }
        h2 {
            font-size: 20px;
            margin-top: 0;
            margin-bottom: 20px;
        }
        .card {
            background-color: var(--card-color);
            border: 1px solid var(--border-color);
            border-radius: 8px;
            padding: 24px;
            margin-bottom: 30px;
        }
        .form-group {
            margin-bottom: 15px;
        }
        label {
            display: block;
            margin-bottom: 8px;
            font-weight: 600;
            font-size: 14px;
        }
        input, select {
            width: 100%;
            padding: 10px;
            background-color: var(--bg-color);
            border: 1px solid var(--border-color);
            border-radius: 6px;
            color: white;
            box-sizing: border-box;
            font-size: 14px;
        }
        input:focus, select:focus {
            outline: none;
            border-color: var(--primary);
        }
        button {
            background-color: var(--primary);
            color: white;
            border: none;
            padding: 12px 24px;
            border-radius: 6px;
            font-weight: 600;
            cursor: pointer;
            font-size: 14px;
            transition: background 0.2s;
        }
        button:hover {
            background-color: var(--primary-hover);
        }
        table {
            width: 100%;
            border-collapse: collapse;
            margin-top: 15px;
        }
        th, td {
            text-align: left;
            padding: 10px 8px;
            border-bottom: 1px solid var(--border-color);
            font-size: 13px;
        }
        .key-link {
            color: #00d4aa;
            text-decoration: none;
        }
        .key-link:hover {
            text-decoration: underline;
        }
        th {
            background-color: var(--bg-color);
            font-weight: 600;
            white-space: nowrap;
        }
        tr:hover {
            background-color: rgba(255, 255, 255, 0.02);
        }
        .status-badge {
            padding: 4px 8px;
            border-radius: 4px;
            font-size: 12px;
            font-weight: 600;
            white-space: nowrap;
        }
        .status-active {
            background-color: rgba(67, 181, 129, 0.2);
            color: var(--success);
        }
        .status-pending {
            background-color: rgba(240, 165, 0, 0.2);
            color: var(--warning);
        }
        .status-expired {
            background-color: rgba(237, 66, 69, 0.2);
            color: var(--danger);
        }
        .key-cell {
            font-family: 'Courier New', Courier, monospace;
            color: #00d4aa;
            font-weight: bold;
            white-space: nowrap;
        }
        .pagination {
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 10px;
            margin-top: 16px;
            padding-top: 12px;
            border-top: 1px solid var(--border-color);
        }
        .page-info {
            font-size: 13px;
            color: #8e92a4;
        }
        .page-links {
            display: flex;
            gap: 6px;
            flex-wrap: wrap;
        }
        .page-btn {
            padding: 6px 12px;
            border-radius: 6px;
            background-color: var(--bg-color);
            border: 1px solid var(--border-color);
            color: var(--text-color);
            text-decoration: none;
            font-size: 13px;
            font-weight: 600;
        }
        .page-btn:hover {
            border-color: var(--primary);
        }
        .page-btn.active {
            background-color: var(--primary);
            border-color: var(--primary);
            color: white;
        }
        .page-btn.disabled {
            opacity: 0.4;
            pointer-events: none;
        }
        .stats-grid {
            display: grid;
            grid-template-columns: repeat(4, 1fr);
            gap: 16px;
            margin-bottom: 30px;
        }
        .stat-card {
            background-color: var(--card-color);
            border: 1px solid var(--border-color);
            border-radius: 8px;
            padding: 18px 20px;
        }
        .stat-label {
            font-size: 12px;
            color: #8e92a4;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            margin-bottom: 6px;
        }
        .stat-value {
            font-size: 26px;
            font-weight: 700;
            color: var(--text-color);
        }
        .toolbar {
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 12px;
            margin-bottom: 16px;
        }
        .btn-sm {
            padding: 8px 14px;
            font-size: 13px;
            text-decoration: none;
            display: inline-block;
            border-radius: 6px;
            font-weight: 600;
            color: white;
            background-color: var(--primary);
        }
        .btn-sm:hover {
            background-color: var(--primary-hover);
        }
        .btn-success {
            background-color: var(--success);
        }
        .btn-success:hover {
            background-color: #36986b;
        }
        .tabs {
            display: flex;
            gap: 10px;
            margin-bottom: 16px;
            border-bottom: 1px solid var(--border-color);
            padding-bottom: 10px;
        }
        .tab-btn {
            background: transparent;
            border: 1px solid var(--border-color);
            color: #a0a4b8;
            padding: 8px 16px;
            border-radius: 6px;
            cursor: pointer;
            font-size: 13px;
            font-weight: 600;
        }
        .tab-btn.active {
            background-color: var(--primary);
            border-color: var(--primary);
            color: white;
        }
        .tab-panel {
            display: none;
        }
        .tab-panel.active {
            display: block;
        }
        @media (max-width: 800px) {
            .stats-grid { grid-template-columns: repeat(2, 1fr); }
        }
    </style>
</head>
<body>
    <div class="container">
        <header>
            <div>
                <h1>✉ ProMailer Pro</h1>
                <div style="color: #7289da; font-size: 14px; margin-top: 5px;">Licensing System Control Panel</div>
            </div>
            <div style="display: flex; align-items: center; gap: 10px;">
                <span class="status-badge status-active">● Active Operations</span>
                <a href="/admin/logout" class="btn-sm" style="background-color: #2c2f3f; border: 1px solid var(--border-color);">Logout</a>
            </div>
        </header>

        <div class="stats-grid">
            <div class="stat-card">
                <div class="stat-label">Total Licenses</div>
                <div class="stat-value">{{ summary.total_licenses }}</div>
            </div>
            <div class="stat-card">
                <div class="stat-label">Active Licenses</div>
                <div class="stat-value" style="color: var(--success);">{{ summary.active_licenses }}</div>
            </div>
            <div class="stat-card">
                <div class="stat-label">Total Emails Blasted</div>
                <div class="stat-value" style="color: var(--primary);">{{ summary.total_emails_sent }}</div>
            </div>
            <div class="stat-card">
                <div class="stat-label">Total Unsubscribed</div>
                <div class="stat-value" style="color: var(--warning);">{{ summary.total_unsubscribed }}</div>
            </div>
        </div>

        <div class="card">
            <h2>🔑 Issue New License Key</h2>
            <form action="/admin/create" method="POST">
                <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 20px;">
                    <div class="form-group">
                        <label for="name">Customer/Client Name</label>
                        <input type="text" id="name" name="customer_name" required placeholder="e.g. John Doe Enterprises">
                    </div>
                    <div class="form-group">
                        <label for="duration">License Duration (Days)</label>
                        <input type="number" id="duration" name="duration_days" min="1" value="30" required placeholder="e.g. 30">
                    </div>
                    <div class="form-group" style="display: flex; align-items: flex-end;">
                        <button type="submit" style="width: 100%;">Create License Key</button>
                    </div>
                </div>
            </form>
        </div>

        <div class="card">
            <div class="toolbar">
                <h2 style="margin: 0;">📋 Active Licenses & Blast Usage</h2>
                <a class="btn-sm btn-success" href="/admin/report/summary.csv{% if selected_lic %}?lic={{ selected_lic }}{% endif %}">⬇ Download License & Blast Summary (CSV)</a>
            </div>
            <div style="overflow-x: auto;">
            <table>
                <thead>
                    <tr>
                        <th>License Key</th>
                        <th>Client</th>
                        <th>Duration</th>
                        <th>Blasts</th>
                        <th>Emails Sent</th>
                        <th>Unsubscribed</th>
                        <th>Hardware Lock (ID)</th>
                        <th>Activated At</th>
                        <th>Expires At</th>
                        <th>Status</th>
                        <th>Action</th>
                    </tr>
                </thead>
                <tbody>
                    {% for lic in licenses %}
                    <tr>
                        <td class="key-cell"><a class="key-link" href="/admin?page={{ lic_pag.page }}&tab={{ active_tab }}&lic={{ lic.license_key }}#reports" title="Filter Tracking & Reports by this key">{{ lic.license_key }}</a></td>
                        <td>{{ lic.customer_name }}</td>
                        <td style="white-space: nowrap;">{{ lic.duration_days }} days</td>
                        <td>{{ lic.blast_runs }}</td>
                        <td><strong style="color: var(--success);">{{ lic.emails_sent }}</strong>{% if lic.emails_failed %} <span style="color: var(--danger); font-size: 11px;">({{ lic.emails_failed }} failed)</span>{% endif %}</td>
                        <td><span style="color: var(--warning); font-weight: 600;">{{ lic.unsub_count }}</span></td>
                        <td style="font-size: 11px; max-width: 110px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;">
                            {{ lic.machine_id or "Not Bound" }}
                        </td>
                        <td style="font-size: 12px; white-space: nowrap;">{{ lic.activated_at_short }}</td>
                        <td style="font-size: 12px; white-space: nowrap;">{{ lic.expires_at_short }}</td>
                        <td>
                            {% if not lic.activated_at %}
                                <span class="status-badge status-pending">Pending</span>
                            {% elif lic.is_expired %}
                                <span class="status-badge status-expired">Expired</span>
                            {% else %}
                                <span class="status-badge status-active">Active</span>
                            {% endif %}
                        </td>
                        <td>
                            <form action="/admin/delete/{{ lic.id }}" method="POST" style="margin:0;">
                                <button type="submit" style="background-color: var(--danger); padding: 6px 12px; font-size: 12px;">Delete</button>
                            </form>
                        </td>
                    </tr>
                    {% endfor %}
                </tbody>
            </table>
            </div>
            {% if lic_pag.total > 0 %}
            <div class="pagination">
                <div class="page-info">Showing {{ lic_pag.start }}–{{ lic_pag.end }} of {{ lic_pag.total }} licenses</div>
                {% if lic_pag.pages > 1 %}
                <div class="page-links">
                    <a class="page-btn {% if lic_pag.page <= 1 %}disabled{% endif %}" href="/admin?page={{ lic_pag.page - 1 }}&bpage={{ blast_pag.page }}&upage={{ unsub_pag.page }}&tab={{ active_tab }}{% if selected_lic %}&lic={{ selected_lic }}{% endif %}">Prev</a>
                    {% for p in range(1, lic_pag.pages + 1) %}
                    <a class="page-btn {% if p == lic_pag.page %}active{% endif %}" href="/admin?page={{ p }}&bpage={{ blast_pag.page }}&upage={{ unsub_pag.page }}&tab={{ active_tab }}{% if selected_lic %}&lic={{ selected_lic }}{% endif %}">{{ p }}</a>
                    {% endfor %}
                    <a class="page-btn {% if lic_pag.page >= lic_pag.pages %}disabled{% endif %}" href="/admin?page={{ lic_pag.page + 1 }}&bpage={{ blast_pag.page }}&upage={{ unsub_pag.page }}&tab={{ active_tab }}{% if selected_lic %}&lic={{ selected_lic }}{% endif %}">Next</a>
                </div>
                {% endif %}
            </div>
            {% endif %}
        </div>

        <div class="card" id="reports">
            <div class="toolbar">
                <h2 style="margin: 0;">📊 Tracking & Reports</h2>
                <form method="GET" action="/admin#reports" style="display: flex; gap: 8px; align-items: center; margin: 0;">
                    <input type="hidden" name="page" value="{{ lic_pag.page }}">
                    <input type="hidden" name="tab" id="filter-tab-input" value="{{ active_tab }}">
                    <input type="text" name="lic" value="{{ selected_lic }}" placeholder="Search License Key or Client..." style="width: 260px;">
                    <button type="submit" style="padding: 9px 16px; font-size: 13px;">Filter</button>
                    {% if selected_lic %}
                    <a href="/admin?page={{ lic_pag.page }}&tab={{ active_tab }}#reports" class="btn-sm" style="background-color: #2c2f3f;">Reset</a>
                    {% endif %}
                </form>
            </div>

            <div class="tabs">
                <button type="button" class="tab-btn {% if active_tab == 'blasts' %}active{% endif %}" onclick="switchTab('blasts', this)">🚀 Email Blast Logs ({{ blast_pag.total }})</button>
                <button type="button" class="tab-btn {% if active_tab == 'unsubs' %}active{% endif %}" onclick="switchTab('unsubs', this)">🚫 Unsubscribed Contacts ({{ unsub_pag.total }})</button>
            </div>

            <div id="tab-blasts" class="tab-panel {% if active_tab == 'blasts' %}active{% endif %}">
                <div class="toolbar" style="margin-bottom: 10px;">
                    <span style="color: #8e92a4; font-size: 13px;">Tracks email blasts reported per license key.</span>
                    <a class="btn-sm btn-success" href="/admin/report/blasts.csv{% if selected_lic %}?lic={{ selected_lic }}{% endif %}">⬇ Download Blast Report (CSV)</a>
                </div>
                <div style="overflow-x: auto;">
                <table>
                    <thead>
                        <tr>
                            <th>License Key</th>
                            <th>Client</th>
                            <th>Sent</th>
                            <th>Failed</th>
                            <th>Total Target</th>
                            <th>Provider</th>
                            <th>Last Updated</th>
                        </tr>
                    </thead>
                    <tbody>
                        {% for b in blasts %}
                        <tr>
                            <td class="key-cell">{{ b.license_key }}</td>
                            <td>{{ b.customer_name or "-" }}</td>
                            <td style="color: var(--success); font-weight: 600;">{{ b.sent_count }}</td>
                            <td style="color: var(--danger);">{{ b.failed_count }}</td>
                            <td>{{ b.total_count }}</td>
                            <td>{{ b.provider or "-" }}</td>
                            <td style="font-size: 12px; white-space: nowrap;">{{ b.updated_at or b.blast_at }}</td>
                        </tr>
                        {% else %}
                        <tr><td colspan="7" style="text-align: center; color: #8e92a4;">No email blasts recorded yet.</td></tr>
                        {% endfor %}
                    </tbody>
                </table>
                </div>
                {% if blast_pag.total > 0 %}
                <div class="pagination">
                    <div class="page-info">Showing {{ blast_pag.start }}–{{ blast_pag.end }} of {{ blast_pag.total }} blast logs</div>
                    {% if blast_pag.pages > 1 %}
                    <div class="page-links">
                        <a class="page-btn {% if blast_pag.page <= 1 %}disabled{% endif %}" href="/admin?page={{ lic_pag.page }}&bpage={{ blast_pag.page - 1 }}&upage={{ unsub_pag.page }}&tab=blasts{% if selected_lic %}&lic={{ selected_lic }}{% endif %}">Prev</a>
                        {% for p in range(1, blast_pag.pages + 1) %}
                        <a class="page-btn {% if p == blast_pag.page %}active{% endif %}" href="/admin?page={{ lic_pag.page }}&bpage={{ p }}&upage={{ unsub_pag.page }}&tab=blasts{% if selected_lic %}&lic={{ selected_lic }}{% endif %}">{{ p }}</a>
                        {% endfor %}
                        <a class="page-btn {% if blast_pag.page >= blast_pag.pages %}disabled{% endif %}" href="/admin?page={{ lic_pag.page }}&bpage={{ blast_pag.page + 1 }}&upage={{ unsub_pag.page }}&tab=blasts{% if selected_lic %}&lic={{ selected_lic }}{% endif %}">Next</a>
                    </div>
                    {% endif %}
                </div>
                {% endif %}
            </div>

            <div id="tab-unsubs" class="tab-panel {% if active_tab == 'unsubs' %}active{% endif %}">
                <div class="toolbar" style="margin-bottom: 10px;">
                    <span style="color: #8e92a4; font-size: 13px;">Contacts who clicked the #UNSUBSCRIBE# link or One-Click unsubscribe.</span>
                    <a class="btn-sm btn-success" href="/admin/report/unsubscribed.csv{% if selected_lic %}?lic={{ selected_lic }}{% endif %}">⬇ Download Unsubscribe Report (CSV)</a>
                </div>
                <div style="overflow-x: auto;">
                <table>
                    <thead>
                        <tr>
                            <th>Email Address</th>
                            <th>License Key / Client</th>
                            <th>Unsubscribed At</th>
                            <th>Action</th>
                        </tr>
                    </thead>
                    <tbody>
                        {% for u in unsubs %}
                        <tr>
                            <td>{{ u.email }}</td>
                            <td class="key-cell">{{ u.license_key }}</td>
                            <td style="font-size: 12px; white-space: nowrap;">{{ u.unsubscribed_at }}</td>
                            <td>
                                <form action="/admin/unsubscribed/delete" method="POST" style="margin:0;">
                                    <input type="hidden" name="email" value="{{ u.email }}">
                                    <button type="submit" style="background-color: var(--danger); padding: 5px 10px; font-size: 12px;">Remove</button>
                                </form>
                            </td>
                        </tr>
                        {% else %}
                        <tr><td colspan="4" style="text-align: center; color: #8e92a4;">No unsubscribed contacts recorded yet.</td></tr>
                        {% endfor %}
                    </tbody>
                </table>
                </div>
                {% if unsub_pag.total > 0 %}
                <div class="pagination">
                    <div class="page-info">Showing {{ unsub_pag.start }}–{{ unsub_pag.end }} of {{ unsub_pag.total }} unsubscribed contacts</div>
                    {% if unsub_pag.pages > 1 %}
                    <div class="page-links">
                        <a class="page-btn {% if unsub_pag.page <= 1 %}disabled{% endif %}" href="/admin?page={{ lic_pag.page }}&bpage={{ blast_pag.page }}&upage={{ unsub_pag.page - 1 }}&tab=unsubs{% if selected_lic %}&lic={{ selected_lic }}{% endif %}">Prev</a>
                        {% for p in range(1, unsub_pag.pages + 1) %}
                        <a class="page-btn {% if p == unsub_pag.page %}active{% endif %}" href="/admin?page={{ lic_pag.page }}&bpage={{ blast_pag.page }}&upage={{ p }}&tab=unsubs{% if selected_lic %}&lic={{ selected_lic }}{% endif %}">{{ p }}</a>
                        {% endfor %}
                        <a class="page-btn {% if unsub_pag.page >= unsub_pag.pages %}disabled{% endif %}" href="/admin?page={{ lic_pag.page }}&bpage={{ blast_pag.page }}&upage={{ unsub_pag.page + 1 }}&tab=unsubs{% if selected_lic %}&lic={{ selected_lic }}{% endif %}">Next</a>
                    </div>
                    {% endif %}
                </div>
                {% endif %}
            </div>
        </div>
    </div>
    <script>
        function switchTab(tabName, btn) {
            document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
            document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
            document.getElementById('tab-' + tabName).classList.add('active');
            btn.classList.add('active');
            var inp = document.getElementById('filter-tab-input');
            if (inp) inp.value = tabName;
        }
    </script>
</body>
</html>
"""

# API ENDPOINT for activation request
@app.route('/api/activate', methods=['POST'])
def api_activate():
    data = request.json
    if not data:
        return jsonify({"status": "error", "message": "Missing JSON payload"}), 400
        
    license_key = data.get('license_key')
    machine_id = data.get('machine_id')
    
    if not license_key or not machine_id:
        return jsonify({"status": "error", "message": "Missing license_key or machine_id"}), 400

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    
    cursor.execute("SELECT * FROM licenses WHERE license_key = ?", (license_key,))
    lic = cursor.fetchone()
    
    if not lic:
        conn.close()
        return jsonify({"status": "error", "message": "Invalid license key."}), 400
        
    # Check hardware lock binding
    if lic['machine_id'] and lic['machine_id'] != machine_id:
        conn.close()
        return jsonify({"status": "error", "message": "This license key is already bound to another computer."}), 400
        
    # Expiration Calculation
    activated_at = lic['activated_at']
    expires_at = lic['expires_at']
    
    if not activated_at:
        # First-time activation
        now_dt = datetime.utcnow()
        exp_dt = now_dt + timedelta(days=lic['duration_days'])
        
        activated_at = now_dt.isoformat()
        expires_at = exp_dt.isoformat()
        
        cursor.execute(
            "UPDATE licenses SET activated_at = ?, expires_at = ?, machine_id = ? WHERE id = ?",
            (activated_at, expires_at, machine_id, lic['id'])
        )
        conn.commit()
    else:
        # Already activated before, verify status is not expired
        exp_dt = datetime.fromisoformat(expires_at)
        if datetime.utcnow() >= exp_dt:
            conn.close()
            return jsonify({"status": "error", "message": "This license key has expired."}), 400

    conn.close()

    # Generate the cryptographic license token for local verification
    payload = {
        "license_key": license_key,
        "customer_name": lic["customer_name"],
        "machine_id": machine_id,
        "expiry": expires_at
    }
    
    token = sign_license_payload(payload)
    
    return jsonify({
        "status": "success",
        "license_token": token,
        "expiry": expires_at
    })

# ── Unsubscribe Webhook (Fired automatically by Gmail One-Click or user click) ──
@app.route('/unsubscribe', methods=['GET', 'POST'])
def handle_unsubscribe():
    email = request.args.get('email') or request.form.get('email')
    lic_key = (request.args.get('lic') or request.form.get('lic') or 'GLOBAL').strip()
    
    if email:
        clean_email = email.strip().lower()
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # Check if lic_key matches either license_key or customer_name
        cursor.execute("SELECT license_key, customer_name FROM licenses WHERE license_key = ? OR customer_name = ?", (lic_key, lic_key))
        lic_row = cursor.fetchone()
        
        # Insert for the passed lic_key
        cursor.execute(
            "INSERT OR IGNORE INTO unsubscribed_contacts (license_key, email) VALUES (?, ?)",
            (lic_key, clean_email)
        )
        
        # Also link to associated license_key and customer_name to ensure desktop auto-sync finds it
        if lic_row:
            if lic_row['license_key'] and lic_row['license_key'].strip() != lic_key:
                cursor.execute(
                    "INSERT OR IGNORE INTO unsubscribed_contacts (license_key, email) VALUES (?, ?)",
                    (lic_row['license_key'].strip(), clean_email)
                )
            if lic_row['customer_name'] and lic_row['customer_name'].strip() != lic_key:
                cursor.execute(
                    "INSERT OR IGNORE INTO unsubscribed_contacts (license_key, email) VALUES (?, ?)",
                    (lic_row['customer_name'].strip(), clean_email)
                )

        conn.commit()
        conn.close()

    if request.method == 'POST':
        return jsonify({"status": "success", "message": "Unsubscribed"}), 200

    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Unsubscribed</title>
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <style>
            body { background: #12131a; color: #e8eaf0; font-family: 'Segoe UI', system-ui, sans-serif; text-align: center; padding: 80px 20px; }
            .card { background: #1a1b27; border: 1px solid #252637; border-radius: 10px; max-width: 480px; margin: 0 auto; padding: 40px 30px; box-shadow: 0 10px 30px rgba(0,0,0,0.5); }
            h2 { color: #43b581; margin-top: 0; font-size: 22px; }
            p { color: #a0a4b8; font-size: 14px; line-height: 1.6; }
        </style>
    </head>
    <body>
        <div class="card">
            <h2>Successfully Unsubscribed</h2>
            <p>Your email address has been removed from this mailing list. You will not receive any further emails from this sender.</p>
        </div>
    </body>
    </html>
    """, 200

# ── API for Desktop App to Auto-Sync Unsubscribed List ──
@app.route('/api/unsubscribed', methods=['GET'])
def api_get_unsubscribed():
    try:
        init_db()
        lic_key = request.args.get('lic', '').strip()
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        if lic_key:
            cursor.execute("SELECT license_key, customer_name FROM licenses WHERE license_key = ? OR customer_name = ?", (lic_key, lic_key))
            lic_row = cursor.fetchone()
            keys = {lic_key, 'GLOBAL'}
            if lic_row:
                if lic_row['license_key']:
                    keys.add(lic_row['license_key'].strip())
                if lic_row['customer_name']:
                    keys.add(lic_row['customer_name'].strip())
            
            placeholders = ','.join(['?'] * len(keys))
            cursor.execute(
                f"SELECT email, datetime(unsubscribed_at, 'localtime') as unsubscribed_at FROM unsubscribed_contacts WHERE license_key IN ({placeholders}) ORDER BY unsubscribed_at DESC",
                tuple(keys)
            )
        else:
            cursor.execute(
                "SELECT email, datetime(unsubscribed_at, 'localtime') as unsubscribed_at FROM unsubscribed_contacts ORDER BY unsubscribed_at DESC"
            )
            
        rows = cursor.fetchall()
        conn.close()
        
        return jsonify({
            "status": "success",
            "count": len(rows),
            "emails": [dict(r) for r in rows]
        })
    except Exception as e:
        return jsonify({
            "status": "error",
            "message": str(e)
        }), 500

@app.route('/api/unsubscribed/delete', methods=['POST'])
def api_delete_unsubscribed():
    try:
        init_db()
        data = request.json or request.form or {}
        lic_key = data.get('lic', '').strip()
        email = data.get('email', '').strip().lower()
        if email:
            conn = sqlite3.connect(DB_PATH)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            if lic_key:
                cursor.execute("SELECT license_key, customer_name FROM licenses WHERE license_key = ? OR customer_name = ?", (lic_key, lic_key))
                lic_row = cursor.fetchone()
                keys = {lic_key, 'GLOBAL'}
                if lic_row:
                    if lic_row['license_key']:
                        keys.add(lic_row['license_key'].strip())
                    if lic_row['customer_name']:
                        keys.add(lic_row['customer_name'].strip())
                placeholders = ','.join(['?'] * len(keys))
                cursor.execute(
                    f"DELETE FROM unsubscribed_contacts WHERE LOWER(email) = ? AND license_key IN ({placeholders})",
                    (email, *tuple(keys))
                )
            else:
                cursor.execute(
                    "DELETE FROM unsubscribed_contacts WHERE LOWER(email) = ?",
                    (email,)
                )
            conn.commit()
            conn.close()
        return jsonify({"status": "success", "message": f"Removed {email}"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route('/api/unsubscribed/clear', methods=['POST'])
def api_clear_unsubscribed():
    try:
        init_db()
        data = request.json or request.form or {}
        lic_key = data.get('lic', '').strip()
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        if lic_key:
            cursor.execute("SELECT license_key, customer_name FROM licenses WHERE license_key = ? OR customer_name = ?", (lic_key, lic_key))
            lic_row = cursor.fetchone()
            keys = {lic_key, 'GLOBAL'}
            if lic_row:
                if lic_row['license_key']:
                    keys.add(lic_row['license_key'].strip())
                if lic_row['customer_name']:
                    keys.add(lic_row['customer_name'].strip())
            placeholders = ','.join(['?'] * len(keys))
            cursor.execute(
                f"DELETE FROM unsubscribed_contacts WHERE license_key IN ({placeholders})",
                tuple(keys)
            )
        else:
            cursor.execute("DELETE FROM unsubscribed_contacts")
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "Cleared unsubscribed contacts"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

# ── API for Email Blast Tracking ──
@app.route('/api/track-blast', methods=['POST'])
def api_track_blast():
    try:
        init_db()
        data = request.json or {}
        raw_lic = (data.get('license_key') or '').strip()
        raw_customer = (data.get('customer_name') or '').strip()
        task_id = (data.get('task_id') or '').strip()
        provider = (data.get('provider') or '').strip()
        sent_count = int(data.get('sent_count') or 0)
        failed_count = int(data.get('failed_count') or 0)
        total_count = int(data.get('total_count') or 0)

        if not raw_lic and not raw_customer:
            return jsonify({"status": "error", "message": "Missing license_key"}), 400

        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        # Resolve canonical license_key and customer_name from licenses table if available
        lookup = raw_lic or raw_customer
        cursor.execute(
            "SELECT license_key, customer_name FROM licenses WHERE license_key = ? OR customer_name = ? LIMIT 1",
            (lookup, raw_customer or lookup)
        )
        lic_row = cursor.fetchone()
        canonical_lic = lic_row['license_key'] if lic_row else lookup
        canonical_customer = (lic_row['customer_name'] if lic_row and lic_row['customer_name'] else raw_customer)

        now_str = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')
        if task_id:
            cursor.execute(
                """
                INSERT INTO email_blasts (license_key, customer_name, task_id, sent_count, failed_count, total_count, provider, blast_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(license_key, task_id) WHERE task_id != '' DO UPDATE SET
                    customer_name = excluded.customer_name,
                    sent_count = excluded.sent_count,
                    failed_count = excluded.failed_count,
                    total_count = excluded.total_count,
                    provider = excluded.provider,
                    updated_at = excluded.updated_at
                """,
                (canonical_lic, canonical_customer, task_id, sent_count, failed_count, total_count, provider, now_str, now_str)
            )
        else:
            cursor.execute(
                """
                INSERT INTO email_blasts (license_key, customer_name, task_id, sent_count, failed_count, total_count, provider, blast_at, updated_at)
                VALUES (?, ?, '', ?, ?, ?, ?, ?, ?)
                """,
                (canonical_lic, canonical_customer, sent_count, failed_count, total_count, provider, now_str, now_str)
            )

        conn.commit()
        conn.close()
        return jsonify({"status": "success", "license_key": canonical_lic})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


def _get_admin_data(selected_lic: str = ""):
    """Fetch licenses, blast stats, unsubscribed contacts, and summary metrics."""
    init_db()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM licenses ORDER BY id DESC")
    lic_rows = cursor.fetchall()

    # Map customer_name -> license_key for normalizing unsubscribed records
    name_to_key = {}
    all_license_options = []
    for r in lic_rows:
        all_license_options.append({"license_key": r["license_key"], "customer_name": r["customer_name"] or ""})
        if r["customer_name"]:
            name_to_key[r["customer_name"].strip()] = r["license_key"].strip()

    # Aggregate blasts per license_key
    cursor.execute("""
        SELECT license_key,
               COUNT(*) as blast_runs,
               COALESCE(SUM(sent_count), 0) as emails_sent,
               COALESCE(SUM(failed_count), 0) as emails_failed
        FROM email_blasts
        GROUP BY license_key
    """)
    blast_by_lic = {r["license_key"]: dict(r) for r in cursor.fetchall()}

    # Fetch all unsubscribed contacts and deduplicate by (canonical_license_key, email)
    cursor.execute(
        "SELECT email, license_key, datetime(unsubscribed_at, 'localtime') as unsubscribed_at "
        "FROM unsubscribed_contacts ORDER BY unsubscribed_at DESC"
    )
    raw_unsubs = cursor.fetchall()

    unsub_by_lic = {}
    dedup_unsubs = {}
    for u in raw_unsubs:
        raw_k = (u["license_key"] or "").strip()
        canon_k = name_to_key.get(raw_k, raw_k)
        em = (u["email"] or "").strip().lower()
        if not em:
            continue
        unsub_by_lic.setdefault(canon_k, set()).add(em)
        dedup_key = (canon_k, em)
        if dedup_key not in dedup_unsubs:
            dedup_unsubs[dedup_key] = {
                "email": em,
                "license_key": canon_k,
                "unsubscribed_at": u["unsubscribed_at"] or "",
            }

    licenses = []
    now = datetime.utcnow()
    active_count = 0
    total_emails_sent = 0
    for row in lic_rows:
        lic = dict(row)
        if lic['expires_at']:
            exp = datetime.fromisoformat(lic['expires_at'])
            lic['is_expired'] = now >= exp
        else:
            lic['is_expired'] = False

        if lic['activated_at'] and not lic['is_expired']:
            active_count += 1

        b_stats = blast_by_lic.get(lic['license_key'], {})
        lic['blast_runs'] = b_stats.get('blast_runs', 0)
        lic['emails_sent'] = b_stats.get('emails_sent', 0)
        lic['emails_failed'] = b_stats.get('emails_failed', 0)
        lic['unsub_count'] = len(unsub_by_lic.get(lic['license_key'], set()))
        lic['activated_at_short'] = lic['activated_at'][:16].replace('T', ' ') if lic['activated_at'] else '-'
        lic['expires_at_short'] = lic['expires_at'][:16].replace('T', ' ') if lic['expires_at'] else '-'
        total_emails_sent += lic['emails_sent']
        licenses.append(lic)

    known_keys = {l['license_key'] for l in licenses}
    for k, b in blast_by_lic.items():
        if k not in known_keys:
            total_emails_sent += b.get('emails_sent', 0)

    if selected_lic:
        q_low = selected_lic.lower()
        matching_keys = {
            l["license_key"] for l in licenses
            if q_low in l["license_key"].lower() or q_low in (l.get("customer_name") or "").lower()
        }
        if not matching_keys:
            matching_keys = {selected_lic}
        placeholders = ",".join(["?"] * len(matching_keys))
        cursor.execute(
            f"SELECT * FROM email_blasts WHERE license_key IN ({placeholders}) ORDER BY updated_at DESC, id DESC LIMIT 200",
            tuple(matching_keys)
        )
        blasts = [dict(r) for r in cursor.fetchall()]
        unsubs = [v for (k, _), v in dedup_unsubs.items() if k in matching_keys or q_low in k.lower()]
    else:
        cursor.execute("SELECT * FROM email_blasts ORDER BY updated_at DESC, id DESC LIMIT 200")
        blasts = [dict(r) for r in cursor.fetchall()]
        unsubs = list(dedup_unsubs.values())

    conn.close()

    summary = {
        "total_licenses": len(licenses),
        "active_licenses": active_count,
        "total_emails_sent": total_emails_sent,
        "total_unsubscribed": len({em for (_, em) in dedup_unsubs.keys()}),
    }
    return licenses, all_license_options, blasts, unsubs, summary


def _csv_response(filename: str, headers: list, rows: list):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


def _paginate(items: list, page: int, per_page: int):
    total = len(items)
    pages = max(1, (total + per_page - 1) // per_page)
    page = max(1, min(page, pages))
    start_idx = (page - 1) * per_page
    end_idx = min(start_idx + per_page, total)
    meta = {
        "page": page,
        "pages": pages,
        "total": total,
        "start": start_idx + 1 if total > 0 else 0,
        "end": end_idx,
    }
    return items[start_idx:end_idx], meta


LOGIN_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>ProMailer Pro | Admin Login</title>
    <style>
        :root {
            --bg-color: #12131a;
            --card-color: #1a1b27;
            --border-color: #252637;
            --text-color: #e8eaf0;
            --primary: #5865f2;
            --primary-hover: #4752c4;
            --danger: #ed4245;
        }
        body {
            background-color: var(--bg-color);
            color: var(--text-color);
            font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
            margin: 0;
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 20px;
            box-sizing: border-box;
        }
        .login-card {
            width: 100%;
            max-width: 420px;
            background-color: var(--card-color);
            border: 1px solid var(--border-color);
            border-radius: 10px;
            padding: 32px 28px;
            box-shadow: 0 14px 40px rgba(0, 0, 0, 0.45);
        }
        h1 {
            margin: 0;
            color: var(--primary);
            font-size: 24px;
            font-weight: 700;
            text-align: center;
        }
        .subtitle {
            color: #7289da;
            font-size: 13px;
            text-align: center;
            margin-top: 6px;
            margin-bottom: 24px;
        }
        .error-box {
            background-color: rgba(237, 66, 69, 0.16);
            border: 1px solid rgba(237, 66, 69, 0.45);
            color: #ff7b7d;
            padding: 10px 12px;
            border-radius: 6px;
            font-size: 13px;
            margin-bottom: 16px;
            text-align: center;
        }
        .form-group {
            margin-bottom: 16px;
        }
        label {
            display: block;
            margin-bottom: 7px;
            font-weight: 600;
            font-size: 13px;
        }
        input {
            width: 100%;
            padding: 11px 12px;
            background-color: var(--bg-color);
            border: 1px solid var(--border-color);
            border-radius: 6px;
            color: white;
            box-sizing: border-box;
            font-size: 14px;
        }
        input:focus {
            outline: none;
            border-color: var(--primary);
        }
        .pwd-wrap {
            position: relative;
        }
        .pwd-wrap input {
            padding-right: 42px;
        }
        .pwd-toggle {
            position: absolute;
            right: 10px;
            top: 50%;
            transform: translateY(-50%);
            width: auto;
            margin: 0;
            padding: 4px;
            background: transparent;
            border: none;
            color: #8e92a4;
            cursor: pointer;
            display: flex;
            align-items: center;
            justify-content: center;
        }
        .pwd-toggle:hover {
            background: transparent;
            color: #ffffff;
        }
        button.btn-submit {
            width: 100%;
            background-color: var(--primary);
            color: white;
            border: none;
            padding: 12px;
            border-radius: 6px;
            font-weight: 600;
            cursor: pointer;
            font-size: 14px;
            margin-top: 6px;
        }
        button.btn-submit:hover {
            background-color: var(--primary-hover);
        }
    </style>
</head>
<body>
    <div class="login-card">
        <h1>✉ ProMailer Pro</h1>
        <div class="subtitle">Admin Control Panel Sign In</div>
        {% if error %}
        <div class="error-box">{{ error }}</div>
        {% endif %}
        <form method="POST" action="/admin/login">
            <input type="hidden" name="next" value="{{ next_url }}">
            <div class="form-group">
                <label for="username">Username</label>
                <input type="text" id="username" name="username" required autofocus autocomplete="username" placeholder="Enter admin username">
            </div>
            <div class="form-group">
                <label for="password">Password</label>
                <div class="pwd-wrap">
                    <input type="password" id="password" name="password" required autocomplete="current-password" placeholder="Enter admin password">
                    <button type="button" class="pwd-toggle" id="togglePwdBtn" aria-label="Show password" title="Show password">
                        <svg id="eyeOpenIcon" xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                            <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"></path>
                            <circle cx="12" cy="12" r="3"></circle>
                        </svg>
                        <svg id="eyeClosedIcon" xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" style="display: none;">
                            <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"></path>
                            <line x1="1" y1="1" x2="23" y2="23"></line>
                        </svg>
                    </button>
                </div>
            </div>
            <button type="submit" class="btn-submit">Sign In</button>
        </form>
    </div>
    <script>
        (function () {
            var btn = document.getElementById('togglePwdBtn');
            var inp = document.getElementById('password');
            var eyeOpen = document.getElementById('eyeOpenIcon');
            var eyeClosed = document.getElementById('eyeClosedIcon');
            if (!btn || !inp) return;
            btn.addEventListener('click', function () {
                var show = inp.type === 'password';
                inp.type = show ? 'text' : 'password';
                eyeOpen.style.display = show ? 'none' : 'block';
                eyeClosed.style.display = show ? 'block' : 'none';
                btn.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
                btn.title = show ? 'Hide password' : 'Show password';
            });
        })();
    </script>
</body>
</html>
"""


def _safe_admin_next(candidate: str) -> str:
    target = (candidate or "").strip()
    if target.startswith("/admin") and not target.startswith("//"):
        return target
    return "/admin"


@app.before_request
def _protect_admin_routes():
    path = request.path or ""
    if path == "/admin" or path.startswith("/admin/"):
        if path in ("/admin/login", "/admin/logout"):
            return None
        if not session.get("admin_logged_in"):
            next_target = request.full_path.rstrip("?") if request.query_string else path
            return redirect(url_for("admin_login", next=_safe_admin_next(next_target)))


@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    next_url = _safe_admin_next(request.values.get('next', '/admin'))
    if session.get("admin_logged_in") and request.method == "GET":
        return redirect(next_url)

    error = ""
    if request.method == "POST":
        username = request.form.get('username') or ""
        password = request.form.get('password') or ""
        user_ok = hmac.compare_digest(username.encode("utf-8"), ADMIN_USERNAME.encode("utf-8"))
        pass_ok = hmac.compare_digest(password.encode("utf-8"), ADMIN_PASSWORD.encode("utf-8"))
        if user_ok and pass_ok:
            session.permanent = True
            session["admin_logged_in"] = True
            return redirect(next_url)
        error = "Invalid username or password."
        return render_template_string(LOGIN_TEMPLATE, error=error, next_url=next_url), 401

    return render_template_string(LOGIN_TEMPLATE, error=error, next_url=next_url)


@app.route('/admin/logout', methods=['GET', 'POST'])
def admin_logout():
    session.pop("admin_logged_in", None)
    return redirect(url_for("admin_login"))


# ADMIN DASHBOARD ROUTES
@app.route('/admin')
def admin_dashboard():
    selected_lic = (request.args.get('lic') or '').strip()
    active_tab = (request.args.get('tab') or 'blasts').strip()
    if active_tab not in ('blasts', 'unsubs'):
        active_tab = 'blasts'
    try:
        page = int(request.args.get('page', 1))
    except ValueError:
        page = 1
    try:
        bpage = int(request.args.get('bpage', 1))
    except ValueError:
        bpage = 1
    try:
        upage = int(request.args.get('upage', 1))
    except ValueError:
        upage = 1

    licenses, all_license_options, blasts, unsubs, summary = _get_admin_data(selected_lic)
    paged_licenses, lic_pag = _paginate(licenses, page, 10)
    paged_blasts, blast_pag = _paginate(blasts, bpage, 15)
    paged_unsubs, unsub_pag = _paginate(unsubs, upage, 15)

    return render_template_string(
        HTML_TEMPLATE,
        licenses=paged_licenses,
        all_license_options=all_license_options,
        blasts=paged_blasts,
        unsubs=paged_unsubs,
        summary=summary,
        selected_lic=selected_lic,
        active_tab=active_tab,
        lic_pag=lic_pag,
        blast_pag=blast_pag,
        unsub_pag=unsub_pag,
    )


@app.route('/admin/report/summary.csv')
def admin_report_summary_csv():
    selected_lic = (request.args.get('lic') or '').strip()
    licenses, _, _, _, _ = _get_admin_data(selected_lic)
    if selected_lic:
        licenses = [l for l in licenses if l['license_key'] == selected_lic]
    headers = [
        "License Key", "Client", "Duration (Days)", "Status",
        "Blast Runs", "Emails Sent", "Emails Failed", "Unsubscribed",
        "Hardware Lock (ID)", "Activated At", "Expires At"
    ]
    rows = []
    for l in licenses:
        status = "Pending" if not l["activated_at"] else ("Expired" if l["is_expired"] else "Active")
        rows.append([
            l["license_key"], l["customer_name"] or "", l["duration_days"], status,
            l["blast_runs"], l["emails_sent"], l["emails_failed"], l["unsub_count"],
            l["machine_id"] or "Not Bound", l["activated_at"] or "", l["expires_at"] or ""
        ])
    return _csv_response("promailer_license_blast_summary.csv", headers, rows)


@app.route('/admin/report/blasts.csv')
def admin_report_blasts_csv():
    selected_lic = (request.args.get('lic') or '').strip()
    _, _, blasts, _, _ = _get_admin_data(selected_lic)
    headers = ["License Key", "Client", "Task ID", "Sent Count", "Failed Count", "Total Target", "Provider", "Started At", "Last Updated"]
    rows = [
        [
            b["license_key"], b.get("customer_name") or "", b.get("task_id") or "",
            b["sent_count"], b["failed_count"], b["total_count"],
            b.get("provider") or "", b.get("blast_at") or "", b.get("updated_at") or ""
        ]
        for b in blasts
    ]
    return _csv_response("promailer_blast_report.csv", headers, rows)


@app.route('/admin/report/unsubscribed.csv')
def admin_report_unsubscribed_csv():
    selected_lic = (request.args.get('lic') or '').strip()
    _, _, _, unsubs, _ = _get_admin_data(selected_lic)
    headers = ["Email Address", "License Key / Client", "Unsubscribed At"]
    rows = [[u["email"], u["license_key"], u["unsubscribed_at"]] for u in unsubs]
    return _csv_response("promailer_unsubscribed_report.csv", headers, rows)


@app.route('/admin/unsubscribed/delete', methods=['POST'])
def admin_delete_unsubscribed():
    email = (request.form.get('email') or '').strip().lower()
    if email:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM unsubscribed_contacts WHERE LOWER(email) = ?", (email,))
        conn.commit()
        conn.close()
    return render_template_string("<script>window.location.href='/admin';</script>")

@app.route('/admin/create', methods=['POST'])
def admin_create():
    customer_name = request.form.get('customer_name')
    duration_days = int(request.form.get('duration_days', 30))
    
    # Generate clean human-readable key format: PM-XXXX-XXXX-XXXX
    rand_chars = uuid.uuid4().hex.upper()
    license_key = f"PM-{rand_chars[:4]}-{rand_chars[4:8]}-{rand_chars[8:12]}"
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO licenses (license_key, customer_name, duration_days) VALUES (?, ?, ?)",
        (license_key, customer_name, duration_days)
    )
    conn.commit()
    conn.close()
    
    return render_template_string(
        "<script>alert('Created License Key:\\n{{ key }}'); window.location.href='/admin';</script>",
        key=license_key
    )

@app.route('/admin/delete/<int:lic_id>', methods=['POST'])
def admin_delete(lic_id):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM licenses WHERE id = ?", (lic_id,))
    conn.commit()
    conn.close()
    return render_template_string("<script>window.location.href='/admin';</script>")

if __name__ == '__main__':
    init_db()
    print("--------------------------------------------------")
    print("ProMailer Board Web Server Admin Portal Running")
    print("Register keys here: http://localhost:5000/admin")
    print("--------------------------------------------------")
    app.run(host='0.0.0.0', port=5000, debug=True)
