FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    AIOPS_AUTH=demo AIOPS_PUBLIC_DEMO=1 \
    AIOPS_ALLOWED_HOSTS=".hf.space,localhost,127.0.0.1" \
    PORT=7860
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY aiops ./aiops
COPY web ./web
COPY data ./data
COPY reports ./reports
# Download the small search model now, so the running site never needs the internet.
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='data/models')"
RUN useradd -m -u 1000 app && chown -R app /app
USER app
# No ANTHROPIC_API_KEY and no Claude login here, on purpose: the site answers only the saved example
# questions, so a visitor can never spend anyone's money. Everything in it is fictional.
EXPOSE 7860
CMD ["python", "-m", "aiops", "serve", "--host", "0.0.0.0"]
