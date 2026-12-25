FROM python:3.14-slim
WORKDIR /app
# Standard library plus maxminddb (reads the DB-IP geolocation database). The checksums make it the same code that was tested
COPY requirements.txt ./
RUN pip install --no-cache-dir --no-deps --require-hashes -r requirements.txt
COPY app.py auth.py ./
COPY static ./static
USER 1000:10
CMD ["python", "-u", "app.py"]
