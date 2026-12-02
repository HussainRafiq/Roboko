FROM python:3.12-slim

# Chromium + driver so Selenium works out of the box in the container
RUN apt-get update && apt-get install -y --no-install-recommends chromium chromium-driver \
    && rm -rf /var/lib/apt/lists/*
ENV CHROME_BIN=/usr/bin/chromium CHROMEDRIVER=/usr/bin/chromedriver ROBOKO_DATA_DIR=/data

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

EXPOSE 8000
VOLUME /data
CMD ["roboko", "serve", "--host", "0.0.0.0"]
