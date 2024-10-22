FROM python:3.12-slim

WORKDIR /code

RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y \
    build-essential \
    curl \
    software-properties-common \
    git \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /code/requirements.txt
RUN pip3 install --no-cache-dir -r requirements.txt

COPY streamlit.py /code
COPY api_driver.py /code
COPY .streamlit/ /code/.streamlit/
COPY cfg/food_waste_map.csv /code/food_waste_map.csv

EXPOSE 8501

HEALTHCHECK CMD curl --fail http://localhost:8501/_stcore/health

ENTRYPOINT ["streamlit", "run", "streamlit.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true", "--server.enableWebsocketCompression=false"]
