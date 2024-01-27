FROM python:3.10

WORKDIR /code

CMD['python3' 'src/mongo_test.py']

