# ml/models_ops/lama_wrapper.py
# Совместимый реэкспорт: общая обёртка LaMa живёт в scanlate.inpaint.
from scanlate.inpaint import AccurateLamaWrapper

__all__ = ["AccurateLamaWrapper"]
