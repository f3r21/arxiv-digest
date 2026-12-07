FROM python:3.15-slim-trixie

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt

COPY *.py ./
COPY inbox ./inbox
COPY templates ./templates
COPY tests ./tests

CMD ["python", "-u", "main.py"]
