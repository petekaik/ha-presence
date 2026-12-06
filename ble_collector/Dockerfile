FROM python:3.12-slim
RUN pip install --no-cache-dir websocket-client==1.8.0 cryptography==44.0.0
COPY collector.py /app/collector.py
WORKDIR /data
CMD ["python", "-u", "/app/collector.py"]
