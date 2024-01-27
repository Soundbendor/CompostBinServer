#code/Dockerfile
FROM python:3.10

WORKDIR /code

COPY ./requirements.txt /code/requirements.txt

RUN pip3 install --no-cache-dir -r requirements.txt

COPY . /code

CMD ["python3", "src/mongo_test.py"]

