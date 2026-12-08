FROM python:3.11-slim

WORKDIR /app

# Helyi idő (Europe/Budapest) a naplókban és az időbélyegekben
COPY --from=nodered/node-red:latest /usr/share/zoneinfo/Europe/Budapest /etc/localtime

COPY publisher/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY publisher/publisher.py .
COPY simulator/szimulator.py .

ENV PYTHONPATH=/app

CMD ["python", "-u", "publisher.py"]