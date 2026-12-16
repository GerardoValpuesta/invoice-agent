FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY invoice_agent ./invoice_agent

# Inside the container the app must listen on all interfaces;
# compose publishes the port on 127.0.0.1 only.
ENV HOST=0.0.0.0 OLLAMA_URL=http://host.docker.internal:11434
EXPOSE 8000
CMD ["python", "-m", "invoice_agent.api"]
