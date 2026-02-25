from flask import Flask, render_template, render_template_string, redirect, url_for, request, flash, send_file, abort
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_user, login_required, logout_user, current_user, UserMixin
from flask_mail import Mail, Message
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
from functools import wraps
from sqlalchemy import func
import pandas as pd
import io
import os

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret')
database_url = os.environ.get('DATABASE_URL')
if database_url:
    app.config['SQLALCHEMY_DATABASE_URI'] = database_url
else:
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///inventory.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# ---- Gmail Configuration ----
app.config['MAIL_SERVER'] = 'smtp.gmail.com'
app.config['MAIL_PORT'] = 587
app.config['MAIL_USE_TLS'] = True
app.config['MAIL_USERNAME'] = os.environ.get('MAIL_USERNAME')
app.config['MAIL_PASSWORD'] = os.environ.get('MAIL_PASSWORD')

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
mail = Mail(app)


# ================= ACCESS CONTROL =================

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role not in ['admin', 'super_admin']:
            flash("Access denied: Administrative privileges required.")
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)

    return decorated_function


# ================= MODELS =================

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120))
    email = db.Column(db.String(120), unique=True)
    password = db.Column(db.String(200))
    role = db.Column(db.String(20))
    assignments = db.relationship('Assignment', backref='user', lazy=True)


class Device(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    asset_tag = db.Column(db.String(100), unique=True)
    name = db.Column(db.String(120))
    model = db.Column(db.String(120))
    serial = db.Column(db.String(120))
    category = db.Column(db.String(80), default='General')  # NEW
    status = db.Column(db.String(50), default='Available')
    notes = db.Column(db.String(300))
    retired = db.Column(db.Boolean, default=False)  # NEW
    assignments = db.relationship('Assignment', backref='device', lazy=True)


class Assignment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.Integer, db.ForeignKey('device.id'))
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    assigned_at = db.Column(db.DateTime, default=datetime.utcnow)
    returned_at = db.Column(db.DateTime)
    assigned_by = db.Column(db.Integer)
    complaints = db.relationship('Complaint', backref='assignment', lazy=True)


class Complaint(db.Model):  # NEW
    id = db.Column(db.Integer, primary_key=True)
    assignment_id = db.Column(db.Integer, db.ForeignKey('assignment.id'))
    issue_type = db.Column(db.String(50))  # Exchange / Return / Repair
    description = db.Column(db.String(500))
    status = db.Column(db.String(20), default='Open')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


@login_manager.user_loader
def load_user(uid):
    return db.session.get(User, int(uid))


@app.context_processor
def inject_complaint_count():
    if current_user.is_authenticated and current_user.role in ['admin', 'super_admin']:
        count = Complaint.query.filter_by(status='Open').count()
        return {'open_complaints': count}
    return {'open_complaints': 0}


# ================= HTML TEMPLATES =================

BASE_HTML = """
<!doctype html>
<html>
<head>
    <title>Corporate Inventory</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.2/dist/css/bootstrap.min.css" rel="stylesheet">
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.1/font/bootstrap-icons.css">
    <style>
        .navbar-brand i { color: #0d6efd; }
        .sticky-top { z-index: 1020; }
    </style>
</head>
<body class="bg-light">
<nav class="navbar navbar-expand-lg navbar-dark bg-dark sticky-top shadow-sm">
    <div class="container-fluid">
        <a class="navbar-brand fw-bold" href="{{ url_for('home') }}">
            <i class="bi bi-cpu-fill me-2"></i>ASSET MGR
        </a>
        <button class="navbar-toggler" type="button" data-bs-toggle="collapse" data-bs-target="#navbarNav">
            <span class="navbar-toggler-icon"></span>
        </button>
        <div class="collapse navbar-collapse" id="navbarNav">
            <div class="navbar-nav me-auto">
                {% if current_user.is_authenticated %}
                <a class="nav-link" href="{{ url_for('dashboard') }}">Dashboard</a>
                <a class="nav-link" href="{{ url_for('devices') }}">Inventory</a>
                <a class="nav-link" href="{{ url_for('my_devices') }}">My Devices</a>
                <a class="nav-link" href="{{ url_for('history') }}">History</a>
                {% if current_user.role in ['admin', 'super_admin'] %}
                <a class="nav-link text-warning fw-bold" href="{{ url_for('complaints') }}">
                    Complaints {% if open_complaints > 0 %}<span class="badge bg-danger">{{ open_complaints }}</span>{% endif %}
                </a>
                <a class="nav-link" href="{{ url_for('reports') }}">Reports</a>
                <div class="nav-item dropdown">
                    <a class="nav-link dropdown-toggle" href="#" data-bs-toggle="dropdown">Admin Actions</a>
                    <ul class="dropdown-menu">
                        <li><a class="dropdown-item" href="{{ url_for('add_device') }}">Add Device</a></li>
                        <li><a class="dropdown-item" href="{{ url_for('add_user') }}">Add User</a></li>
                        <li><a class="dropdown-item" href="{{ url_for('assign') }}">Issue Asset</a></li>
                    </ul>
                </div>
                {% endif %}
                {% endif %}
            </div>
            {% if current_user.is_authenticated %}
            <div class="navbar-nav">
                <span class="nav-link text-white-50 small me-2">{{ current_user.name }}</span>
                <a class="btn btn-outline-danger btn-sm" href="{{ url_for('logout') }}">Logout</a>
            </div>
            {% endif %}
        </div>
    </div>
</nav>
<div class="container mt-4 mb-5">
    {% with messages = get_flashed_messages() %}
      {% if messages %}{% for msg in messages %}<div class="alert alert-primary alert-dismissible fade show shadow-sm">{{ msg }}<button type="button" class="btn-close" data-bs-dismiss="alert"></button></div>{% endfor %}{% endif %}
    {% endwith %}
    {% block content %}{% endblock %}
</div>
<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.2/dist/js/bootstrap.bundle.min.js"></script>
</body>
</html>
"""


# ================= ROUTES =================

@app.route('/')
def home():
    return render_template_string("""
    {% extends 'base.html' %}
    {% block content %}
    <div class="row align-items-center py-5">
        <div class="col-lg-7">
            <h1 class="display-4 fw-bold mb-3">Enterprise Asset Portal</h1>
            <p class="lead text-muted mb-4">Complete lifecycle management for company hardware—from procurement to retirement.</p>
            {% if not current_user.is_authenticated %}
                <a href="{{ url_for('login') }}" class="btn btn-primary btn-lg px-5 shadow">Portal Login</a>
            {% else %}
                <a href="{{ url_for('dashboard') }}" class="btn btn-primary btn-lg px-5 shadow">Enter Dashboard</a>
            {% endif %}
        </div>
        <div class="col-lg-5 text-center">
            <i class="bi bi-shield-lock-fill text-primary opacity-25" style="font-size: 12rem;"></i>
        </div>
    </div>
    {% endblock %}
    """)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u = User.query.filter_by(email=request.form['email']).first()
        if u and check_password_hash(u.password, request.form['password']):
            login_user(u)
            return redirect(url_for('dashboard'))
        flash('Invalid Credentials.')
    return render_template_string("""
    {% extends 'base.html' %}
    {% block content %}
    <div class="row justify-content-center mt-5">
        <div class="col-md-4">
            <div class="card shadow border-0">
                <div class="card-body p-4">
                    <h3 class="text-center mb-4">Sign In</h3>
                    <form method="post">
                        <div class="mb-3"><label class="form-label small fw-bold">Email Address</label><input class="form-control" name="email" type="email" required></div>
                        <div class="mb-4"><label class="form-label small fw-bold">Password</label><input class="form-control" name="password" type="password" required></div>
                        <button class="btn btn-primary w-100 py-2">Login</button>
                    </form>
                </div>
            </div>
        </div>
    </div>
    {% endblock %}
    """)


@app.route('/logout')
def logout(): logout_user(); return redirect(url_for('home'))


@app.route('/dashboard')
@login_required
def dashboard():
    d_count = Device.query.filter_by(retired=False).count()
    my_assigned = Assignment.query.filter_by(user_id=current_user.id, returned_at=None).count()
    avail_count = Device.query.filter_by(status='Available', retired=False).count()

    # Category Stats
    cat_stats = db.session.query(Device.category, func.count(Device.id)).filter_by(retired=False).group_by(
        Device.category).all()

    DASH_T = """
    {% extends 'base.html' %}
    {% block content %}
    <div class="d-flex justify-content-between align-items-center mb-4">
        <h3><i class="bi bi-speedometer2 me-2"></i>Overview</h3>
        <div class="btn-group">
            {% if current_user.role in ['admin', 'super_admin'] %}
            <a href="{{ url_for('test_email') }}" class="btn btn-sm btn-outline-secondary">Test SMTP</a>
            {% endif %}
        </div>
    </div>
    <div class="row text-center g-4 mb-5">
        <div class="col-md-4">
            <div class="card shadow-sm border-0 bg-white h-100"><div class="card-body">
                <div class="text-muted small text-uppercase fw-bold mb-2">Total Assets</div><h2 class="display-6">{{ devices_count }}</h2>
            </div></div>
        </div>
        <div class="col-md-4">
            <div class="card shadow-sm border-0 bg-white h-100"><div class="card-body">
                <div class="text-muted small text-uppercase fw-bold mb-2">My Active Items</div><h2 class="display-6 text-primary">{{ my_assigned_count }}</h2>
            </div></div>
        </div>
        <div class="col-md-4">
            <div class="card shadow-sm border-0 bg-white h-100"><div class="card-body">
                <div class="text-muted small text-uppercase fw-bold mb-2">Ready for Issue</div><h2 class="display-6 text-success">{{ avail_count }}</h2>
            </div></div>
        </div>
    </div>

    <div class="row">
        <div class="col-md-6">
            <div class="card shadow-sm border-0">
                <div class="card-header bg-white fw-bold">Category Distribution</div>
                <div class="card-body p-0">
                    <ul class="list-group list-group-flush">
                        {% for cat, count in cat_stats %}
                        <li class="list-group-item d-flex justify-content-between align-items-center">
                            {{ cat }} <span class="badge bg-secondary rounded-pill">{{ count }}</span>
                        </li>
                        {% endfor %}
                    </ul>
                </div>
            </div>
        </div>
        <div class="col-md-6">
            <div class="card shadow-sm border-0 bg-dark text-white p-4">
                <h5>Need Help?</h5>
                <p class="small opacity-75">If your equipment is faulty or you need an exchange, visit the "My Devices" section to raise a ticket.</p>
                <a href="{{ url_for('my_devices') }}" class="btn btn-light btn-sm">Go to My Devices</a>
            </div>
        </div>
    </div>
    {% endblock %}
    """
    return render_template_string(DASH_T, devices_count=d_count, my_assigned_count=my_assigned,
                                  avail_count=avail_count, cat_stats=cat_stats)


@app.route('/devices')
@login_required
def devices():
    query = request.args.get('q', '').strip()
    cat_filter = request.args.get('category', '').strip()

    db_query = Device.query.filter_by(retired=False)

    if query:
        db_query = db_query.filter(Device.name.ilike(f"%{query}%") | Device.serial.ilike(f"%{query}%"))
    if cat_filter:
        db_query = db_query.filter_by(category=cat_filter)

    devices_list = db_query.all()
    categories = [c[0] for c in db.session.query(Device.category).distinct().all()]

    DEV_T = """
    {% extends 'base.html' %}
    {% block content %}
    <div class="card shadow-sm mb-4 border-0">
        <div class="card-body">
            <form method="get" class="row g-3">
                <div class="col-md-6">
                    <input type="text" name="q" class="form-control" placeholder="Search by name or serial..." value="{{ query or '' }}">
                </div>
                <div class="col-md-4">
                    <select name="category" class="form-select">
                        <option value="">All Categories</option>
                        {% for c in categories %}
                        <option value="{{c}}" {% if cat_filter == c %}selected{% endif %}>{{c}}</option>
                        {% endfor %}
                    </select>
                </div>
                <div class="col-md-2">
                    <button class="btn btn-primary w-100">Filter</button>
                </div>
            </form>
        </div>
    </div>

    <div class="table-responsive bg-white rounded shadow-sm">
        <table class="table table-hover align-middle mb-0">
            <thead class="table-light"><tr><th>Asset Tag</th><th>Name</th><th>Category</th><th>Status</th><th>Actions</th></tr></thead>
            <tbody>
                {% for d in devices %}
                <tr>
                    <td><code class="fw-bold">{{ d.asset_tag }}</code></td>
                    <td>{{ d.name }}<br><small class="text-muted">{{ d.serial }}</small></td>
                    <td><span class="badge bg-light text-dark border">{{ d.category }}</span></td>
                    <td><span class="badge bg-{% if d.status=='Available' %}success{% else %}warning text-dark{% endif %}">{{ d.status }}</span></td>
                    <td>
                        {% if current_user.role in ['admin', 'super_admin'] %}
                        <a href="{{ url_for('retire_device', id=d.id) }}" class="btn btn-sm btn-outline-danger" onclick="return confirm('Retire this asset? This removes it from active list.')">Retire</a>
                        {% endif %}
                    </td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
    {% endblock %}
    """
    return render_template_string(DEV_T, devices=devices_list, query=query, categories=categories,
                                  cat_filter=cat_filter)


@app.route('/my-devices')
@login_required
def my_devices():
    active = Assignment.query.filter_by(user_id=current_user.id, returned_at=None).all()
    MY_T = """
    {% extends 'base.html' %}
    {% block content %}
    <h3><i class='bi bi-person-badge me-2'></i>Allocated Equipment</h3>
    <div class='table-responsive bg-white shadow-sm rounded'>
        <table class='table table-hover align-middle mb-0'>
            <thead class="table-light"><tr><th>Device</th><th>Serial Number</th><th>Assigned</th><th>Actions</th></tr></thead>
            <tbody>
                {% for a in rows %}
                <tr>
                    <td><strong>{{a.device.name}}</strong><br><small>{{a.device.category}}</small></td>
                    <td>{{a.device.serial}}</td>
                    <td>{{a.assigned_at.strftime('%Y-%m-%d')}}</td>
                    <td>
                        <a class='btn btn-sm btn-warning rounded-pill px-3' href='/report-issue/{{a.id}}'>
                            <i class="bi bi-flag-fill me-1"></i>Report Issue
                        </a>
                    </td>
                </tr>
                {% else %}
                <tr><td colspan="4" class="text-center py-4 text-muted">No active devices assigned to you.</td></tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
    {% endblock %}
    """
    return render_template_string(MY_T, rows=active)


@app.route('/report-issue/<int:aid>', methods=['GET', 'POST'])
@login_required
def report_issue(aid):
    a = db.session.get(Assignment, aid)
    if not a or a.user_id != current_user.id:
        abort(403)

    if request.method == 'POST':
        c = Complaint(
            assignment_id=aid,
            issue_type=request.form['type'],
            description=request.form['desc']
        )
        db.session.add(c)
        db.session.commit()
        flash('Support ticket created successfully.')
        return redirect(url_for('my_devices'))

    T = """
    {% extends 'base.html' %}
    {% block content %}
    <div class="row justify-content-center">
        <div class="col-md-6">
            <h3>Raise a Ticket: {{a.device.name}}</h3>
            <form method='post' class='card card-body shadow border-0'>
                <label class="form-label small fw-bold">Issue Type</label>
                <select name='type' class='form-select mb-3'>
                    <option>Repair</option><option>Exchange</option><option>Return</option>
                </select>
                <label class="form-label small fw-bold">Describe Problem</label>
                <textarea name='desc' class='form-control mb-3' rows="4" placeholder='Please provide details about the issue...' required></textarea>
                <button class='btn btn-danger py-2'>Submit Ticket</button>
            </form>
        </div>
    </div>
    {% endblock %}
    """
    return render_template_string(T, a=a)


@app.route('/complaints')
@login_required
@admin_required
def complaints():
    rows = Complaint.query.order_by(Complaint.created_at.desc()).all()
    T = """
    {% extends 'base.html' %}
    {% block content %}
    <h3 class='text-danger mb-4'><i class='bi bi-exclamation-circle-fill me-2'></i>User Complaints</h3>
    <div class="table-responsive bg-white shadow rounded">
        <table class='table table-hover align-middle mb-0'>
            <thead class="table-dark"><tr><th>User</th><th>Asset</th><th>Type</th><th>Description</th><th>Status</th><th>Action</th></tr></thead>
            <tbody>
                {% for c in rows %}
                <tr>
                    <td>{{c.assignment.user.name}}</td>
                    <td>{{c.assignment.device.name}}</td>
                    <td><span class="badge bg-light text-dark">{{c.issue_type}}</span></td>
                    <td><small>{{c.description}}</small></td>
                    <td><span class='badge bg-{% if c.status=="Open" %}danger{% else %}success{% endif %}'>{{c.status}}</span></td>
                    <td>
                        {% if c.status == 'Open' %}
                        <a class='btn btn-sm btn-success' href='/complaint-resolve/{{c.id}}'>Resolve</a>
                        {% endif %}
                    </td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
    {% endblock %}
    """
    return render_template_string(T, rows=rows)


@app.route('/complaint-resolve/<int:id>')
@login_required
@admin_required
def complaint_resolve(id):
    c = db.session.get(Complaint, id)
    if c:
        c.status = 'Resolved'
        db.session.commit()
        flash('Complaint marked as Resolved.')
    return redirect(url_for('complaints'))


@app.route('/history')
@login_required
def history():
    recs = Assignment.query.order_by(Assignment.assigned_at.desc()).all()
    HIST_T = """
    {% extends 'base.html' %}
    {% block content %}
    <h3 class="mb-3">Global Audit Logs</h3>
    <div class="table-responsive bg-white rounded shadow-sm">
        <table class="table table-hover align-middle mb-0">
            <thead class="table-light"><tr><th>Asset</th><th>User</th><th>Issued</th><th>Returned</th><th>Action</th></tr></thead>
            <tbody>
                {% for r in records %}
                <tr>
                    <td><strong>{{ r.device.name }}</strong></td>
                    <td>{{ r.user.name }}</td>
                    <td>{{ r.assigned_at.strftime('%Y-%m-%d %H:%M') }}</td>
                    <td>{% if r.returned_at %}{{ r.returned_at.strftime('%Y-%m-%d %H:%M') }}{% else %}<span class="text-primary fw-bold">Active</span>{% endif %}</td>
                    <td>
                        {% if not r.returned_at and current_user.role in ['admin', 'super_admin'] %}
                        <a href="{{ url_for('return_device', id=r.id) }}" class="btn btn-sm btn-warning">Process Return</a>
                        {% endif %}
                    </td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
    {% endblock %}
    """
    return render_template_string(HIST_T, records=recs)


@app.route('/reports')
@login_required
@admin_required
def reports():
    issues = db.session.query(func.date(Assignment.assigned_at), func.count(Assignment.id)).group_by(
        func.date(Assignment.assigned_at)).all()
    stats = {str(d): {'date': d, 'issued': c, 'returned': 0} for d, c in issues}

    returns = db.session.query(func.date(Assignment.returned_at), func.count(Assignment.id)).filter(
        Assignment.returned_at != None).group_by(func.date(Assignment.returned_at)).all()
    for d, c in returns:
        d_str = str(d)
        if d_str in stats:
            stats[d_str]['returned'] = c
        else:
            stats[d_str] = {'date': d, 'issued': 0, 'returned': c}

    REP_T = """
    {% extends 'base.html' %}
    {% block content %}
    <div class="d-flex justify-content-between align-items-center mb-4">
        <h3>Daily Asset Flow</h3>
        <a href="{{ url_for('reports_export') }}" class="btn btn-success btn-sm">
            <i class="bi bi-file-earmark-excel me-1"></i>Export to Excel
        </a>
    </div>
    <div class="table-responsive bg-white shadow rounded">
        <table class="table table-striped mb-0">
            <thead class="table-dark"><tr><th>Date</th><th>Issued Out</th><th>Returned In</th></tr></thead>
            <tbody>{% for s in stats %}<tr><td>{{s.date}}</td><td>{{s.issued}}</td><td>{{s.returned}}</td></tr>{% endfor %}</tbody>
        </table>
    </div>
    {% endblock %}
    """
    return render_template_string(REP_T, stats=sorted(stats.values(), key=lambda x: x['date'], reverse=True))


@app.route('/reports-export')
@login_required
@admin_required
def reports_export():
    data = db.session.query(func.date(Assignment.assigned_at).label('date'),
                            func.count(Assignment.id).label('issued')).group_by(func.date(Assignment.assigned_at)).all()
    df = pd.DataFrame(data, columns=['Date', 'Assets Issued'])
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine='openpyxl') as writer:
        df.to_excel(writer, index=False)
    buf.seek(0)
    return send_file(buf, download_name=f'inventory_report_{datetime.now().strftime("%Y%m%d")}.xlsx',
                     as_attachment=True)


@app.route('/assign', methods=['GET', 'POST'])
@login_required
@admin_required
def assign():
    if request.method == 'POST':
        device = db.session.get(Device, request.form['device_id'])
        user = db.session.get(User, request.form['user_id'])
        a = Assignment(device_id=device.id, user_id=user.id, assigned_by=current_user.id)
        device.status = 'Assigned'
        db.session.add(a)
        db.session.commit()
        try:
            msg = Message('Asset Issued: ' + device.name, sender=app.config['MAIL_USERNAME'], recipients=[user.email])
            msg.body = f"Hello {user.name},\n\nThe following asset has been issued to you:\nDevice: {device.name}\nSerial: {device.serial}\nDate: {datetime.now().strftime('%Y-%m-%d')}\n\nPlease contact IT for returns."
            mail.send(msg)
            flash('Success: Asset issued and email notification sent.')
        except:
            flash('Success: Asset issued, but email notification failed.')
        return redirect(url_for('history'))

    avail_devices = Device.query.filter_by(status='Available', retired=False).all()
    users = User.query.all()
    return render_template_string("""
    {% extends 'base.html' %} {% block content %}
    <div class="row justify-content-center">
        <div class="col-md-5">
            <h3>Issue Asset</h3>
            <form method="post" class="card card-body shadow border-0">
                <label class="small fw-bold mb-1">Select Asset</label>
                <select class="form-select mb-3" name="device_id">
                    {% for d in devices %}<option value="{{d.id}}">{{d.name}} ({{d.serial}})</option>{% endfor %}
                </select>
                <label class="small fw-bold mb-1">Assign To User</label>
                <select class="form-select mb-3" name="user_id">
                    {% for u in users %}<option value="{{u.id}}">{{u.name}} ({{u.email}})</option>{% endfor %}
                </select>
                <button class="btn btn-primary py-2">Confirm Issuance</button>
            </form>
        </div>
    </div>
    {% endblock %}""", devices=avail_devices, users=users)


@app.route('/return/<int:id>')
@login_required
@admin_required
def return_device(id):
    a = db.session.get(Assignment, id)
    if a:
        a.returned_at = datetime.utcnow()
        dev = db.session.get(Device, a.device_id)
        dev.status = 'Available'
        db.session.commit()
        flash('Return processed successfully.')
    return redirect(url_for('history'))


@app.route('/add_device', methods=['GET', 'POST'])
@login_required
@admin_required
def add_device():
    if request.method == 'POST':
        d = Device(asset_tag=request.form['asset_tag'], name=request.form['name'],
                   model=request.form['model'], serial=request.form['serial'],
                   category=request.form['category'])
        db.session.add(d)
        db.session.commit()
        flash('New asset added to inventory.')
        return redirect(url_for('devices'))
    return render_template_string("""
    {% extends 'base.html' %} {% block content %}
    <div class="row justify-content-center">
        <div class="col-md-5">
            <h3>Add New Asset</h3>
            <form method="post" class="card card-body shadow border-0">
                <input class="form-control mb-2" name="asset_tag" placeholder="Asset Tag (e.g. IT-2024-001)" required>
                <input class="form-control mb-2" name="name" placeholder="Device Name (e.g. MacBook Pro)" required>
                <input class="form-control mb-2" name="model" placeholder="Model Info">
                <input class="form-control mb-2" name="serial" placeholder="Serial Number" required>
                <select class="form-select mb-3" name="category">
                    <option>Laptop</option><option>Mobile</option><option>Peripheral</option><option>Monitor</option><option>Other</option>
                </select>
                <button class="btn btn-success">Save Asset</button>
            </form>
        </div>
    </div>
    {% endblock %}""")


@app.route('/add_user', methods=['GET', 'POST'])
@login_required
@admin_required
def add_user():
    if request.method == 'POST':
        u = User(name=request.form['name'], email=request.form['email'],
                 password=generate_password_hash(request.form['password']), role=request.form['role'])
        db.session.add(u)
        db.session.commit()
        flash(f'User {u.name} created successfully.')
        return redirect(url_for('dashboard'))
    return render_template_string("""
    {% extends 'base.html' %} {% block content %}
    <div class="row justify-content-center">
        <div class="col-md-5">
            <h3>Create User Account</h3>
            <form method="post" class="card card-body shadow border-0">
                <input class="form-control mb-2" name="name" placeholder="Full Name" required>
                <input class="form-control mb-2" name="email" placeholder="Corporate Email" required>
                <input class="form-control mb-2" name="password" placeholder="Password" type="password" required>
                <select class="form-select mb-3" name="role"><option value="employee">Employee</option><option value="admin">Admin</option></select>
                <button class="btn btn-primary">Create Account</button>
            </form>
        </div>
    </div>
    {% endblock %}""")


@app.route('/retire-device/<int:id>')
@login_required
@admin_required
def retire_device(id):
    d = db.session.get(Device, id)
    if d:
        d.status = 'Retired'
        d.retired = True
        db.session.commit()
        flash(f'Asset {d.asset_tag} has been retired.')
    return redirect(url_for('devices'))


@app.route('/test-email')
@login_required
@admin_required
def test_email():
    try:
        msg = Message('SMTP Test Success', sender=app.config['MAIL_USERNAME'], recipients=[current_user.email])
        msg.body = "This is a test from the Asset Management Portal. Email is working!"
        mail.send(msg)
        flash('Test email sent to your address.')
    except Exception as e:
        flash(f'SMTP Failure: {str(e)}')
    return redirect(url_for('dashboard'))


@app.before_request
def setup_dirs():
    if not os.path.exists('templates'): os.makedirs('templates')
    # Save the base template globally for render_template_string to work
    with open('templates/base.html', 'w') as f:
        f.write(BASE_HTML)


if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        if not User.query.filter_by(email="admin@company.com").first():
            admin = User(name="System Administrator", email="admin@company.com",
                         password=generate_password_hash("admin123"),
                         role="super_admin")
            db.session.add(admin)
            db.session.commit()
    app.run(debug=True)