FROM python:3.12.12-slim-bookworm
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY nimbus_service ./nimbus_service
COPY data ./data
COPY agent ./agent
COPY certs/ca_bundle.pem ./certs/
COPY tools ./tools
CMD ["python","-m","uvicorn","nimbus_service.main:app","--host","0.0.0.0","--port","8001"]
