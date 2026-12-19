FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 AIOPS_AUTH=password
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY aiops ./aiops
COPY web ./web
COPY data ./data
COPY reports ./reports
RUN useradd -m app && chown -R app /app
USER app
# Secrets are NEVER baked into the image. Set these in the host's settings:
#   AIOPS_SECRET          32+ random characters (signs session cookies)
#   AIOPS_ALLOWED_HOSTS   your public host name, e.g. ai-ops.example.com
#   ANTHROPIC_API_KEY     your own key (the host's secret store)
# Passwords: open a shell on the running container and run  python -m aiops set-password <user>
EXPOSE 8000
CMD ["python", "-m", "aiops", "serve", "--host", "0.0.0.0"]
