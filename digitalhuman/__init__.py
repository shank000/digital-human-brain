"""数字人 · 单人数字伙伴，DeepSeek 负责模型推理。"""

import os

# Audio normalization does not need a host-wide OpenBLAS thread pool. A thread per
# logical core can reserve hundreds of MiB of commit on Windows.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")
