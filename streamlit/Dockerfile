FROM condaforge/miniforge3:latest

WORKDIR /code
ARG DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    build-essential \
    curl \
    software-properties-common \
    git \
    && rm -rf /var/lib/apt/lists/*

COPY environment_streamlit.yml /code/environment_streamlit.yml
RUN conda env create -f environment_streamlit.yml
ENV PATH /opt/conda/envs/compost-bin-streamlit/bin:$PATH
RUN /bin/bash -c "source activate compost-bin-streamlit"

COPY streamlit.py /code

EXPOSE 8501

HEALTHCHECK CMD curl --fail http://localhost:8501/_stcore/health

ENTRYPOINT ["streamlit", "run", "streamlit_app.py", "--server.port=8501", "--server.address=0.0.0.0"]
