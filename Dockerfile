FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 TZ=America/Bogota
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY bot.py respaldo.py ./
COPY deuda ./deuda
VOLUME ["/app/data"]
CMD ["python", "bot.py"]
