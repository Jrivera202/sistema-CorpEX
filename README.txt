Versión parcheada con rutas absolutas para que no aparezca 'archivo no encontrado' al generar/ver PDF.

Pasos:
1) python -m venv .venv
2) Activar entorno y: pip install -r requirements.txt
3) (Si venías de otra versión) borra corpex.db
4) python seed.py
5) flask --app app run --debug

Los PDFs se guardan SIEMPRE en: generated_pdfs/ dentro de la carpeta del proyecto.
