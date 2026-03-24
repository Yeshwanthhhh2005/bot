FROM python:3.12-slim

WORKDIR /app

# Install system deps for PyMuPDF, python-docx
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Build frontend (optional — skip if dist/ already exists in image context)
RUN if [ -f package.json ]; then \
      apt-get update && apt-get install -y --no-install-recommends nodejs npm && \
      npm ci --ignore-scripts && npm run build && \
      apt-get purge -y nodejs npm && rm -rf /var/lib/apt/lists/*; \
    fi

EXPOSE 5055

ENV ENVIRONMENT=production \
    HOST=0.0.0.0 \
    PORT=5055

CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "5055"]
