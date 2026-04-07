# Horton — Social Engineering CTF Training Tool
# Uses python:3.11-slim to keep the image lean (~300MB vs ~900MB full)

FROM python:3.11-slim

WORKDIR /app

# Install dependencies first (cached layer — only rebuilds when requirements change)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY . .

# Never run as root in a container
RUN useradd -m horton
USER horton

# Environment variables can be passed at runtime:
#   docker run -e LLM_PROVIDER=anthropic -e ANTHROPIC_API_KEY=sk-ant-... horton
# Or via .env file:
#   docker run --env-file .env horton

CMD ["python", "main.py"]
