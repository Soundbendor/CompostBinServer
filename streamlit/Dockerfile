FROM python:3.12-slim

WORKDIR /code

RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /code/requirements.txt
RUN pip3 install --no-cache-dir -r /code/requirements.txt

# uid/gid 1000 maps to host UID 2147001001 on lxc-compost, which has read ACL access on /mnt/holocron/compostsense/secrets
RUN groupadd --gid 1000 streamlit \
    && useradd --create-home --uid 1000 --gid 1000 streamlit \
    && mkdir -p /code/.streamlit

COPY --chown=streamlit:streamlit auth.py /code/auth.py
COPY --chown=streamlit:streamlit models.py /code/models.py
COPY --chown=streamlit:streamlit ply_parser.py /code/ply_parser.py
COPY --chown=streamlit:streamlit api_driver.py /code/api_driver.py
COPY --chown=streamlit:streamlit streamlit.py /code/streamlit.py
COPY --chown=streamlit:streamlit views/ /code/views/
COPY --chown=streamlit:streamlit assets/ /code/assets/
COPY --chown=streamlit:streamlit .streamlit/config.toml /code/.streamlit/config.toml

USER streamlit

EXPOSE 8501

HEALTHCHECK CMD curl --fail http://localhost:8501/_stcore/health

ENTRYPOINT ["streamlit", "run", "streamlit.py", "--server.port=8501", "--server.address=0.0.0.0", "--server.headless=true", "--server.enableWebsocketCompression=false"]
