FROM python:3.12-slim
RUN python -m pip install --no-cache-dir --only-binary=:all: numpy==2.2.6 scipy==1.15.3
COPY runner.py /opt/mm/runner.py
USER 65534:65534
WORKDIR /tmp
ENTRYPOINT ["python","-I","-B","/opt/mm/runner.py"]
