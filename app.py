from flask import Flask, render_template, request, redirect, url_for, flash, send_file, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, login_user, logout_user, login_required, current_user, UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import os, io, requests
import qrcode
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.lib import colors
import config

# === Absolute base dir to avoid "file not found" ===
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)
app.config.from_object('config')
db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'

# ---------- MODELOS ----------
class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default='agencia')  # admin | agencia
    agency = db.Column(db.String(50), nullable=True)
    active = db.Column(db.Boolean, default=True)

    def set_password(self, pwd): self.password_hash = generate_password_hash(pwd)
    def check_password(self, pwd): return check_password_hash(self.password_hash, pwd)

class Tarifa(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    empresa_envio = db.Column(db.String(50), nullable=False) # DHL/FEDEX/ECONOMICO
    precio_por_lb = db.Column(db.Float, nullable=False, default=35.0)
    factor_volumetrico = db.Column(db.Integer, nullable=False, default=166)
    activo = db.Column(db.Boolean, default=True)
    fecha_inicio = db.Column(db.Date, default=datetime.utcnow)

class Guia(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    numero_guia = db.Column(db.String(20), unique=True, nullable=False)
    fecha = db.Column(db.Date, default=datetime.utcnow)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
    cliente = db.Column(db.String(120), nullable=False)
    # Destino y ubicación
    destino = db.Column(db.String(120), nullable=False)
    pais = db.Column(db.String(2), nullable=False, default='US')
    codigo_postal = db.Column(db.String(15), nullable=True)
    ciudad = db.Column(db.String(80), nullable=True)
    estado = db.Column(db.String(80), nullable=True)
    # Envío
    empresa_envio = db.Column(db.String(50), nullable=False)
    alto_cm = db.Column(db.Float, nullable=False)
    ancho_cm = db.Column(db.Float, nullable=False)
    largo_cm = db.Column(db.Float, nullable=False)
    peso_real_lb = db.Column(db.Float, nullable=False)
    peso_volumetrico_lb = db.Column(db.Float, nullable=False)
    peso_facturable_lb = db.Column(db.Float, nullable=False)
    precio_total = db.Column(db.Float, nullable=False)
    contenido_interno = db.Column(db.Text, nullable=True)  # SOLO INTERNO
    estado = db.Column(db.String(50), default='Recibido')
    pdf_path = db.Column(db.String(255), nullable=True)
    # Anulación
    voided = db.Column(db.Boolean, default=False)
    void_reason = db.Column(db.String(200), nullable=True)
    void_user = db.Column(db.String(50), nullable=True)
    void_timestamp = db.Column(db.DateTime, nullable=True)

class EstadoHist(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    guia_id = db.Column(db.Integer, db.ForeignKey('guia.id'))
    estado = db.Column(db.String(50), nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    nota = db.Column(db.String(200), nullable=True)

@login_manager.user_loader
def load_user(uid):
    return User.query.get(int(uid))

# ---------- HELPERS ----------
def siguiente_numero_guia():
    last = Guia.query.order_by(Guia.id.desc()).first()
    n = 1 if not last else last.id + 1
    return f"CE-{n:06d}"

def obtener_tarifa(empresa):
    t = Tarifa.query.filter_by(empresa_envio=empresa, activo=True).order_by(Tarifa.fecha_inicio.desc()).first()
    if not t:
        t = Tarifa(empresa_envio=empresa, precio_por_lb=35.0, factor_volumetrico=166, activo=True)
        db.session.add(t); db.session.commit()
    return t

def generar_qr(url):
    img = qrcode.make(url)
    bio = io.BytesIO()
    img.save(bio, format='PNG')
    bio.seek(0)
    return bio

def generar_pdf(guia: Guia):
    # Use absolute paths
    pdf_dir = os.path.join(BASE_DIR, "generated_pdfs")
    os.makedirs(pdf_dir, exist_ok=True)
    pdf_path = os.path.join(pdf_dir, f"{guia.numero_guia}.pdf")

    c = canvas.Canvas(pdf_path, pagesize=A4)
    W, H = A4

    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(20*mm, (H-20*mm), f"{config.COMPANY_NAME} - Guía de Envío")
    c.setFont("Helvetica", 11)
    c.drawString(20*mm, (H-27*mm), f"Guía: {guia.numero_guia}   Fecha: {guia.fecha.strftime('%Y-%m-%d')}")

    if guia.voided:
        c.setFont('Helvetica-Bold', 70)
        c.setFillColor(colors.red)
        c.saveState()
        c.translate(100*mm, 150*mm)
        c.rotate(30)
        c.drawCentredString(0, 0, 'ANULADA')
        c.restoreState()
        c.setFillColor(colors.black)

    y = H - 40*mm
    c.setFont("Helvetica-Bold", 12); c.drawString(20*mm, y, "Datos del Envío"); y -= 6*mm
    c.setFont("Helvetica", 11)
    c.drawString(20*mm, y, f"Cliente: {guia.cliente}"); y -= 6*mm
    c.drawString(20*mm, y, f"Destino: {guia.destino}"); y -= 6*mm
    c.drawString(20*mm, y, f"Ubicación: {guia.ciudad or ''}, {guia.estado or ''}, {guia.pais}  (CP: {guia.codigo_postal or ''})"); y -= 6*mm
    c.drawString(20*mm, y, f"Empresa: {guia.empresa_envio}"); y -= 6*mm
    c.drawString(20*mm, y, f"Medidas (cm): {guia.alto_cm} x {guia.ancho_cm} x {guia.largo_cm}"); y -= 6*mm
    c.drawString(20*mm, y, f"Peso real: {guia.peso_real_lb:.2f} lb   Volumétrico: {guia.peso_volumetrico_lb:.2f} lb   Facturable: {guia.peso_facturable_lb:.2f} lb"); y -= 6*mm
    c.drawString(20*mm, y, f"Precio total: Q {guia.precio_total:.2f}"); y -= 10*mm

    track_url = config.TRACK_BASE_URL + guia.numero_guia
    qr = generar_qr(track_url)
    qr_img = ImageReader(qr)
    c.drawImage(qr_img, 150*mm, (H-60*mm), 35*mm, 35*mm, mask='auto')
    c.setFont("Helvetica", 9)
    c.drawString(150*mm, (H-62*mm), "Escanea para rastrear")

    y -= 10*mm
    c.setFont("Helvetica-Bold", 12); c.drawString(20*mm, y, "Firma de Recibido"); y -= 10*mm
    c.line(20*mm, y, 90*mm, y); c.drawString(20*mm, y-5, "Firma del Cliente")
    c.line(100*mm, y, 180*mm, y); c.drawString(100*mm, y-5, "Nombre completo")
    y -= 15*mm

    c.setFont("Helvetica-Bold", 11); c.drawString(20*mm, y, "Términos y Condiciones (resumen):"); y -= 6*mm
    c.setFont("Helvetica", 9)
    terms = [
        "El contenido declarado es responsabilidad del remitente.",
        "No se transportan objetos prohibidos (armas, drogas, explosivos, dinero en efectivo, sustancias peligrosas).",
        "En caso de violación, el envío puede ser retenido y notificado a autoridades.",
        "Tiempos de entrega estimados; pueden variar por aduanas/clima.",
        "Uso del servicio implica aceptación de términos."
    ]
    for t in terms:
        c.drawString(22*mm, y, f"- {t}"); y -= 5*mm

    c.showPage(); c.save()
    guia.pdf_path = pdf_path
    db.session.commit()
    return pdf_path

# ---------- RUTAS ----------
@login_manager.user_loader
def load_user(uid):
    return User.query.get(int(uid))

@app.route('/')
def index():
    if not current_user.is_authenticated:
        return redirect(url_for('login'))
    return redirect(url_for('admin_dashboard' if current_user.role=='admin' else 'agencia_dashboard'))

@app.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        u = User.query.filter_by(username=request.form['username']).first()
        if u and u.check_password(request.form['password']) and u.active:
            login_user(u)
            return redirect(url_for('index'))
        flash('Credenciales inválidas o usuario inactivo', 'danger')
    return render_template('login.html')

@app.route('/logout')
def logout():
    logout_user()
    return redirect(url_for('login'))

# --- Admin
@app.route('/admin')
@login_required
def admin_dashboard():
    if current_user.role != 'admin': return redirect(url_for('agencia_dashboard'))
    guias = Guia.query.order_by(Guia.id.desc()).limit(50).all()
    tarifas = Tarifa.query.all()
    return render_template('admin_dashboard.html', guias=guias, tarifas=tarifas)

@app.route('/admin/tarifas', methods=['POST'])
@login_required
def admin_tarifas_post():
    if current_user.role != 'admin': return redirect(url_for('index'))
    empresa = request.form['empresa_envio']
    precio = float(request.form['precio_por_lb'])
    factor = int(request.form['factor_volumetrico'])
    t = Tarifa(empresa_envio=empresa, precio_por_lb=precio, factor_volumetrico=factor, activo=True)
    db.session.add(t); db.session.commit()
    flash('Tarifa actualizada', 'success')
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/guia/<int:gid>/pdf')
@login_required
def admin_pdf(gid):
    g = Guia.query.get_or_404(gid)
    if not g.pdf_path or not os.path.exists(g.pdf_path):
        generar_pdf(g)
    return send_file(g.pdf_path, as_attachment=False)

# --- Agencia
@app.route('/agencia')
@login_required
def agencia_dashboard():
    if current_user.role != 'agencia': return redirect(url_for('admin_dashboard'))
    guias = Guia.query.filter_by(user_id=current_user.id).order_by(Guia.id.desc()).all()
    return render_template('agencia_dashboard.html', guias=guiias)

@app.route('/agencia/nueva', methods=['GET','POST'])
@login_required
def agencia_nueva():
    if current_user.role != 'agencia': return redirect(url_for('index'))
    if request.method == 'POST':
        cliente = request.form['cliente']
        destino = request.form['destino']
        empresa = request.form['empresa_envio']
        alto = float(request.form['alto_cm'])
        ancho = float(request.form['ancho_cm'])
        largo = float(request.form['largo_cm'])
        peso_real = float(request.form['peso_real_lb'])
        contenido = request.form.get('contenido_interno','')
        pais = request.form.get('pais','US')
        cp = request.form.get('codigo_postal') or None
        ciudad = request.form.get('ciudad') or None
        estado = request.form.get('estado') or None

        tarifa = obtener_tarifa(empresa)
        pv = (alto*ancho*largo)/tarifa.factor_volumetrico  # lb
        pf = max(peso_real, pv)
        precio = round(pf * tarifa.precio_por_lb, 2)

        numero = siguiente_numero_guia()
        g = Guia(
            numero_guia=numero, user_id=current_user.id, cliente=cliente, destino=destino,
            empresa_envio=empresa, alto_cm=alto, ancho_cm=ancho, largo_cm=largo,
            peso_real_lb=peso_real, peso_volumetrico_lb=pv, peso_facturable_lb=pf,
            precio_total=precio, contenido_interno=contenido, estado='Recibido',
            fecha=datetime.utcnow().date(), pais=pais, codigo_postal=cp, ciudad=ciudad, estado=estado
        )
        db.session.add(g); db.session.commit()
        db.session.add(EstadoHist(guia_id=g.id, estado='Recibido'))
        db.session.commit()
        flash(f'Guía {numero} creada. Precio Q {precio:.2f}', 'success')
        return redirect(url_for('agencia_dashboard'))
    return render_template('agencia_nueva.html')

@app.route('/agencia/guia/<int:gid>/pdf')
@login_required
def agencia_pdf(gid):
    g = Guia.query.get_or_404(gid)
    if g.user_id != current_user.id and current_user.role!='admin':
        flash('Sin permiso', 'danger'); return redirect(url_for('index'))
    if not g.pdf_path or not os.path.exists(g.pdf_path):
        generar_pdf(g)
    return send_file(g.pdf_path, as_attachment=False)

# --- Anulación de guía (admin o dueño)
from datetime import datetime as dt
@app.route('/guia/<int:gid>/anular', methods=['POST'])
@login_required
def anular_guia(gid):
    g = Guia.query.get_or_404(gid)
    if current_user.role != 'admin' and g.user_id != current_user.id:
        flash('No tienes permiso para anular esta guía.', 'danger')
        return redirect(request.referrer or url_for('index'))
    if g.estado == 'Entregado':
        flash('No se puede anular una guía ya entregada.', 'warning')
        return redirect(request.referrer or url_for('index'))
    if g.voided:
        flash('La guía ya estaba anulada.', 'info')
        return redirect(request.referrer or url_for('index'))
    reason = request.form.get('reason','').strip()
    if len(reason) < 5:
        flash('Indica un motivo de anulación (mínimo 5 caracteres).', 'warning')
        return redirect(request.referrer or url_for('index'))
    g.voided = True
    g.void_reason = reason
    g.void_user = current_user.username
    g.void_timestamp = dt.utcnow()
    g.estado = 'Anulada'
    db.session.add(EstadoHist(guia_id=g.id, estado='Anulada', nota=reason))
    db.session.commit()
    flash(f'Guía {g.numero_guia} anulada correctamente.', 'success')
    return redirect(request.referrer or url_for('index'))

# --- Rastreo público
@app.route('/track/<numero>')
def track(numero):
    g = Guia.query.filter_by(numero_guia=numero).first_or_404()
    hist = EstadoHist.query.filter_by(guia_id=g.id).order_by(EstadoHist.timestamp.asc()).all()
    return render_template('track.html', guia=g, hist=hist)

# --- API ZIP lookup (proxy opcional)
@app.route('/api/ziplookup')
def ziplookup():
    country = request.args.get('country','US')
    code = request.args.get('zip','')
    try:
        r = requests.get(f"https://api.zippopotam.us/{country}/{code}", timeout=6)
        if r.status_code != 200:
            return jsonify({"ok": False}), 404
        data = r.json()
        places = data.get("places", [])
        out = [{"city": p.get("place name"), "state": p.get("state")} for p in places]
        return jsonify({"ok": True, "places": out, "country": data.get("country abbreviation")})
    except Exception as e:
        return jsonify({"ok": False, 'error': str(e)}), 500

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)
