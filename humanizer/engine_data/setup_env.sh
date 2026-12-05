#!/usr/bin/env bash
# Creates the training/serving environment for the style engine (Python 3.13, on D:).
set -u
cd "$(dirname "$0")/.."
PY313="/c/Users/CG/AppData/Local/Programs/Python/Python313/python.exe"
[ -d .venv ] || "$PY313" -m venv .venv
VPY=".venv/Scripts/python.exe"
"$VPY" -m pip install --upgrade pip >/dev/null 2>&1
ok=0
for cu in cu128 cu126 cu124; do
  echo "== trying torch from $cu"
  if "$VPY" -m pip install torch --index-url "https://download.pytorch.org/whl/$cu"; then ok=1; echo "TORCH_INDEX=$cu"; break; fi
done
[ $ok = 1 ] || { echo "TORCH INSTALL FAILED"; exit 1; }
"$VPY" -m pip install transformers peft trl bitsandbytes accelerate datasets sentence-transformers fastapi uvicorn python-docx || { echo "DEPS INSTALL FAILED"; exit 1; }
"$VPY" -c "import torch,transformers,peft,trl,bitsandbytes,sentence_transformers,fastapi;print('ENV_OK torch',torch.__version__,'cuda',torch.cuda.is_available(),'| transformers',transformers.__version__,'| peft',peft.__version__,'| trl',trl.__version__,'| bnb',bitsandbytes.__version__)"
