#code/Dockerfile
FROM condaforge/miniforge3:latest

WORKDIR /code

COPY ./environment.yml /code/environment.yml

RUN conda env create -f environment.yml
ENV PATH /opt/conda/envs/compost-bin-server/bin:$PATH
RUN /bin/bash -c "source activate compost-bin-server"

COPY . /code

CMD ["uvicorn", "fastapi_skeleton.main:app", "--proxy-headers", "--host", "0.0.0.0", "--port", "80"]

