#!/usr/bin/env bash
set -euo pipefail

root_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
remote=${STATION_PI_REMOTE:-gumapi@gumapi.local}
ssh_options=(-i ~/.ssh/gumapi5_ed25519 -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=8)
venv_path=.venvs/observation-station

cd -- "$root_dir"
./deploy_to_pi.sh servomotor_monitoring station_controller station_web

model_file=$root_dir/../yolo11n.pt
if [[ -f $model_file ]]; then
    printf 'Copie du modèle yolo11n.pt sur la Raspberry Pi…\n'
    scp "${ssh_options[@]}" -- "$model_file" "$remote:yolo11n.pt"
else
    printf 'YOLO téléchargera le modèle officiel sur la Pi si nécessaire.\n'
fi

printf 'Création de l’environnement Python sur la Raspberry Pi…\n'
if ! ssh "${ssh_options[@]}" "$remote" \
    "python3 -m venv '$venv_path' && \
     '$venv_path/bin/python' -m pip install --upgrade pip && \
     '$venv_path/bin/python' -m pip install --index-url https://download.pytorch.org/whl/cpu torch torchvision && \
     if '$venv_path/bin/python' -m pip show opencv-python-headless >/dev/null 2>&1; then
         '$venv_path/bin/python' -m pip uninstall -y opencv-python-headless opencv-python
     fi && \
     '$venv_path/bin/python' -m pip install -r station_web/requirements.txt && \
     '$venv_path/bin/python' -m pip check && \
     '$venv_path/bin/python' -" <<'PY'
import cv2
import numpy as np
import smbus2
import torch
import ultralytics

print(f"Dépendances chargées : OpenCV {cv2.__version__}, PyTorch {torch.__version__}, "
      f"Ultralytics {ultralytics.__version__}", flush=True)
model = ultralytics.YOLO("yolo11n.pt", task="detect")
frame = np.zeros((320, 320, 3), dtype=np.uint8)
result, = model.predict(frame, device="cpu", imgsz=320, verbose=False)
print(f"Inférence YOLO validée sur CPU ({result.speed['inference']:.0f} ms).")
PY
then
    printf '\nInstallation interrompue. Si le module venv manque sur la Pi, exécuter une fois :\n' >&2
    printf '  sudo apt update && sudo apt install python3-venv\n' >&2
    printf 'Puis relancer %s depuis le PC.\n' "${0##*/}" >&2
    exit 1
fi

printf '\nInstallation terminée. Lancer maintenant :\n'
printf '  ./launch_station.sh\n'
