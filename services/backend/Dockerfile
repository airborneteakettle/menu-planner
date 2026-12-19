FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 FLASK_APP=wsgi.py
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --system --uid 10001 app && mkdir /data && chown app /data && chmod +x entrypoint.sh
USER app
ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["web"]
