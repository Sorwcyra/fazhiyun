FROM python:3.12-slim

WORKDIR /app
RUN python -m pip install --no-cache-dir fastembed==0.9.1 'fastapi>=0.115,<1' 'uvicorn>=0.34,<1'
COPY service.py .
CMD ["python", "-m", "uvicorn", "service:app", "--host", "0.0.0.0", "--port", "8080"]
