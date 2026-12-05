"""Export the bytes occupied by Qdrant data on each read-only volume."""
import os
import time
from pathlib import Path
from prometheus_client import Gauge, start_http_server

used = Gauge("rag_qdrant_storage_bytes","File bytes in Qdrant storage",["peer"])
start_http_server(9101)
while True:
    for volume in Path("/storage").iterdir():
        total = 0
        for folder, _, files in os.walk(volume):
            for filename in files:
                try:
                    total += (Path(folder)/filename).stat().st_size
                except FileNotFoundError:
                    continue
        used.labels(volume.name).set(total)
    time.sleep(30)

