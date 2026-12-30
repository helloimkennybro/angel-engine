"""Self-contained LLM backends and Hugging Face model storage."""

import os

from engine.paths import LLM_MODELS

LLM_DIR = LLM_MODELS
HF_HOME = os.path.join(LLM_DIR, '.cache', 'huggingface')
HF_HUB_CACHE = os.path.join(HF_HOME, 'hub')
os.environ['HF_HOME'] = HF_HOME
os.environ['HF_HUB_CACHE'] = HF_HUB_CACHE
os.environ['TRANSFORMERS_CACHE'] = HF_HUB_CACHE

