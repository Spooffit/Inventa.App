FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SERVE_STATIC=1

WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY manage.py .
COPY config/ config/
COPY inventory/ inventory/
RUN DJANGO_SECRET_KEY=collectstatic python manage.py collectstatic --noinput

USER 10001:10001
EXPOSE 8000

CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py setup_roles && exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers 1 --threads 2 --timeout 60 --no-control-socket"]
