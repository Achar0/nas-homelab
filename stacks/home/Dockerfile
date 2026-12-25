FROM python:3.14-slim
WORKDIR /app
# Standard library plus cryptography (passkey signatures). The checksums make it the same code that was tested
COPY requirements.txt ./
RUN pip install --no-cache-dir --no-deps --require-hashes -r requirements.txt
COPY server.py auth.py passkeys.py settings.py discovery.py docker.py guest.py feeds.py attention.py backups.py updates.py arrivals.py episodes.py telegram.py report.py news_db.py weather.py desk.py iptv.py feeds.json ./
COPY static ./static
USER 1000:10
CMD ["python", "-u", "server.py"]
