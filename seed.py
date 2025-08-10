from app import db, User, Tarifa, app
with app.app_context():
    db.create_all()
    if not User.query.filter_by(username='admin').first():
        u = User(username='admin', role='admin', agency=None, active=True)
        u.set_password('demo2025')
        db.session.add(u)
    if not User.query.filter_by(username='agencia1').first():
        a = User(username='agencia1', role='agencia', agency='Agencia 1', active=True)
        a.set_password('demo2025')
        db.session.add(a)
    if not Tarifa.query.first():
        db.session.add(Tarifa(empresa_envio='DHL', precio_por_lb=45.0, factor_volumetrico=166, activo=True))
        db.session.add(Tarifa(empresa_envio='FEDEX', precio_por_lb=42.0, factor_volumetrico=166, activo=True))
        db.session.add(Tarifa(empresa_envio='ECONOMICO', precio_por_lb=30.0, factor_volumetrico=166, activo=True))
    db.session.commit()
    print('Usuarios y tarifas creados.')
