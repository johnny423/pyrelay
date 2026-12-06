FROM python:3.11.1-slim

WORKDIR /app/

RUN sed -i 's|http://deb.debian.org/debian|http://archive.debian.org/debian|g; s|http://security.debian.org/debian-security|http://archive.debian.org/debian-security|g' /etc/apt/sources.list
RUN apt-get update
RUN apt-get install build-essential -y
RUN apt-get install pkg-config -y --no-install-recommends

COPY pyproject.toml requirements.txt  /app/

RUN pip install -r requirements.txt

COPY pyrelay /app/pyrelay
ENV PYTHONPATH=/app
