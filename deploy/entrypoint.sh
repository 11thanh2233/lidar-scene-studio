#!/bin/sh
# Start the shared Studio. Mounts: /nuscenes (nuscenes-mini, nuscenes-lidarseg-mini, nuscenes-maps), /assets (GLB models),
# /bank (photo donors, may be empty), /studio-home (datasets, batches, projects, settings: keep it on a volume).
set -e
: "${STUDIO_PASSWORD:?Set STUDIO_PASSWORD: the one password every user types (12 characters or more)}"
home="${STUDIO_HOME:-/studio-home}"
mkdir -p "$home/data" "$home/runs"
[ -e /app/p1_p2/map_expansion/expansion ] || ln -s /nuscenes/nuscenes-maps/expansion /app/p1_p2/map_expansion/expansion
if [ ! -f "$home/data/nusc.json" ]; then   # first start: index nuScenes mini (the file holds paths under /nuscenes)
    [ -d /nuscenes/nuscenes-mini ] || { echo "Mount nuScenes at /nuscenes (it needs /nuscenes/nuscenes-mini)." >&2; exit 1; }
    cd /app/source-tool/lidar-scene-studio
    python -I adapters.py nusc --root /nuscenes/nuscenes-mini --seg-root /nuscenes/nuscenes-lidarseg-mini \
        --map-root /nuscenes/nuscenes-maps --out "$home/data/nusc.json"
fi
cd /app
python="$(python -c 'import os, sys; print(os.path.realpath(sys.executable))')"
exec "$python" p1_p2/p1p2.py --project source-tool/lidar-scene-studio --bank-dir /bank --ai-python "$python" \
    --assets /assets --cycles-blender /usr/local/bin/no-blender --runs-dir "$home/runs" --host 0.0.0.0 --port "${PORT:-8932}"
