from flask import Flask, render_template, request, redirect, url_for, session, jsonify, abort
from flask_wtf import FlaskForm, CSRFProtect
from wtforms import StringField, PasswordField, SubmitField
from wtforms.validators import DataRequired
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from dotenv import load_dotenv
import os
import hmac
import hashlib
import requests

load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv('SECRET_KEY', 'dev-secret')

# CSRF
csrf = CSRFProtect(app)

# Login manager
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# Rate limiter
limiter = Limiter(key_func=get_remote_address, app=app, default_limits=["200 per day", "50 per hour"])


class SimpleLoginForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired()])
    password = PasswordField('Password', validators=[DataRequired()])
    submit = SubmitField('Login')


class User(UserMixin):
    def __init__(self, id):
        self.id = id


@login_manager.user_loader
def load_user(user_id):
    return User(user_id)


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    form = SimpleLoginForm()
    if form.validate_on_submit():
        # simple env-based credential check (for demo only)
        expected_user = os.getenv('DEMO_USER', 'demo') # You would store these in a database, with an encrypted password
        expected_pass = os.getenv('DEMO_PASS', 'demo')
        if form.username.data == expected_user and form.password.data == expected_pass:
            user = User(form.username.data)
            login_user(user)
            session['username'] = form.username.data
            return redirect(url_for('protected'))
        else:
            return render_template('login.html', form=form, error='Invalid credentials')
    return render_template('login.html', form=form)


@app.route('/logout')
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for('index'))


@app.route('/protected')
@login_required #Must be logged in to access
def protected():
    return render_template('protected.html', user=current_user) #Passes information from the app to the html template


# Example webhook endpoint (no auth, just demonstrates receiving JSON)
# For example, if you're using an external service like a calendar app, it can send information here for you to handle in your app
# This route has signature validation to ensure only the right requests are processed
@app.route('/webhook', methods=['POST'])
@limiter.limit('10 per minute')
@csrf.exempt
def webhook():
    # Read raw body for signature verification
    payload_bytes = request.get_data()

    # Check signature header(s) - support common header names
    sig_header = request.headers.get('X-Signature') or request.headers.get('X-Hub-Signature-256') or request.headers.get('X-Hub-Signature')

    def verify_webhook_signature(secret: str, payload: bytes, header: str) -> bool:
        """Verify HMAC SHA256 signature.

        Expects header like: 'sha256=hexdigest' or raw hexdigest.
        """
        if not secret or not header:
            return False
        # Normalize header
        if header.startswith('sha256='):
            header_val = header.split('=', 1)[1]
        else:
            header_val = header
        computed = hmac.new(secret.encode('utf-8'), payload, hashlib.sha256).hexdigest()
        return hmac.compare_digest(computed, header_val)

    webhook_secret = os.getenv('WEBHOOK_SECRET')
    if webhook_secret:
        if not verify_webhook_signature(webhook_secret, payload_bytes, sig_header):
            return jsonify({'error': 'Invalid signature'}), 401

    if not request.is_json:
        return jsonify({'error': 'Expected JSON payload'}), 400
    payload = request.get_json()
    # In a real app you'd verify signatures and process the payload
    print('Received webhook:', payload)
    return jsonify({'status': 'received'}), 200


# Simple API endpoint with token auth
def token_required(f):
    def wrapper(*args, **kwargs):
        token = request.headers.get('X-API-KEY') or request.args.get('api_key')
        expected = os.getenv('API_KEY', 'secret-token')
        if not token or token != expected:
            return jsonify({'error': 'Unauthorized'}), 401
        return f(*args, **kwargs)
    wrapper.__name__ = f.__name__
    return wrapper


# API endpoint for other servers to get information from your server
@app.route('/api/data')
@limiter.limit('30 per minute')
@token_required
def api_data():
    sample = {'data': 'This is example API data', 'user': session.get('username')}
    return jsonify(sample)


@app.route('/demo/get')
def demo_get():
    """Server-side demo: perform a GET to a target URL and return the result.

    Query params:
      - url: target URL (default https://httpbin.org/get)
      - api_key: optional API key to send in X-API-KEY header
    """
    target = request.args.get('url', 'https://httpbin.org/get')
    api_key = request.args.get('api_key')
    headers = {}
    if api_key:
        headers['X-API-KEY'] = api_key
    try:
        resp = requests.get(target, headers=headers, timeout=10)
    except Exception as e:
        print('demo_get: request failed', target, str(e))
        return jsonify({'error': 'request failed', 'detail': str(e)}), 500

    # Try to return JSON if possible
    content_type = resp.headers.get('content-type', '')
    try:
        body = resp.json()
        print('demo_get: got', target, resp.status_code)
        return jsonify({'status': resp.status_code, 'json': body})
    except Exception:
        print('demo_get: got text', target, resp.status_code)
        return jsonify({'status': resp.status_code, 'text': resp.text})


if __name__ == '__main__':
    app.run(debug=True)
