set -e
cd /home/user/alien-space-hardware/alien-space-of-science-main
P=/home/user/venv/bin/python
$P alien.py temporal --clusters /home/user/alien-space-hardware/hw_runs/full16399/temporal/clusters_frozen.json --coherence-model /home/user/alien-space-hardware/hw_runs/full16399/models/temporal_coherence --availability-model /home/user/alien-space-hardware/hw_runs/full16399/models/temporal_availability --max-venue-year 2024 --top-k 1000 10000 --output-dir /home/user/alien-space-hardware/hw_runs/full16399/results/temporal --sample-candidates 3000000
$P alien.py temporal --k 2 --clusters /home/user/alien-space-hardware/hw_runs/full16399/temporal/clusters_frozen.json --coherence-model /home/user/alien-space-hardware/hw_runs/full16399/models/temporal_coherence --availability-model /home/user/alien-space-hardware/hw_runs/full16399/models/temporal_availability --max-venue-year 2024 --top-k 1000 10000 --output-dir /home/user/alien-space-hardware/hw_runs/full16399/results/temporal_k2
echo ALL_TEMPORAL_DONE
