# Runs page + API in one container (an alternative to Vercel).
# The React page is already built into public/ (cd web && npm run build).
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt
COPY app.py ./
COPY drawcheck/ drawcheck/
COPY api/ api/
COPY data/ data/
COPY public/ public/
ENV PORT=8000
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app:app --host 0.0.0.0 --port ${PORT}"]
