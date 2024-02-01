#code/Dockerfile
FROM conda-forge/mambaforge-pypy3:latest

WORKDIR /code

COPY ./environment.yml /code/environment.yml

RUN conda env create -f environment.yml
ENV PATH /opt/conda/envs/compost-bin-server/bin:$PATH
RUN /bin/bash -c "source activate compost-bin-server"

COPY . /code

CMD ["python3", "src/mongo_test.py"]

