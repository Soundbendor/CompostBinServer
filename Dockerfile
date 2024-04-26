#code/Dockerfile
FROM condaforge/miniforge3:latest

WORKDIR /code

RUN apt-get update && apt-get install ffmpeg libsm6 libxext6  -y

COPY ./environment.yml /code/environment.yml

RUN conda env create -f environment.yml
ENV PATH /opt/conda/envs/compost-bin-server/bin:$PATH
RUN /bin/bash -c "source activate compost-bin-server"

COPY . /code

CMD ["uvicorn", "src.main:app", "--proxy-headers", "--host", "0.0.0.0", "--port", "80"]

