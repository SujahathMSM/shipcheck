# LangGraph Platform image (self-hosted enterprise stack AND LangGraph Cloud
# both build from this). The base image ships the LangGraph API server.
FROM langgraph/langgraph-api:3.12

# Install the project (src layout) into the image's environment.
ADD . /deps/shipcheck
RUN PYTHONDONTWRITEBYTECODE=1 pip install --no-cache-dir -e /deps/shipcheck

# Graph registry read by the API server.
ENV LANGSERVE_GRAPHS='{"shipcheck": "shipcheck.graph:graph"}'

WORKDIR /deps/shipcheck/src
EXPOSE 2024
