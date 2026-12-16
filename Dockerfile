FROM python:3.12-slim
WORKDIR /app
COPY main.py /app/main.py
ENV PYTHONUNBUFFERED=1
EXPOSE 8890
CMD ["python", "main.py"]
