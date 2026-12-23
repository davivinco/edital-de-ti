FROM python:3.13.18-slim-trixie
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir --root-user-action=ignore -r requirements.txt
COPY app ./app
RUN useradd -u 10001 -M vinco
USER vinco
ENV PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.principal:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header"]
