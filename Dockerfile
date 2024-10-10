#code/Dockerfile
FROM condaforge/miniforge3:latest

WORKDIR /code

COPY ./environment.yml /code/environment.yml

RUN conda env create --name compost-bin-server --file environment.yml
ENV PATH /opt/conda/envs/compost-bin-server/bin:$PATH
RUN /bin/bash -c "source activate compost-bin-server"
RUN conda uninstall -n compost-bin-server --force opencv
RUN conda install -n compost-bin-server -c fastai opencv-python-headless

COPY . /code

CMD ["uvicorn", "src.main:app", "--proxy-headers", "--host", "0.0.0.0", "--port", "80", "--access-logfile", "-"]
