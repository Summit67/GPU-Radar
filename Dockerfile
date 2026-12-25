FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home radar
COPY . .
RUN mkdir -p /app/staticfiles
USER radar
CMD ["waitress-serve","--port=8080","radar.wsgi:application"]

