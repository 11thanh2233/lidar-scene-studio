# LiDAR Scene Studio as a shared server: the Studio plus P1–P2 fast preview (no Blender), one shared password.
# Build from the repository root:  docker build -f deploy/Dockerfile -t lidar-scene-studio .
# The image holds code only. nuScenes, the GLB models and the user data are mounted at run time (see docker-compose.yml).
FROM python:3.11-slim

# Versions of the team's working environment; opencv headless because a server has no display.
RUN pip install --no-cache-dir numpy==2.4.6 scipy==1.17.1 matplotlib==3.11.2 pillow==13.0.0 psutil==7.2.2 opencv-python-headless==5.1.0.95

# P1–P2 opens its GLB path only when it is given a Blender executable, and calls it only for the Cycles render.
# This image has no Blender: fast preview works, choosing "Blender Cycles" answers with this error.
RUN printf '#!/bin/sh\necho "Blender is not part of this image: use fast preview." >&2\nexit 1\n' > /usr/local/bin/no-blender \
    && chmod +x /usr/local/bin/no-blender

WORKDIR /app
COPY source-tool/lidar-scene-studio source-tool/lidar-scene-studio
COPY p1_p2 p1_p2
COPY deploy/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && useradd --create-home studio && mkdir -p /studio-home /bank && chown studio /studio-home /bank /app/p1_p2/map_expansion

ENV STUDIO_HOME=/studio-home PORT=8932 PYTHONUNBUFFERED=1 MPLCONFIGDIR=/tmp/matplotlib
USER studio
EXPOSE 8932
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s \
    CMD python -c "import os, socket; socket.create_connection(('127.0.0.1', int(os.environ['PORT'])), 4)"
ENTRYPOINT ["/entrypoint.sh"]
